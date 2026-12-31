"""Protocol 2 serial driver. Simulation and physical operation are mutually exclusive."""

from __future__ import annotations

import glob
import json
import logging
import math
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

try:
    import serial  # type: ignore
except ImportError:  # pragma: no cover
    serial = None

logger = logging.getLogger("canaryos.mcu")


@dataclass(slots=True)
class MCUState:
    connected: bool = False
    home: bool = False
    armed: bool = False
    fault: bool = False
    steps: int = 0
    stroke: int = 0
    peak: int = 0
    sample: int = 0
    simulated: bool = True
    port: str = "simulated://uno-r3"
    anvil_pct: float = 0.0          # 0.0 (safe top) .. 100.0 (impact!)
    target_anvil_pct: float = 0.0
    head_deg: int = 90              # 35..145 SG90 pan angle
    limit_hit: bool = False         # Key button physical limit switch (pin A4)
    tilt_hits: int = 0              # Ball switch perch vibration counter (pin A5)
    ldr_raw: int = 720              # Photoresistor 0..1023 (pin A0)
    temp_c: float = 26.5            # LM35 temperature sensor (pin A1)
    alarm: str = "GREEN"            # GREEN | AMBER | RED
    relay_on: bool = False          # Relay mechanical clacker (pin D7)
    last_rfid_uid: str = ""
    last_rfid_role: str = ""        # "sre_safe" | "chaos_yolo" | ""
    last_update_ts: float = field(default_factory=time.time)

    def to_dict(self) -> dict:
        return asdict(self)


class RFIDRegistry:
    """Auto-enrolls the user's RFID White Card & Blue Keychain without hardcoding hex UIDs.

    First unknown UID tapped -> enrolled as 'sre_safe' (Senior SRE Badge).
    Second unknown UID tapped -> enrolled as 'chaos_yolo' (Friday 5PM YOLO Keychain).
    Can also be swapped/assigned via the EdgeWire Web Cockpit API.
    """

    def __init__(self, registry_path: Path) -> None:
        self.path = registry_path
        self._lock = threading.Lock()
        self.cards: dict[str, str] = self._load()

    def _load(self) -> dict[str, str]:
        if self.path.exists():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return {str(k).upper(): str(v) for k, v in data.items()}
            except Exception as exc:
                logger.warning("Failed reading RFID registry %s: %s", self.path, exc)
        return {
            "SIM-WHITE-CARD": "sre_safe",
            "SIM-BLUE-TAG": "chaos_yolo",
        }

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.cards, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    def resolve_or_enroll(self, uid: str) -> str:
        norm = uid.strip().upper()
        if not norm:
            return ""
        with self._lock:
            if norm in self.cards:
                return self.cards[norm]
            existing_roles = {
                role for k, role in self.cards.items() if not k.startswith("SIM-")
            }
            role = "sre_safe" if "sre_safe" not in existing_roles else "chaos_yolo"
            self.cards[norm] = role
            self.save()
            logger.info("Auto-enrolled RFID UID %s as role '%s'", norm, role)
            return role

    def assign(self, uid: str, role: str) -> None:
        if role not in {"sre_safe", "chaos_yolo"}:
            raise ValueError(f"Unsupported RFID role: {role}")
        with self._lock:
            self.cards[uid.strip().upper()] = role
            self.save()


def discover_serial_port(preferred: str = "auto") -> str | None:
    if preferred and preferred.lower() != "auto":
        return preferred if Path(preferred).exists() else None
    patterns = [
        "/dev/ttyACM*",
        "/dev/ttyUSB*",
        "/dev/cu.usbmodem*",
        "/dev/cu.usbserial*",
    ]
    for pattern in patterns:
        matches = sorted(glob.glob(pattern))
        if matches:
            return matches[0]
    return None


