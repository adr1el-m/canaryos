"""7-inch HDMI Monitor KMS/DRM HUD + ALSA HDMI Voice Synthesizer.

Audio strategy:
  - Dynamically inspects /proc/asound/cards (and `aplay -l`) to route audio over HDMI
    (`vc4hdmi0` / `vc4hdmi1`) to the 7-inch monitor's native speaker (and its 3.5mm jack).
  - Uses offline Piper neural TTS (`/opt/piper/piper` + `/data/models/*.onnx`) when cached,
    falling back seamlessly to `espeak-ng` so first-boot speech works immediately offline.

Display strategy:
  - Targets 800x480 (fits native 7-inch HDMI monitors and stays well inside AdmiralOS's
    64 MB CMA buffer ceiling when `x-admrl: { tty: true }` is enabled).
  - Uses Pygame KMS/DRM on Linux `/dev/dri`, with automatic headless Pillow rendering so
    `/api/hud.jpg` always mirrors Barnaby's expressive face in the EdgeWire Web Cockpit.
"""

from __future__ import annotations

import io
import logging
import math
import os
import platform
import re
import shutil
import subprocess
import threading
import time
from collections import deque
from pathlib import Path
from typing import Callable

from PIL import Image, ImageDraw, ImageFont

logger = logging.getLogger("canaryos.hud")


def detect_alsa_hdmi_device(preferred: str = "auto") -> str:
    """Finds the best ALSA playback device for Raspberry Pi HDMI audio."""
    if preferred and preferred.lower() != "auto":
        return preferred

    cards_path = Path("/proc/asound/cards")
    if cards_path.exists():
        try:
            content = cards_path.read_text(encoding="utf-8", errors="ignore")
            # Match lines like: " 0 [vc4hdmi0       ]: vc4-hdmi - vc4-hdmi-0"
            entries = re.findall(r"^\s*(\d+)\s+\[([^\]]+)\]", content, flags=re.MULTILINE)
            cleaned = [(num, name.strip()) for num, name in entries]
            for priority in ("vc4hdmi0", "vc4hdmi1", "hdmi", "headphones"):
                for _num, name in cleaned:
                    if priority in name.lower():
                        return f"plughw:CARD={name},DEV=0"
            if cleaned:
                return f"plughw:CARD={cleaned[0][1]},DEV=0"
        except Exception as exc:
            logger.debug("ALSA card scan fallback: %s", exc)

    return "default"


