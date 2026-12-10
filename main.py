"""Application entry point for StudyTutorAI desktop UI and optional CLI runner."""

from __future__ import annotations

import argparse
import ctypes
import logging
import socket
import sys
import threading
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Callable, Optional, Sequence

import cv2
import numpy as np

from core.audio import AudioManager
from core.camera import CameraStream
from core.config import get_app_root, load_config
from core.detectors import FaceEyeDetector, ObjectDetector
from core.state_engine import MonitorSnapshot, StateEngine

WINDOW_NAME = "StudyTutorAI - Phase 3"
DEFAULT_CONFIG_PATH = Path("config.json")
MAX_CONSECUTIVE_READ_FAILURES = 30
APP_USER_MODEL_ID = "RiteshKumarSahu.StudyTutorAI.1.0"
SINGLE_INSTANCE_MUTEX_NAME = "Local\\StudyTutorAI_SingleInstance_Mutex"
WAKE_SIGNAL = b"WAKE"
ERROR_ALREADY_EXISTS = 183
_FROZEN_LOG_ATTR = "_studytutor_frozen_log"


class _RotatingLogStream:
    """Thread-safe stdout/stderr proxy writing into a shared RotatingFileHandler."""

    encoding = "utf-8"
    errors = "replace"
    closed = False

    def __init__(self, handler: RotatingFileHandler) -> None:
        self._handler = handler

    def write(self, message: str) -> int:
        if not message:
            return 0
        text = str(message)
        self._handler.acquire()
        try:
            if self._handler.stream is None:
                self._handler.stream = self._handler._open()
            stream = self._handler.stream
            if stream is not None:
                if self._handler.maxBytes > 0:
                    stream.seek(0, 2)
                    encoded_len = len(text.encode(self.encoding, self.errors))
                    if stream.tell() + encoded_len >= self._handler.maxBytes:
                        self._handler.doRollover()
                        stream = self._handler.stream
                if stream is not None:
                    stream.write(text)
                    stream.flush()
        except Exception:
            pass
        finally:
            self._handler.release()
        return len(text)

    def writelines(self, lines: Sequence[str]) -> None:
        for line in lines:
            self.write(line)

    def flush(self) -> None:
        self._handler.acquire()
        try:
            if self._handler.stream is not None:
                self._handler.stream.flush()
        except Exception:
            pass
        finally:
            self._handler.release()

    def isatty(self) -> bool:
        return False

    def writable(self) -> bool:
        return True

    def readable(self) -> bool:
        return False

    def close(self) -> None:
        pass


def configure_frozen_logging(
    log_dir: Optional[Path] = None, force: bool = False
) -> Optional[Path]:
    """Redirect stdout/stderr and root logging to rotating app.log in frozen builds."""
    if not force and not getattr(sys, "frozen", False):
        return None

    target_dir = Path(log_dir) if log_dir is not None else get_app_root()
    target_dir.mkdir(parents=True, exist_ok=True)
    log_path = target_dir / "app.log"

    handler = RotatingFileHandler(
        log_path,
        maxBytes=1_048_576,
        backupCount=2,
        encoding="utf-8",
        delay=False,
    )
    handler.setFormatter(
        logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    )
    setattr(handler, _FROZEN_LOG_ATTR, True)

    root_logger = logging.getLogger()
    for existing in list(root_logger.handlers):
        is_prior_frozen = getattr(existing, _FROZEN_LOG_ATTR, False)
        is_null_stream = (
            isinstance(existing, logging.StreamHandler) and existing.stream is None
        )
        if is_prior_frozen or is_null_stream:
            root_logger.removeHandler(existing)
            try:
                existing.close()
            except Exception:
                pass
    if root_logger.level == logging.NOTSET or root_logger.level > logging.INFO:
        root_logger.setLevel(logging.INFO)
    root_logger.addHandler(handler)

    proxy = _RotatingLogStream(handler)
    sys.stdout = proxy  # type: ignore[assignment]
    sys.stderr = proxy  # type: ignore[assignment]
    return log_path


def set_app_user_model_id(app_id: str = APP_USER_MODEL_ID) -> bool:
    """Assign an explicit Windows AppUserModelID so Taskbar icon & grouping work."""
    if sys.platform != "win32":
        return False
    try:
        shell32 = ctypes.windll.shell32  # type: ignore[attr-defined]
        return int(shell32.SetCurrentProcessExplicitAppUserModelID(str(app_id))) == 0
    except Exception:
        return False


