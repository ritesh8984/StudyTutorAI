"""Application entry point for StudyTutorAI desktop UI and optional CLI runner."""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from typing import Optional, Sequence

import cv2
import numpy as np

from core.audio import AudioManager
from core.camera import CameraStream
from core.config import load_config
from core.detectors import FaceEyeDetector, ObjectDetector
from core.state_engine import MonitorSnapshot, StateEngine

WINDOW_NAME = "StudyTutorAI - Phase 3"
DEFAULT_CONFIG_PATH = Path("config.json")
MAX_CONSECUTIVE_READ_FAILURES = 30

# BGR color palette for OpenCV overlay
COLOR_GREEN = (0, 255, 0)
COLOR_AMBER = (0, 191, 255)
COLOR_RED = (0, 0, 255)
COLOR_BLUE = (255, 144, 30)
COLOR_EYE_DOT = (180, 255, 180)
COLOR_TEXT = (240, 240, 240)
COLOR_SUBTEXT = (200, 200, 200)

STATE_BADGE_MAP: dict[str, tuple[str, tuple[int, int, int]]] = {
    "STUDYING": ("STUDYING", COLOR_GREEN),
    "PHONE": ("PHONE DETECTED", COLOR_AMBER),
    "SLEEP": ("DROWSY / SLEEP", COLOR_RED),
    "AWAY": ("AWAY", COLOR_BLUE),
    "PAUSED": ("PAUSED", COLOR_SUBTEXT),
    "IDLE": ("IDLE", COLOR_SUBTEXT),
}


def _draw_overlays(
    frame: np.ndarray,
    phone_boxes: list[tuple[int, int, int, int]],
    eye_landmarks: list[tuple[int, int]],
) -> None:
    """Draw amber phone bounding boxes and subtle eye landmark dots."""
    for x, y, w, h in phone_boxes:
        cv2.rectangle(frame, (x, y), (x + w, y + h), COLOR_AMBER, 2)
        label_y = max(18, y - 6)
        cv2.putText(
            frame,
            "PHONE",
            (x, label_y),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.52,
            COLOR_AMBER,
            2,
            cv2.LINE_AA,
        )

    for px, py in eye_landmarks:
        cv2.circle(frame, (px, py), 2, COLOR_EYE_DOT, -1, cv2.LINE_AA)


def _draw_hud(
    frame: np.ndarray,
    snapshot: MonitorSnapshot,
    engine: StateEngine,
    fps: float,
) -> None:
    """Render the top-left Phase 2 state badge, FPS/EAR, timer progress, and quit hint."""
    frame_h, frame_w = frame.shape[:2]
    x1, y1 = 10, 10
    x2 = min(frame_w - 10, 560)
    y2 = min(frame_h - 10, 134)

    if x2 > x1 and y2 > y1:
        roi = frame[y1:y2, x1:x2]
        backdrop = np.zeros_like(roi)
        cv2.addWeighted(backdrop, 0.60, roi, 0.40, 0.0, dst=roi)

    badge_text, badge_color = STATE_BADGE_MAP.get(
        snapshot.state, (snapshot.state, COLOR_TEXT)
    )
    blink_text = f"{snapshot.blink:.2f}" if snapshot.blink is not None else "--"
    ear_text = f"{snapshot.ear:.2f}" if snapshot.ear is not None else "--"
    timers_text = (
        f"Phone: {snapshot.phone_timer:.1f}/{engine.phone_delay_sec:.1f}s  "
        f"Sleep: {snapshot.sleep_timer:.1f}/{engine.sleep_delay_sec:.1f}s  "
        f"Away: {snapshot.away_timer:.1f}/{engine.absence_delay_sec:.1f}s"
    )

    cv2.putText(
        frame,
        badge_text,
        (20, 38),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.74,
        badge_color,
        2,
        cv2.LINE_AA,
    )
    cv2.putText(
        frame,
        f"FPS: {fps:.1f}  |  Blink: {blink_text} (thr {engine.blink_threshold:.2f})  |  EAR: {ear_text}",
        (20, 68),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.52,
        COLOR_TEXT,
        1,
        cv2.LINE_AA,
    )
    cv2.putText(
        frame,
        timers_text,
        (20, 96),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.50,
        COLOR_TEXT,
        1,
        cv2.LINE_AA,
    )
    cv2.putText(
        frame,
        "Keys: 1=Phone 2=Sleep 3=Away | Q=Quit",
        (20, 122),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.48,
        COLOR_SUBTEXT,
        1,
        cv2.LINE_AA,
    )


def _should_exit(window_name: str, key: int) -> bool:
    """Return True when Q/Esc is pressed or the preview window is closed."""
    if key in (ord("q"), ord("Q"), 27):
        return True
    try:
        return cv2.getWindowProperty(window_name, cv2.WND_PROP_VISIBLE) < 1
    except cv2.error:
        return True


def _handle_hotkey(key: int, audio: AudioManager) -> None:
    """Trigger manual slot test playback on keys 1, 2, and 3."""
    hotkey_map = {
        ord("1"): "phone",
        ord("2"): "sleep",
        ord("3"): "absence",
    }
    slot = hotkey_map.get(key)
    if slot is not None:
        audio.test_sound(slot)
        print(f"[TEST SOUND] {slot}", flush=True)


