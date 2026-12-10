# Project Memory & Progress Log — StudyTutorAI

## Project Snapshot
- **Name:** StudyTutorAI
- **Platform:** Windows 10/11 Desktop Application (Python 3.10+)
- **IDE / Agent:** Antigravity
- **Goal:** Offline webcam-based study tutor & focus monitor that stays silent during normal study and plays user-selected custom sounds on Phone Usage, Sleeping (closed eyes), or Left Seat (absence).

## Current Phase
- **Active Phase:** Complete (`v1.0.1` Native Windows App Released).
- **Last Updated:** 2026-12-10

## Non-Negotiable Performance Rule
- **NEVER override or auto-reduce the user's chosen `target_fps` behind their back.** Camera capture and MediaPipe Face Landmarker run at the exact `target_fps` configured by the user (`5–30 FPS`, default `15 FPS`)—including when the camera preview is hidden or minimized to the system tray.

## Key Architecture Decisions Locked In
1. **100% Local AI:** No cloud APIs; all vision runs locally on CPU.
2. **Dual Vision Models:**
   - **MediaPipe Face Landmarker:** `eyeBlinkLeft` / `eyeBlinkRight` blendshapes (`blink_threshold = 0.45`, `0.30` detection/presence/tracking confidences, `0.85s` sleep flicker grace) OR Eye Aspect Ratio (`ear_threshold = 0.14`), smoothed with `0.5` EMA + person-ROI head-crop fallback (on miss or `face_box_width < 110px`).
   - **ONNX Runtime YOLO11s (`yolo11s.onnx`, async 480px):** Runs on a rate-limited (`0.35s` calm / `0.20s` active) single-slot daemon background worker thread (`imgsz=480`, `phone_confidence=0.25`, `person_confidence=0.45`, `intra_op_num_threads=2`) with zero runtime `torch`/`ultralytics` imports (`~233 MB` RSS).
3. **Customizable Target FPS (`5–30 FPS`, default `15`):** User-adjustable live slider updates `MonitorService` sleep cadence (`1.0 / target_fps`) and dynamic UI preview refresh (`max(33, int(1000 / target_fps))` ms) without restart, while monotonic timers in `StateEngine` keep debounce delays accurate at any FPS.
4. **Textbook Reading Safeguard:** Combining YOLO `person` detection with MediaPipe face detection prevents false "Left Seat" alarms when the user looks down at a physical book or notebook.
5. **Anti-False-Alarm Debounce Timers:**
   - Phone: `2.5s` default (`1.0s` flicker grace buffer)
   - Sleep: `3.5s` default (ignores 0.2s blinks)
   - Absence: `8.0s` default
   - Alert repeat cooldown: `5.0s` default
6. **Custom Audio:** `pygame.mixer` supporting `.mp3`, `.wav`, `.ogg` with 3 independent user-selected sound slots persisted in `config.json`.
7. **Desktop UI:** `CustomTkinter` dark mode + `pystray` Windows system tray + `PyInstaller` `.exe` packaging.

## Milestone Log
- `[x]` **Phase 0:** Created complete 8-file engineering documentation suite (`01-PRD.md` through `TRD.md`).
- `[x]` **Phase 1:** Workspace scaffold, `.venv`, Windows `CAP_DSHOW` webcam stream (15 FPS), basic face presence test. (Verified on physical webcam: ~14.6 FPS, clean face detection, clean exit on `Q`.)
- `[x]` **Phase 2:** MediaPipe EAR sleep detector + YOLOv8n phone/person detector + debounce state engine. (Verified on physical webcam: 14.6–15.0 FPS, live EAR ~0.16 open / ~0.11 closed -> calibrated `ear_threshold` to `0.14`.)
- `[x]` **Phase 3:** `pygame.mixer` audio alert manager + `config.json` persistence + Accuracy Upgrade (`yolo11s.pt` async 480px, `eyeBlink` blendshapes, `1.0s` phone grace). (Verified on physical webcam: ~14.7 FPS, accurate chest/bottom-edge phone detection, clean blendshape tracking, and audio alerts.)
- `[x]` **Phase 4:** `CustomTkinter` dark-mode UI + system tray + camera preview toggle + Windows 11/Linear UI polish (`1040x660`, DWM dark titlebar, tinted semantic pills, `AI Overlay` toggle, session alert pills). (Verified on Windows.)
- `[x]` **Phase 4.5 (Optimization & Accuracy):** Exported `yolo11s.pt` to `yolo11s.onnx` (`onnxruntime`, zero `torch`/`ultralytics` runtime imports, `~233 MB` RSS), thread capping (`cv2.setNumThreads(2)`), customizable Target FPS (`5–30`), person-ROI head-crop distance fallback, `0.45` blink threshold, and `0.85s` sleep flicker grace.
- `[x]` **Phase 5:** PyInstaller Windows `--onedir --noconsole` `.exe` build (`dist/StudyTutorAI/StudyTutorAI.exe`, `413.64 MB` unpacked; `dist/StudyTutorAI-v1.0.0-Windows.zip`, `179.02 MB`), `%APPDATA%/StudyTutorAI/config.json` seeding, `assets/icon.ico`, `.gitignore`, and `README.md`.
- `[x]` **v1.0.1 Native Windows App Upgrade:** Assigned `SetCurrentProcessExplicitAppUserModelID("RiteshKumarSahu.StudyTutorAI.1.0")`, added Windows named-mutex single-instance guard + localhost TCP wake restore, close-to-tray (`WM_DELETE_WINDOW` minimizes when active, exits when `IDLE`), rotating `%APPDATA%\StudyTutorAI\app.log` stream redirection in frozen builds, rebuilt `dist/StudyTutorAI-v1.0.1-Windows.zip` (`413.69 MB` unpacked; `179.07 MB` zipped) with `scripts/Install_StudyTutorAI.bat` (`%LOCALAPPDATA%\StudyTutorAI` + Desktop & Start Menu shortcuts), and verified locally.

## Known Watch-Outs / Notes for Upcoming Phases
- On Windows, use `cv2.CAP_DSHOW` to avoid slow 10-second webcam initialization.
- Verify MediaPipe version in `.venv` so `FaceLandmarker` / `FaceDetector` uses the supported API cleanly.
- Ensure PyInstaller build includes `assets/models/` and `assets/sounds/` via a resource path helper.
