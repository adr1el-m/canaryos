"""Runtime configuration and release metadata for CanaryOS."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError:
        return default


@dataclass(slots=True)
class Settings:
    node_role: str = "canary"  # "canary" or "witness"
    port: int = 8080
    data_dir: Path = Path("/data")

    # Release / Git blame context (drives healthy vs. cursed probation behavior)
    release_version: str = "1.0.0-safe"
    release_channel: str = "safe"  # "safe" or "cursed_yolo"
    commit_author: str = "adr1el-m"
    commit_sha: str = "local"
    commit_message: str = "Baseline"
    repo_url: str = "https://github.com/adr1el-m/canaryos"

    # Hardware interfaces ("auto", "true", "false" or explicit device path)
    simulate_hardware: str = "true"
    serial_port: str = "auto"
    serial_baud: int = 115200
    camera_device: str = "/dev/video0"
    audio_device: str = "auto"
    hdmi_hud_enabled: str = "auto"
    printer_enabled: str = "false"
    printer_queue_name: str = "Epson_L3110"

    # Witness node target (when NODE_ROLE=witness)
    target_canary_url: str = "http://127.0.0.1:8080"

    # Physical Safety Invariant thresholds (what trips /healthz -> 503 -> Admiral rollback)
    danger_anvil_pct: float = 84.0
    danger_ldr_threshold: int = 210  # 0..1023; lower = darker shadow as anvil nears Barnaby
    danger_tilt_hits: int = 4        # Ball-switch vibration pulses in rolling window
    max_temp_c: float = 55.0

    # Exit only after allowing the platform to observe the sustained fault.
    exit_on_safety_trip: bool = True

    def __post_init__(self) -> None:
        if self.simulate_hardware not in {"true", "false"}:
            raise ValueError("Set SIMULATE_HARDWARE explicitly to true or false")
        if not (1 <= self.danger_anvil_pct <= 84 and 0 <= self.danger_ldr_threshold < 1023
                and 1 <= self.danger_tilt_hits <= 100 and 10 <= self.max_temp_c <= 60):
            raise ValueError("Invalid trip thresholds")

    @property
    def is_cursed_release(self) -> bool:
        return self.release_channel.lower() in {"cursed", "cursed_yolo", "yolo", "broken"}

    @property
    def incidents_dir(self) -> Path:
        return self.data_dir / "incidents"

    @property
    def postmortems_dir(self) -> Path:
        return self.data_dir / "postmortems"

    @property
    def models_dir(self) -> Path:
        return self.data_dir / "models"

    @property
    def pending_rollback_file(self) -> Path:
        return self.incidents_dir / "pending_rollback.json"

    @property
    def rfid_registry_file(self) -> Path:
        return self.data_dir / "rfid_registry.json"

    def ensure_dirs(self) -> None:
        for folder in (
            self.data_dir,
            self.data_dir / "tmp",
            self.incidents_dir,
            self.postmortems_dir,
            self.models_dir,
        ):
            folder.mkdir(parents=True, exist_ok=True)

    @classmethod
    def from_env(cls) -> Settings:
        data_dir = Path(os.getenv("CANARY_DATA_DIR", "/data"))
        exit_raw = os.getenv("EXIT_ON_SAFETY_TRIP", "true").strip().lower()
        settings = cls(
            node_role=os.getenv("NODE_ROLE", "canary").strip().lower(),
            port=_env_int("PORT", 8080),
            data_dir=data_dir,
            release_version=os.getenv("RELEASE_VERSION", "1.0.0-safe"),
            release_channel=os.getenv("RELEASE_CHANNEL", "safe"),
            commit_author=os.getenv("COMMIT_AUTHOR", "adr1el-m"),
            commit_sha=os.getenv("COMMIT_SHA", "local"),
            commit_message=os.getenv(
                "COMMIT_MESSAGE",
                "Baseline",
            ),
            repo_url=os.getenv("REPO_URL", "https://github.com/adr1el-m/canaryos"),
            simulate_hardware=os.getenv("SIMULATE_HARDWARE", "true").strip().lower(),
            serial_port=os.getenv("SERIAL_PORT", "auto").strip(),
            serial_baud=_env_int("SERIAL_BAUD", 115200),
            camera_device=os.getenv("CAMERA_DEVICE", "/dev/video0").strip(),
            audio_device=os.getenv("AUDIO_DEVICE", "auto").strip(),
            hdmi_hud_enabled=os.getenv("HDMI_HUD_ENABLED", "auto").strip().lower(),
            printer_enabled=os.getenv("PRINTER_ENABLED", "false").strip().lower(),
            printer_queue_name=os.getenv("PRINTER_QUEUE_NAME", "Epson_L3110").strip(),
            target_canary_url=os.getenv("TARGET_CANARY_URL", "http://127.0.0.1:8080").strip(),
            danger_anvil_pct=_env_float("DANGER_ANVIL_PCT", 84.0),
            danger_ldr_threshold=_env_int("DANGER_LDR_THRESHOLD", 210),
            danger_tilt_hits=_env_int("DANGER_TILT_HITS", 4),
            max_temp_c=_env_float("MAX_TEMP_C", 55.0),
            exit_on_safety_trip=exit_raw not in {"0", "false", "no"},
        )
        settings.ensure_dirs()
        return settings
