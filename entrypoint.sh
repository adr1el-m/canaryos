#!/bin/sh
set -eu

# Use persistent volume /data rather than Admiral's RAM-backed /tmp tmpfs
DATA_DIR="${CANARY_DATA_DIR:-/data}"
mkdir -p \
  "${DATA_DIR}/tmp" \
  "${DATA_DIR}/models" \
  "${DATA_DIR}/incidents" \
  "${DATA_DIR}/postmortems"

export TMPDIR="${DATA_DIR}/tmp"

# Start CUPS in background if available and auto-register Epson L3110 USB printer
if [ "${PRINTER_ENABLED:-false}" = true ] && command -v cupsd >/dev/null 2>&1; then
  cupsd || true
  (
    sleep 2
    if command -v lpinfo >/dev/null 2>&1 && command -v lpadmin >/dev/null 2>&1; then
      USB_URI="$(lpinfo -v 2>/dev/null | awk '/usb:\/\/EPSON/ {print $2; exit}' || true)"
      if [ -n "${USB_URI}" ]; then
        PPD_MODEL="$(lpinfo -m 2>/dev/null | awk 'tolower($0) ~ /l3110.*escpr/ {print $1; exit}' || true)"
        if [ -z "${PPD_MODEL}" ]; then
          echo "No L3110 ESC/P-R driver. Saving PDFs only." >&2
          exit 0
        fi
        lpadmin -p "${PRINTER_QUEUE_NAME:-Epson_L3110}" -E -v "${USB_URI}" -m "${PPD_MODEL}" || exit 1
        lpoptions -d "${PRINTER_QUEUE_NAME:-Epson_L3110}" || true
        echo "[entrypoint] Auto-registered Epson USB printer: ${USB_URI} (${PPD_MODEL})"
      fi
    fi
  ) &
fi

# Background-cache lightweight Piper neural voice onto persistent /data/models (non-blocking
# so first-boot probation never stalls if internet is slow; falls back to espeak-ng until cached)
VOICE_ONNX="${DATA_DIR}/models/en_US-lessac-low.onnx"
VOICE_JSON="${DATA_DIR}/models/en_US-lessac-low.onnx.json"
if [ -x /opt/piper/piper ] && [ ! -s "${VOICE_ONNX}" ]; then
  (
    curl -fsSL -o "${VOICE_ONNX}.part" \
      "https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/en/en_US/lessac/low/en_US-lessac-low.onnx" && \
    curl -fsSL -o "${VOICE_JSON}.part" \
      "https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/en/en_US/lessac/low/en_US-lessac-low.onnx.json" && \
    mv "${VOICE_ONNX}.part" "${VOICE_ONNX}" && \
    mv "${VOICE_JSON}.part" "${VOICE_JSON}" && \
    echo "[entrypoint] Cached offline Piper neural voice model in ${DATA_DIR}/models"
  ) >/dev/null 2>&1 &
fi

exec python -m canaryos.main
