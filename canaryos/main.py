"""CanaryOS. The control loop owns motion and recovery. HTTP reads are passive."""
from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

import httpx
import uvicorn
from fastapi import FastAPI, HTTPException, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse

from canaryos.config import Settings
from canaryos.postmortem_printer import PostmortemPrinter
from canaryos.serial_mcu import RFIDRegistry, SerialMCUManager
from canaryos.vision import VisionEngine
from canaryos.voice_and_hud import HdmiHudRenderer, VoiceSynthesizer

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("canaryos.main")


class CanarySupervisor:
    """Core state machine linking physical invariants to AdmiralOS container health."""

    def __init__(self, settings: Settings, enable_voice_output: bool = True) -> None:
        self.settings = settings
        self.rfid_registry = RFIDRegistry(settings.rfid_registry_file)
        self.mcu = SerialMCUManager(
            serial_port=settings.serial_port,
            baud=settings.serial_baud,
            simulate_mode=settings.simulate_hardware,
            rfid_registry=self.rfid_registry,
            on_rfid_event=self._on_rfid_tap,
        )
        self.vision = VisionEngine(
            camera_device=settings.camera_device,
            simulate_mode=settings.simulate_hardware,
        )
        self.voice = VoiceSynthesizer(
            models_dir=settings.models_dir,
            audio_device=settings.audio_device,
            enabled=enable_voice_output,
        )
        self.printer = PostmortemPrinter(
            postmortems_dir=settings.postmortems_dir,
            printer_enabled=settings.printer_enabled,
            printer_queue_name=settings.printer_queue_name,
        )
        self.hud = HdmiHudRenderer(
            state_provider=self.status_dict,
            hdmi_enabled=settings.hdmi_hud_enabled,
        )

        self.boot_ts = time.time()
        self.mode: str = "PROBATION_CHAOS" if settings.is_cursed_release else "HEALTHY"
        self.safety_tripped: bool = False
        self.trip_reason: str = ""
        self.trip_ts: float = 0.0
        self.drill_active: bool = False
        self.last_postmortem: dict | None = None
        self.report_task = None
        self._stop = False
        self._task: asyncio.Task | None = None

    def start_hardware(self) -> None:
        self.pending = None
        self.record_error = ""
        self.home_samples = 0
        self.last_sample = -1
        self.started = 0.0
        self.armed_before = False
        self.can_start = False
        self.mcu.start()
        self.vision.start()
        path = self.settings.pending_rollback_file
        if path.exists():
            try:
                incident = json.loads(path.read_text())
                if (incident["simulated"] != self.mcu.snapshot().simulated
                        or not incident.get("incident_id") or "trip_epoch" not in incident):
                    raise ValueError("Incompatible incident. Check the data volume.")
                self.pending = incident
                self.trip_reason = incident["trip_reason"]
                self.trip_ts = time.monotonic()
                self.safety_tripped = True
                self.mode = "SAFETY_TRIPPED" if self.settings.is_cursed_release else "RETURNING"
            except (ValueError, KeyError, TypeError, OSError) as exc:
                self.record_error = f"Check pending incident: {exc}"
        else:
            self.mode = "HEALTHY" if self.mcu.snapshot().simulated else "WAITING"
            self.voice.say("I'm on the clock.")
        self.mcu.home()
        self.tick()
        self.hud.start()

    def stop_hardware(self) -> None:
        self._stop = True
        self.mcu.home()
        self.hud.stop()
        self.vision.stop()
        self.mcu.stop()
        self.voice.stop()

    def evaluate_safety_invariants(self, s=None) -> list[str]:
        s = s or self.mcu.snapshot()
        if not s.simulated:
            if not s.connected or time.time() - s.last_update_ts > 0.65:
                return ["UNO_OFFLINE"]
            if s.fault:
                return ["WINCH_FAULT"]
            if not s.stroke:
                return ["BENCH_MODE"]
        violations = []
        if s.limit_hit:
            violations.append("HARD_HAT_LIMIT_SWITCH_HIT")
        if s.anvil_pct >= self.settings.danger_anvil_pct:
            violations.append("ANVIL_CLEARANCE_CRITICAL")
        if s.ldr_raw <= self.settings.danger_ldr_threshold:
            violations.append("BEAM_BLOCKED")
        if s.tilt_hits >= self.settings.danger_tilt_hits:
            violations.append("PERCH_VIBRATION")
        if s.temp_c >= self.settings.max_temp_c or s.temp_c < 5:
            violations.append("TEMPERATURE_OUT_OF_RANGE")
        return violations

    async def run_loop(self) -> None:
        while not self._stop:
            try:
                self.tick()
            except Exception:
                logger.exception("Supervisor stopped")
                self.record_error = "Controller error. Inspect the logs."
                self.mcu.home()
                return
            await asyncio.sleep(0.04)

    def tick(self) -> None:
        s = self.mcu.snapshot()
        self.vision.set_anvil_hint(s.anvil_pct)
        violations = self.evaluate_safety_invariants(s)
        at_home = s.home and s.steps == 0 and s.anvil_pct == 0 and not violations
        pressed = s.armed and not self.armed_before
        self.armed_before = s.armed
        now = time.monotonic()
        if self.record_error:
            self.mode = "FAULT"
            return
        if self.safety_tripped:
            if self.settings.is_cursed_release:
                # Preserve the first event across retries. Never run the motor twice.
                if (self.settings.exit_on_safety_trip and now - self.trip_ts >= 20
                        and (at_home or now - self.trip_ts >= 45)):
                    os._exit(42)
                return
            if not at_home:
                self.home_samples = 0
            elif s.sample != self.last_sample:
                self.last_sample = s.sample
                self.home_samples += 1
            if self.home_samples >= 3 and not s.armed:
                self._finish_recovery()
            return

        if self.started:
            if not s.simulated and not s.armed:
                violations.append("BUTTON_RELEASED")
            if now - self.started > 45:
                violations.append("TRAVEL_TIMEOUT")
            if violations:
                self._handle_safety_trip(" + ".join(violations), s)
                return
            self.mcu.command(anvil_pct=92, head_deg=int(90 + 12 * math.sin(now * 12)), alarm="RED")
            return

        if not at_home:
            self.mode = "WAITING"
            self.can_start = False
            return
        if self.mode == "WAITING":
            self.mode = "HEALTHY"
        if not s.armed:
            self.can_start = True
        if not self.printing and ((s.simulated and self.settings.is_cursed_release) or (pressed and self.can_start)):
            self._begin()
        else:
            self.mcu.command(anvil_pct=0, head_deg=self.vision.snapshot().recommended_servo_deg,
                             alarm="GREEN")

    def _begin(self) -> None:
        self.can_start = False
        self.started = time.monotonic()
        self.drill_active = not self.settings.is_cursed_release
        self.mode = "CHAOS_DRILL" if self.drill_active else "PROBATION_CHAOS"
        self.voice.say("Was that tested?" if self.drill_active else "Who approved this release?")

    def _handle_safety_trip(self, reason, s) -> None:
        self.safety_tripped = True
        self.trip_reason = reason
        self.trip_ts = time.monotonic()
        self.mode = "RETURNING" if self.drill_active else "SAFETY_TRIPPED"
        self.mcu.home()
        self.voice.say("I asked for a raise.")
        now = datetime.now(timezone.utc)
        key = now.strftime("%Y%m%d-%H%M%S-%f")
        path = self.settings.incidents_dir / f"crashcam_{key}.jpg"
        cfg = self.settings
        incident = {
            "incident_id": key, "timestamp_utc": now.strftime("%Y-%m-%d %H:%M:%S UTC"),
            "trip_epoch": now.timestamp(), "simulated": s.simulated,
            "source": "Local drill" if self.drill_active else "Fault configuration",
            "failed_version": cfg.release_version, "commit_author": cfg.commit_author,
            "commit_sha": cfg.commit_sha, "repo_url": cfg.repo_url,
            "commit_message": cfg.commit_message, "trip_reason": reason,
            "anvil_pct": round(s.anvil_pct, 1), "ldr_raw": s.ldr_raw,
            "tilt_hits": s.tilt_hits, "temp_c": s.temp_c, "snapshot_path": str(path),
            "camera_live": self.vision.snapshot().camera_live,
        }
        self.pending = incident
        self.drill_active = False
        self.started = 0
        self.home_samples = 0
        self.last_sample = s.sample
        pending = cfg.pending_rollback_file
        temp = pending.with_suffix(".tmp")
        temp.write_text(json.dumps(incident, indent=2))
        temp.replace(pending)
        try:
            self.vision.capture_crash_snapshot(path, release_version=cfg.release_version,
                commit_author=cfg.commit_author, commit_message=cfg.commit_message,
                trip_reason=reason, anvil_pct=s.anvil_pct)
        except Exception:
            logger.exception("Frame unavailable")

    def _finish_recovery(self) -> None:
        incident = self.pending.copy()
        incident["restored_version"] = self.settings.release_version
        incident["recovery_s"] = round(max(0, time.time() - incident["trip_epoch"]), 2)
        incident["home_confirmed"] = True
        archive = self.settings.incidents_dir / ("incident_" + incident["incident_id"] + ".json")
        archive.write_text(json.dumps(incident, indent=2))
        self.settings.pending_rollback_file.unlink()
        self.pending = None
        self.safety_tripped = False
        self.trip_reason = ""
        self.mode = "RECOVERED"
        self.voice.say("Still employed.")
        self.last_postmortem = {**incident, "print_status": "preparing"}
        self.report_task = asyncio.create_task(self._report(incident))

    async def _report(self, incident):
        try:
            cert = await asyncio.to_thread(self.printer.generate_and_print, incident)
            self.last_postmortem = {**incident, **cert}
        except Exception:
            logger.exception("Report generation failed")
            self.last_postmortem = {**incident, "print_status": "failed"}

    def start_chaos_drill(self) -> dict:
        if not self.mcu.snapshot().simulated or self.settings.is_cursed_release:
            raise HTTPException(403, "Use the local hold button on the baseline rig.")
        if self.health_report()[0] != 200 or self.started or self.printing:
            raise HTTPException(409, "Wait for home and the previous report.")
        self._begin()
        return self.status_dict()

    @property
    def printing(self):
        return bool(self.last_postmortem and self.last_postmortem["print_status"] == "preparing")

    def reset_to_healthy(self) -> dict:
        if self.settings.is_cursed_release or not self.mcu.snapshot().simulated:
            raise HTTPException(403, "Reset is only available in a simulated drill.")
        if self.started:
            self._handle_safety_trip("OPERATOR_STOP", self.mcu.snapshot())
        elif not self.safety_tripped:
            self.mcu.home()
            self.mode = "HEALTHY"
        return self.status_dict()

    def _on_rfid_tap(self, uid: str, role: str) -> None:
        if role == "chaos_yolo":
            self.start_chaos_drill()
        else:
            self.reset_to_healthy()

    def health_report(self) -> tuple[int, dict]:
        s = self.mcu.snapshot()
        problems = self.evaluate_safety_invariants(s)
        if not self.started and (not s.home or s.steps or s.anvil_pct):
            problems.append("HOME_UNCONFIRMED")
        reason = self.record_error or self.trip_reason or " + ".join(problems)
        unhealthy = self.safety_tripped or bool(reason)
        return (503 if unhealthy else 200), {
            "status": "unhealthy" if unhealthy else "healthy", "mode": self.mode,
            "release_version": self.settings.release_version,
            "release_channel": self.settings.release_channel,
            "safety_tripped": self.safety_tripped, "trip_reason": reason,
            "uptime_s": round(time.time() - self.boot_ts, 1),
        }

    def status_dict(self) -> dict:
        code, health = self.health_report()
        return {
            **health,
            "http_health_code": code,
            "commit_author": self.settings.commit_author,
            "commit_sha": self.settings.commit_sha,
            "commit_message": self.settings.commit_message,
            "repo_url": self.settings.repo_url,
            "danger_anvil_pct": self.settings.danger_anvil_pct,
            "danger_ldr": self.settings.danger_ldr_threshold,
            "danger_tilt": self.settings.danger_tilt_hits,
            "hdmi_kms_active": self.hud.kms_active,
            "subtitle": self.voice.latest_subtitle(),
            "speech_log": self.voice.recent_lines(),
            "mcu": self.mcu.snapshot().to_dict(),
            "vision": {
                "camera_live": self.vision.snapshot().camera_live,
                "motion_detected": self.vision.snapshot().motion_detected,
                "motion_x_norm": self.vision.snapshot().motion_x_norm,
                "privacy_redactions": self.vision.snapshot().privacy_redactions,
                "recommended_servo_deg": self.vision.snapshot().recommended_servo_deg,
                "fps": self.vision.snapshot().fps,
            },
            "report_busy": self.printing,
            "last_postmortem": self.last_postmortem,
            "has_postmortem_pdf": bool(self.last_postmortem and self.last_postmortem.get("pdf_path")),
        }