class SingleInstanceGuard:
    """Windows named-mutex + localhost wakeup guard preventing duplicate instances."""

    def __init__(
        self,
        mutex_name: str = SINGLE_INSTANCE_MUTEX_NAME,
        port_file: Optional[Path] = None,
    ) -> None:
        self._mutex_name = mutex_name
        self._port_file = (
            Path(port_file)
            if port_file is not None
            else (get_app_root() / "instance.port")
        )
        self._mutex_handle: Optional[int] = None
        self._kernel32 = (
            ctypes.WinDLL("kernel32", use_last_error=True)
            if sys.platform == "win32"
            else None
        )
        if self._kernel32 is not None:
            self._kernel32.CreateMutexW.argtypes = [
                ctypes.c_void_p,
                ctypes.c_bool,
                ctypes.c_wchar_p,
            ]
            self._kernel32.CreateMutexW.restype = ctypes.c_void_p
            self._kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
            self._kernel32.CloseHandle.restype = ctypes.c_bool

        self._server_sock: Optional[socket.socket] = None
        self._listener_thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._listen_port: Optional[int] = None
        self._wake_lock = threading.Lock()
        self._wake_callback: Optional[Callable[[], None]] = None
        self._pending_wake: bool = False

    def acquire(self) -> bool:
        """Acquire named mutex and start loopback wake server on the primary instance."""
        if self._kernel32 is not None:
            ctypes.set_last_error(0)
            handle = self._kernel32.CreateMutexW(None, False, self._mutex_name)
            last_err = ctypes.get_last_error()
            if not handle:
                self._start_wake_server()
                return True
            if last_err == ERROR_ALREADY_EXISTS:
                self._kernel32.CloseHandle(handle)
                return False
            self._mutex_handle = handle

        self._start_wake_server()
        return True

    def _start_wake_server(self) -> None:
        if self._server_sock is not None:
            return
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.bind(("127.0.0.1", 0))
            sock.listen(4)
            sock.settimeout(0.5)
            port = int(sock.getsockname()[1])
        except OSError as exc:
            logging.getLogger(__name__).warning(
                "Could not start single-instance wake listener: %s", exc
            )
            return

        self._server_sock = sock
        self._listen_port = port
        try:
            self._port_file.parent.mkdir(parents=True, exist_ok=True)
            self._port_file.write_text(str(port), encoding="utf-8")
        except OSError:
            pass

        self._stop_event.clear()
        self._listener_thread = threading.Thread(
            target=self._accept_loop,
            name="SingleInstanceWakeListener",
            daemon=True,
        )
        self._listener_thread.start()

    def _accept_loop(self) -> None:
        sock = self._server_sock
        if sock is None:
            return
        while not self._stop_event.is_set():
            try:
                conn, _addr = sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                conn.settimeout(1.0)
                data = conn.recv(64)
                if data.strip().upper().startswith(WAKE_SIGNAL):
                    self._trigger_wake()
            except OSError:
                pass
            finally:
                try:
                    conn.close()
                except OSError:
                    pass

    def set_wake_callback(self, callback: Callable[[], None]) -> None:
        """Register the callback invoked when a duplicate launch sends WAKE."""
        should_fire = False
        with self._wake_lock:
            self._wake_callback = callback
            if self._pending_wake:
                self._pending_wake = False
                should_fire = True
        if should_fire:
            try:
                callback()
            except Exception:
                pass

    def _trigger_wake(self) -> None:
        with self._wake_lock:
            callback = self._wake_callback
            if callback is None:
                self._pending_wake = True
                return
        try:
            callback()
        except Exception:
            pass

    def notify_existing_instance(
        self, timeout_sec: float = 0.5, retries: int = 5
    ) -> bool:
        """Send WAKE to the active primary instance over localhost TCP."""
        for attempt in range(max(1, retries)):
            try:
                raw_port = self._port_file.read_text(encoding="utf-8").strip()
                port = int(raw_port)
                if not (1 <= port <= 65535):
                    raise ValueError(f"Invalid port: {raw_port}")
                with socket.create_connection(
                    ("127.0.0.1", port), timeout=timeout_sec
                ) as client:
                    client.sendall(WAKE_SIGNAL)
                return True
            except (OSError, ValueError):
                if attempt + 1 < retries:
                    time.sleep(0.05)
        return False

    def release(self) -> None:
        """Stop loopback wake listener, clean up port file, and close mutex handle."""
        self._stop_event.set()
        sock = self._server_sock
        self._server_sock = None
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
        if self._listener_thread is not None and self._listener_thread.is_alive():
            self._listener_thread.join(timeout=1.0)
        self._listener_thread = None

        if self._listen_port is not None:
            try:
                if (
                    self._port_file.is_file()
                    and self._port_file.read_text(encoding="utf-8").strip()
                    == str(self._listen_port)
                ):
                    self._port_file.unlink(missing_ok=True)
            except OSError:
                pass
        self._listen_port = None

        if self._mutex_handle is not None and self._kernel32 is not None:
            try:
                self._kernel32.CloseHandle(self._mutex_handle)
            except Exception:
                pass
            self._mutex_handle = None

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
    if not args.cli:
        configure_frozen_logging()
        set_app_user_model_id()

    guard = SingleInstanceGuard()
    if not guard.acquire():
        guard.notify_existing_instance()
        return

    exit_code = 0
    try:
        if args.cli:
            exit_code = run_phase3_monitor(DEFAULT_CONFIG_PATH)
        else:
            from ui.app import run_app

            exit_code = run_app(
                DEFAULT_CONFIG_PATH,
                register_wake_callback=guard.set_wake_callback,
            )
    finally:
        guard.release()

    if exit_code != 0:
        raise SystemExit(exit_code)


if __name__ == "__main__":
    main()
