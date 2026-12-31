<div align="center">

<img src="docs/assets/hero_banner.png" alt="CanaryOS (Barnaby) — The Literal Physical Canary Deployment for AdmiralOS" width="100%" />

# CanaryOS ("Barnaby")
### *The Literal Physical Canary Deployment Whose Life Depends on AdmiralOS Automatic Rollbacks*

[![Build & Publish Multi-Arch GHCR](https://github.com/adr1el-m/canaryos/actions/workflows/publish.yml/badge.svg)](https://github.com/adr1el-m/canaryos/actions/workflows/publish.yml)
[![Platform: AdmiralOS (board: rpi)](https://img.shields.io/badge/AdmiralOS-board%3A%20rpi%20%7C%20ARM64-10B981?logo=raspberrypi&logoColor=white)](https://admrl.co/holiday-pi-bake-off)
[![Topic: holiday-pi-bake-off](https://img.shields.io/badge/GitHub%20Topic-holiday--pi--bake--off-F59E0B)](https://github.com/topics/holiday-pi-bake-off)
[![Python 3.12](https://img.shields.io/badge/Python-3.12-38BDF8?logo=python&logoColor=white)](Dockerfile)
[![License: MIT](https://img.shields.io/badge/License-MIT-A78BFA)](LICENSE)

**Built for the [Admiral Holiday Pi Bake Off](https://admrl.co/holiday-pi-bake-off)** · *Zero human faces required (100% Face-Free Cage Crash-Cam + Built-In Privacy Shield)* · *Runs on real hardware OR zero-hardware Digital Twin (`SIMULATE_HARDWARE=auto`)*

</div>

---

## Table of Contents
1. [Why CanaryOS Exists](#-why-canaryos-exists)
2. [Visual Walkthrough (HDMI HUD, Crash-Cam, & Printed Postmortem)](#-visual-walkthrough)
3. [System Architecture & Rollback Diagrams](#-system-architecture--rollback-diagrams)
4. [3-Minute Judge Reproduction (Zero Special Wiring Needed)](#-3-minute-judge-reproduction-zero-special-wiring-needed)
5. [Physical Hardware BOM & Pin-by-Pin Wiring](#-physical-hardware-bom--pin-by-pin-wiring)
6. [AdmiralOS Native Engineering Highlights](#-admiralos-native-engineering-highlights)
7. [HTTP API & Environment Variables Reference](#-http-api--environment-variables-reference)
8. [Repository Structure](#-repository-structure)
9. [90-Second Demo Video Shot List (Face-Free)](#-90-second-demo-video-shot-list-face-free)

---

## Why CanaryOS Exists

In software engineering, we casually call risky rollouts **"canary deployments"**—borrowing the metaphor from coal-mine canaries—yet nobody ever puts an *actual* physical canary on the line when pushing unverified Friday 5 PM commits.

**CanaryOS** turns that metaphor back into physical reality. Meet **Barnaby**: an animatronic, hard-hatted canary perched inside a real cage, powered by a **Raspberry Pi 5 running AdmiralOS** paired over USB Serial with an **Arduino UNO R3 real-time safety co-processor**. Suspended directly over Barnaby's tiny yellow construction hard hat on a stepper-motor winch hangs the **Foam Anvil of Tech Debt**.

* **In Healthy Production (`v1.0.0-safe`):** Barnaby blinks contentedly on a **7-inch HDMI KMS/DRM screen**, keeps the Foam Anvil retracted at `0%`, scans his cage, and serves a zero-inbound-port Mission Control dashboard over **Admiral EdgeWire** (`:8080`).
* **When a Cursed "Vibe-Coded" Build Ships (`v2.0.0-yolo`):**
  1. The update enters **AdmiralOS's 3-minute probation window**.
  2. Hazard relays *CLACK*, red strobes flash, Barnaby's 7-inch HDMI eyes dilate in terror, and offline neural TTS (**Piper ONNX** / `espeak-ng` routed out of the 7-inch monitor's native HDMI speaker) roasts the offending `git commit` message out loud while the stepper winch lowers the Foam Anvil millimeter-by-millimeter toward his hard hat.
  3. **Hardware-in-the-Loop `healthcheck:`:** Instead of checking a superficial `HTTP 200`, `/healthz` evaluates **5 real physical safety invariants** (`HARD_HAT_LIMIT_SWITCH`, `ANVIL_CLEARANCE_PCT`, `ANVIL_OPTICAL_LDR_BEAM`, `PERCH_BALL_VIBRATION`, `LM35_THERMAL`).
  4. Inches before impact, `/healthz` trips `503 Service Unavailable`, snapping a **Black-Box Cage Crash-Cam freeze-frame** of Barnaby beneath the intercepted anvil onto the persistent `canary-data:/data` volume.
  5. **AdmiralOS automatically aborts probation and rolls back offline to `v1.0.0-safe`**, which detects the surviving `/data` forensic payload, **rewinds the stepper winch to `0% SAFE`**, and fires a USB-connected **Epson EcoTank L3110 Color Inkjet Printer** to print an official **A4 Full-Color Certificate of Canary Survival & Incident Postmortem**!

---

## Visual Walkthrough

### 1. 7-Inch HDMI KMS/DRM Animated Screen (`800x480` Direct VT3 Rendering)
Barnaby's expressive face renders directly to `/dev/dri` via `x-admrl: { tty: true }` without X11/Wayland overhead (and mirrors live at `/api/hud.jpg` for remote viewing over **Admiral EdgeWire**):

<p align="center">
  <img src="docs/assets/hud_comparison.png" alt="7-inch HDMI KMS/DRM HUD — Probation Failure vs Automatic AdmiralOS Rollback" width="100%" />
</p>

### 2. Black-Box Cage Crash-Cam & Epson L3110 A4 Color Survival Certificate
The USB webcam points strictly **at Barnaby's birdcage** (never at any person—plus an automatic OpenCV face-pixelation privacy shield blurs any accidental background passerby). The instant AdmiralOS restores `v1.0.0-safe`, CUPS (`printer-driver-escpr`) prints this full-page color report on the **Epson L3110** (also downloadable at `/api/postmortems/latest.pdf`):

<table>
  <tr>
    <td width="48%" align="center" valign="top">
      <img src="docs/assets/cage_crashcam.png" alt="Face-Free Black-Box Cage Crash-Cam Freeze-Frame" width="100%" />
      <br />
      <sub><strong>Black-Box Cage Crash-Cam</strong> — Captured onto surviving <code>/data</code> milliseconds before probation abort.</sub>
    </td>
    <td width="52%" align="center" valign="top">
      <img src="docs/assets/postmortem_certificate.png" alt="A4 Color Survival & Rollback Postmortem Certificate" width="84%" />
      <br />
      <sub><strong>Epson L3110 Color Printout</strong> — Embeds the Crash-Cam freeze-frame, commit blame, telemetry, and QR code.</sub>
    </td>
  </tr>
</table>

---

## System Architecture & Rollback Diagrams

### End-to-End Hardware & Software Topology

```mermaid
flowchart LR
    subgraph Pi5["Raspberry Pi 5 (AdmiralOS · barnaby-prime)"]
        Sup["CanaryOS Supervisor (FastAPI · Python 3.12)"]
        Cam["Face-Free Cage Crash-Cam + Privacy Shield"]
        HUD["800x480 KMS/DRM HUD + Piper/ALSA HDMI TTS"]
        HC["Compose healthcheck: GET /healthz (5s)"]
        Print["ReportLab A4 PDF + CUPS ESC/P-R Spooler"]
        Vol[("Named Volume canary-data:/data\n(Survives AdmiralOS Rollbacks!)")]
    end

    USB_Cam["USB Webcam (/dev/video0)"] --> Cam --> Sup
    Sup <-->|"115200 Baud JSON (/dev/ttyACM0)"| UNO["Arduino UNO R3\n(5V Safety & Actuator MCU)"]
    Sup --> HUD --> HDMI["7-inch HDMI Monitor\n+ Native Speaker / 3.5mm Out"]
    Sup --> Print --> Epson["Epson L3110 USB Color Printer\n(/dev/bus/usb)"]
    HC -->|"503 x3 in Probation"| Admrl["AdmiralOS Agent\n(Offline Auto-Rollback)"]
    Sup <--> Vol
    Sup <-->|"Zero Inbound Ports"| EW["Admiral EdgeWire (:8080)\nWeb Cockpit & Digital Twin"]
    ESP32["ESP32 Wi-Fi Black-Box\nFlight Recorder"] -->|"Polls /healthz @ 2 Hz"| Sup

    subgraph Cage["Physical Birdcage Breadboard (5V Isolated)"]
        Winch["28BYJ-48 Stepper + ULN2003\n(Foam Anvil Doom Winch)"]
        Head["9g SG90 Servo\n(Barnaby Head Pan)"]
        Sensors["Hard-Hat Limit Button (A4)\n+ Perch Ball Switch (A5)\n+ Optical LDR Beam (A0) + LM35 (A1)"]
        RFID["RC522 RFID (3.3V)\nWhite Card = SRE Safe\nBlue Tag = Chaos Drill"]
        Alert["Relay Clacker + RGB LED + Buzzer"]
    end

    UNO --> Winch & Head & Alert
    Sensors & RFID --> UNO
```

### Cross-Rollback Forensic Handoff Sequence

```mermaid
sequenceDiagram
    autonumber
    actor Dev as Developer / CLI
    participant Adm as AdmiralOS Probation Agent
    participant V2 as CanaryOS v2.0.0-yolo (Cursed)
    participant UNO as Arduino UNO R3 (Cage MCU)
    participant Vol as Persistent Volume (/data)
    participant V1 as CanaryOS v1.0.0-safe (Restored)
    participant L3110 as Epson L3110 Color Printer

    Dev->>Adm: admrl local apply --compose docker-compose.cursed.yml
    Adm->>V2: Start container (3-minute probation window begins)
    V2->>UNO: {"cmd":"SET","anvil_pct":92,"alarm":"RED","relay":1}
    Note over UNO: Stepper lowers Foam Anvil;<br/>Relay clacks; TTS roasts commit
    UNO-->>V2: {"limit_hit":1,"anvil_pct":85.6,"ldr":162}
    Note over UNO: Local hardware interlock halts downward steps immediately!
    V2->>Vol: Save crashcam_<id>.jpg + pending_rollback.json (atomic rename)
    Adm->>V2: Healthcheck probe GET :8080/healthz
    V2-->>Adm: HTTP 503 Service Unavailable (HARD_HAT_LIMIT_SWITCH_HIT)
    Note over Adm: 3 probation failures recorded -> Abort & Roll Back Offline!
    Adm->>V1: Restore last known-good v1.0.0-safe (mounting same /data volume)
    V1->>UNO: {"cmd":"HOME"} (Rewind Foam Anvil to 0%, LED GREEN)
    V1->>Vol: Consume pending_rollback.json & render A4 Color Postmortem PDF
    V1->>L3110: lp -d Epson_L3110 postmortem_<id>.pdf
    Note over L3110: Prints Full-Color Survival Certificate!
```

### Supervisor State Machine

```mermaid
stateDiagram-v2
    [*] --> HEALTHY : Boot v1.0.0-safe (No pending incident)
    [*] --> ROLLED_BACK_SAFE : Boot v1.0.0-safe (pending_rollback.json found on /data)
    [*] --> PROBATION_CHAOS : Boot v2.0.0-yolo (RELEASE_CHANNEL=cursed_yolo)

    HEALTHY --> CHAOS_DRILL : Blue RFID Tag / POST /api/drill/start
    CHAOS_DRILL --> SAFETY_TRIPPED : Anvil >= 84% / Limit Switch / LDR / Vibration
    PROBATION_CHAOS --> SAFETY_TRIPPED : Physical Safety Invariant Violated

    SAFETY_TRIPPED --> ADMIRAL_AUTO_ROLLBACK : /healthz -> 503 + Exit 42 (Real Probation)
    SAFETY_TRIPPED --> ROLLED_BACK_SAFE : Auto-Rescue & Print (Interactive Drill Mode)
    ADMIRAL_AUTO_ROLLBACK --> ROLLED_BACK_SAFE : v1.0.0-safe Restored + Epson L3110 Print

    ROLLED_BACK_SAFE --> HEALTHY : White SRE RFID Card / POST /api/drill/reset
```

---

## 3-Minute Judge Reproduction (Zero Special Wiring Needed!)

Don't have an animatronic birdcage, Arduino UNO, or Epson printer attached to your test device? **`SIMULATE_HARDWARE=auto` is enabled by default**: when `/dev/ttyACM0` or `/dev/video0` is absent, CanaryOS seamlessly launches an interactive **Physics & SVG Digital Twin** with simulated stepper kinematics, optical beam shadow, and downloadable **A4 Color Postmortem PDFs**.

### Option A: Deploy Directly to Any AdmiralOS Device (`rpi` or `x86_64`)
1. **Deploy Healthy Baseline (`v1.0.0-safe`):** Import [`docker-compose.yml`](docker-compose.yml) in the Admiral Dashboard (*Deploy > Configurations > New configuration > Import `docker-compose.yml`*), or apply via CLI:
   ```sh
   admrl local apply <device> --compose docker-compose.yml
   ```
2. **Open EdgeWire Web Cockpit:** Tunnel to port `8080` via **Admiral EdgeWire** (or visit `http://<device-ip>:8080` on LAN) to see the live Birdcage Digital Twin, `800x480` HDMI screen mirror, and Black-Box Cage Crash-Cam.
3. **Trigger Real AdmiralOS Automatic Rollback:** Apply [`docker-compose.cursed.yml`](docker-compose.cursed.yml) (`v2.0.0-yolo`):
   ```sh
   admrl local apply <device> --compose docker-compose.cursed.yml
   admrl local status <device>
   ```
   Watch `v2.0.0-yolo` lower the Foam Anvil -> trip `/healthz` (`503`) -> automatically roll back to `v1.0.0-safe` -> expose the printable **A4 Color Survival Certificate** right in the web dashboard (`/api/postmortems/latest.pdf`)!
4. *(For instant one-click testing without redeploying, click **"Tap Blue RFID (Chaos & Rollback Drill)"** inside the web cockpit.)*

### Option B: Run Locally with Docker or Python 3.12+
```sh
git clone https://github.com/adr1el-m/canaryos.git
cd canaryos

# Via Docker:
docker build -t ghcr.io/adr1el-m/canaryos:latest .
docker run --rm -p 8080:8080 ghcr.io/adr1el-m/canaryos:latest

# Or directly via Python 3.12+:
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
CANARY_DATA_DIR=./data python -m canaryos.main
```
Then open `http://127.0.0.1:8080` and run `pytest -v` to execute the automated verification suite.

---

## Physical Hardware BOM & Pin-by-Pin Wiring

<p align="center">
  <img src="docs/assets/wiring_diagram.png" alt="CanaryOS Hardware Topology & Pin-by-Pin Arduino UNO R3 Wiring Schematic" width="100%" />
</p>

### Bill of Materials
* **Primary AdmiralOS Node:** **Raspberry Pi 5** (4 GB / 8 GB) + 32 GB microSD + 27W USB-C PSU
* **Display & Audio:** **7-inch HDMI Monitor with Built-in Speaker** (& 3.5mm audio-out jack)
* **Optics:** **USB V4L2 Webcam** (`/dev/video0`, aimed at Barnaby's birdcage — never at people)
* **Postmortem Output:** **Epson EcoTank L3110 USB Color Inkjet Printer** (USB Type-B -> Pi 5 USB)
* **5V Real-Time Safety MCU:** **Arduino UNO R3 + RFID Starter Kit** (connected via USB Type-B -> Pi 5 `/dev/ttyACM0`, completely isolating 5V motors/sensors from Pi 5's 3.3V RP1 GPIO pins!)
* **Independent Fleet Witness:** **ESP32 DevKit** (Wi-Fi Black-Box Flight Recorder; uses built-in `GPIO 2` LED and `GPIO 0` `BOOT` button with zero extra wires)

### Exact Arduino UNO R3 Pin Allocation
Open [`firmware/arduino_uno_canary/arduino_uno_canary.ino`](firmware/arduino_uno_canary/arduino_uno_canary.ino) in Arduino IDE, install **`MFRC522`** from Library Manager, and wire:

| UNO R3 Pin | Kit Module | Role in CanaryOS | Wiring & Safety Notes |
| :--- | :--- | :--- | :--- |
| `D0 / D1` | USB Cable to Pi 5 | `115200` baud JSON telemetry & commands | Includes 4.5s hardware deadman auto-retract if Linux restarts |
| `D2..D5` | ULN2003 + 28BYJ-48 Stepper | **Foam Anvil Doom Winch** (`IN1..IN4`) | Coils auto-de-energize when stationary so motor stays cool |
| `D6` | 9g SG90 Micro Servo | **Barnaby's Animatronic Head** (`35..145` deg) | Smooth cage scan in prod; frantic shiver during probation |
| `D7` | 5V Relay Module (`IN`) | Mechanical *CLACK-CLACK* Red-Alert contactor | Tactile industrial audio cue during probation failure |
| `D8` | Buzzer (`+`) | Submarine klaxon chirps | `-` to `GND` |
| `D9..D13` | RC522 RFID + Card + Tag | **White Card** = SRE Safe · **Blue Tag** = Drill | **Wire RC522 `3.3V` strictly to UNO `3.3V` (NEVER 5V!)**. `RST=9, SDA=10, MOSI=11, MISO=12, SCK=13`. Cards auto-enroll on first tap! |
| `A0` | Photoresistor + 10kΩ | Optical anvil danger-zone beam | `5V -> LDR -> A0 -> 10kΩ -> GND` |
| `A1` | LM35 Temp Sensor | Cage environmental telemetry | `5V`, `OUT -> A1`, `GND` |
| `A2 / A3` | RGB LED (`R`, `G`) | `Green` = Safe · `Amber` = Watchdog · `Red` = Trip | Wire via 220Ω current-limiting resistors to `GND` |
| `A4` | Key Button (`INPUT_PULLUP`) | **Hard-Hat Limit Switch** | Between `A4` and `GND`; **halts downward stepper in C++ immediately!** |
| `A5` | Ball Switch (`INPUT_PULLUP`) | **Perch Vibration / Thrash Sensor** | Clip to perch; wire between `A5` and `GND` |

---

## AdmiralOS Native Engineering Highlights

We verified every detail of CanaryOS against [`docs.admrl.co`](https://docs.admrl.co/) and [`AdmrlOS/pi-bakeoff`](https://github.com/AdmrlOS/pi-bakeoff):

1. **Compose-Level `healthcheck:` (Not Just `Dockerfile`):** AdmiralOS evaluates `healthcheck:` declared in `docker-compose.yml` (`interval: 5s, timeout: 3s, retries: 1`) rather than `Dockerfile` `HEALTHCHECK` metadata. Both are provided so AdmiralOS probation rollbacks and standalone `docker run` work identically.
2. **Default `/dev` Passthrough Without `409 host_access_not_allowed`:** Because AdmiralOS sets `options.isolateDevices: false` by default (`rbind, rslave`), `/dev/ttyACM0`, `/dev/video0`, `/dev/bus/usb`, `/dev/snd`, and `/dev/dri` work seamlessly with `network_mode: "host"` without requiring privileged fleet security overrides.
3. **RAM-Safe Persistent Storage (`TMPDIR=/data/tmp`):** AdmiralOS runs with no swap and mounts `/tmp` as a RAM-backed `tmpfs`. CanaryOS routes temporary files, cached Piper ONNX voice models, and forensic rollback snapshots onto the named `canary-data:/data` volume.
4. **VT3 KMS/DRM Display + Dynamic ALSA HDMI Discovery:** Uses `x-admrl: { tty: true }` at `800x480` (fitting comfortably inside the 64 MB CMA display buffer pool), strips `libasound2-plugins` to prevent PulseAudio routing failures, and parses `/proc/asound/cards` to target `vc4hdmi0` / `vc4hdmi1` deterministically regardless of USB enumeration order.
5. **Multi-Device Fleet Witness:** Deploy [`docker-compose.witness.yml`](docker-compose.witness.yml) (`NODE_ROLE=witness`) to a second AdmiralOS node (e.g., an `x86_64` VM/PC or second Pi) alongside [`esp32_blackbox.ino`](firmware/esp32_blackbox/esp32_blackbox.ino) to audit `barnaby-prime` externally while its container is mid-crash/rollback.

---

## HTTP API & Environment Variables Reference

### Key Endpoints (`:8080`)
| Method & Path | Purpose |
| :--- | :--- |
| `GET /` | Interactive **EdgeWire Web Cockpit & Birdcage SVG Digital Twin** |
| `GET /healthz` | **Physical Safety Invariant Healthcheck** (`200 OK` when safe; atomically snapshots Crash-Cam to `/data` and returns `503` on violation) |
| `GET /api/status` | Full JSON telemetry (MCU sensors, anvil %, RFID registry, speech subtitles, postmortem metadata) |
| `GET /api/hud.jpg` | Live `800x480` JPEG mirror of the 7-inch HDMI KMS/DRM screen |
| `GET /api/camera.mjpg` | Live MJPEG stream from the face-free Black-Box Cage Crash-Cam |
| `POST /api/drill/start` | Triggers an interactive Chaos & Rollback Drill (same as tapping the Blue RFID keychain) |
| `POST /api/drill/reset` | Resets cage interlocks to green (same as tapping the White SRE RFID card) |
| `POST /api/sim/{event}` | Digital Twin fault injectors (`trip_limit`, `shake_perch`, `rfid_chaos`, `rfid_sre`, `clear_faults`) |
| `POST /api/postmortems/reprint` | Generates & dispatches an A4 Color Survival Certificate to `Epson_L3110` on demand |
| `GET /api/postmortems/latest.pdf` | Downloads the latest A4 Full-Color Rollback Postmortem PDF |

### Environment Variables
| Variable | Default | Description |
| :--- | :--- | :--- |
| `RELEASE_CHANNEL` | `safe` | `safe` (`v1.0.0-safe`) or `cursed_yolo` (`v2.0.0-yolo` probation failure profile) |
| `RELEASE_VERSION` | `1.0.0-safe` | Displayed on 7-inch HDMI HUD, Crash-Cam overlay, and printed certificate |
| `COMMIT_AUTHOR` / `COMMIT_MESSAGE` | `adr1el-m` / `...` | Git blame metadata roasted via TTS and printed on the A4 postmortem |
| `SIMULATE_HARDWARE` | `auto` | `auto` (uses real UNO/Webcam if connected, Digital Twin otherwise), `true`, or `false` |
| `SERIAL_PORT` | `auto` | Auto-scans `/dev/ttyACM*` and `/dev/ttyUSB*` at `115200` baud |
| `CAMERA_DEVICE` | `/dev/video0` | V4L2 MJPG USB webcam path |
| `AUDIO_DEVICE` | `auto` | Auto-selects `vc4hdmi0` / `vc4hdmi1` ALSA HDMI output |
| `PRINTER_ENABLED` / `PRINTER_QUEUE_NAME` | `auto` / `Epson_L3110` | Dispatches generated A4 PDFs via CUPS `lp` when queue is online |
| `DANGER_ANVIL_PCT` | `84.0` | Winch descent percentage threshold that trips `/healthz -> 503` |

---

## Repository Structure

```text
canaryos/
├── Dockerfile                     # Multi-arch (ARM64/AMD64) Python 3.12 + KMS/DRM + Piper TTS + CUPS ESC/P-R
├── entrypoint.sh                  # Prepares /data volume, auto-registers Epson L3110 USB, caches Piper voice
├── admiral.yaml                   # Native `admrl build` / `admrl local apply` configuration (board: rpi)
├── docker-compose.yml             # v1.0.0-safe baseline release with Compose healthcheck & x-admrl.tty
├── docker-compose.cursed.yml      # v2.0.0-yolo cursed release that triggers AdmiralOS automatic rollback
├── docker-compose.witness.yml     # Optional 2nd AdmiralOS fleet witness workload (blackbox-coroner)
├── canaryos/
│   ├── config.py                  # Typed environment settings & persistent /data paths
│   ├── serial_mcu.py              # Arduino UNO R3 JSON serial driver, RFID auto-enrollment, & Physics Twin
│   ├── vision.py                  # Face-free V4L2 Black-Box Cage Crash-Cam & automatic face-blur shield
│   ├── voice_and_hud.py           # 800x480 HDMI KMS/DRM animated Canary HUD + ALSA HDMI neural TTS
│   ├── postmortem_printer.py      # ReportLab/Pillow A4 Color Survival Certificate + CUPS Epson dispatcher
│   └── main.py                    # FastAPI supervisor, /healthz invariant engine, & EdgeWire Web Cockpit
├── firmware/
│   ├── arduino_uno_canary/        # Non-blocking UNO R3 sketch with hardware limit stop & 4.5s deadman rewind
│   └── esp32_blackbox/            # Zero-wiring ESP32 Wi-Fi Flight Recorder & remote BOOT-button chaos trigger
├── docs/assets/                   # Architecture & wiring visuals, HUD captures, and sample A4 postmortem
└── tests/test_canaryos.py         # Automated pytest suite verifying probation failure -> rollback -> PDF print
```

---

## 90-Second Demo Video Shot List (Face-Free)

1. **`0:00–0:12` The Hook:** Tight desk shot of Barnaby in his birdcage wearing a mini yellow hard hat beneath the suspended grey **"TECH DEBT"** Foam Anvil while his 7-inch HDMI eyes blink green. Voiceover/captions: *"We call risky updates 'canary deployments'—so I built a real canary whose life depends on AdmiralOS's automatic rollback."*
2. **`0:12–0:28` Healthy Fleet & Zero-Port Cockpit:** Pan across the 7-inch HDMI HUD, the USB **Black-Box Cage Cam** aimed at the cage, the **ESP32 Flight Recorder**, and the **Admiral EdgeWire** cockpit showing `1.0.0-safe // HEALTHY`.
3. **`0:28–0:56` The Friday 5 PM Cursed Deploy:** Run `admrl local apply <pi> --compose docker-compose.cursed.yml` (`v2.0.0-yolo: "fix: trust me bro"`). The relay clacks, red LEDs strobe, Barnaby's HDMI eyes dilate, and his voice roasts the commit message out of the monitor speaker as the stepper winch lowers the Foam Anvil toward his hard hat.
4. **`0:56–1:14` Hardware Healthcheck & Offline Rollback:** The anvil hits the `84%` safety tripwire inches above Barnaby's hard hat -> Cage Crash-Cam freezes the near-miss -> `/healthz` returns `503` -> **AdmiralOS automatically aborts probation and rolls back to `v1.0.0-safe`** -> the stepper winch rewinds the anvil back to `0%`!
5. **`1:14–1:30` The Grand Finale:** Cut to the **Epson L3110 USB color printer** pulling paper and printing the full-color **A4 Certificate of Canary Survival & Incident Postmortem** featuring the Black-Box Cage Crash-Cam snapshot and QR code!

---

## License & Disclaimer

Released under the [MIT License](LICENSE). Built independently for the [Admiral Holiday Pi Bake Off](https://admrl.co/holiday-pi-bake-off); not affiliated with or endorsed by Raspberry Pi Ltd, NVIDIA Corporation, or Seiko Epson Corporation. Zero real canaries were harmed.
