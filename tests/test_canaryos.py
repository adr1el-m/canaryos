"""End-to-end tests for CanaryOS physical safety healthchecks, face-free Crash-Cam, and rollbacks."""

from __future__ import annotations

import time
import pytest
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
        assert "CanaryOS" in r_ui.text
        assert "Barnaby" in r_ui.text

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

    original = cursed_cfg.pending_rollback_file.read_bytes()
    with TestClient(create_app(cursed_cfg, enable_voice_output=False)) as retry:
        time.sleep(0.2)
        assert retry.get("/healthz").status_code == 503
        assert retry.get("/api/status").json()["mcu"]["target_anvil_pct"] == 0
        assert original == cursed_cfg.pending_rollback_file.read_bytes()

    safe_cfg = _make_settings(
        tmp_path,
        release_version="1.0.0-safe",
        release_channel="safe",
        commit_author="adr1el-m",
    )
    safe_app = create_app(safe_cfg, enable_voice_output=False)

    with TestClient(safe_app) as client:
        wait_for(client, lambda s: s["has_postmortem_pdf"])
        r_health = client.get("/healthz")
        assert r_health.status_code == 200
        assert r_health.json()["mode"] == "RECOVERED"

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


def wait_for(client, predicate, timeout=4):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        state = client.get("/api/status").json()
        if predicate(state):
            return state
        time.sleep(.03)
    pytest.fail(str(state))


def test_full_travel_no_manual_injection(tmp_path):
    cfg = _make_settings(tmp_path)
    with TestClient(create_app(cfg, enable_voice_output=False)) as client:
        assert client.post("/api/drill/start").status_code == 200
        assert client.post("/api/drill/start").status_code == 409
        trip = wait_for(client, lambda s: s["safety_tripped"], 7)
        assert trip["trip_reason"].startswith("ANVIL_CLEARANCE_CRITICAL")
        assert trip["mcu"]["target_anvil_pct"] == 0
        assert not trip["has_postmortem_pdf"]
        assert client.get("/healthz").status_code == 503
        recovered = wait_for(client, lambda s: s["has_postmortem_pdf"], 7)
        assert recovered["http_health_code"] == 200
        assert recovered["mcu"]["anvil_pct"] == 0
        incident = client.get("/api/postmortems/latest.json").json()
        assert incident["home_confirmed"] and incident["simulated"]
        assert incident["source"] == "Local drill"
        assert 84 <= incident["anvil_pct"] <= 87
        assert not cfg.pending_rollback_file.exists()
        assert client.post("/api/drill/start").status_code == 200
        client.post("/api/drill/reset")
        wait_for(client, lambda s: s["mode"] == "RECOVERED" and not s["report_busy"])
        assert len(list(cfg.incidents_dir.glob("incident_*.json"))) == 2


def test_no_uno_never_substitutes_simulation(tmp_path):
    cfg = _make_settings(tmp_path, simulate_hardware="false", serial_port="/missing/uno",
                         camera_device="/dev/video99999")
    with TestClient(create_app(cfg, enable_voice_output=False)) as client:
        assert client.get("/healthz").status_code == 503
        assert client.post("/api/drill/start").status_code == 403
        assert client.post("/api/sim/clear_faults").status_code == 403
        state = client.get("/api/status").json()
        assert not state["mcu"]["simulated"]
        assert state["mcu"]["target_anvil_pct"] == 0


def test_physical_gate_and_loss_of_feedback(tmp_path):
    cfg = _make_settings(tmp_path, simulate_hardware="false", serial_port="/missing/uno",
                         camera_device="/dev/video99999")
    app = create_app(cfg, enable_voice_output=False)
    with TestClient(app) as client:
        mcu = app.state.supervisor.mcu
        sample = dict(t="STATE", protocol=2, home=1, steps=0, peak=0, armed=0, stroke=1024,
                      fault=0, head_deg=90, limit_hit=0, ldr=600, temp_c=25, tilt_hits=0)
        assert not mcu.accept_sample(dict(sample, temp_c=float("nan")))
        assert not mcu.accept_sample({"t": "STATE"})
        assert mcu.accept_sample(sample)
        wait_for(client, lambda s: s["mode"] == "HEALTHY")
        assert mcu.accept_sample(dict(sample, armed=1))
        wait_for(client, lambda s: s["mcu"]["target_anvil_pct"] > 0)
        assert mcu.accept_sample(dict(sample, armed=1, home=0, steps=100))
        lost = wait_for(client, lambda s: s["safety_tripped"])
        assert lost["trip_reason"] == "UNO_OFFLINE"
        assert lost["mcu"]["target_anvil_pct"] == 0
        assert mcu.accept_sample(dict(sample, home=0))
        time.sleep(.18)
        assert not client.get("/api/status").json()["has_postmortem_pdf"]
        for _ in range(3):
            assert mcu.accept_sample(sample)
            time.sleep(.08)
        wait_for(client, lambda s: s["has_postmortem_pdf"])


def test_reject_ambiguous_hardware_and_bad_thresholds(tmp_path):
    with pytest.raises(ValueError):
        _make_settings(tmp_path, simulate_hardware="auto")
    with pytest.raises(ValueError):
        _make_settings(tmp_path, danger_anvil_pct=99)
