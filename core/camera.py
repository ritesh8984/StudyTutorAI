"""OpenCV webcam capture stream with Windows backend fallback and warm-up checks."""

from __future__ import annotations

import logging
import sys
from types import TracebackType
from typing import Optional

import cv2
import numpy as np

logger = logging.getLogger(__name__)

WARMUP_FRAMES = 5
BLACK_FRAME_MEAN_THRESHOLD = 1.0
READ_TIMEOUT_MS = 2000.0
CONSECUTIVE_BLACK_WARN_THRESHOLD = 15


class CameraStream:
    """Manages a mirrored OpenCV webcam stream with safe resource cleanup."""

    def __init__(
        self,
        camera_index: int = 0,
        width: int = 640,
        height: int = 480,
        target_fps: int = 30,
    ) -> None:
        """Configure webcam capture index, frame dimensions, and target FPS."""
        self.camera_index: int = camera_index
        self.width: int = width
        self.height: int = height
        self.target_fps: int = max(1, int(target_fps))
        self.backend_name: str = "UNINITIALIZED"
        self._cap: Optional[cv2.VideoCapture] = None
        self._consecutive_black_reads: int = 0

    @property
    def is_opened(self) -> bool:
        """Return True when the underlying VideoCapture device is open."""
        return self._cap is not None and self._cap.isOpened()

    def _backend_candidates(self) -> list[tuple[str, Optional[int]]]:
        """Return ordered (label, OpenCV backend API) candidates for this platform."""
        if sys.platform.startswith("win"):
            return [
                ("CAP_DSHOW", cv2.CAP_DSHOW),
                ("CAP_MSMF", cv2.CAP_MSMF),
                ("DEFAULT", None),
            ]
        return [("DEFAULT", None)]

    def _open_and_configure(self, backend_api: Optional[int]) -> cv2.VideoCapture:
        """Open VideoCapture with low-latency buffering, MJPG hint, and resolution."""
        cap = (
            cv2.VideoCapture(self.camera_index)
            if backend_api is None
            else cv2.VideoCapture(self.camera_index, backend_api)
        )
        if not cap.isOpened():
            return cap

        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1.0)
        cap.set(cv2.CAP_PROP_FOURCC, float(cv2.VideoWriter_fourcc(*"MJPG")))
        if hasattr(cv2, "CAP_PROP_READ_TIMEOUT_MSEC"):
            cap.set(cv2.CAP_PROP_READ_TIMEOUT_MSEC, READ_TIMEOUT_MS)
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, float(self.width))
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, float(self.height))
        # Request at least 30 FPS from hardware so software throttling cleanly hits 5-30 FPS.
        cap.set(cv2.CAP_PROP_FPS, float(max(30, self.target_fps)))
        return cap

    def _warmup_probe(self, cap: cv2.VideoCapture) -> tuple[bool, bool]:
        """Discard warm-up frames and check whether non-black frames arrive."""
        got_any_frame = False
        got_non_black = False
        for _ in range(WARMUP_FRAMES):
            ok, frame = cap.read()
            if ok and frame is not None and frame.size > 0:
                got_any_frame = True
                if float(frame.mean()) >= BLACK_FRAME_MEAN_THRESHOLD:
                    got_non_black = True
        return got_any_frame, got_non_black

    def start(self) -> CameraStream:
        """Open webcam with CAP_DSHOW, falling back to CAP_MSMF/default on error or black frames.

        Raises:
            RuntimeError: If no backend can open or read frames from the camera.
        """
        if self.is_opened:
            return self

        black_fallback_candidate: Optional[tuple[str, Optional[int]]] = None

        for label, api in self._backend_candidates():
            cap = self._open_and_configure(api)
            if not cap.isOpened():
                logger.warning(
                    "Backend %s failed to open camera %s; trying next backend.",
                    label,
                    self.camera_index,
                )
                cap.release()
                continue

            got_any_frame, got_non_black = self._warmup_probe(cap)
            if got_non_black:
                self._cap = cap
                self.backend_name = label
                self._consecutive_black_reads = 0
                return self

            cap.release()
            if got_any_frame:
                logger.warning(
                    "Backend %s delivered black warm-up frames (mean < %.1f); trying fallback.",
                    label,
                    BLACK_FRAME_MEAN_THRESHOLD,
                )
                black_fallback_candidate = (label, api)
            else:
                logger.warning(
                    "Backend %s opened camera %s but returned no frames; trying fallback.",
                    label,
                    self.camera_index,
                )

        if black_fallback_candidate is not None:
            label, api = black_fallback_candidate
            cap = self._open_and_configure(api)
            if cap.isOpened():
                self._warmup_probe(cap)
                self._cap = cap
                self.backend_name = label
                self._consecutive_black_reads = 0
                logger.warning(
                    "All backends returned dark frames; continuing with %s (check privacy shutter/lighting).",
                    label,
                )
                return self
            cap.release()

        self._cap = None
        self.backend_name = "UNINITIALIZED"
        raise RuntimeError(
            f"Unable to open webcam at index {self.camera_index}. "
            "Ensure a camera is connected and not in use by another application."
        )

    def read(self) -> tuple[bool, Optional[np.ndarray]]:
        """Read one frame, reject empty frames, and mirror horizontally."""
        if not self.is_opened or self._cap is None:
            return False, None

        ok, frame = self._cap.read()
        if not ok or frame is None or frame.size == 0:
            return False, None

        if float(frame.mean()) < BLACK_FRAME_MEAN_THRESHOLD:
            self._consecutive_black_reads += 1
            if self._consecutive_black_reads == CONSECUTIVE_BLACK_WARN_THRESHOLD:
                logger.warning(
                    "Camera %s (%s) returned %d consecutive black frames.",
                    self.camera_index,
                    self.backend_name,
                    self._consecutive_black_reads,
                )
        else:
            self._consecutive_black_reads = 0

        mirrored = cv2.flip(frame, 1)
        return True, mirrored

    def release(self) -> None:
        """Safely release the VideoCapture handle and reset internal state."""
        cap = self._cap
        self._cap = None
        self.backend_name = "UNINITIALIZED"
        self._consecutive_black_reads = 0
        if cap is not None:
            try:
                cap.release()
            except Exception as exc:  # pragma: no cover - defensive cleanup guard
                logger.warning("Error while releasing camera stream: %s", exc)

    def __enter__(self) -> CameraStream:
        """Start the camera stream on context manager entry."""
        return self.start()

    def __exit__(
        self,
        exc_type: Optional[type[BaseException]],
        exc_val: Optional[BaseException],
        exc_tb: Optional[TracebackType],
    ) -> None:
        """Release the camera stream on context manager exit."""
        self.release()
