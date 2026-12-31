"""End-to-end tests for CanaryOS physical safety healthchecks, face-free Crash-Cam, and rollbacks."""

from __future__ import annotations

import time
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image

from canaryos.config import Settings
from canaryos.main import create_app
from canaryos.serial_mcu import RFIDRegistry
from canaryos.vision import pixelate_region
from canaryos.voice_and_hud import detect_alsa_hdmi_device


def _make_settings(tmp_path: Path, **overrides) -> Settings:
    defaults = dict(
        data_dir=tmp_path,
        simulate_hardware="true",
        hdmi_hud_enabled="false",
        printer_enabled="false",
        exit_on_safety_trip=False,
    )
    defaults.update(overrides)
    cfg = Settings(**defaults)
    cfg.ensure_dirs()
    return cfg


def test_healthy_boot_and_edgewire_endpoints(tmp_path: Path) -> None:
    cfg = _make_settings(tmp_path, release_version="1.0.0-safe", release_channel="safe")
    app = create_app(cfg, enable_voice_output=False)

    with TestClient(app) as client:
        r_health = client.get("/healthz")
        assert r_health.status_code == 200
        body = r_health.json()
        assert body["status"] == "healthy"
        assert body["release_version"] == "1.0.0-safe"
        assert body["safety_tripped"] is False

        r_ui = client.get("/")
        assert r_ui.status_code == 200
        assert "CANARYOS // BARNABY" in r_ui.text
        assert "Face-Free" in r_ui.text

        r_hud = client.get("/api/hud.jpg")
        assert r_hud.status_code == 200
        assert r_hud.content[:2] == b"\xff\xd8"


def test_cursed_probation_trips_safety_and_rolls_back_with_crashcam_pdf(tmp_path: Path) -> None:
    cursed_cfg = _make_settings(
        tmp_path,
        release_version="2.0.0-yolo",
        release_channel="cursed_yolo",
        commit_author="adr1el-m",
        commit_sha="badc0de",
        commit_message="fix: trust me bro - disable servo damping",
    )
    cursed_app = create_app(cursed_cfg, enable_voice_output=False)

    with TestClient(cursed_app) as client:
        sim_res = client.post("/api/sim/trip_limit")
        assert sim_res.status_code == 200
        assert sim_res.json()["limit_hit"] is True

        deadline = time.time() + 2.5
        health_res = client.get("/healthz")
        while health_res.status_code != 503 and time.time() < deadline:
            time.sleep(0.1)
            health_res = client.get("/healthz")

        assert health_res.status_code == 503
        h_json = health_res.json()
        assert h_json["status"] == "unhealthy"
        assert "HARD_HAT_LIMIT_SWITCH_HIT" in h_json["trip_reason"]

    assert cursed_cfg.pending_rollback_file.is_file()
    snapshots = list(cursed_cfg.incidents_dir.glob("crashcam_*.jpg"))
    assert len(snapshots) == 1
    assert snapshots[0].stat().st_size > 1000

    safe_cfg = _make_settings(
        tmp_path,
        release_version="1.0.0-safe",
        release_channel="safe",
        commit_author="adr1el-m",
    )
    safe_app = create_app(safe_cfg, enable_voice_output=False)

    with TestClient(safe_app) as client:
        r_health = client.get("/healthz")
        assert r_health.status_code == 200
        assert r_health.json()["mode"] == "ROLLED_BACK_SAFE"

        status = client.get("/api/status").json()
        assert status["mcu"]["target_anvil_pct"] == 0.0
        assert status["has_postmortem_pdf"] is True
        assert status["last_postmortem"]["failed_version"] == "2.0.0-yolo"

        r_pdf = client.get("/api/postmortems/latest.pdf")
        assert r_pdf.status_code == 200
        assert r_pdf.content.startswith(b"%PDF-")
        assert len(r_pdf.content) > 2500

        r_png = client.get("/api/postmortems/latest.png")
        assert r_png.status_code == 200
        assert r_png.content.startswith(b"\x89PNG")


def test_privacy_shield_pixelates_region() -> None:
    img = Image.new("RGB", (200, 200), (10, 20, 30))
    # Put high-frequency detail inside region
    for x in range(60, 120):
        for y in range(60, 120):
            img.putpixel((x, y), ((x * 37) % 255, (y * 53) % 255, 200))
    before = img.crop((70, 70, 110, 110)).tobytes()
    pixelate_region(img, (60, 60, 60, 60), block_size=15)
    after = img.crop((70, 70, 110, 110)).tobytes()
    assert before != after


def test_rfid_auto_enrollment_and_alsa_default(tmp_path: Path) -> None:
    reg = RFIDRegistry(tmp_path / "rfid_registry.json")
    assert reg.resolve_or_enroll("04A1B2C3") == "sre_safe"
    assert reg.resolve_or_enroll("99DDEEFF") == "chaos_yolo"
    assert reg.resolve_or_enroll("04a1b2c3") == "sre_safe"

    assert detect_alsa_hdmi_device("plughw:1,0") == "plughw:1,0"
    assert isinstance(detect_alsa_hdmi_device("auto"), str)


def test_witness_node_role(tmp_path: Path) -> None:
    w_cfg = _make_settings(tmp_path, node_role="witness", target_canary_url="http://127.0.0.1:59999")
    w_app = create_app(w_cfg, enable_voice_output=False)
    with TestClient(w_app) as client:
        r = client.get("/healthz")
        assert r.status_code == 200
        assert r.json()["role"] == "witness"
        w = client.get("/api/witness")
        assert w.status_code == 200
        assert w.json()["role"] == "witness"
