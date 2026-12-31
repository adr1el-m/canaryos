"""USB Webcam V4L2 Black-Box Cage Crash-Cam & Visual Motion Proprioception (100% Face-Free).

Point the USB webcam AT BARNABY'S BIRDCAGE & THE FOAM ANVIL (never at yourself!):
  1. Tracks mechanical motion inside the cage (anvil descent / perch movement) via frame-diffing.
  2. Captures dramatic "Black-Box Cage Crash-Cam" freeze-frames of Barnaby & the hovering
     Foam Anvil milliseconds before AdmiralOS rolls back a bad deployment.
  3. Built-in Privacy Shield (`redact_human_faces=True` by default): if a human face ever
     accidentally enters the background while filming, it is automatically pixelated before
     streaming or saving to disk!
"""

from __future__ import annotations

import io
import logging
import math
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

try:
    import cv2  # type: ignore
    import numpy as np  # type: ignore
except ImportError:  # pragma: no cover
    cv2 = None
    np = None

logger = logging.getLogger("canaryos.vision")


@dataclass(slots=True)
class VisionState:
    camera_live: bool = False
    motion_detected: bool = False
    motion_x_norm: float = 0.0   # -1.0 (left) .. +1.0 (right) cage motion centroid
    privacy_redactions: int = 0
    recommended_servo_deg: int = 90
    fps: float = 0.0


