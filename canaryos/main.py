"""CanaryOS FastAPI Supervisor, Physical Safety HEALTHCHECK, & EdgeWire Web Cockpit.

Supports two node roles:
  1. `NODE_ROLE=canary` (default, runs on Raspberry Pi 5 `barnaby-prime`):
     - Supervises Arduino UNO R3 cage actuators & physical safety invariants
     - Monitors Barnaby's cage via a face-free USB V4L2 Black-Box Crash-Cam (with privacy face-blur shield)
     - Drives 7-inch HDMI KMS/DRM animated HUD + ALSA HDMI neural TTS voice
     - Returns HTTP 503 on `GET /healthz` when physical safety invariants trip, triggering
       AdmiralOS automatic rollback
     - Recovers forensic evidence across the rollback boundary via persistent `/data` volume
       and prints a full-color A4 Cage Crash-Cam Postmortem Certificate on the Epson L3110!
  2. `NODE_ROLE=witness` (optional 2nd AdmiralOS device `blackbox-coroner`):
     - Independently polls `barnaby-prime` across crashes and logs exact rollback downtime.
"""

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
        self._incident_recorded_this_cycle: bool = False
        self._stop = False
        self._task: asyncio.Task | None = None

    def start_hardware(self) -> None:
        self.mcu.start()
        self.vision.start()

        if self.settings.is_cursed_release:
            self.voice.say(
                f"Warning! Probation deploy {self.settings.release_version} by {self.settings.commit_author}. "
                f"Commit says: {self.settings.commit_message}. Lowering the Foam Anvil of Consequences!"
            )
        else:
            # Safe release booted — check if AdmiralOS just rolled us back from a cursed build!
            self.mcu.home()
            if not self._recover_pending_rollback_if_present():
                self.voice.say("Canary O S version 1 point 0 safe online. All physical invariants green.")

        self.hud.start()

    def stop_hardware(self) -> None:
        self._stop = True
        self.hud.stop()
        self.vision.stop()
        self.mcu.stop()
        self.voice.stop()

    def evaluate_safety_invariants(self) -> list[str]:
        s = self.mcu.snapshot()
        violations: list[str] = []
        if s.limit_hit:
            violations.append("HARD_HAT_LIMIT_SWITCH_HIT")
        if s.anvil_pct >= self.settings.danger_anvil_pct:
            violations.append(f"ANVIL_CLEARANCE_CRITICAL({s.anvil_pct:.1f}%)")
        if s.ldr_raw <= self.settings.danger_ldr_threshold:
            violations.append(f"ANVIL_OPTICAL_BEAM_BROKEN(ldr={s.ldr_raw})")
        if s.tilt_hits >= self.settings.danger_tilt_hits:
            violations.append(f"PERCH_VIOLENT_THRASH(hits={s.tilt_hits})")
        if s.temp_c >= self.settings.max_temp_c:
            violations.append(f"CAGE_OVERHEAT({s.temp_c:.1f}C)")
        return violations

    async def run_loop(self) -> None:
        while not self._stop:
            now = time.time()
            mcu_now = self.mcu.snapshot()
            self.vision.set_anvil_hint(mcu_now.anvil_pct)
            vis = self.vision.snapshot()

            if self.settings.is_cursed_release or self.drill_active:
                # Cursed probation behavior: shiver Barnaby's head & lower foam anvil!
                shiver = int(18 * math.sin(now * 16.0))
                pan = max(35, min(145, vis.recommended_servo_deg + shiver))
                self.mcu.command(
                    anvil_pct=92.0,
                    head_deg=pan,
                    alarm="RED",
                    relay=(int(now * 4) % 2 == 0),
                    beep=1 if int(now * 2) % 3 == 0 else 0,
                )
            elif not self.safety_tripped:
                # Healthy mode: curious canary cage scan, keep anvil retracted at 0%
                self.mcu.command(
                    anvil_pct=0.0,
                    head_deg=vis.recommended_servo_deg,
                    alarm="GREEN",
                    relay=False,
                )

            violations = self.evaluate_safety_invariants()
            if violations and not self.safety_tripped:
                self._handle_safety_trip("+".join(violations))

            # If this was an interactive Blue-RFID / Web Chaos Drill on v1.0.0-safe,
            # auto-execute the rescue + Epson L3110 postmortem print after 2.2s of red alert!
            if self.drill_active and self.safety_tripped and (now - self.trip_ts >= 2.2):
                self.drill_active = False
                self._recover_from_drill()

            # If this is a TRUE cursed release (`docker-compose.cursed.yml`), exit non-zero
            # after holding HTTP 503 briefly so AdmiralOS counts 3 rapid probation failures
            # (~15s total) and executes automatic OS-level rollback to v1.0.0-safe!
            if (
                self.settings.is_cursed_release
                and self.safety_tripped
                and self.settings.exit_on_safety_trip
                and (now - self.trip_ts >= 2.5)
            ):
                logger.error("Exiting cursed release with code 42 so AdmiralOS triggers probation rollback")
                os._exit(42)

            await asyncio.sleep(0.15)

    def _handle_safety_trip(self, reason: str) -> None:
        self.safety_tripped = True
        self.trip_reason = reason
        self.trip_ts = time.time()
        self.mode = "SAFETY_TRIPPED"

        mcu_snap = self.mcu.snapshot()
        # Immediately halt further downward travel at current position
        self.mcu.command(
            anvil_pct=min(mcu_snap.anvil_pct, self.settings.danger_anvil_pct),
            alarm="RED",
            relay=True,
            beep=2,
        )

        if not self._incident_recorded_this_cycle:
            self._incident_recorded_this_cycle = True
            incident_id = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
            snapshot_path = self.settings.incidents_dir / f"crashcam_{incident_id}.jpg"
            failed_ver = (
                self.settings.release_version
                if self.settings.is_cursed_release
                else "2.0.0-yolo-drill"
            )
            failed_msg = (
                self.settings.commit_message
                if self.settings.is_cursed_release
                else "chore(drill): blue RFID chaos drill - test physical safety rollback"
            )

            self.vision.set_anvil_hint(mcu_snap.anvil_pct)
            self.vision.capture_crash_snapshot(
                snapshot_path,
                release_version=failed_ver,
                commit_author=self.settings.commit_author,
                commit_message=failed_msg,
                trip_reason=reason,
                anvil_pct=mcu_snap.anvil_pct,
            )

            incident = {
                "incident_id": incident_id,
                "timestamp_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
                "failed_version": failed_ver,
                "restored_version": "1.0.0-safe",
                "commit_author": self.settings.commit_author,
                "commit_sha": self.settings.commit_sha if self.settings.is_cursed_release else "drill01",
                "commit_message": failed_msg,
                "repo_url": self.settings.repo_url,
                "trip_reason": reason,
                "anvil_pct": round(mcu_snap.anvil_pct, 1),
                "ldr_raw": mcu_snap.ldr_raw,
                "tilt_hits": mcu_snap.tilt_hits,
                "temp_c": mcu_snap.temp_c,
                "snapshot_path": str(snapshot_path),
                "barnaby_quote": (
                    f"Physical invariant {reason} tripped at {mcu_snap.anvil_pct:.1f}% anvil descent! "
                    "Black-Box Cage Cam captured the Foam Anvil inches above my hard hat before "
                    "AdmiralOS automatic rollback saved my feathers."
                ),
            }
            tmp_file = self.settings.pending_rollback_file.with_suffix(".tmp")
            tmp_file.write_text(json.dumps(incident, indent=2), encoding="utf-8")
            tmp_file.replace(self.settings.pending_rollback_file)
            logger.warning("Safety trip recorded to surviving /data volume: %s", reason)

        self.voice.say(f"Physical safety violation! {reason.replace('_', ' ')}. Requesting Admiral rollback now!")

    def _recover_pending_rollback_if_present(self) -> bool:
        pending = self.settings.pending_rollback_file
        if not pending.is_file():
            return False
        try:
            incident = json.loads(pending.read_text(encoding="utf-8"))
        except Exception as exc:
            logger.error("Corrupt pending_rollback.json (%s)", exc)
            pending.unlink(missing_ok=True)
            return False

        incident["restored_version"] = self.settings.release_version
        archived = self.settings.incidents_dir / f"incident_{incident.get('incident_id', 'recovered')}.json"
        pending.replace(archived)

        self.mcu.home()
        self.safety_tripped = False
        self.trip_reason = ""
        self.mode = "ROLLED_BACK_SAFE"
        self._incident_recorded_this_cycle = False

        cert = self.printer.generate_and_print(incident)
        self.last_postmortem = {**incident, **cert}

        self.voice.say(
            f"Phew! Admiral O S automatically rolled back {incident.get('failed_version')} to "
            f"{self.settings.release_version}. Rewinding anvil and printing the Black Box survival postmortem!"
        )
        return True

    def _recover_from_drill(self) -> None:
        self._recover_pending_rollback_if_present()

    def start_chaos_drill(self) -> dict:
        if self.settings.is_cursed_release:
            return self.status_dict()
        self.safety_tripped = False
        self.trip_reason = ""
        self._incident_recorded_this_cycle = False
        self.drill_active = True
        self.mode = "CHAOS_DRILL"
        self.voice.say(
            "Chaos drill initiated! Simulating reckless Friday 5 P M deployment. Lowering foam anvil!"
        )
        return self.status_dict()

    def reset_to_healthy(self) -> dict:
        self.drill_active = False
        self.safety_tripped = False
        self.trip_reason = ""
        self._incident_recorded_this_cycle = False
        self.mode = "HEALTHY"
        self.mcu.home()
        self.voice.say("Senior S R E clearance accepted. All cage interlocks reset to green.")
        return self.status_dict()

    def _on_rfid_tap(self, uid: str, role: str) -> None:
        if role == "chaos_yolo":
            self.start_chaos_drill()
        else:
            self.reset_to_healthy()

    def health_report(self) -> tuple[int, dict]:
        violations = self.evaluate_safety_invariants()
        if violations and not self.safety_tripped:
            self._handle_safety_trip("+".join(violations))
        unhealthy = self.safety_tripped or bool(violations)
        code = 503 if unhealthy else 200
        return code, {
            "status": "unhealthy" if unhealthy else "healthy",
            "mode": self.mode,
            "release_version": self.settings.release_version,
            "release_channel": self.settings.release_channel,
            "safety_tripped": unhealthy,
            "trip_reason": self.trip_reason or "+".join(violations),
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
            "rfid_cards": self.rfid_registry.cards,
            "last_postmortem": self.last_postmortem,
            "has_postmortem_pdf": (self.settings.postmortems_dir / "latest.pdf").is_file(),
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
        self.last_rollback_duration_s: float | None = None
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
                        self.last_rollback_duration_s = dur
                        self.outage_started_ts = None
                        self._record("ROLLBACK_RECOVERED", f"Restored to {ver} in {dur}s")
                    self.target_online = True
                    self.last_seen_version = ver
                except Exception:
                    if self.outage_started_ts is None:
                        self.outage_started_ts = now
                        self._record("CONTAINER_UNREACHABLE", "Primary canary restarting / rolling back")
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


EDGEWIRE_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>CanaryOS // Barnaby Physical Deployment Canary</title>
<style>
  :root {
    --bg: #0b101b; --panel: #131b2e; --border: #263452;
    --txt: #e2e8f0; --muted: #94a3b8;
    --green: #34d399; --red: #f87171; --amber: #fbbf24; --blue: #38bdf8;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0; font-family: ui-sans-serif, system-ui, -apple-system, sans-serif;
    background: var(--bg); color: var(--txt);
  }
  header {
    display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center;
    padding: 14px 22px; background: #070b14; border-bottom: 2px solid var(--border);
  }
  .badge {
    padding: 6px 12px; border-radius: 999px; font-weight: 700; font-size: 13px;
    background: #064e3b; color: #a7f3d0;
  }
  .badge.bad { background: #7f1d1d; color: #fecaca; animation: pulse 0.6s infinite alternate; }
  @keyframes pulse { from { opacity: 1; } to { opacity: 0.55; } }
  main {
    max-width: 1280px; margin: 18px auto; padding: 0 16px;
    display: grid; grid-template-columns: repeat(auto-fit, minmax(360px, 1fr)); gap: 16px;
  }
  .card {
    background: var(--panel); border: 1px solid var(--border);
    border-radius: 12px; padding: 16px;
  }
  h2 { margin: 0 0 12px; font-size: 15px; letter-spacing: 0.04em; color: var(--blue); text-transform: uppercase; }
  .btns { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 12px; }
  button, a.btn {
    cursor: pointer; border: 1px solid var(--border); border-radius: 8px;
    padding: 9px 13px; font-weight: 600; font-size: 13px; color: var(--txt);
    background: #1e293b; text-decoration: none; display: inline-block;
  }
  button.danger { background: #991b1b; border-color: #ef4444; }
  button.good { background: #065f46; border-color: #10b981; }
  img.feed { width: 100%; border-radius: 8px; border: 1px solid var(--border); background: #000; }
  .kv { display: grid; grid-template-columns: 150px 1fr; row-gap: 6px; font-size: 13px; }
  .kv span.k { color: var(--muted); }
  .quote {
    margin-top: 12px; padding: 10px 12px; border-left: 3px solid var(--amber);
    background: #0b1324; border-radius: 6px; font-size: 13px;
  }
</style>
</head>
<body>
<header>
  <div>
    <strong style="font-size:18px;">CANARYOS // BARNABY PHYSICAL DEPLOYMENT CANARY</strong>
    <div style="font-size:12px;color:var(--muted);">AdmiralOS Physical Safety Supervisor &middot; EdgeWire Zero-Port Cockpit</div>
  </div>
  <div id="healthBadge" class="badge">CONNECTING...</div>
</header>

<main>
  <section class="card">
    <h2>Live Birdcage Digital Twin (Synced w/ UNO R3)</h2>
    <svg viewBox="0 0 360 280" style="width:100%;background:#090e18;border-radius:8px;border:1px solid #22304d;">
      <rect x="70" y="16" width="220" height="248" rx="18" fill="none" stroke="#475569" stroke-width="4"/>
      <line x1="180" y1="16" x2="180" y2="90" id="winchRope" stroke="#cbd5e1" stroke-width="3"/>
      <!-- Foam Anvil of Tech Debt -->
      <g id="anvilGroup" transform="translate(130, 30)">
        <polygon points="10,0 90,0 100,32 0,32" fill="#64748b" stroke="#e2e8f0" stroke-width="2"/>
        <text x="50" y="21" font-size="11" font-weight="bold" fill="#fff" text-anchor="middle">TECH DEBT</text>
      </g>
      <!-- Danger Tripwire -->
      <line x1="76" y1="188" x2="284" y2="188" stroke="#ef4444" stroke-dasharray="5,5" stroke-width="1.5"/>
      <text x="82" y="183" font-size="9" fill="#ef4444">84% SAFETY HEALTHCHECK TRIPWIRE</text>
      <!-- Perch & Barnaby -->
      <rect x="95" y="236" width="170" height="7" rx="3" fill="#b45309"/>
      <g id="barnabyGroup" transform="translate(180, 212)">
        <circle cx="0" cy="0" r="24" fill="#facc15"/>
        <!-- Hard hat -->
        <path d="M -22 -10 A 22 20 0 0 1 22 -10 Z" fill="#f59e0b" stroke="#fef08a" stroke-width="1.5"/>
        <rect x="-26" y="-12" width="52" height="4" rx="2" fill="#d97706"/>
        <circle id="eyeL" cx="-8" cy="-1" r="4" fill="#0f172a"/>
        <circle id="eyeR" cx="8" cy="-1" r="4" fill="#0f172a"/>
        <polygon points="-5,6 5,6 0,14" fill="#ea580c"/>
      </g>
    </svg>
    <div class="quote" id="subtitleBox">BARNABY: "Initializing cage sensors..."</div>
    <div class="btns">
      <button class="danger" onclick="act('/api/drill/start')">Tap Blue RFID (Chaos &amp; Rollback Drill)</button>
      <button class="good" onclick="act('/api/drill/reset')">Tap White SRE Card (Reset Safe)</button>
      <button onclick="act('/api/sim/trip_limit')">Trip Hard-Hat Limit Switch</button>
      <button onclick="act('/api/postmortems/reprint')">Print Color Postmortem (Epson L3110)</button>
    </div>
  </section>

  <section class="card">
    <h2>7-Inch HDMI KMS/DRM Screen &amp; Black-Box Cage Crash-Cam (Face-Free)</h2>
    <img class="feed" id="hudImg" src="/api/hud.jpg" alt="7-inch HDMI HUD" style="margin-bottom:10px;" />
    <img class="feed" src="/api/camera.mjpg" alt="USB V4L2 Cage Crash-Cam Feed" />
  </section>

  <section class="card">
    <h2>AdmiralOS Probation &amp; MCU Telemetry</h2>
    <div class="kv" id="telemetryKv"></div>
    <h2 style="margin-top:16px;">Latest Rollback Survival Certificate</h2>
    <div id="certLinks" style="margin-bottom:8px;font-size:13px;color:var(--muted);">No rollback incident recorded yet.</div>
    <img class="feed" id="certPreview" style="display:none;" alt="Postmortem Certificate Preview" />
  </section>
</main>

<script>
async function act(url) {
  await fetch(url, { method: 'POST' });
  await refresh();
}
async function refresh() {
  try {
    const r = await fetch('/api/status');
    const s = await r.json();
    const b = document.getElementById('healthBadge');
    b.textContent = `${s.status.toUpperCase()} // ${s.mode} // ${s.release_version} (/healthz -> ${s.http_health_code})`;
    b.className = s.http_health_code === 200 ? 'badge' : 'badge bad';

    const pct = s.mcu.anvil_pct || 0;
    const anvilY = 24 + (pct / 100.0) * 145;
    document.getElementById('anvilGroup').setAttribute('transform', `translate(130, ${anvilY})`);
    document.getElementById('winchRope').setAttribute('y2', anvilY);

    const gaze = ((90 - (s.mcu.head_deg || 90)) / 55.0) * 6;
    document.getElementById('eyeL').setAttribute('cx', -8 + gaze);
    document.getElementById('eyeR').setAttribute('cx', 8 + gaze);
    document.getElementById('subtitleBox').textContent = `BARNABY: "${s.subtitle}"`;
    document.getElementById('hudImg').src = '/api/hud.jpg?t=' + Date.now();

    const rows = [
      ['MCU Link', `${s.mcu.port} (${s.mcu.simulated ? 'Digital Twin' : 'Hardware UNO R3'})`],
      ['Anvil Winch', `${pct.toFixed(1)}% (Trip >= ${s.danger_anvil_pct}%)`],
      ['Head Servo', `${s.mcu.head_deg} deg (Cage motion: ${s.vision.motion_detected})`],
      ['Limit Switch', s.mcu.limit_hit ? 'TRIPPED!' : 'Clear'],
      ['LDR Optical Beam', `${s.mcu.ldr_raw} / 1023`],
      ['Perch Vibration', `${s.mcu.tilt_hits} hits`],
      ['Cage Temp', `${s.mcu.temp_c} C`],
      ['Commit Blame', `@${s.commit_author} (${s.commit_sha})`],
      ['Last RFID Tap', s.mcu.last_rfid_uid ? `${s.mcu.last_rfid_uid} (${s.mcu.last_rfid_role})` : 'None'],
    ];
    document.getElementById('telemetryKv').innerHTML = rows
      .map(([k, v]) => `<span class="k">${k}</span><span>${v}</span>`).join('');

    if (s.has_postmortem_pdf) {
      const pm = s.last_postmortem || {};
      document.getElementById('certLinks').innerHTML =
        `<a class="btn" href="/api/postmortems/latest.pdf" target="_blank">Download A4 Color Postmortem PDF</a> ` +
        `<span style="margin-left:8px;">Print status: <strong>${pm.print_status || 'archived'}</strong></span>`;
      const img = document.getElementById('certPreview');
      img.style.display = 'block';
      img.src = '/api/postmortems/latest.png?t=' + (pm.incident_id || 'latest');
    }
  } catch (e) {}
}
setInterval(refresh, 450);
refresh();
</script>
</body>
</html>
"""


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
                "last_rollback_duration_s": witness.last_rollback_duration_s,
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
        try:
            return supervisor.mcu.inject_simulated_event(event_type)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/postmortems/reprint")
    async def api_reprint():
        if supervisor.last_postmortem:
            incident = dict(supervisor.last_postmortem)
        else:
            snap = cfg.incidents_dir / "crashcam_manual.jpg"
            supervisor.vision.capture_crash_snapshot(
                snap,
                release_version=cfg.release_version,
                commit_author=cfg.commit_author,
                commit_message="manual: test Epson L3110 color survival certificate print",
                trip_reason="MANUAL_AUDIT_TEST",
                anvil_pct=supervisor.mcu.snapshot().anvil_pct,
            )
            incident = {
                "incident_id": datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S"),
                "timestamp_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
                "failed_version": "2.0.0-test",
                "restored_version": cfg.release_version,
                "commit_author": cfg.commit_author,
                "commit_sha": cfg.commit_sha,
                "commit_message": "manual: test Epson L3110 color survival certificate print",
                "repo_url": cfg.repo_url,
                "trip_reason": "MANUAL_AUDIT_TEST",
                "anvil_pct": supervisor.mcu.snapshot().anvil_pct,
                "ldr_raw": supervisor.mcu.snapshot().ldr_raw,
                "tilt_hits": supervisor.mcu.snapshot().tilt_hits,
                "temp_c": supervisor.mcu.snapshot().temp_c,
                "snapshot_path": str(snap),
            }
        cert = supervisor.printer.generate_and_print(incident)
        supervisor.last_postmortem = {**incident, **cert}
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
