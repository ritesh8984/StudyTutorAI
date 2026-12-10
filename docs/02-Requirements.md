# Requirements Specification — StudyTutorAI

## 1. Functional Requirements

### FR-1: Webcam Acquisition & Session Control
- **FR-1.1:** The app shall access the default Windows webcam (configurable via camera index in `config.json`) when the user clicks **Start**.
- **FR-1.2:** The app shall support **Pause** (temporarily suspends all alerts and timers for water/restroom breaks) and **Stop** (releases the webcam hardware cleanly).
- **FR-1.3:** The app shall display a clear error message if the webcam is disconnected or locked by another application.

### FR-2: Normal Study State
- **FR-2.1:** While a person is seated in front of the laptop, eyes are open (including normal blinks), and no phone is detected, the state shall remain `STUDYING` and no sound shall play.

### FR-3: Phone Detection
- **FR-3.1:** The app shall detect mobile phones (`cell phone` class) held or used within the webcam frame.
- **FR-3.2:** A Phone Alert shall trigger only when a phone is continuously detected for at least `phone_delay_sec` (default: `2.5` seconds).
- **FR-3.3:** When triggered, the app shall play the user's configured custom Phone Alert sound.

### FR-4: Sleep / Drowsiness Detection
- **FR-4.1:** The app shall track eyelid closure using facial landmarks and Eye Aspect Ratio (EAR).
- **FR-4.2:** A Sleep Alert shall trigger only when EAR remains below the closed-eye threshold for at least `sleep_delay_sec` (default: `3.5` seconds), ignoring normal blinks (< 0.5 seconds).
- **FR-4.3:** When triggered, the app shall play the user's configured custom Sleep Alert sound.

### FR-5: Absence / Left Seat Detection
- **FR-5.1:** The app shall detect when the user leaves the desk using combined face detection and person-body detection (so tilting the head down to read a physical notebook does not trigger a false absence alert).
- **FR-5.2:** An Absence Alert shall trigger only when neither a face nor a person is detected for at least `absence_delay_sec` (default: `8.0` seconds).
- **FR-5.3:** When triggered, the app shall play the user's configured custom Absence Alert sound.

### FR-6: Custom Audio & Configuration Persistence
- **FR-6.1:** The user shall be able to browse and select any local `.mp3`, `.wav`, or `.ogg` file independently for each of the three alert slots.
- **FR-6.2:** The app shall provide a **Test** button for each sound slot and a master volume slider (`0%` to `100%`).
- **FR-6.3:** A repeat cooldown (`alert_cooldown_sec`, default: `5.0` seconds) shall prevent overlapping audio playback while a distraction continues.
- **FR-6.4:** If a user-selected sound file is missing or not yet assigned, the app shall fall back cleanly to a built-in default alert tone without crashing.
- **FR-6.5:** All sound file paths, volume, and timer thresholds shall persist automatically in `config.json`.

### FR-7: Windows Desktop Interface
- **FR-7.1:** The app shall provide a live status indicator (`IDLE`, `STUDYING`, `PAUSED`, `PHONE DETECTED`, `DROWSY`, `AWAY`).
- **FR-7.2:** The user shall be able to toggle the live webcam preview on or off to avoid self-distraction.
- **FR-7.3:** The app shall support minimizing to the Windows system tray while continuing to monitor in the background.

## 2. Non-Functional Requirements

| Category | Requirement |
| :--- | :--- |
| **Privacy** | 100% offline processing. Zero video frames, images, or telemetry saved to disk or transmitted over the network. |
| **Performance** | Capture throttled to 15 FPS at 640x480; YOLO inference skipped across frame intervals (every 3–5 frames) to keep CPU usage low. |
| **Startup Latency** | Webcam initialization uses Windows DirectShow (`CAP_DSHOW`) to open in under 2 seconds. |
| **Reliability** | Camera hardware is always released cleanly on Stop, window close, or unexpected exception. |
| **Usability** | Dark-mode modern Windows UI; no command-line interaction required after packaging into `.exe`. |
| **Platform** | Windows 10 and Windows 11 (64-bit), Python 3.10+. |