def pixelate_region(img: Image.Image, box: tuple[int, int, int, int], block_size: int = 16) -> Image.Image:
    """Heavily pixelates a bounding box (x, y, w, h) so accidental human faces never appear."""
    x, y, w, h = box
    x0 = max(0, x)
    y0 = max(0, y)
    x1 = min(img.width, x + w)
    y1 = min(img.height, y + h)
    if x1 <= x0 or y1 <= y0:
        return img

    crop = img.crop((x0, y0, x1, y1))
    small_w = max(1, (x1 - x0) // block_size)
    small_h = max(1, (y1 - y0) // block_size)
    mosaic = crop.resize((small_w, small_h), Image.Resampling.BILINEAR).resize(
        (x1 - x0, y1 - y0), Image.Resampling.NEAREST
    )
    img.paste(mosaic, (x0, y0))
    draw = ImageDraw.Draw(img)
    draw.rectangle([x0, y0, x1, y1], outline=(56, 189, 248), width=2)
    draw.text((x0 + 4, y0 + 4), "PRIVACY SHIELD", fill=(56, 189, 248), font=ImageFont.load_default())
    return img


class VisionEngine:
    """Watches Barnaby's birdcage & anvil (face-free) and snaps Black-Box Crash-Cam frames."""

    def __init__(
        self,
        camera_device: str = "/dev/video0",
        simulate_mode: str = "auto",
        redact_human_faces: bool = True,
    ) -> None:
        self.camera_device = camera_device
        self.simulate_mode = simulate_mode
        self.redact_human_faces = redact_human_faces

        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

        self._state = VisionState()
        self._latest_rgb: Image.Image | None = None
        self._latest_jpeg: bytes = b""
        self._motion_box: tuple[int, int, int, int] | None = None
        self._anvil_pct_hint: float = 0.0
        self._face_cascade = None

        if cv2 is not None:
            cascade_path = Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml"
            if cascade_path.exists():
                self._face_cascade = cv2.CascadeClassifier(str(cascade_path))

    def set_anvil_hint(self, anvil_pct: float) -> None:
        with self._lock:
            self._anvil_pct_hint = max(0.0, min(100.0, float(anvil_pct)))

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="vision-loop", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def snapshot(self) -> VisionState:
        with self._lock:
            return VisionState(
                camera_live=self._state.camera_live,
                motion_detected=self._state.motion_detected,
                motion_x_norm=self._state.motion_x_norm,
                privacy_redactions=self._state.privacy_redactions,
                recommended_servo_deg=self._state.recommended_servo_deg,
                fps=self._state.fps,
            )

    def latest_jpeg(self) -> bytes:
        with self._lock:
            if self._latest_jpeg:
                return self._latest_jpeg
            anvil_pct = self._anvil_pct_hint
        return self._encode_jpeg(self._render_synthetic_cage_frame(time.monotonic(), anvil_pct=anvil_pct))

    def capture_crash_snapshot(
        self,
        output_path: Path,
        *,
        release_version: str,
        commit_author: str,
        commit_message: str,
        trip_reason: str,
        anvil_pct: float = 85.0,
    ) -> Path:
        """Saves a face-free Black-Box Cage Crash-Cam JPEG of Barnaby & the intercepted Anvil."""
        with self._lock:
            base = (
                self._latest_rgb.copy()
                if self._state.camera_live and self._latest_rgb is not None
                else self._render_synthetic_cage_frame(time.monotonic(), anvil_pct=anvil_pct, panic=True)
            )
            box = self._motion_box if self._state.camera_live else None

        live = self.snapshot().camera_live
        annotated = self._annotate_crashcam_overlay(
            base,
            motion_box=box,
            release_version=release_version,
            commit_author=commit_author,
            commit_message=commit_message,
            trip_reason=trip_reason,
            anvil_pct=anvil_pct,
        )
        if not live:
            ImageDraw.Draw(annotated).text((14, 55), "SCHEMATIC", fill="white", font=ImageFont.load_default(size=17))
        output_path.parent.mkdir(parents=True, exist_ok=True)
        annotated.save(output_path, format="JPEG", quality=90)
        logger.info("Saved face-free Black-Box Cage Crash-Cam snapshot to %s", output_path)
        return output_path

    # --- Internal capture, cage motion tracking & privacy shield ---

    def _open_camera(self):
        if cv2 is None or self.simulate_mode == "true":
            return None
        dev_str = self.camera_device
        if dev_str.startswith("/dev/video") and not Path(dev_str).exists():
            return None
        idx_or_path: int | str = int(dev_str) if dev_str.isdigit() else dev_str
        backend = getattr(cv2, "CAP_V4L2", cv2.CAP_ANY) if isinstance(idx_or_path, str) else cv2.CAP_ANY
        cap = cv2.VideoCapture(idx_or_path, backend)
        if not cap or not cap.isOpened():
            return None
        cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
        cap.set(cv2.CAP_PROP_FPS, 15)
        return cap

    def _loop(self) -> None:
        cap = self._open_camera()
        last_ts = time.monotonic()
        smoothed_deg = 90.0
        prev_gray = None

        while not self._stop.is_set():
            now = time.monotonic()
            dt = max(0.001, now - last_ts)
            last_ts = now

            pil_img: Image.Image | None = None
            motion_box: tuple[int, int, int, int] | None = None
            live = False
            redacted_count = 0

            with self._lock:
                anvil_pct = self._anvil_pct_hint

            if cap is not None and cv2 is not None and np is not None:
                ok, frame = cap.read()
                if ok and frame is not None:
                    live = True
                    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                    blur = cv2.GaussianBlur(gray, (15, 15), 0)

                    # 1. Track mechanical cage/anvil motion via frame differencing
                    if prev_gray is not None:
                        delta = cv2.absdiff(prev_gray, blur)
                        _, thresh = cv2.threshold(delta, 22, 255, cv2.THRESH_BINARY)
                        contours, _ = cv2.findContours(thresh, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                        valid = [c for c in contours if cv2.contourArea(c) > 650]
                        if valid:
                            biggest = max(valid, key=cv2.contourArea)
                            mx, my, mw, mh = cv2.boundingRect(biggest)
                            motion_box = (int(mx), int(my), int(mw), int(mh))
                    prev_gray = blur

                    rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                    pil_img = Image.fromarray(rgb)

                    # 2. Automatic Privacy Shield: pixelate any accidental human face in background!
                    if self.redact_human_faces and self._face_cascade is not None:
                        faces = self._face_cascade.detectMultiScale(
                            gray, scaleFactor=1.18, minNeighbors=5, minSize=(44, 44)
                        )
                        for fx, fy, fw, fh in faces:
                            pad = 12
                            pixelate_region(pil_img, (int(fx - pad), int(fy - pad), int(fw + 2 * pad), int(fh + 2 * pad)))
                            redacted_count += 1
                else:
                    cap.release()
                    cap = None

            if pil_img is None:
                pil_img = self._render_synthetic_cage_frame(now, anvil_pct=anvil_pct, panic=(anvil_pct >= 65.0))
                anvil_y = int(42 + (anvil_pct / 100.0) * 195)
                motion_box = (210, anvil_y, 220, 62) if anvil_pct > 2.0 else None

            w_img = max(1, pil_img.width)
            if motion_box is not None:
                mx, _my, mw, _mh = motion_box
                center_x = mx + mw * 0.5
                norm_x = (center_x - (w_img * 0.5)) / (w_img * 0.5)
                target_deg = 90.0 + norm_x * 32.0
                smoothed_deg = 0.75 * smoothed_deg + 0.25 * target_deg
                motion_detected = True
            else:
                # Idle curious canary scan left/right
                norm_x = round(0.35 * math.sin(now * 0.55), 3)
                target_deg = 90.0 + norm_x * 30.0
                smoothed_deg = 0.88 * smoothed_deg + 0.12 * target_deg
                motion_detected = False

            hud_frame = self._draw_live_reticle(pil_img.copy(), motion_box, live, anvil_pct)
            jpeg_bytes = self._encode_jpeg(hud_frame)

            with self._lock:
                self._latest_rgb = pil_img
                self._latest_jpeg = jpeg_bytes
                self._motion_box = motion_box
                self._state.camera_live = live
                self._state.motion_detected = motion_detected
                self._state.motion_x_norm = round(float(norm_x), 3)
                self._state.privacy_redactions = redacted_count
                self._state.recommended_servo_deg = max(35, min(145, int(round(smoothed_deg))))
                self._state.fps = round(1.0 / dt, 1)

            time.sleep(0.08)

        if cap is not None:
            cap.release()

    @staticmethod
    def _encode_jpeg(img: Image.Image) -> bytes:
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=80)
        return buf.getvalue()

    @staticmethod
    def _render_synthetic_cage_frame(t: float, anvil_pct: float = 0.0, panic: bool = False) -> Image.Image:
        """Draws a 100% face-free Black-Box Crash-Cam view of Barnaby's cage & descending Foam Anvil."""
        img = Image.new("RGB", (640, 480), (14, 20, 32) if not panic else (48, 14, 20))
        draw = ImageDraw.Draw(img)
        font = ImageFont.load_default()

        # Telemetry grid
        for gx in range(0, 640, 40):
            draw.line([(gx, 0), (gx, 480)], fill=(26, 36, 52), width=1)
        for gy in range(0, 480, 40):
            draw.line([(0, gy), (640, gy)], fill=(26, 36, 52), width=1)

        # Birdcage bars
        draw.rounded_rectangle([130, 24, 510, 440], radius=24, outline=(110, 130, 160), width=4)
        for bx in range(175, 480, 45):
            draw.line([(bx, 28), (bx, 436)], fill=(45, 58, 78), width=2)

        # Winch cable + Foam Anvil of Tech Debt
        anvil_y = int(42 + (min(100.0, max(0.0, anvil_pct)) / 100.0) * 195)
        draw.line([(320, 24), (320, anvil_y)], fill=(210, 220, 235), width=4)
        draw.polygon(
            [(225, anvil_y), (415, anvil_y), (432, anvil_y + 56), (208, anvil_y + 56)],
            fill=(100, 116, 139),
            outline=(226, 232, 240),
            width=3,
        )
        draw.text((262, anvil_y + 22), "FOAM ANVIL // TECH DEBT", fill=(255, 255, 255), font=font)

        # 84% laser safety tripwire line
        trip_y = int(42 + 0.84 * 195) + 56
        draw.line([(136, trip_y), (504, trip_y)], fill=(248, 113, 113), width=2)
        draw.text((146, trip_y - 14), "Reference mark (84%)", fill=(248, 113, 113), font=font)

        # Perch & Barnaby the Hard-Hatted Canary (zero human faces!)
        draw.rounded_rectangle([170, 386, 470, 398], radius=5, fill=(180, 83, 9))
        shiver = int(6 * math.sin(t * 28.0)) if panic else 0
        bx, by = 320 + shiver, 344
        draw.ellipse([bx - 40, by - 40, bx + 40, by + 40], fill=(250, 204, 21), outline=(254, 240, 138), width=2)
        # Yellow safety hard hat
        draw.pieslice([bx - 38, by - 52, bx + 38, by - 8], 180, 360, fill=(245, 158, 11), outline=(254, 240, 138), width=2)
        draw.rectangle([bx - 45, by - 32, bx + 45, by - 25], fill=(217, 119, 6))
        # Canary eyes looking UP at the anvil when descending
        pupil_dy = -5 if anvil_pct > 25 else 0
        draw.ellipse([bx - 19, by - 12, bx - 7, by], fill=(255, 255, 255))
        draw.ellipse([bx + 7, by - 12, bx + 19, by], fill=(255, 255, 255))
        draw.ellipse([bx - 15, by - 8 + pupil_dy, bx - 11, by - 4 + pupil_dy], fill=(15, 23, 42))
        draw.ellipse([bx + 11, by - 8 + pupil_dy, bx + 15, by - 4 + pupil_dy], fill=(15, 23, 42))
        draw.polygon([(bx - 9, by + 6), (bx + 9, by + 6), (bx, by + 20)], fill=(234, 88, 12))

        draw.text((14, 10), "SCHEMATIC  /  NO CAMERA", fill=(125, 211, 252), font=font)
        return img

    @staticmethod
    def _draw_live_reticle(
        img: Image.Image,
        motion_box: tuple[int, int, int, int] | None,
        live: bool,
        anvil_pct: float,
    ) -> Image.Image:
        draw = ImageDraw.Draw(img)
        font = ImageFont.load_default()
        badge = "USB camera" if live else "Travel model"
        draw.rectangle([10, 444, 340, 470], fill=(12, 18, 28))
        draw.text((18, 451), f"{badge} | ANVIL {anvil_pct:.0f}%", fill=(90, 240, 165), font=font)
        if motion_box is not None:
            x, y, w, h = motion_box
            draw.rectangle([x, y, x + w, y + h], outline=(251, 191, 36), width=2)
            draw.text((x, max(4, y - 14)), "MECHANISM MOTION", fill=(251, 191, 36), font=font)
        return img

    @staticmethod
    def _annotate_crashcam_overlay(
        img: Image.Image,
        *,
        motion_box: tuple[int, int, int, int] | None,
        release_version: str,
        commit_author: str,
        commit_message: str,
        trip_reason: str,
        anvil_pct: float,
    ) -> Image.Image:
        draw = ImageDraw.Draw(img)
        font = ImageFont.load_default()
        ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

        draw.rectangle([0, 0, img.width, 46], fill=(175, 22, 34))
        draw.text(
            (12, 8),
            f"Controller event  / {release_version}",
            fill=(255, 255, 255),
            font=font,
        )
        draw.text(
            (12, 24),
            f"TRAVEL AT TRIP {anvil_pct:.1f}%   BUILD: @{commit_author}   TIME: {ts}",
            fill=(255, 232, 210),
            font=font,
        )

        if motion_box is not None:
            x, y, w, h = motion_box
            draw.rectangle([x, y, x + w, y + h], outline=(255, 72, 72), width=4)
            draw.text((x, max(50, y - 16)), "Motion", fill=(255, 110, 110), font=font)

        draw.rectangle([0, img.height - 54, img.width, img.height], fill=(18, 18, 24))
        draw.text((12, img.height - 44), f"TRIP: {trip_reason}", fill=(255, 110, 110), font=font)
        draw.text((12, img.height - 24), f"Configuration: {commit_message[:74]}", fill=(230, 230, 240), font=font)
        return img
