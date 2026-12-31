FROM python:3.12-slim-bookworm

ARG TARGETARCH

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# System packages for:
# - ALSA HDMI audio (alsa-utils) + offline fallback TTS (espeak-ng)
# - Epson L3110 USB color inkjet printing (cups, cups-client, printer-driver-escpr)
# - 7-inch HDMI monitor KMS/DRM direct rendering without X11 (libsdl2)
# - OpenCV V4L2 USB webcam support
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    ca-certificates \
    alsa-utils \
    espeak-ng \
    cups \
    cups-client \
    printer-driver-escpr \
    libsdl2-2.0-0 \
    libsdl2-ttf-2.0-0 \
    libsdl2-image-2.0-0 \
    libgl1 \
    libglib2.0-0 \
    fonts-dejavu-core \
    && (apt-get remove -y libasound2-plugins || true) \
    && rm -rf /var/lib/apt/lists/*

# Install precompiled Piper neural TTS binary for fast offline speech on Pi 5 ARM64 / AMD64
RUN set -eux; \
    mkdir -p /opt/piper; \
    case "${TARGETARCH:-arm64}" in \
      arm64) PIPER_ARCH="aarch64" ;; \
      amd64) PIPER_ARCH="x86_64" ;; \
      *) PIPER_ARCH="" ;; \
    esac; \
    if [ -n "$PIPER_ARCH" ]; then \
      curl -fsSL "https://github.com/rhasspy/piper/releases/download/2023.11.14-2/piper_linux_${PIPER_ARCH}.tar.gz" \
        | tar -xz -C /opt || true; \
    fi

# Ensure root has device access groups for V4L2, USB serial, audio, DRM, and USB printers
RUN usermod -aG video,dialout,plugdev,audio,lp,lpadmin root || true

WORKDIR /app

COPY requirements.txt /app/requirements.txt
RUN pip install -r /app/requirements.txt

ARG REVISION=local
ENV COMMIT_SHA=$REVISION
LABEL org.opencontainers.image.source="https://github.com/adr1el-m/canaryos" \
      org.opencontainers.image.revision=$REVISION
COPY canaryos /app/canaryos
COPY entrypoint.sh /app/entrypoint.sh
RUN chmod +x /app/entrypoint.sh

EXPOSE 8080

# Standard Docker HEALTHCHECK (Note: AdmiralOS evaluates healthcheck: in docker-compose.yml)
HEALTHCHECK --interval=5s --timeout=3s --start-period=8s --retries=1 \
  CMD curl -fsS http://127.0.0.1:8080/healthz || exit 1

ENTRYPOINT ["/app/entrypoint.sh"]
