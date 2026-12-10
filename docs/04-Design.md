# UI & UX Design Specification — StudyTutorAI

## 1. Design Philosophy

StudyTutorAI sits beside the user for hours at a time, so its interface must be **calm, minimal, and distraction-free**. A dark-mode layout reduces eye strain during late-night study sessions, while a single high-contrast status banner communicates the current state at a glance.

## 2. Color System (Dark Mode Default)

| Role | Hex Color | Usage |
| :--- | :--- | :--- |
| Window Background | `#121417` | Main application frame |
| Card / Panel Surface | `#1C1F26` | Grouped settings and preview cards |
| Primary Text | `#F1F3F5` | Headings, labels, active controls |
| Secondary Text | `#9AA0A6` | Helper hints, slider values, file paths |
| Status: Studying | `#2ECC71` | Green badge when focused |
| Status: Paused / Idle | `#6C757D` | Neutral gray badge |
| Status: Phone Alert | `#F39C12` | Amber/orange warning badge |
| Status: Sleep Alert | `#E74C3C` | Red alert badge |
| Status: Away Alert | `#3B82F6` | Blue away badge |

## 3. Main Window Layout (Two-Column Compact Desktop Window)

- **Default Window Size:** `900 x 600` pixels (resizable, minimum `780 x 520`).
- **Top Header Bar:**
  - App title (`StudyTutorAI`) on the left.
  - Large pill-shaped live **Status Badge** (`IDLE`, `STUDYING`, `PAUSED`, `PHONE DETECTED`, `DROWSY`, `AWAY`) in the center.
  - Active **Session Timer** (`00:42:15`) on the right.
- **Left Panel — Live Monitor & Controls (55% width):**
  - **Camera Preview Box:** 16:9 / 4:3 rounded container showing mirrored feed with optional AI overlays (face box, EAR score, phone box).
  - **Preview Toggle Switch:** `Show Camera Preview` (ON/OFF). Turning it OFF hides the video feed and shows a clean "Monitoring Active (Preview Hidden)" card to prevent self-distraction.
  - **Primary Action Row:**
    - `Start Monitoring` (primary accent button)
    - `Pause / Resume` (secondary button, also bound to `Space` when focused)
    - `Stop` (muted destructive button)
    - `Minimize to Tray` (compact icon/text button)
- **Right Panel — Alerts & Sensitivity Settings (45% width):**
  - **Custom Alert Sounds Card:** Three identical rows—**Phone Detected**, **Sleeping / Eyes Closed**, and **Left Seat / Away**. Each row includes:
    - Filename label (truncated cleanly, showing `Default Tone` if unset)
    - `Choose File` button (opens Windows file dialog filtered to `.mp3`, `.wav`, `.ogg`)
    - `Test` button (plays a preview immediately)
  - **Master Volume Slider:** `0%` to `100%` with live numeric percentage.
  - **Timing & Sensitivity Card:**
    - `Phone Trigger Delay` slider (`1.0s` – `10.0s`, default `2.5s`)
    - `Sleep Trigger Delay` slider (`1.5s` – `10.0s`, default `3.5s`)
    - `Away Trigger Delay` slider (`3.0s` – `30.0s`, default `8.0s`)
    - `Alert Repeat Cooldown` slider (`2.0s` – `20.0s`, default `5.0s`)

## 4. Audio UX Behavior

- **Non-Overlapping Playback:** If an alert sound is already playing, the engine waits until it finishes plus the configured cooldown before replaying.
- **Immediate Recovery:** As soon as the user puts down the phone, opens their eyes, or sits back down, active alert playback stops gracefully and the status returns to `STUDYING`.

## 5. System Tray Menu

Right-clicking the Windows system tray icon provides:
- `Open StudyTutorAI`
- `Pause / Resume Monitoring`
- `Quit`
