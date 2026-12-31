"""Full-Color A4 Postmortem & AdmiralOS Rollback Survival Certificate Generator.

Generates both:
  1. Print-ready A4 PDF (`ReportLab`) -> sent automatically to Epson L3110 via CUPS (`lp`)
  2. High-res Color PNG (`Pillow`) -> previewed live in EdgeWire Web Cockpit
"""

from __future__ import annotations

import logging
import shutil
import subprocess
import textwrap
from datetime import datetime, timezone
from pathlib import Path

import qrcode
from PIL import Image, ImageDraw, ImageFont
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

logger = logging.getLogger("canaryos.printer")


class PostmortemPrinter:
    """Renders Black-Box Cage Crash-Cam postmortem certificates and dispatches them to Epson L3110."""

    def __init__(
        self,
        postmortems_dir: Path,
        printer_enabled: str = "auto",
        printer_queue_name: str = "Epson_L3110",
    ) -> None:
        self.postmortems_dir = postmortems_dir
        self.printer_enabled = printer_enabled
        self.printer_queue_name = printer_queue_name
        self.postmortems_dir.mkdir(parents=True, exist_ok=True)

    def generate_and_print(self, incident: dict) -> dict:
        incident_id = str(incident.get("incident_id", datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")))
        pdf_path = self.postmortems_dir / f"postmortem_{incident_id}.pdf"
        png_path = self.postmortems_dir / f"postmortem_{incident_id}.png"
        latest_pdf = self.postmortems_dir / "latest.pdf"
        latest_png = self.postmortems_dir / "latest.png"

        snapshot_file = Path(str(incident.get("snapshot_path", "")))
        repo_url = str(incident.get("repo_url", "https://github.com/adr1el-m/canaryos"))
        qr_img = self._make_qr(repo_url)

        self._render_pdf(pdf_path, incident=incident, snapshot_file=snapshot_file, qr_img=qr_img)
        self._render_png(png_path, incident=incident, snapshot_file=snapshot_file, qr_img=qr_img)

        shutil.copyfile(pdf_path, latest_pdf)
        shutil.copyfile(png_path, latest_png)

        print_result = self._dispatch_to_cups(pdf_path)
        result = {
            "incident_id": incident_id,
            "pdf_path": str(pdf_path),
            "png_path": str(png_path),
            "latest_pdf": str(latest_pdf),
            "latest_png": str(latest_png),
            **print_result,
        }
        logger.info("Generated Rollback Postmortem Certificate %s (%s)", incident_id, print_result["print_status"])
        return result

    @staticmethod
    def _make_qr(url: str) -> Image.Image:
        qr = qrcode.QRCode(box_size=6, border=2)
        qr.add_data(url)
        qr.make(fit=True)
        return qr.make_image(fill_color="black", back_color="white").convert("RGB")

    def _render_pdf(
        self,
        pdf_path: Path,
        *,
        incident: dict,
        snapshot_file: Path,
        qr_img: Image.Image,
    ) -> None:
        w, h = A4  # 595.27 x 841.89 pt
        c = canvas.Canvas(str(pdf_path), pagesize=A4)

        # Outer border
        c.setStrokeColor(colors.HexColor("#1E293B"))
        c.setLineWidth(3)
        c.rect(20, 20, w - 40, h - 40)

        # Header banner
        c.setFillColor(colors.HexColor("#991B1B"))
        c.rect(20, h - 115, w - 40, 95, stroke=0, fill=1)
        c.setFillColor(colors.white)
        c.setFont("Helvetica-Bold", 20)
        c.drawCentredString(w / 2, h - 58, "ADMIRALOS AUTOMATIC ROLLBACK")
        c.setFont("Helvetica-Bold", 14)
        c.drawCentredString(w / 2, h - 80, "OFFICIAL CERTIFICATE OF CANARY SURVIVAL & INCIDENT POSTMORTEM")
        c.setFont("Helvetica", 10)
        c.drawCentredString(
            w / 2,
            h - 100,
            f"Incident #{incident.get('incident_id')}  |  Restored Target: {incident.get('restored_version', '1.0.0-safe')}",
        )

        # Emerald survival stamp ribbon
        c.setFillColor(colors.HexColor("#065F46"))
        c.rect(36, h - 156, w - 72, 28, stroke=0, fill=1)
        c.setFillColor(colors.HexColor("#ECFDF5"))
        c.setFont("Helvetica-Bold", 9.5)
        c.drawCentredString(
            w / 2,
            h - 145,
            "BARNABY STATUS: ALIVE & UNCRUSHED  //  PHYSICAL HEALTHCHECK INTERCEPTED PROBATION FAILURE",
        )

        # Black-Box Cage Crash-Cam Evidence Box (Left — 100% Face-Free!)
        c.setStrokeColor(colors.HexColor("#DC2626"))
        c.setLineWidth(2)
        c.rect(36, h - 410, 260, 232, stroke=1, fill=0)
        if snapshot_file.is_file():
            c.drawImage(
                ImageReader(str(snapshot_file)),
                42,
                h - 384,
                width=248,
                height=186,
                preserveAspectRatio=True,
                anchor="c",
            )
        c.setFillColor(colors.HexColor("#DC2626"))
        c.setFont("Helvetica-Bold", 9.5)
        c.drawCentredString(166, h - 402, "EVIDENCE A: BLACK-BOX CAGE CRASH-CAM")

        # Forensic Summary Panel (Right)
        c.setFillColor(colors.HexColor("#0F172A"))
        c.setFont("Helvetica-Bold", 12)
        c.drawString(312, h - 196, "FORENSIC ROLLBACK TELEMETRY")

        rows = [
            ("UTC Timestamp", str(incident.get("timestamp_utc", ""))),
            ("Rejected Release", f"{incident.get('failed_version', '2.0.0-yolo')} ({incident.get('commit_sha', 'badc0de')})"),
            ("Restored Release", str(incident.get("restored_version", "1.0.0-safe"))),
            ("Commit Author", f"@{incident.get('commit_author', 'adr1el-m')}"),
            ("Safety Trip Cause", str(incident.get("trip_reason", "PHYSICAL_LIMIT_SWITCH"))),
            ("Anvil Descent Peak", f"{float(incident.get('anvil_pct', 85.0)):.1f}% (Danger >= 84.0%)"),
            ("Optical LDR Beam", f"{incident.get('ldr_raw', 165)} / 1023"),
            ("Perch Vibration", f"{incident.get('tilt_hits', 5)} ball-switch hits"),
            ("Cage Temperature", f"{incident.get('temp_c', 26.5)} C"),
        ]

        y = h - 220
        for key, val in rows:
            c.setFont("Helvetica-Bold", 9.5)
            c.setFillColor(colors.HexColor("#334155"))
            c.drawString(312, y, f"{key}:")
            c.setFont("Helvetica", 9.5)
            c.setFillColor(colors.HexColor("#0F172A"))
            c.drawString(414, y, val[:32])
            y -= 20

        # Offending Commit Blame Callout
        c.setFillColor(colors.HexColor("#FEF2F2"))
        c.setStrokeColor(colors.HexColor("#EF4444"))
        c.rect(36, h - 500, w - 72, 68, stroke=1, fill=1)
        c.setFillColor(colors.HexColor("#991B1B"))
        c.setFont("Helvetica-Bold", 11)
        c.drawString(48, h - 452, "OFFENDING COMMIT MESSAGE CAUGHT IN PROBATION:")
        c.setFont("Courier-Bold", 10.5)
        c.setFillColor(colors.HexColor("#1E293B"))
        c.drawString(48, h - 474, str(incident.get("commit_message", ""))[:76])
        c.setFont("Helvetica-Oblique", 9)
        c.drawString(
            48,
            h - 491,
            "Remediation: AdmiralOS detected 3 probation health failures, aborted rollout offline, and rewound Doom Winch to 0%.",
        )

        # Barnaby's Official Roast Statement
        c.setFillColor(colors.HexColor("#F8FAFC"))
        c.setStrokeColor(colors.HexColor("#CBD5E1"))
        c.rect(36, h - 610, w - 72, 92, stroke=1, fill=1)
        c.setFillColor(colors.HexColor("#0F172A"))
        c.setFont("Helvetica-Bold", 11)
        c.drawString(48, h - 538, "STATEMENT FROM BARNABY (CHIEF PRODUCTION CANARY):")
        c.setFont("Helvetica", 10)
        roast = str(
            incident.get(
                "barnaby_quote",
                "You pushed unverified motor gains straight to my birdcage, watched a foam anvil drop toward my hard hat, "
                "and AdmiralOS had to save my feathers automatically. Please write unit tests before touching deploy again.",
            )
        )
        wrapped_roast = textwrap.wrap(roast, width=84)[:3]
        ry = h - 560
        for rline in wrapped_roast:
            c.drawString(48, ry, rline)
            ry -= 16

        # Footer with QR code & verification stamp
        c.drawImage(ImageReader(qr_img), 36, 42, width=110, height=110)
        c.setFont("Helvetica-Bold", 11)
        c.setFillColor(colors.HexColor("#0F172A"))
        c.drawString(160, 128, "REPRODUCE THIS BUILD ON ADMIRALOS")
        c.setFont("Helvetica", 9.5)
        c.setFillColor(colors.HexColor("#334155"))
        c.drawString(160, 110, f"Repository: {incident.get('repo_url', 'https://github.com/adr1el-m/canaryos')}")
        c.drawString(160, 94, "GitHub Topic: holiday-pi-bake-off")
        c.drawString(160, 78, "Hardware Stack: Raspberry Pi 5 + Arduino UNO R3 + USB V4L2 + Epson L3110")
        c.setFont("Helvetica-Bold", 10)
        c.setFillColor(colors.HexColor("#065F46"))
        c.drawString(160, 54, "VERIFIED AUTONOMOUS HARDWARE ROLLBACK  //  ZERO CANARIES HARMED")

        c.showPage()
        c.save()

    @staticmethod
    def _render_png(
        png_path: Path,
        *,
        incident: dict,
        snapshot_file: Path,
        qr_img: Image.Image,
    ) -> None:
        img = Image.new("RGB", (900, 1200), (252, 252, 253))
        draw = ImageDraw.Draw(img)
        font = ImageFont.load_default()

        draw.rectangle([18, 18, 882, 1182], outline=(30, 41, 59), width=4)
        draw.rectangle([18, 18, 882, 150], fill=(153, 27, 27))
        draw.text((220, 46), "ADMIRALOS AUTOMATIC ROLLBACK CERTIFICATE", fill=(255, 255, 255), font=font)
        draw.text(
            (185, 78),
            f"INCIDENT #{incident.get('incident_id')}  |  RESTORED: {incident.get('restored_version', '1.0.0-safe')}",
            fill=(254, 226, 226),
            font=font,
        )
        draw.rectangle([38, 168, 862, 212], fill=(6, 95, 70))
        draw.text(
            (130, 184),
            "BARNABY STATUS: ALIVE & UNCRUSHED // PHYSICAL HEALTHCHECK SAVED THE CAGE",
            fill=(236, 253, 245),
            font=font,
        )

        if snapshot_file.is_file():
            try:
                mug = Image.open(snapshot_file).convert("RGB").resize((390, 292))
                img.paste(mug, (42, 238))
            except Exception:
                pass
        draw.rectangle([40, 236, 434, 532], outline=(220, 38, 38), width=3)
        draw.text((76, 542), "EVIDENCE A: BLACK-BOX CAGE CRASH-CAM SNAPSHOT", fill=(185, 28, 28), font=font)

        details = [
            f"UTC Time:       {incident.get('timestamp_utc', '')}",
            f"Failed Build:   {incident.get('failed_version', '2.0.0-yolo')} ({incident.get('commit_sha', 'badc0de')})",
            f"Restored Build: {incident.get('restored_version', '1.0.0-safe')}",
            f"Author:         @{incident.get('commit_author', 'adr1el-m')}",
            f"Trip Reason:    {incident.get('trip_reason', '')}",
            f"Anvil Peak:     {float(incident.get('anvil_pct', 85.0)):.1f}%",
            f"LDR Beam:       {incident.get('ldr_raw', 165)} / 1023",
            f"Vibration Hits: {incident.get('tilt_hits', 5)}",
            f"Cage Temp:      {incident.get('temp_c', 26.5)} C",
        ]
        y = 248
        for line in details:
            draw.text((462, y), line, fill=(15, 23, 42), font=font)
            y += 32

        draw.rectangle([40, 590, 860, 700], fill=(254, 242, 242), outline=(239, 68, 68), width=2)
        draw.text((58, 608), "OFFENDING COMMIT MESSAGE CAUGHT IN PROBATION:", fill=(153, 27, 27), font=font)
        draw.text((58, 642), str(incident.get("commit_message", ""))[:95], fill=(30, 41, 59), font=font)

        qr_resized = qr_img.resize((160, 160))
        img.paste(qr_resized, (42, 985))
        draw.text((224, 1025), f"Repo: {incident.get('repo_url', '')}", fill=(15, 23, 42), font=font)
        draw.text((224, 1055), "Topic: holiday-pi-bake-off  |  Printed via CUPS ESC/P-R (Epson L3110)", fill=(51, 65, 85), font=font)
        draw.text((224, 1090), "ZERO CANARIES WERE HARMED IN THIS DEPLOYMENT.", fill=(6, 95, 70), font=font)

        img.save(png_path, format="PNG")

    def _dispatch_to_cups(self, pdf_path: Path) -> dict:
        if self.printer_enabled == "false":
            return {"print_status": "saved_pdf_only", "print_detail": "PRINTER_ENABLED=false"}

        lp_bin = shutil.which("lp")
        lpstat_bin = shutil.which("lpstat")
        if not lp_bin or not lpstat_bin:
            return {"print_status": "saved_pdf_only", "print_detail": "CUPS lp client not installed on host"}

        try:
            chk = subprocess.run(
                [lpstat_bin, "-p", self.printer_queue_name],
                capture_output=True,
                text=True,
                timeout=4,
                check=False,
            )
            if chk.returncode != 0:
                return {
                    "print_status": "saved_pdf_only",
                    "print_detail": f"Queue '{self.printer_queue_name}' not connected ({chk.stderr.strip() or 'offline'})",
                }

            job = subprocess.run(
                [
                    lp_bin,
                    "-d",
                    self.printer_queue_name,
                    "-o",
                    "media=A4",
                    "-o",
                    "fit-to-page",
                    "-t",
                    f"CanaryOS-{pdf_path.stem}",
                    str(pdf_path),
                ],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            if job.returncode == 0:
                return {"print_status": "printed_to_cups", "print_detail": job.stdout.strip()}
            return {"print_status": "cups_error", "print_detail": job.stderr.strip() or job.stdout.strip()}
        except Exception as exc:
            return {"print_status": "cups_error", "print_detail": str(exc)}
