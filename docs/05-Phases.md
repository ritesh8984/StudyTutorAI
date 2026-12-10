# Phased Implementation Roadmap — StudyTutorAI

Each phase produces a runnable, testable milestone. Do not advance to the next phase until all acceptance criteria for the current phase pass.

## Phase 0: Project Documentation (Current)
- **Objective:** Lock in product scope, requirements, architecture, design, coding rules, and technical specs before writing code.
- **Deliverables:** `01-PRD.md`, `02-Requirements.md`, `03-Architecture.md`, `04-Design.md`, `05-Phases.md`, `06-Rules.md`, `Memory.md`, `TRD.md`.
- **Exit Criteria:** All 8 docs saved in the workspace and reviewed.

## Phase 1: Workspace Setup & Webcam Foundation
- **Objective:** Build the clean folder scaffold, Python virtual environment (`.venv`), fast Windows webcam reader, and basic face-presence verification loop.
- **Deliverables:** `requirements.txt`, `config.json`, `core/camera.py`, `core/presence.py`, `main.py` (Phase 1 test runner).
- **Acceptance Criteria:**
  - Webcam opens in under 2 seconds via `CAP_DSHOW`.
  - Runs smoothly at ~15 FPS with low CPU usage.
  - Status switches cleanly between `STUDYING (Face Detected)` and `NO FACE DETECTED`.
  - Pressing `Q` releases the webcam cleanly without errors.

## Phase 2: AI Detectors & Anti-False-Alarm Timers
- **Objective:** Implement all three distraction detectors (Phone, Sleep/EAR, Absence) and the debounce state machine.
- **Deliverables:** `core/detectors.py`, `core/state_engine.py`, updated `main.py` debug overlay.
- **Acceptance Criteria:**
  - Normal blinking does not trigger Sleep.
  - Looking down at a physical book does not trigger Absence (thanks to YOLO `person` fallback).
  - Holding a phone for `>= 2.5s`, closing eyes for `>= 3.5s`, or leaving frame for `>= 8.0s` reliably prints and displays the corresponding alert state.

## Phase 3: Custom Audio Engine & Config Persistence
- **Objective:** Connect `pygame.mixer` so each of the three alert states plays its own manually selected custom sound file with cooldown protection.
- **Deliverables:** `core/config.py`, `core/audio.py`, fallback tone asset in `assets/sounds/`.
- **Acceptance Criteria:**
  - Plays `.mp3`, `.wav`, and `.ogg` files cleanly without blocking the camera loop.
  - Never overlaps sounds; respects `alert_cooldown_sec` and `volume`.
  - Missing or invalid audio file paths fall back gracefully without crashing.

## Phase 4: Modern Windows Desktop UI & System Tray
- **Objective:** Replace the OpenCV test window with a polished dark-mode `CustomTkinter` desktop app and Windows system tray integration.
- **Deliverables:** `ui/app.py`, `ui/tray.py`, final `main.py` entry point.
- **Acceptance Criteria:**
  - Start, Pause, Stop, and Minimize-to-Tray work smoothly with zero UI freezing.
  - User can browse and test all 3 custom sounds and adjust all delay sliders live.
  - All changes persist in `config.json` across restarts.
  - Toggling camera preview OFF hides the video while monitoring continues normally.

## Phase 5: Real-World Tuning & Standalone Windows `.exe`
- **Objective:** Stress-test under real study conditions (dim lighting, glasses, notebooks), optimize CPU usage, and package for one-click Windows launch.
- **Deliverables:** Tuned thresholds, PyInstaller `.spec` build script, standalone Windows distribution folder / `.exe`.
- **Acceptance Criteria:**
  - Runs cleanly on Windows without opening a terminal window.
  - All bundled model files and default sound assets load via PyInstaller-safe resource paths (`sys._MEIPASS`).
  - Sustained 30-minute study test runs with zero memory leaks or crashes.
