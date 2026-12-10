# Project Coding Rules & Antigravity Guardrails — StudyTutorAI

These rules govern all code written in this repository. Every Antigravity prompt and code change must strictly follow them.

## 1. Strict Phase Discipline
- Only implement features belonging to the **active phase** defined in `05-Phases.md`.
- Do not prematurely add UI, audio, or packaging code during Phases 1–2.
- Update `Memory.md` after every completed phase or bug fix.

## 2. Privacy & Offline-Only Mandate
- Never save webcam frames, screenshots, or video clips to disk.
- Never add cloud APIs, telemetry, analytics, or external network calls (except initial one-time download of local open-source model weights if missing).

## 3. Windows Hardware & Stability Rules
- Always initialize OpenCV webcams with `cv2.CAP_DSHOW` on Windows, with an automatic fallback to the default backend if DirectShow fails.
- Always wrap webcam loops in `try...finally` so `cap.release()` is guaranteed on exit, Stop, or crash.
- Never run OpenCV, MediaPipe, or YOLO inference on the `CustomTkinter` main UI thread.

## 4. Dependency & API Compatibility
- Always install dependencies inside the project virtual environment (`.venv`), never globally.
- Verify the installed `mediapipe` version before writing imports; support the modern `mediapipe.tasks.vision` API cleanly without relying on removed legacy paths.
- Use `pathlib.Path` for all file paths so relative paths work both in development and inside a PyInstaller `.exe` bundle (`sys._MEIPASS` helper).

## 5. Clean Modular Code Standards
- Keep business logic strictly inside `core/` and presentation strictly inside `ui/`.
- Use clear type hints and concise docstrings on every public class and method.
- Handle missing/corrupt `config.json` or missing custom sound files gracefully by falling back to safe defaults instead of crashing.
- Never hardcode absolute user paths (e.g., `C:\Users\...`) in source code.

## 6. Verification Before Handoff
- After editing code, always run a quick import/syntax check in `.venv`.
- Report the exact terminal command to run and verify the milestone.