class VoiceSynthesizer:
    """Non-blocking offline voice roaster for Barnaby."""

    def __init__(self, models_dir: Path, audio_device: str = "auto", enabled: bool = True) -> None:
        self.models_dir = models_dir
        self.preferred_device = audio_device
        self.enabled = enabled
        self.history: deque[dict[str, object]] = deque(maxlen=15)
        self._lock = threading.Lock()
        self._queue: deque[str] = deque(maxlen=4)
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._worker, name="tts-worker", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(timeout=1.5)

    def say(self, text: str) -> None:
        clean = " ".join(text.strip().split())
        if not clean:
            return
        entry = {"ts": round(time.time(), 2), "text": clean}
        with self._lock:
            self.history.appendleft(entry)
            self._queue.append(clean)
        logger.info("Barnaby says: %s", clean)

    def latest_subtitle(self) -> str:
        with self._lock:
            return str(self.history[0]["text"]) if self.history else "All production systems nominal."

    def recent_lines(self) -> list[dict[str, object]]:
        with self._lock:
            return list(self.history)

    def _worker(self) -> None:
        while not self._stop.is_set():
            line: str | None = None
            with self._lock:
                if self._queue:
                    line = self._queue.popleft()
            if not line:
                time.sleep(0.1)
                continue
            if not self.enabled:
                continue
            try:
                self._speak_blocking(line)
            except Exception as exc:
                logger.debug("TTS audio skipped (%s)", exc)

    def _speak_blocking(self, text: str) -> None:
        piper_bin = Path("/opt/piper/piper")
        model_path = self.models_dir / "en_US-lessac-low.onnx"
        aplay_bin = shutil.which("aplay")
        alsa_dev = detect_alsa_hdmi_device(self.preferred_device)

        if piper_bin.is_file() and model_path.is_file() and aplay_bin:
            piper_proc = subprocess.Popen(
                [str(piper_bin), "--model", str(model_path), "--output-raw"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            )
            aplay_proc = subprocess.Popen(
                [aplay_bin, "-q", "-D", alsa_dev, "-r", "16000", "-f", "S16_LE", "-t", "raw", "-"],
                stdin=piper_proc.stdout,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            if piper_proc.stdin:
                piper_proc.stdin.write((text + "\n").encode("utf-8"))
                piper_proc.stdin.close()
            if piper_proc.stdout:
                piper_proc.stdout.close()
            piper_proc.wait(timeout=12)
            aplay_proc.wait(timeout=12)
            return

        espeak_bin = shutil.which("espeak-ng") or shutil.which("espeak")
        if espeak_bin and aplay_bin:
            espeak_proc = subprocess.Popen(
                [espeak_bin, "-s", "165", "-p", "62", "--stdout", text],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            )
            aplay_proc = subprocess.Popen(
                [aplay_bin, "-q", "-D", alsa_dev],
                stdin=espeak_proc.stdout,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            if espeak_proc.stdout:
                espeak_proc.stdout.close()
            espeak_proc.wait(timeout=12)
            aplay_proc.wait(timeout=12)
            return

        if platform.system() == "Darwin" and os.getenv("ALLOW_MAC_SAY", "0") == "1":
            say_bin = shutil.which("say")
            if say_bin:
                subprocess.run([say_bin, text], timeout=12, check=False)


class HdmiHudRenderer:
    """Renders Barnaby's 800x480 animated face & telemetry to HDMI KMS/DRM + JPEG mirror."""

    WIDTH = 800
    HEIGHT = 480

    def __init__(
        self,
        state_provider: Callable[[], dict],
        hdmi_enabled: str = "auto",
    ) -> None:
        self.state_provider = state_provider
        self.hdmi_enabled = hdmi_enabled
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._latest_jpeg: bytes = b""
        self._kms_active = False
        self._thread: threading.Thread | None = None

    @property
    def kms_active(self) -> bool:
        return self._kms_active

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="hdmi-hud", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def latest_jpeg(self) -> bytes:
        with self._lock:
            if self._latest_jpeg:
                return self._latest_jpeg
        img = self._render_pil_frame(self.state_provider(), time.monotonic())
        return self._to_jpeg(img)

    def _try_init_kms_pygame(self):
        if self.hdmi_enabled == "false":
            return None, None
        if platform.system() != "Linux" or not Path("/dev/dri").exists():
            if self.hdmi_enabled != "true":
                return None, None
        try:
            os.environ.setdefault("SDL_VIDEODRIVER", "kmsdrm")
            os.environ.setdefault("SDL_NOMOUSE", "1")
            import pygame  # type: ignore

            pygame.display.init()
            screen = pygame.display.set_mode((self.WIDTH, self.HEIGHT))
            pygame.mouse.set_visible(False)
            self._kms_active = True
            logger.info("Initialized 800x480 KMS/DRM display on 7-inch HDMI monitor")
            return pygame, screen
        except Exception as exc:
            logger.info("HDMI KMS/DRM direct display inactive (%s); serving Web HUD mirror", exc)
            self._kms_active = False
            return None, None

    def _loop(self) -> None:
        pygame_mod, screen = self._try_init_kms_pygame()
        while not self._stop.is_set():
            t = time.monotonic()
            state = self.state_provider()
            pil_img = self._render_pil_frame(state, t)
            jpeg = self._to_jpeg(pil_img)
            with self._lock:
                self._latest_jpeg = jpeg

            if pygame_mod is not None and screen is not None:
                try:
                    pygame_mod.event.pump()
                    surf = pygame_mod.image.fromstring(
                        pil_img.tobytes(), pil_img.size, pil_img.mode
                    )
                    screen.blit(surf, (0, 0))
                    pygame_mod.display.flip()
                except Exception as exc:
                    logger.warning("KMS/DRM frame blit error: %s", exc)
                    pygame_mod, screen = None, None
                    self._kms_active = False

            time.sleep(0.10)

        if pygame_mod is not None:
            try:
                pygame_mod.display.quit()
            except Exception:
                pass

    @staticmethod
    def _to_jpeg(img: Image.Image) -> bytes:
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=82)
        return buf.getvalue()

    def _render_pil_frame(self, state: dict, t: float) -> Image.Image:
        mode = str(state.get("mode", "HEALTHY"))
        mcu = state.get("mcu", {})
        anvil_pct = float(mcu.get("anvil_pct", 0))
        head_deg = int(mcu.get("head_deg", 90))
        subtitle = str(state.get("subtitle", ""))
        panic = mode in {"PROBATION_CHAOS", "SAFETY_TRIPPED", "CHAOS_DRILL", "RETURNING"}
        bg = "#1D2724"
        accent = "#FF8865" if panic or state.get("http_health_code") == 503 else "#FFCF36"
        img = Image.new("RGB", (self.WIDTH, self.HEIGHT), bg)
        draw = ImageDraw.Draw(img)
        font = ImageFont.load_default(size=20)
        label = "Simulation" if mcu.get("simulated") else "Physical rig"
        phase = {"CHAOS_DRILL":"Local drill","HEALTHY":"On duty","PROBATION_CHAOS":"Fault configuration",
                 "SAFETY_TRIPPED":"Fault latched","WAITING":"Check rig","RETURNING":"Returning home",
                 "RECOVERED":"Back on duty"}.get(mode,mode)
        draw.text((20,14), label, fill=accent, font=font)
        draw.text((780,14), phase, anchor="ra", fill=accent, font=font)
        # Barnaby's giant yellow hard-hatted expressive eyes (center stage!)
        gaze_offset = int(((90 - head_deg) / 55.0) * 34)
        jitter_x = int(7 * math.sin(t * 33.0)) if panic else 0
        jitter_y = int(5 * math.cos(t * 29.0)) if panic else 0

        # Yellow safety hard-hat dome above eyes
        draw.pieslice([215, 58, 585, 195], 180, 360, fill=(248, 198, 34), outline=(255, 226, 110), width=3)
        draw.rectangle([190, 120, 610, 136], fill=(230, 174, 18))
        draw.text((357, 89), "Barnaby", fill=(30, 26, 12), font=font)

        blink = (not panic) and (int(t * 4.0) % 19 == 0)
        for eye_cx in (305, 495):
            ex, ey = eye_cx + jitter_x, 235 + jitter_y
            if blink:
                draw.rounded_rectangle([ex - 66, ey - 8, ex + 66, ey + 8], radius=6, fill=(245, 245, 250))
                continue
            draw.ellipse([ex - 68, ey - 74, ex + 68, ey + 74], fill=(248, 250, 255), outline=accent, width=4)
            pupil_r = 18 if panic else 28
            px = ex + gaze_offset
            py = ey - (14 if anvil_pct > 30 else 0)
            draw.ellipse(
                [px - pupil_r, py - pupil_r, px + pupil_r, py + pupil_r],
                fill=(22, 24, 32),
            )
            draw.ellipse([px - 9, py - 14, px - 1, py - 6], fill=(255, 255, 255))

            if panic:
                # Angry/terrified angled eyebrows
                slope = 22 if eye_cx < 400 else -22
                draw.line([(ex - 62, ey - 82 + slope), (ex + 62, ey - 82 - slope)], fill=(255, 82, 82), width=7)

        # Orange Canary Beak
        beak_open = 24 if panic else 6
        draw.polygon([(370, 305), (430, 305), (400, 336)], fill=(255, 146, 36))
        draw.polygon([(376, 308 + beak_open), (424, 308 + beak_open), (400, 332 + beak_open)], fill=(224, 112, 20))

        draw.text((400,376), subtitle, anchor="ma", fill="#F6F4EB", font=ImageFont.load_default(size=30))
        draw.text((18,431), str(state.get("release_version","")), fill=accent, font=font)
        draw.text((782,431), f"Travel  {anvil_pct:.1f}%", anchor="ra", fill=accent, font=font)
        draw.rectangle((0,467,round(799*anvil_pct/100),479), fill=accent)
        return img
