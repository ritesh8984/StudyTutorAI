"""Thread-safe background monitoring controller for StudyTutorAI."""

from __future__ import annotations

import copy
import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Optional

import cv2
import numpy as np

from core.audio import AudioManager
from core.camera import CameraStream
from core.config import clamp_target_fps, load_config
from core.detectors import FaceEyeDetector, ObjectDetector
from core.state_engine import MonitorSnapshot, StateEngine

logger = logging.getLogger(__name__)

MAX_CONSECUTIVE_READ_FAILURES = 30
COLOR_AMBER = (0, 191, 255)
COLOR_EYE_DOT = (180, 255, 180)


@dataclass(frozen=True)
class ServiceStatus:
    """Thread-safe view of MonitorService state, snapshot, and live telemetry."""

    running: bool
    loading: bool
    paused: bool
    fps: float
    error: Optional[str]
    snapshot: MonitorSnapshot
    alert_counts: dict[str, int] = field(
        default_factory=lambda: {"phone": 0, "sleep": 0, "absence": 0}
    )


def _idle_snapshot() -> MonitorSnapshot:
    """Return a clean default IDLE snapshot."""
    return MonitorSnapshot(
        state="IDLE",
        ear=None,
        blink=None,
        phone_timer=0.0,
        sleep_timer=0.0,
        away_timer=0.0,
        should_play_alert=None,
    )


def _draw_preview_overlays(
    frame: np.ndarray,
    phone_boxes: list[tuple[int, int, int, int]],
    eye_landmarks: list[tuple[int, int]],
) -> None:
    """Draw subtle phone bounding boxes and eye landmark dots on a BGR preview frame."""
    for x, y, w, h in phone_boxes:
        cv2.rectangle(frame, (x, y), (x + w, y + h), COLOR_AMBER, 2)
        label_y = max(18, y - 6)
        cv2.putText(
            frame,
            "PHONE",
            (x, label_y),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.50,
            COLOR_AMBER,
            2,
            cv2.LINE_AA,
        )

    for px, py in eye_landmarks:
        cv2.circle(frame, (px, py), 2, COLOR_EYE_DOT, -1, cv2.LINE_AA)


