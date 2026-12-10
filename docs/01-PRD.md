# Product Requirements Document (PRD) — StudyTutorAI

## 1. Product Overview

**StudyTutorAI** is a 100% local, offline Windows desktop application that acts as a personal study tutor and focus monitor. When activated during a study session in front of a laptop, it continuously observes the user via the built-in or external webcam. While the user studies normally, the tool stays completely silent. When a distraction occurs—picking up a phone, falling asleep, or leaving the desk—it plays a user-selected custom alert sound to bring the user back on track.

## 2. Problem Statement

Self-study in front of a laptop is easily derailed by unconscious habits: picking up a smartphone, drifting off to sleep during late-night or long sessions, or walking away from the desk and losing track of time. Traditional Pomodoro timers cannot detect actual user behavior, and cloud-based webcam monitors raise privacy concerns and incur ongoing costs.

## 3. Target User

- **Primary User:** A student or self-learner studying on a Windows laptop/PC (reading digital notes, watching lectures, or studying physical books/notebooks in front of the laptop).
- **Environment:** Home desk or study room with standard indoor or dim desk-lamp lighting.

## 4. Product Goals

1. **Zero-Friction Focus Monitoring:** One-click Start, Pause (for planned breaks), and Stop controls.
2. **High Accuracy, Low False Alarms:** Distinguish real distractions from normal human behaviors (blinking, glancing down at a physical textbook, briefly reaching for water).
3. **Full Audio Personalization:** Allow the user to pick their own custom `.mp3`, `.wav`, or `.ogg` alert sound for each of the three distraction types.
4. **100% Privacy & Offline Execution:** All video frames are processed locally in RAM and never recorded, saved to disk, or uploaded anywhere.
5. **Lightweight Background Operation:** Keep CPU usage and fan noise low enough to run alongside browsers, PDFs, or video lectures.

## 5. Core Features (MVP)

| Feature | Behavior | User Control |
| :--- | :--- | :--- |
| **Silent Study Mode** | Monitors continuously without interrupting when the user is studying normally. | Start / Pause / Stop |
| **Phone Usage Detection** | Detects when a smartphone is picked up or used in frame and plays the Phone alert sound. | Custom sound file + delay slider |
| **Sleep / Drowsiness Detection** | Detects prolonged closed eyes and plays the Sleep alert sound. | Custom sound file + delay slider |
| **Left Seat / Absence Detection** | Detects when no person is in front of the camera and plays the Absence alert sound. | Custom sound file + delay slider |
| **Custom Audio Manager** | Independent sound slots for Phone, Sleep, and Absence with Test buttons and master volume. | File picker + volume slider |
| **Windows Tray & Preview Toggle** | Optional camera preview toggle and minimize-to-tray support so the user is not distracted by their own video. | Preview switch + tray icon |

## 6. Out of Scope (v1.0)

- Cloud accounts, user authentication, or remote servers.
- Video recording or saving webcam snapshots to disk.
- Mobile (Android/iOS) or macOS/Linux builds (Windows 10/11 only for v1.0).
- Screen-content tracking or website blocking (v1.0 focuses strictly on webcam-based physical focus cues).

## 7. Success Metrics

- Webcam opens in under 2 seconds on Windows 10/11.
- Normal blinking and looking down at a physical notebook produce zero false alerts.
- Picking up a phone, closing eyes past the sleep threshold, or leaving the chair reliably triggers the exact assigned custom sound.
- Average CPU usage remains under 25% on a standard modern laptop during active monitoring.
