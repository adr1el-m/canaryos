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
        if not incident.get("home_confirmed"):
            raise ValueError("Home must be confirmed before issuing a certificate")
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
        logger.info("Generated incident report %s (%s)", incident_id, print_result["print_status"])
        return result

    @staticmethod
    def _make_qr(url: str) -> Image.Image:
        qr = qrcode.QRCode(box_size=6, border=4)
        qr.add_data(url)
        qr.make(fit=True)
        return qr.make_image(fill_color="black", back_color="white").convert("RGB")

    def _render_pdf(self, pdf_path, *, incident, snapshot_file, qr_img):
        i = incident
        pdf = canvas.Canvas(str(pdf_path), pagesize=A4)
        pdf.setTitle("Barnaby | Certificate of survival")
        pdf.setAuthor("CanaryOS")
        ink, muted, accent = "#1D2724", "#53605A", "#FFCF36"

        def label(x, y, value, size=11, font="Helvetica", color=ink):
            pdf.setFillColor(colors.HexColor(color))
            pdf.setFont(font, size)
            pdf.drawString(x, y, str(value))

        def rule(y):
            pdf.setStrokeColor(colors.HexColor(ink))
            pdf.line(42, y, 553, y)

        kind = "Simulation" if i["simulated"] else "Physical rig"
        label(42, 789, "CanaryOS", 19, "Helvetica-Bold")
        label(340, 789, i["incident_id"], 11, "Courier")
        rule(776)
        label(40, 718, "Certificate of survival", 45, "Helvetica-Bold")
        label(42, 684, f'{kind}   /   {i["source"]}   /   {i["timestamp_utc"]}', 12)
        pdf.setFillColor(colors.HexColor(accent))
        pdf.rect(42, 616, 511, 43, fill=1, stroke=0)
        label(54, 632, "Barnaby", 17, "Helvetica-Bold")
        label(325, 632, "Cleared for another shift", 15, "Helvetica-Bold")
        if snapshot_file.is_file():
            pdf.drawImage(str(snapshot_file), 42, 380, 292, 219, preserveAspectRatio=True)
        else:
            label(42, 488, "No frame available")
        label(42, 363, "Cage camera" if i["camera_live"] else "Illustration from telemetry", 10, color=muted)
        for index, (name, value) in enumerate([
            ("Travel at trip", f'{i["anvil_pct"]:.1f}%'),
            ("Trip to confirmed home", f'{i["recovery_s"]:.2f} s'),
            ("Temperature", f'{i["temp_c"]:.1f} C'),
            ("Light / vibration", f'{i["ldr_raw"]} ADC  /  {i["tilt_hits"]} hits'),
        ]):
            y = 584 - 57 * index
            label(355, y, name, 11, color=muted)
            label(355, y - 23, value, 18, "Helvetica-Bold")
        rule(345)
        label(42, 317, "Trigger", 12, "Helvetica-Bold")
        for n, line in enumerate(textwrap.wrap(i["trip_reason"].replace("_"," ").lower(), 64)[:3]):
            label(164, 317 - n * 14, line, 10, "Courier")
        for n, (name, value) in enumerate([
            ("At trip", i["failed_version"]), ("At recovery", i["restored_version"]),
            ("Source revision", i["commit_sha"][:40]),
        ]):
            label(42, 260-24*n, name, 12, "Helvetica-Bold")
            label(164, 260-24*n, value[:48], 11, "Courier")
        rule(190)
        pdf.drawImage(ImageReader(qr_img), 42, 66, 100, 100)
        label(164, 144, "Build notes and source", 13, "Helvetica-Bold")
        label(164, 123, i["repo_url"], 10, "Courier")
        label(164, 92, "This report records the controller's observations.", 11, color=muted)
        label(164, 76, "Check Admiral workload history to verify a rollback.", 11, color=muted)
        pdf.showPage()
        pdf.save()

    @staticmethod
    def _render_png(png_path, *, incident, snapshot_file, qr_img):
        card = Image.new("RGB", (860, 620), "#F6F4EB")
        d = ImageDraw.Draw(card)
        d.rectangle((0,0,859,78), fill="#FFCF36")
        d.text((28,18), "Barnaby  /  Certificate of survival", font=ImageFont.load_default(size=35), fill="#1D2724")
        if snapshot_file.is_file():
            with Image.open(snapshot_file) as snap:
                card.paste(snap.resize((560,420)), (28,100))
        card.paste(qr_img.resize((180,180), Image.Resampling.NEAREST), (622,318))
        source = "Simulation" if incident["simulated"] else "Physical rig"
        d.multiline_text((616,108), f'{source}\n{incident["source"]}\n\nTrip  {incident["anvil_pct"]}%\nHome  {incident["recovery_s"]} s',
                         font=ImageFont.load_default(size=21), fill="#1D2724", spacing=10)
        d.text((28,550), incident["incident_id"] + "   /   " + incident["timestamp_utc"],
               font=ImageFont.load_default(size=21), fill="#1D2724")
        card.save(png_path)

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
                return {"print_status": "queued", "print_detail": job.stdout.strip()}
            return {"print_status": "cups_error", "print_detail": job.stderr.strip() or job.stdout.strip()}
        except Exception as exc:
            return {"print_status": "cups_error", "print_detail": str(exc)}
