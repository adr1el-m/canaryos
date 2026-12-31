"""Arduino UNO R3 USB-Serial driver + Physics Digital Twin fallback.

Protocol (115200 baud, newline-delimited JSON):
  UNO -> Pi 5:
    {"t":"STATE","anvil_pct":0.0,"head_deg":90,"limit_hit":0,"tilt_hits":0,"ldr":680,"temp_c":26.3,"alarm":"GREEN","relay":0,"rfid":""}
  Pi 5 -> UNO:
    {"cmd":"SET","anvil_pct":35.0,"head_deg":110,"alarm":"AMBER","relay":0,"beep":1}
    {"cmd":"HOME"}
    {"cmd":"PING"}
"""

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
        simulate_mode: str = "auto",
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
        self._state = MCUState()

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
        payload: dict[str, object] = {"cmd": "SET"}
        with self._lock:
            if anvil_pct is not None:
                clamped_pct = max(0.0, min(100.0, float(anvil_pct)))
                self._state.target_anvil_pct = clamped_pct
                payload["anvil_pct"] = round(clamped_pct, 1)
            if head_deg is not None:
                clamped_deg = max(35, min(145, int(head_deg)))
                self._state.head_deg = clamped_deg
                payload["head_deg"] = clamped_deg
            if alarm is not None:
                self._state.alarm = alarm
                payload["alarm"] = alarm
            if relay is not None:
                self._state.relay_on = bool(relay)
                payload["relay"] = 1 if relay else 0
            if beep:
                payload["beep"] = int(beep)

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
        if self.simulate_mode == "true" or serial is None:
            with self._lock:
                self._state.connected = True
                self._state.simulated = True
                self._state.port = "simulated://uno-r3"
            return

        port = discover_serial_port(self.preferred_port)
        if not port:
            if self.simulate_mode == "false":
                logger.warning("SERIAL_PORT not found and SIMULATE_HARDWARE=false")
            with self._lock:
                self._state.connected = self.simulate_mode != "false"
                self._state.simulated = True
                self._state.port = "simulated://uno-r3"
            return

        try:
            ser = serial.Serial(port=port, baudrate=self.baud, timeout=0.15)
            # Arduino UNO resets on DTR open; allow bootloader to settle
            time.sleep(1.6)
            self._serial = ser
            with self._lock:
                self._state.connected = True
                self._state.simulated = False
                self._state.port = port
            logger.info("Connected to Arduino UNO R3 on %s @ %d baud", port, self.baud)
        except Exception as exc:
            logger.warning("Could not open serial %s (%s) — using Digital Twin", port, exc)
            with self._lock:
                self._state.connected = True
                self._state.simulated = True
                self._state.port = "simulated://uno-r3"

    def _close_serial(self) -> None:
        ser = self._serial
        self._serial = None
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
            logger.warning("Serial write error (%s) — falling back to reconnect/twin", exc)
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
        last_ping = 0.0
        while not self._stop.is_set():
            now = time.monotonic()
            if self._serial is not None:
                if now - last_ping >= 1.0:
                    self._write_json({"cmd": "PING"})
                    last_ping = now
                self._read_serial_lines()
            else:
                if self.simulate_mode != "true" and int(now) % 5 == 0:
                    port = discover_serial_port(self.preferred_port)
                    if port:
                        self._connect_if_available()
                self._step_physics_twin(now)
            time.sleep(0.05)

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

        rfid_uid = str(msg.get("rfid", "")).strip()
        with self._lock:
            self._state.connected = True
            self._state.simulated = False
            self._state.anvil_pct = float(msg.get("anvil_pct", self._state.anvil_pct))
            self._state.head_deg = int(msg.get("head_deg", self._state.head_deg))
            self._state.limit_hit = bool(msg.get("limit_hit", 0))
            self._state.tilt_hits = int(msg.get("tilt_hits", 0))
            self._state.ldr_raw = int(msg.get("ldr", self._state.ldr_raw))
            self._state.temp_c = float(msg.get("temp_c", self._state.temp_c))
            self._state.alarm = str(msg.get("alarm", self._state.alarm))
            self._state.relay_on = bool(msg.get("relay", self._state.relay_on))
            self._state.last_update_ts = time.time()

        if rfid_uid:
            self._handle_rfid(rfid_uid)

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
                drop = (self._state.anvil_pct - 65.0) * 18.0
                self._state.ldr_raw = max(85, int(545 - drop))

            # Physical limit switch trips at >= 85% anvil descent (or manual injection)
            self._state.limit_hit = self._sim_manual_limit or (self._state.anvil_pct >= 85.0)

            # Perch ball-switch vibration rises during RED chaos oscillation, decays when safe
            if self._sim_manual_tilt_burst > 0:
                self._state.tilt_hits = self._sim_manual_tilt_burst
                self._sim_manual_tilt_burst = max(0, self._sim_manual_tilt_burst - 1)
            elif self._state.alarm == "RED" and self._state.anvil_pct > 55.0:
                self._state.tilt_hits = min(8, self._state.tilt_hits + 1)
            else:
                self._state.tilt_hits = max(0, self._state.tilt_hits - 1)

            self._state.temp_c = round(26.4 + 0.4 * math.sin(now * 0.5), 1)
            self._state.last_update_ts = time.time()
