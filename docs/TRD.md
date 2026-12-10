# Technical Requirements Document (TRD) — StudyTutorAI

## 1. Runtime & Environment Specifications

- **OS:** Windows 10 / Windows 11 (64-bit)
- **Python Version:** Python 3.10 or 3.11 (recommended for best `mediapipe` and `torch`/`ultralytics` wheel compatibility on Windows)
- **Virtual Environment:** `.venv/` inside project root
- **Target Hardware:** Standard laptop CPU (no dedicated GPU required); 720p/480p built-in or USB webcam.

## 2. Camera Pipeline Specification (`core/camera.py`)

- **Backend:** `cv2.VideoCapture(camera_index, cv2.CAP_DSHOW)` with fallback to `cv2.VideoCapture(camera_index)`.
- **Capture Resolution:** `640 x 480` pixels.
- **Target Frame Rate:** `15 FPS` (sleep remainder of `1 / 15` sec per loop iteration to cap CPU load).
- **Orientation:** Horizontal flip (`cv2.flip(frame, 1)`) for natural mirror preview.

## 3. Computer Vision Specifications (`core/detectors.py`)

### 3.1 Sleep / Drowsiness Detection (MediaPipe Face Landmarker)
- **Model:** `face_landmarker.task` (stored locally in `assets/models/`).
- **Eye Landmark Indices (MediaPipe 468-point mesh):**
  - Left Eye: `[33, 160, 158, 133, 153, 144]`
  - Right Eye: `[362, 385, 387, 263, 373, 380]`
- **Eye Aspect Ratio (EAR) Formula:**
  $$\text{EAR} = \frac{\|p_2 - p_6\| + \|p_3 - p_5\|}{2 \cdot \|p_1 - p_4\|}$$
- **Combined EAR:** `avg_ear = (left_ear + right_ear) / 2.0`
- **Default Closed-Eye Threshold:** `ear_threshold = 0.21` (tunable in `config.json` for users with glasses or narrow eye geometry).
- **Trigger Condition:** `avg_ear < ear_threshold` continuously for `>= sleep_delay_sec` (default `3.5s`).

### 3.2 Phone & Person Detection (Ultralytics YOLOv8n)
- **Model:** `yolov8n.pt` (~6 MB, stored locally in `assets/models/`).
- **Inference Stride:** Run YOLO once every `4` frames (~3.75 detections/sec at 15 FPS) and cache the latest bounding boxes across skipped frames to reduce CPU load by ~70%.
- **Target COCO Classes:**
  - `67` (`cell phone`): confidence threshold `>= 0.45`.
  - `0` (`person`): confidence threshold `>= 0.50`.
- **Phone Trigger Condition:** `cell phone` detected continuously for `>= phone_delay_sec` (default `2.5s`), allowing a 1-frame flicker grace buffer (`0.5s` decay) so minor occlusion does not prematurely reset the timer.

### 3.3 Absence / Left Seat Detection (Hybrid Logic)
- **Condition:** `is_present = face_detected OR person_detected`.
- **Rationale:** If the user looks down at a physical book/notebook, `face_detected` may temporarily become `False`, while `person_detected` remains `True`, preventing false away alerts.
- **Trigger Condition:** `is_present == False` continuously for `>= absence_delay_sec` (default `8.0s`).

## 4. State Engine & Debounce Specification (`core/state_engine.py`)

- Uses monotonic wall-clock time (`time.monotonic()`) rather than frame counts so delays stay accurate even if FPS fluctuates.
- **Alert Emission Contract:** Returns a structured `MonitorSnapshot` dataclass containing:
  - `state`: `"IDLE" | "PAUSED" | "STUDYING" | "PHONE" | "SLEEP" | "AWAY"`
  - `ear`: `float | None`
  - `phone_timer`: `float`
  - `sleep_timer`: `float`
  - `away_timer`: `float`
  - `should_play_alert`: `"phone" | "sleep" | "absence" | None`
- **Cooldown Rule:** After emitting an alert for a state, suppress re-emission for `alert_cooldown_sec` (default `5.0s`). Reset immediately when state returns to `"STUDYING"`.

## 5. Audio & Configuration Schema

### 5.1 `config.json` Schema
```json
{
  "camera_index": 0,
  "frame_width": 640,
  "frame_height": 480,
  "target_fps": 15,
  "yolo_frame_stride": 4,
  "ear_threshold": 0.21,
  "phone_confidence": 0.45,
  "person_confidence": 0.50,
  "timers": {
    "phone_delay_sec": 2.5,
    "sleep_delay_sec": 3.5,
    "absence_delay_sec": 8.0,
    "alert_cooldown_sec": 5.0
  },
  "sounds": {
    "phone": "",
    "sleep": "",
    "absence": ""
  },
  "volume": 0.8,
  "show_preview": true
}
```

### 5.2 Audio Playback (`core/audio.py`)
- Initialize `pygame.mixer.init()` once on startup with graceful error logging if no audio output device is connected.
- Supported formats: `.mp3`, `.wav`, `.ogg`.
- `play_alert(alert_type)` checks if `pygame.mixer.music.get_busy()` is `False` before playing, applies `volume`, and falls back to `assets/sounds/default_alert.wav` if the configured file path is empty or missing.

## 6. Packaging Specification (Phase 5)

- **Tool:** `PyInstaller` (`--noconsole --onedir` recommended first for fast startup, optional `--onefile`).
- **Resource Path Helper:**
  ```python
  def resource_path(relative_path: str) -> Path:
      base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
      return base / relative_path
  ```
- **Bundled Data:** `assets/models/`, `assets/sounds/`, and default `config.json` template (user `config.json` written to executable directory or `%APPDATA%/StudyTutorAI` so settings remain writable).
