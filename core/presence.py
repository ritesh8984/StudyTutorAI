"""Face presence detection using MediaPipe Tasks FaceDetector."""

from __future__ import annotations

import logging
import os
import shutil
import urllib.error
import urllib.request
from pathlib import Path
from types import TracebackType
from typing import Optional

import cv2
import mediapipe as mp
import numpy as np
from mediapipe.tasks.python import BaseOptions
from mediapipe.tasks.python.vision import (
    FaceDetector,
    FaceDetectorOptions,
    RunningMode,
)

from core.config import resource_path

logger = logging.getLogger(__name__)

MODEL_RELATIVE_PATH = Path("assets") / "models" / "blaze_face_short_range.tflite"
MODEL_DOWNLOAD_URL = (
    "https://storage.googleapis.com/mediapipe-models/"
    "face_detector/blaze_face_short_range/float16/1/"
    "blaze_face_short_range.tflite"
)


def _download_model(destination: Path, url: str = MODEL_DOWNLOAD_URL) -> Path:
    """Download the BlazeFace TFLite model atomically via a temporary file."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = destination.with_suffix(f"{destination.suffix}.tmp")
    logger.info("Downloading BlazeFace model to %s ...", destination)

    try:
        with urllib.request.urlopen(url, timeout=30) as response:
            with tmp_path.open("wb") as out_file:
                shutil.copyfileobj(response, out_file)
        if not tmp_path.exists() or tmp_path.stat().st_size == 0:
            raise OSError("Downloaded model file is empty.")
        os.replace(tmp_path, destination)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        tmp_path.unlink(missing_ok=True)
        raise RuntimeError(
            f"Failed to download BlazeFace model from {url} to {destination}: {exc}"
        ) from exc

    logger.info("BlazeFace model downloaded successfully to %s.", destination)
    return destination


def ensure_face_model(model_path: Optional[str | Path] = None) -> Path:
    """Return the local BlazeFace model path, downloading it once if missing."""
    if model_path is None:
        resolved = resource_path(MODEL_RELATIVE_PATH)
    else:
        candidate = Path(model_path)
        resolved = candidate if candidate.is_absolute() else resource_path(candidate)

    if not resolved.exists() or resolved.stat().st_size == 0:
        _download_model(resolved)

    return resolved


class PresenceDetector:
    """Stateless MediaPipe BlazeFace detector for fast user presence checks."""

    def __init__(
        self,
        min_detection_confidence: float = 0.5,
        model_path: Optional[str | Path] = None,
    ) -> None:
        """Initialize the MediaPipe FaceDetector using RunningMode.IMAGE."""
        self.min_detection_confidence: float = min_detection_confidence
        self.model_path: Path = ensure_face_model(model_path)

        options = FaceDetectorOptions(
            base_options=BaseOptions(model_asset_path=str(self.model_path)),
            running_mode=RunningMode.IMAGE,
            min_detection_confidence=self.min_detection_confidence,
        )
        self._detector: Optional[FaceDetector] = FaceDetector.create_from_options(options)

    def detect(
        self, frame_bgr: Optional[np.ndarray]
    ) -> tuple[bool, list[tuple[int, int, int, int]]]:
        """Detect faces in a BGR frame and return (detected, [(x, y, w, h), ...])."""
        if (
            self._detector is None
            or frame_bgr is None
            or not isinstance(frame_bgr, np.ndarray)
            or frame_bgr.size == 0
            or frame_bgr.ndim < 2
        ):
            return False, []

        height, width = frame_bgr.shape[:2]
        if height <= 0 or width <= 0:
            return False, []

        if frame_bgr.ndim == 2:
            rgb_frame = cv2.cvtColor(frame_bgr, cv2.COLOR_GRAY2RGB)
        elif frame_bgr.shape[2] == 4:
            rgb_frame = cv2.cvtColor(frame_bgr, cv2.COLOR_BGRA2RGB)
        else:
            rgb_frame = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)

        rgb_contiguous = np.ascontiguousarray(rgb_frame, dtype=np.uint8)
        mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb_contiguous)
        result = self._detector.detect(mp_image)

        boxes: list[tuple[int, int, int, int]] = []
        for detection in result.detections or ():
            bbox = detection.bounding_box
            if bbox is None:
                continue
            x1 = max(0, min(int(bbox.origin_x), width))
            y1 = max(0, min(int(bbox.origin_y), height))
            x2 = max(0, min(int(bbox.origin_x + bbox.width), width))
            y2 = max(0, min(int(bbox.origin_y + bbox.height), height))
            box_w = max(0, x2 - x1)
            box_h = max(0, y2 - y1)
            if box_w > 0 and box_h > 0:
                boxes.append((x1, y1, box_w, box_h))

        return len(boxes) > 0, boxes

    def close(self) -> None:
        """Release the underlying MediaPipe FaceDetector resources."""
        detector = self._detector
        self._detector = None
        if detector is not None:
            try:
                detector.close()
            except Exception as exc:  # pragma: no cover - defensive cleanup guard
                logger.warning("Error while closing PresenceDetector: %s", exc)

    def __enter__(self) -> PresenceDetector:
        """Return this detector instance on context manager entry."""
        return self

    def __exit__(
        self,
        exc_type: Optional[type[BaseException]],
        exc_val: Optional[BaseException],
        exc_tb: Optional[TracebackType],
    ) -> None:
        """Close detector resources on context manager exit."""
        self.close()