class SerialMCUManager:
    """Manages real Arduino UNO R3 serial link or high-fidelity Physics Digital Twin."""

    def __init__(
        self,
        serial_port: str = "auto",
        baud: int = 115200,
        simulate_mode: str = "true",
        rfid_registry: RFIDRegistry | None = None,
        on_rfid_event: Callable[[str, str], None] | None = None,
    ) -> None:
        self.preferred_port = serial_port
        self.baud = baud
        self.simulate_mode = simulate_mode
        self.rfid_registry = rfid_registry
        self.on_rfid_event = on_rfid_event

        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._serial = None
        self._thread: threading.Thread | None = None
        self._state = MCUState(simulated=simulate_mode == "true", port=serial_port)

        # Simulation internal physics variables
        self._sim_last_tick = time.monotonic()
        self._sim_manual_limit = False
        self._sim_manual_tilt_burst = 0

    def start(self) -> None:
        self._connect_if_available()
        self._thread = threading.Thread(target=self._loop, name="mcu-loop", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self._close_serial()

    def snapshot(self) -> MCUState:
        with self._lock:
            return MCUState(**self._state.to_dict())

    def command(
        self,
        *,
        anvil_pct: float | None = None,
        head_deg: int | None = None,
        alarm: str | None = None,
        relay: bool | None = None,
        beep: int = 0,
    ) -> None:
        with self._lock:
            if anvil_pct is not None:
                clamped_pct = max(0.0, min(100.0, float(anvil_pct)))
                self._state.target_anvil_pct = clamped_pct
            if head_deg is not None:
                clamped_deg = max(35, min(145, int(head_deg)))
                self._state.head_deg = clamped_deg
            if alarm is not None:
                self._state.alarm = alarm
            if relay is not None:
                self._state.relay_on = bool(relay)
            payload = {"cmd": "SET", "pct": int(self._state.target_anvil_pct),
                       "head": self._state.head_deg, "red": int(self._state.alarm == "RED")}

        self._write_json(payload)

    def home(self) -> None:
        with self._lock:
            self._state.target_anvil_pct = 0.0
            self._state.head_deg = 90
            self._state.alarm = "GREEN"
            self._state.relay_on = False
            self._sim_manual_limit = False
            self._sim_manual_tilt_burst = 0
        self._write_json({"cmd": "HOME"})

    def inject_simulated_event(self, event_type: str) -> dict:
        """Allows judges / EdgeWire Digital Twin users to test physical sensors & RFID cards."""
        if event_type == "rfid_sre":
            self._handle_rfid("SIM-WHITE-CARD")
        elif event_type == "rfid_chaos":
            self._handle_rfid("SIM-BLUE-TAG")
        elif event_type == "trip_limit":
            with self._lock:
                self._sim_manual_limit = True
                self._state.limit_hit = True
        elif event_type == "shake_perch":
            with self._lock:
                self._sim_manual_tilt_burst += 6
                self._state.tilt_hits += 6
        elif event_type == "clear_faults":
            self.home()
        else:
            raise ValueError(f"Unknown simulated event: {event_type}")
        return self.snapshot().to_dict()

    # --- Internal serial & physics loop ---

    def _connect_if_available(self) -> None:
        if self.simulate_mode == "true":
            with self._lock:
                self._state.connected = self._state.home = True
                self._state.port = "simulation"
            return
        port = discover_serial_port(self.preferred_port)
        if not serial or not port:
            logger.warning("No Uno connected. Motion disabled.")
            return
        try:
            self._serial = serial.Serial(port=port, baudrate=self.baud, timeout=0.15, write_timeout=0.2)
            with self._lock:
                self._state.port = port
        except Exception as exc:
            logger.warning("Cannot open %s: %s", port, exc)

    def _close_serial(self) -> None:
        ser = self._serial
        self._serial = None
        with self._lock:
            self._state.connected = self._state.armed = False
        if ser is not None:
            try:
                ser.close()
            except Exception:
                pass

    def _write_json(self, payload: dict) -> None:
        ser = self._serial
        if ser is None:
            return
        try:
            line = (json.dumps(payload, separators=(",", ":")) + "\n").encode("utf-8")
            ser.write(line)
        except Exception as exc:
            logger.warning("Serial write error (%s) — motion disabled", exc)
            self._close_serial()

    def _handle_rfid(self, uid: str) -> None:
        role = self.rfid_registry.resolve_or_enroll(uid) if self.rfid_registry else "sre_safe"
        with self._lock:
            self._state.last_rfid_uid = uid
            self._state.last_rfid_role = role
        if self.on_rfid_event:
            try:
                self.on_rfid_event(uid, role)
            except Exception as exc:
                logger.exception("Error in RFID callback: %s", exc)

    def _loop(self) -> None:
        while not self._stop.is_set():
            if self.simulate_mode == "true":
                self._step_physics_twin(time.monotonic())
                self._stop.wait(0.02)
            elif self._serial is not None:
                self._read_serial_lines()
            else:
                # Reopening a serial port can reset the Uno. Require explicit restart.
                self._stop.wait(0.25)

    def _read_serial_lines(self) -> None:
        ser = self._serial
        if ser is None:
            return
        try:
            raw = ser.readline()
        except Exception as exc:
            logger.warning("Serial read failed: %s", exc)
            self._close_serial()
            return
        if not raw:
            return
        text = raw.decode("utf-8", errors="ignore").strip()
        if not text.startswith("{"):
            return
        try:
            msg = json.loads(text)
        except json.JSONDecodeError:
            return

        self.accept_sample(msg)

    def accept_sample(self, msg: dict) -> bool:
        if not isinstance(msg, dict) or msg.get("t") != "STATE" or msg.get("protocol") != 2:
            return False
        fields = {"steps": 12000, "stroke": 12000, "peak": 12000, "head_deg": 180,
                  "limit_hit": 1, "home": 1, "armed": 1, "fault": 1,
                  "tilt_hits": 255, "ldr": 1023}
        for k, bound in fields.items():
            if type(msg.get(k)) is not int or not 0 <= msg[k] <= bound:
                return False
        if type(msg.get("temp_c")) not in (int, float) or not 0 <= msg["temp_c"] <= 501:
            return False
        if msg["stroke"] and msg["steps"] > msg["stroke"]:
            return False
        with self._lock:
            s = self._state
            s.connected, s.simulated = True, False
            s.steps, s.stroke, s.peak = msg["steps"], msg["stroke"], msg["peak"]
            s.anvil_pct = 100 * s.steps / s.stroke if s.stroke else 0
            s.home, s.armed, s.fault = bool(msg["home"]), bool(msg["armed"]), bool(msg["fault"])
            s.limit_hit, s.head_deg = bool(msg["limit_hit"]), msg["head_deg"]
            s.ldr_raw, s.tilt_hits, s.temp_c = msg["ldr"], msg["tilt_hits"], msg["temp_c"]
            s.last_update_ts = time.time()
            s.sample += 1
        return True

    def _step_physics_twin(self, now: float) -> None:
        dt = max(0.01, min(0.25, now - self._sim_last_tick))
        self._sim_last_tick = now
        with self._lock:
            # Stepper winch moves at ~22% full travel per second (reaches 85% danger in ~3.9s)
            diff = self._state.target_anvil_pct - self._state.anvil_pct
            max_step = 22.0 * dt
            if abs(diff) <= max_step:
                self._state.anvil_pct = self._state.target_anvil_pct
            else:
                self._state.anvil_pct += math.copysign(max_step, diff)

            # Photoresistor darkens smoothly as foam anvil eclipses cage light above 65%
            if self._state.anvil_pct < 65.0:
                self._state.ldr_raw = int(710 - self._state.anvil_pct * 2.5)
            else:
                drop = (self._state.anvil_pct - 65.0) * 16.0
                self._state.ldr_raw = max(85, int(545 - drop))

            # Physical limit switch trips at >= 87% anvil descent (or manual injection)
            self._state.limit_hit = self._sim_manual_limit or (self._state.anvil_pct >= 87.0)

            # Perch ball-switch vibration rises during RED chaos oscillation, decays when safe
            if self._sim_manual_tilt_burst > 0:
                self._state.tilt_hits = self._sim_manual_tilt_burst
                self._sim_manual_tilt_burst = max(0, self._sim_manual_tilt_burst - 1)
            else:
                self._state.tilt_hits = max(0, self._state.tilt_hits - 1)

            self._state.temp_c = round(26.4 + 0.4 * math.sin(now * 0.5), 1)
            self._state.home = self._state.anvil_pct == 0
            self._state.sample += 1
            self._state.last_update_ts = time.time()