class MonitorService:
    """Runs webcam capture, AI inference, state engine, and alerts off the UI thread."""

    def __init__(
        self,
        config: Optional[dict[str, Any]] = None,
        audio: Optional[AudioManager] = None,
    ) -> None:
        """Initialize configuration, audio manager, and thread-safe state slots."""
        self._lock = threading.Lock()
        self._config: dict[str, Any] = (
            copy.deepcopy(config) if config is not None else load_config()
        )
        self._owns_audio: bool = audio is None
        self.audio: AudioManager = (
            audio if audio is not None else AudioManager.from_config(self._config)
        )

        self._show_preview: bool = bool(self._config.get("show_preview", True))
        self._show_ai_overlay: bool = bool(self._config.get("show_ai_overlay", False))
        self._target_fps: int = clamp_target_fps(self._config.get("target_fps", 15))
        self._ui_visible: bool = True
        self._stop_event = threading.Event()
        self._worker: Optional[threading.Thread] = None

        self._running: bool = False
        self._loading: bool = False
        self._paused: bool = False
        self._latest_fps: float = 0.0
        self._last_error: Optional[str] = None
        self._latest_snapshot: MonitorSnapshot = _idle_snapshot()
        self._latest_preview_rgb: Optional[np.ndarray] = None
        self._alert_counts: dict[str, int] = {"phone": 0, "sleep": 0, "absence": 0}

        self._engine: Optional[StateEngine] = None
        self._object_detector: Optional[ObjectDetector] = None

    @property
    def is_running(self) -> bool:
        """Return True while the monitoring service thread is active."""
        with self._lock:
            return self._running

    @property
    def is_loading(self) -> bool:
        """Return True while AI models and camera are initializing."""
        with self._lock:
            return self._loading

    @property
    def is_paused(self) -> bool:
        """Return True when monitoring is currently paused."""
        with self._lock:
            return self._paused

    def get_status(self) -> ServiceStatus:
        """Return an atomic snapshot of service flags, FPS, error, and AI state."""
        with self._lock:
            return ServiceStatus(
                running=self._running,
                loading=self._loading,
                paused=self._paused,
                fps=self._latest_fps,
                error=self._last_error,
                snapshot=self._latest_snapshot,
                alert_counts=dict(self._alert_counts),
            )

    def get_latest_snapshot(self) -> MonitorSnapshot:
        """Return the most recent MonitorSnapshot produced by the worker thread."""
        with self._lock:
            return self._latest_snapshot

    def get_latest_preview_frame(self) -> Optional[np.ndarray]:
        """Return the newest RGB preview frame when preview & UI are visible, else None."""
        with self._lock:
            if not self._show_preview or not self._ui_visible:
                return None
            return self._latest_preview_rgb

    def set_ui_visible(self, visible: bool) -> None:
        """Inform MonitorService whether the window is visible or minimized to tray."""
        is_visible = bool(visible)
        with self._lock:
            self._ui_visible = is_visible
            if not is_visible:
                self._latest_preview_rgb = None

    def start(self) -> None:
        """Start background monitoring on a dedicated daemon worker thread."""
        with self._lock:
            if self._worker is not None and self._worker.is_alive():
                return
            self._stop_event.clear()
            self._running = True
            self._loading = True
            self._paused = False
            self._latest_fps = 0.0
            self._last_error = None
            self._latest_snapshot = _idle_snapshot()
            self._latest_preview_rgb = None
            self._alert_counts = {"phone": 0, "sleep": 0, "absence": 0}

            worker = threading.Thread(
                target=self._run_loop,
                daemon=True,
                name="MonitorServiceWorker",
            )
            self._worker = worker
        worker.start()

    def pause(self) -> None:
        """Pause monitoring and silence any active alert sound."""
        with self._lock:
            if not self._running or self._paused:
                return
            self._paused = True
            if self._engine is not None:
                self._engine.set_paused(True)
            if not self._loading:
                self._latest_snapshot = MonitorSnapshot(
                    state="PAUSED",
                    ear=None,
                    blink=None,
                    phone_timer=0.0,
                    sleep_timer=0.0,
                    away_timer=0.0,
                    should_play_alert=None,
                )
        self.audio.stop()

    def resume(self) -> None:
        """Resume monitoring from a paused state."""
        with self._lock:
            if not self._running or not self._paused:
                return
            self._paused = False
            if self._engine is not None:
                self._engine.set_paused(False)
            if self._object_detector is not None:
                self._object_detector.reset_cache()

    def stop(self, timeout: float = 5.0) -> None:
        """Stop the worker thread and wait cleanly for camera/model release."""
        self._stop_event.set()
        with self._lock:
            worker = self._worker
        if worker is not None and worker.is_alive():
            if threading.current_thread() is not worker:
                worker.join(timeout=timeout)
        with self._lock:
            self._worker = None
            self._running = False
            self._loading = False
            self._paused = False
            self._latest_fps = 0.0
            self._latest_preview_rgb = None
            self._latest_snapshot = _idle_snapshot()
            self._alert_counts = {"phone": 0, "sleep": 0, "absence": 0}
        self.audio.stop()

    def shutdown(self) -> None:
        """Stop monitoring and close AudioManager if owned by this service."""
        self.stop()
        if self._owns_audio:
            self.audio.close()

    def update_config(self, cfg: dict[str, Any]) -> None:
        """Apply live settings updates safely across StateEngine, Detectors, and Audio."""
        new_cfg = copy.deepcopy(cfg)
        clamped_fps = clamp_target_fps(new_cfg.get("target_fps", self._target_fps))
        new_cfg["target_fps"] = clamped_fps
        with self._lock:
            self._config = new_cfg
            self._target_fps = clamped_fps
            self._show_preview = bool(new_cfg.get("show_preview", True))
            self._show_ai_overlay = bool(new_cfg.get("show_ai_overlay", False))
            if not self._show_preview:
                self._latest_preview_rgb = None
            if self._engine is not None:
                self._engine.update_settings(new_cfg)
            if self._object_detector is not None:
                self._object_detector.update_thresholds(
                    phone_confidence=float(new_cfg.get("phone_confidence", 0.25)),
                    person_confidence=float(new_cfg.get("person_confidence", 0.45)),
                )

        try:
            self.audio.set_volume(float(new_cfg.get("volume", self.audio.volume)))
        except (TypeError, ValueError):
            pass

        sounds = new_cfg.get("sounds", {})
        if isinstance(sounds, dict):
            for slot in ("phone", "sleep", "absence"):
                if slot in sounds:
                    self.audio.update_sound_path(slot, str(sounds.get(slot, "") or ""))

    def _run_loop(self) -> None:
        """Worker thread entry point: warm up AI models, open camera, and loop at target FPS."""
        with self._lock:
            cfg = copy.deepcopy(self._config)

        camera_index = int(cfg.get("camera_index", 0))
        frame_width = int(cfg.get("frame_width", 640))
        frame_height = int(cfg.get("frame_height", 480))
        initial_fps = clamp_target_fps(cfg.get("target_fps", 15))
        camera = CameraStream(
            camera_index=camera_index,
            width=frame_width,
            height=frame_height,
            target_fps=initial_fps,
        )

        face_detector: Optional[FaceEyeDetector] = None
        object_detector: Optional[ObjectDetector] = None

        try:
            cv2.setNumThreads(2)

            # Load and warm up AI models before opening Windows camera capture.
            warmup_frame = np.zeros((240, 320, 3), dtype=np.uint8)
            face_detector = FaceEyeDetector()
            if self._stop_event.is_set():
                return
            face_detector.warmup(warmup_frame)

            object_detector = ObjectDetector.from_config(cfg)
            if self._stop_event.is_set():
                return
            object_detector.warmup(warmup_frame)

            engine = StateEngine.from_config(cfg)
            with self._lock:
                engine.update_settings(self._config)
                engine.set_paused(self._paused)
                self._engine = engine
                self._object_detector = object_detector

            if self._stop_event.is_set():
                return
            camera.start()

            with self._lock:
                self._loading = False

            prev_tick = time.monotonic()
            smoothed_fps = 0.0
            consecutive_failures = 0
            prev_state: Optional[str] = None

            while not self._stop_event.is_set():
                loop_start = time.monotonic()

                with self._lock:
                    paused = self._paused
                    show_preview = self._show_preview
                    show_ai_overlay = self._show_ai_overlay
                    ui_visible = self._ui_visible
                    target_fps = self._target_fps
                frame_interval = 1.0 / float(target_fps)

                if paused:
                    snapshot = engine.update(
                        face_detected=False,
                        person_detected=False,
                        phone_detected=False,
                        avg_ear=None,
                        avg_blink=None,
                    )
                    if prev_state in ("PHONE", "SLEEP", "AWAY") and self.audio.is_playing:
                        self.audio.stop()
                    prev_state = snapshot.state
                    smoothed_fps = 0.0
                    with self._lock:
                        self._latest_snapshot = snapshot
                        self._latest_fps = 0.0
                        self._latest_preview_rgb = None
                    self._stop_event.wait(timeout=0.15)
                    prev_tick = time.monotonic()
                    continue

                ok, frame = camera.read()
                if not ok or frame is None:
                    consecutive_failures += 1
                    if consecutive_failures >= MAX_CONSECUTIVE_READ_FAILURES:
                        with self._lock:
                            self._last_error = (
                                "Lost webcam feed after repeated read failures."
                            )
                        return
                    time.sleep(0.01)
                    continue

                consecutive_failures = 0
                obj_res = object_detector.detect(frame)
                face_res = face_detector.detect(frame, person_boxes=obj_res.person_boxes)
                snapshot = engine.update(
                    face_detected=face_res.face_detected,
                    person_detected=obj_res.person_detected,
                    phone_detected=obj_res.phone_detected,
                    avg_ear=face_res.avg_ear,
                    avg_blink=face_res.avg_blink,
                )

                object_detector.set_high_frequency(
                    snapshot.phone_timer > 0.0
                    or snapshot.away_timer > 0.0
                    or snapshot.state in ("PHONE", "AWAY")
                )

                if snapshot.should_play_alert is not None:
                    with self._lock:
                        slot = snapshot.should_play_alert
                        self._alert_counts[slot] = self._alert_counts.get(slot, 0) + 1
                    self.audio.play_alert(snapshot.should_play_alert)
                elif (
                    snapshot.state == "STUDYING"
                    and prev_state in ("PHONE", "SLEEP", "AWAY")
                    and self.audio.is_playing
                ):
                    self.audio.stop()

                if show_preview and ui_visible:
                    if show_ai_overlay:
                        _draw_preview_overlays(
                            frame, obj_res.phone_boxes, face_res.eye_landmarks
                        )
                    rgb_preview = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                else:
                    rgb_preview = None

                prev_state = snapshot.state

                elapsed = time.monotonic() - loop_start
                remaining = frame_interval - elapsed
                if remaining > 0:
                    self._stop_event.wait(timeout=remaining)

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

                with self._lock:
                    self._latest_snapshot = snapshot
                    self._latest_fps = smoothed_fps
                    self._latest_preview_rgb = (
                        rgb_preview
                        if (self._show_preview and self._ui_visible)
                        else None
                    )

        except Exception as exc:
            logger.exception("MonitorService worker failed: %s", exc)
            with self._lock:
                self._last_error = str(exc)
        finally:
            camera.release()
            if object_detector is not None:
                object_detector.close()
            if face_detector is not None:
                face_detector.close()
            self.audio.stop()
            with self._lock:
                self._engine = None
                self._object_detector = None
                self._running = False
                self._loading = False
                self._paused = False
                self._latest_fps = 0.0
                self._latest_preview_rgb = None
                self._latest_snapshot = _idle_snapshot()