def run_phase3_monitor(config_path: Path = DEFAULT_CONFIG_PATH) -> int:
    """Run the Phase 3 webcam loop with AI detectors, StateEngine, and AudioManager."""
    config = load_config(Path(config_path))

    camera_index = int(config.get("camera_index", 0))
    frame_width = int(config.get("frame_width", 640))
    frame_height = int(config.get("frame_height", 480))
    raw_fps = float(config.get("target_fps", 15))
    target_fps = raw_fps if raw_fps > 0 else 15.0
    frame_interval = 1.0 / target_fps

    camera = CameraStream(
        camera_index=camera_index,
        width=frame_width,
        height=frame_height,
    )
    face_detector: Optional[FaceEyeDetector] = None
    object_detector: Optional[ObjectDetector] = None
    audio: Optional[AudioManager] = None

    try:
        cv2.setNumThreads(2)

        # Load audio and warm up AI models before opening Windows camera capture
        # so torch/YOLOv8n initialization cannot stall camera frame buffers.
        audio = AudioManager.from_config(config)
        warmup_frame = np.zeros((240, 320, 3), dtype=np.uint8)
        face_detector = FaceEyeDetector()
        face_detector.warmup(warmup_frame)
        object_detector = ObjectDetector.from_config(config)
        object_detector.warmup(warmup_frame)
        engine = StateEngine.from_config(config)

        camera.start()

        prev_tick = time.monotonic()
        smoothed_fps = 0.0
        consecutive_failures = 0
        diag_frames_logged = 0
        prev_state: Optional[str] = None

        while True:
            loop_start = time.monotonic()

            t_read = time.perf_counter()
            ok, frame = camera.read()
            read_ms = (time.perf_counter() - t_read) * 1000.0
            if not ok or frame is None:
                consecutive_failures += 1
                if consecutive_failures >= MAX_CONSECUTIVE_READ_FAILURES:
                    print(
                        "Error: Lost webcam feed after repeated read failures.",
                        file=sys.stderr,
                    )
                    return 1
                time.sleep(0.01)
                continue

            consecutive_failures = 0
            t_yolo = time.perf_counter()
            obj_res = object_detector.detect(frame)
            yolo_ms = (time.perf_counter() - t_yolo) * 1000.0

            t_face = time.perf_counter()
            face_res = face_detector.detect(frame, person_boxes=obj_res.person_boxes)
            face_ms = (time.perf_counter() - t_face) * 1000.0

            if diag_frames_logged < 3:
                diag_frames_logged += 1
                frame_mean = float(frame.mean())
                print(
                    f"[DIAG {diag_frames_logged}/3] backend={camera.backend_name} "
                    f"frame_mean={frame_mean:.1f} read_ms={read_ms:.1f} "
                    f"face_ms={face_ms:.1f} yolo_ms={yolo_ms:.1f}",
                    flush=True,
                )

            snapshot = engine.update(
                face_detected=face_res.face_detected,
                person_detected=obj_res.person_detected,
                phone_detected=obj_res.phone_detected,
                avg_ear=face_res.avg_ear,
                avg_blink=face_res.avg_blink,
            )

            if snapshot.should_play_alert is not None:
                print(
                    f"[ALERT TRIGGERED] {snapshot.should_play_alert}",
                    flush=True,
                )
                audio.play_alert(snapshot.should_play_alert)
            elif (
                snapshot.state == "STUDYING"
                and prev_state in ("PHONE", "SLEEP", "AWAY")
                and audio.is_playing
            ):
                audio.stop()

            prev_state = snapshot.state

            _draw_overlays(frame, obj_res.phone_boxes, face_res.eye_landmarks)
            _draw_hud(frame, snapshot, engine, smoothed_fps)

            cv2.imshow(WINDOW_NAME, frame)
            key = cv2.waitKey(1) & 0xFF
            if _should_exit(WINDOW_NAME, key):
                break
            _handle_hotkey(key, audio)

            elapsed = time.monotonic() - loop_start
            remaining = frame_interval - elapsed
            if remaining > 0:
                time.sleep(remaining)

            now = time.monotonic()
            dt = now - prev_tick
            prev_tick = now
            if dt > 0:
                inst_fps = 1.0 / dt
                smoothed_fps = (
                    inst_fps
                    if smoothed_fps == 0.0
                    else (0.85 * smoothed_fps + 0.15 * inst_fps)
                )

        return 0
    except RuntimeError as exc:
        print(f"Startup error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 0
    finally:
        camera.release()
        if object_detector is not None:
            object_detector.close()
        if face_detector is not None:
            face_detector.close()
        if audio is not None:
            audio.close()
        cv2.destroyAllWindows()


def _build_arg_parser() -> argparse.ArgumentParser:
    """Create the command-line parser for GUI and optional --cli modes."""
    parser = argparse.ArgumentParser(description="StudyTutorAI focus monitor")
    parser.add_argument(
        "--cli",
        action="store_true",
        help="Run the Phase 3 OpenCV debug window instead of the desktop UI.",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> None:
    """Launch the CustomTkinter desktop app by default, or --cli debug runner."""
    args = _build_arg_parser().parse_args(argv)
    if args.cli:
        exit_code = run_phase3_monitor(DEFAULT_CONFIG_PATH)
    else:
        from ui.app import run_app

        exit_code = run_app(DEFAULT_CONFIG_PATH)
    if exit_code != 0:
        raise SystemExit(exit_code)


if __name__ == "__main__":
    main()
