# System Architecture — StudyTutorAI

## 1. Architectural Style

StudyTutorAI uses a **modular, local event-driven pipeline** written in Python. Video capture and AI inference run on a background worker thread so the Windows GUI thread remains responsive at all times.

## 2. High-Level Data Flow

1. **Webcam Input (`core/camera.py`):** Captures mirrored 640x480 frames at 15 FPS using OpenCV (`cv2.CAP_DSHOW`).
2. **AI Vision Layer (`core/vision.py`):**
   - Runs **MediaPipe Face Landmarker** on every frame to extract face presence and eye landmarks (EAR).
   - Runs **Ultralytics YOLOv8n** every 3–5 frames to detect `cell phone` (COCO class 67) and `person` (COCO class 0).
3. **State & Debounce Engine (`core/state_engine.py`):** Tracks continuous duration timers for each distraction, resolves priority, and emits discrete alert events while respecting cooldowns.
4. **Audio Alert Manager (`core/audio.py`):** Plays the assigned `.mp3`/`.wav`/`.ogg` sound via `pygame.mixer` on non-blocking channels.
5. **Config Manager (`core/config.py`):** Loads and saves `config.json` safely with defaults and schema validation.
6. **Windows UI & System Tray (`ui/app.py`, `ui/tray.py`):** Renders the `CustomTkinter` desktop window, live status badge, optional preview canvas, sound pickers, and system tray menu.

## 3. Project Directory Structure

```text
StudyTutorAI/
├── main.py                     # Application entry point
├── config.json                 # Persisted user settings & sound paths
├── requirements.txt            # Locked Python dependencies
├── docs/                       # Spec-driven engineering documents
│   ├── 01-PRD.md
│   ├── 02-Requirements.md
│   ├── 03-Architecture.md
│   ├── 04-Design.md
│   ├── 05-Phases.md
│   ├── 06-Rules.md
│   ├── Memory.md
│   └── TRD.md
├── core/
│   ├── __init__.py
│   ├── config.py               # JSON config load/save + defaults
│   ├── camera.py               # OpenCV CAP_DSHOW webcam stream
│   ├── presence.py             # Phase 1 face presence wrapper
│   ├── detectors.py            # Phase 2 MediaPipe EAR + YOLOv8n detectors
│   ├── state_engine.py         # Phase 2 debounce timers & state machine
│   └── audio.py                # Phase 3 pygame.mixer custom sound engine
├── ui/
│   ├── __init__.py
│   ├── app.py                  # Phase 4 CustomTkinter main window
│   └── tray.py                 # Phase 4 pystray Windows system tray
└── assets/
    ├── models/                 # Local AI model weights (MediaPipe / yolov8n.pt)
    └── sounds/                 # Default fallback tones + user sound folder
```

## 4. State Machine & Alert Priority

When multiple conditions occur simultaneously, the state engine resolves them in strict priority order:

1. **PAUSED / IDLE** — Monitoring inactive; all timers reset to `0.0`.
2. **AWAY (Absence)** — Neither face nor person detected continuously for `>= absence_delay_sec`.
3. **PHONE** — `cell phone` detected continuously for `>= phone_delay_sec`.
4. **SLEEP (Drowsy)** — Eye Aspect Ratio (EAR) `< ear_threshold` continuously for `>= sleep_delay_sec`.
5. **STUDYING** — Default quiet state; all timers reset when the user returns to normal posture.

## 5. Threading Model

- **Main Thread:** Runs `CustomTkinter` event loop (`app.mainloop()`). Never runs OpenCV or AI inference directly.
- **Vision Worker Thread:** Reads frames, runs MediaPipe/YOLO, updates `StateEngine`, triggers `AudioManager`, and posts lightweight status + optional preview frames to the UI via a thread-safe queue or `app.after()`.
- **System Tray Thread:** Runs `pystray.Icon` in a detached daemon thread for Show/Pause/Quit controls.

## 6. Technology Stack

| Layer | Library / Tool | Purpose |
| :--- | :--- | :--- |
| Language | Python 3.10+ | Fast prototyping & rich AI ecosystem |
| Camera | `opencv-python` | Fast Windows webcam capture (`CAP_DSHOW`) |
| Face & Eye AI | `mediapipe` | Real-time CPU facial landmarks & EAR |
| Object AI | `ultralytics` (`yolov8n.pt`) | Phone (`67`) & person (`0`) detection |
| Audio | `pygame` (`pygame.mixer`) | Non-blocking `.mp3`/`.wav`/`.ogg` playback |
| Desktop UI | `customtkinter`, `Pillow` | Modern dark-mode Windows GUI |
| System Tray | `pystray` | Background Windows tray icon & menu |
| Packaging | `pyinstaller` | Standalone Windows `.exe` distribution |