# --- Witness Node Mode (Optional 2nd AdmiralOS Fleet Device) ---


class WitnessSupervisor:
    """Independent fleet black-box flight recorder watching barnaby-prime across crashes."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.target_url = settings.target_canary_url.rstrip("/")
        self.events: list[dict] = []
        self.target_online: bool = False
        self.outage_started_ts: float | None = None
        self.last_outage_duration_s: float | None = None
        self.last_seen_version: str = "unknown"
        self._stop = False

    async def run_loop(self) -> None:
        async with httpx.AsyncClient(timeout=2.0) as client:
            while not self._stop:
                now = time.time()
                try:
                    resp = await client.get(f"{self.target_url}/api/status")
                    data = resp.json()
                    ver = str(data.get("release_version", "unknown"))
                    healthy = resp.status_code == 200 and data.get("status") == "healthy"
                    if not healthy and self.outage_started_ts is None:
                        self.outage_started_ts = now
                        self._record("OUTAGE_DETECTED", f"{ver} reported {data.get('trip_reason')}")
                    elif healthy and self.outage_started_ts is not None:
                        dur = round(now - self.outage_started_ts, 2)
                        self.last_outage_duration_s = dur
                        self.outage_started_ts = None
                        self._record("SERVICE_RECOVERED", f"Restored to {ver} in {dur}s")
                    self.target_online = True
                    self.last_seen_version = ver
                except Exception:
                    if self.outage_started_ts is None:
                        self.outage_started_ts = now
                        self._record("CONTAINER_UNREACHABLE", "No response from the primary")
                    self.target_online = False
                await asyncio.sleep(0.75)

    def _record(self, kind: str, detail: str) -> None:
        self.events.insert(
            0,
            {
                "timestamp_utc": datetime.now(timezone.utc).strftime("%H:%M:%S UTC"),
                "event": kind,
                "detail": detail,
            },
        )
        del self.events[40:]


EDGEWIRE_HTML = Path(__file__).with_name("station.html").read_text(encoding="utf-8")


def create_app(
    settings: Settings | None = None,
    *,
    enable_voice_output: bool = True,
) -> FastAPI:
    cfg = settings or Settings.from_env()

    if cfg.node_role == "witness":
        witness = WitnessSupervisor(cfg)

        @asynccontextmanager
        async def witness_lifespan(_app: FastAPI):
            task = asyncio.create_task(witness.run_loop())
            yield
            witness._stop = True
            task.cancel()

        w_app = FastAPI(title="CanaryOS Black-Box Witness", lifespan=witness_lifespan)

        @w_app.get("/healthz")
        async def witness_health():
            return {"status": "healthy", "role": "witness", "target_online": witness.target_online}

        @w_app.get("/")
        @w_app.get("/api/witness")
        async def witness_status():
            return {
                "role": "witness",
                "target_url": witness.target_url,
                "target_online": witness.target_online,
                "last_seen_version": witness.last_seen_version,
                "last_outage_duration_s": witness.last_outage_duration_s,
                "events": witness.events,
            }

        return w_app

    supervisor = CanarySupervisor(cfg, enable_voice_output=enable_voice_output)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        supervisor.start_hardware()
        supervisor._task = asyncio.create_task(supervisor.run_loop())
        yield
        supervisor.stop_hardware()
        if supervisor.report_task:
            await supervisor.report_task
        if supervisor._task:
            supervisor._task.cancel()

    app = FastAPI(title="CanaryOS Physical Deployment Canary", lifespan=lifespan)
    app.state.supervisor = supervisor

    @app.get("/", response_class=HTMLResponse)
    async def index():
        return EDGEWIRE_HTML

    @app.get("/healthz")
    async def healthz():
        code, report = supervisor.health_report()
        return JSONResponse(status_code=code, content=report)

    @app.get("/api/status")
    async def api_status():
        return supervisor.status_dict()

    @app.get("/api/hud.jpg")
    async def api_hud_jpg():
        return Response(content=supervisor.hud.latest_jpeg(), media_type="image/jpeg")

    @app.get("/api/camera.mjpg")
    async def api_camera_mjpg():
        async def stream():
            while not supervisor._stop:
                frame = supervisor.vision.latest_jpeg()
                yield (
                    b"--frame\r\n"
                    b"Content-Type: image/jpeg\r\n\r\n" + frame + b"\r\n"
                )
                await asyncio.sleep(0.12)

        return StreamingResponse(stream(), media_type="multipart/x-mixed-replace; boundary=frame")

    @app.post("/api/drill/start")
    async def api_drill_start():
        return supervisor.start_chaos_drill()

    @app.post("/api/drill/reset")
    async def api_drill_reset():
        return supervisor.reset_to_healthy()

    @app.post("/api/sim/{event_type}")
    async def api_sim_event(event_type: str):
        if cfg.simulate_hardware != "true":
            raise HTTPException(403, "Simulation disabled")
        try:
            result = supervisor.mcu.inject_simulated_event(event_type)
            supervisor.tick()
            return result
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/postmortems/latest.json")
    async def report_json():
        if not supervisor.last_postmortem:
            raise HTTPException(404, "No completed incident this session")
        return supervisor.last_postmortem

    @app.get("/api/postmortems/latest.pdf")
    async def api_latest_pdf():
        pdf = cfg.postmortems_dir / "latest.pdf"
        if not pdf.is_file():
            raise HTTPException(status_code=404, detail="No postmortem PDF generated yet")
        return FileResponse(pdf, media_type="application/pdf", filename="canaryos_postmortem.pdf")

    @app.get("/api/postmortems/latest.png")
    async def api_latest_png():
        png = cfg.postmortems_dir / "latest.png"
        if not png.is_file():
            raise HTTPException(status_code=404, detail="No postmortem PNG generated yet")
        return FileResponse(png, media_type="image/png")

    return app


def main() -> None:
    cfg = Settings.from_env()
    app = create_app(cfg, enable_voice_output=True)
    uvicorn.run(app, host="0.0.0.0", port=cfg.port, log_level="info")


if __name__ == "__main__":
    main()
