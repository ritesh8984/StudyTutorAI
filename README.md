# StudyTutorAI

A **100% offline, privacy-first Windows desktop AI study monitor** that stays completely silent while you focus and plays your chosen custom sound alerts if you pick up your phone, doze off, or step away from your desk.

---

## Features

- **100% Local & Private:** Runs all computer vision and audio locally on CPU—zero cloud APIs, zero telemetry, and zero webcam frames or screenshots ever saved to disk.
- **Three Distraction Detectors with Anti-False-Alarm Timers:**
  - **Phone Usage:** Async ONNX Runtime **YOLO11s** (`480px`) detects phones even at chest or lower-frame level (`2.5s` default delay + `1.0s` flicker grace buffer).
  - **Sleeping / Drowsiness:** MediaPipe **Face Landmarker** `eyeBlinkLeft` / `eyeBlinkRight` blendshapes (`0.45` threshold) + Eye Aspect Ratio (`0.14` fallback) with `0.85s` sleep flicker grace and automatic person-ROI zoomed head-crop fallback for sitting 1–1.5m back. Ignores normal eye blinks.
  - **Left Seat / Away:** Hybrid `face_detected OR person_detected` logic prevents false away alarms when looking down at physical textbooks or notebooks.
- **Custom Alert Sounds & Immediate Recovery:** Assign any `.mp3`, `.wav`, or `.ogg` file independently for Phone, Sleep, and Away alerts (with a built-in dual-chime WAV fallback), master volume control, non-overlapping playback, and instant silencing the moment you refocus.
- **Customizable Performance (`5–30 FPS`):** Live `Target FPS` slider switches smoothly between `Low CPU` (`5–10 FPS`), `Balanced` (`11–18 FPS`), and `Smooth` (`19–30 FPS`) without restarting.
- **Restrained Dark-Mode Windows 11 UI & System Tray:** Native DWM dark titlebar, tinted semantic status pills, live session stopwatch, optional camera preview & `AI Overlay` toggles, and background Windows system tray (`Open`, `Pause / Resume`, `Quit`).

---

## Tech Stack

| Layer | Technology |
| :--- | :--- |
| Language | Python 3.12 (Windows 10 / 11) |
| Camera Capture | OpenCV (`cv2.CAP_DSHOW` with `CAP_MSMF` fallback) |
| Face & Eye AI | MediaPipe Tasks `FaceLandmarker` (`face_landmarker.task`) |
| Object AI | ONNX Runtime `YOLO11s` (`yolo11s.onnx`, `CPUExecutionProvider`) |
| Audio | Pygame (`pygame.mixer`) |
| Desktop UI & Tray | CustomTkinter, Pillow, `pystray` |
| Packaging | PyInstaller (`--onedir --noconsole`) |

---

## Quick Start

### Option 1: Download & Install Windows Standalone App (No Python Required)
1. Download `StudyTutorAI-v1.0.1-Windows.zip` from the [GitHub Releases](https://github.com/ritesh8984/StudyTutorAI/releases) page.
2. Extract the archive and run **`Install_StudyTutorAI.bat`** to install into `%LOCALAPPDATA%\StudyTutorAI` with Desktop and Start Menu shortcuts (or run **`StudyTutorAI\StudyTutorAI.exe`** directly).
3. Settings and rotating diagnostics persist automatically in `%APPDATA%\StudyTutorAI\config.json` and `%APPDATA%\StudyTutorAI\app.log`. Clicking `X` while monitoring minimizes cleanly to the system tray; relaunching brings the existing window back to the front.

### Option 2: Run from Source
```powershell
git clone https://github.com/ritesh8984/StudyTutorAI.git
cd StudyTutorAI

py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

.\.venv\Scripts\python.exe main.py
```

Optional CLI debug window:
```powershell
.\.venv\Scripts\python.exe main.py --cli
```

---

## Building the Windows `.exe` Locally

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\pyinstaller.exe --noconfirm StudyTutorAI.spec
```
The standalone distribution is output to `dist\StudyTutorAI\StudyTutorAI.exe`.

---

## Project Structure

```text
StudyTutorAI/
├── main.py                  # GUI & --cli entry point
├── StudyTutorAI.spec        # PyInstaller Windows build spec
├── requirements.txt         # Runtime dependencies (zero PyTorch/Ultralytics)
├── requirements-dev.txt     # Optional export & packaging tools
├── core/
│   ├── audio.py             # pygame.mixer custom alert engine
│   ├── camera.py            # Windows CAP_DSHOW/CAP_MSMF camera stream
│   ├── config.py            # JSON config loader & %APPDATA% frozen seeding
│   ├── detectors.py         # MediaPipe FaceLandmarker + ONNX YOLO11s worker
│   ├── monitor_service.py   # Thread-safe background monitoring service
│   └── state_engine.py      # Monotonic debounce timers & priority engine
├── ui/
│   ├── app.py               # CustomTkinter dark-mode desktop window
│   └── tray.py              # pystray Windows system tray
├── assets/
│   ├── icon.ico             # Multi-resolution Windows app icon
│   ├── models/              # Local AI weights (face_landmarker.task, yolo11s.onnx)
│   └── sounds/              # Built-in default_alert.wav fallback tone
├── scripts/
│   ├── Install_StudyTutorAI.bat # Windows %LOCALAPPDATA% & shortcut installer
│   └── export_yolo_onnx.py      # One-time YOLO11s PyTorch -> ONNX exporter
└── docs/                    # Architecture, PRD, TRD, rules, and progress log
```

---

## License

This project is licensed under the **MIT License** — see [LICENSE](LICENSE) for details.

