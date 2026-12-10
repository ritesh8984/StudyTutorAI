"""MediaPipe Face Landmarker (blendshape + EAR) and ONNX Runtime YOLO11s detectors."""

from __future__ import annotations

import logging
import math
import os
import shutil
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from types import TracebackType
from typing import Any, Optional, Sequence

import cv2
import mediapipe as mp
import numpy as np
import onnxruntime as ort
from mediapipe.tasks.python import BaseOptions
from mediapipe.tasks.python.vision import (
    FaceLandmarker,
    FaceLandmarkerOptions,
    RunningMode,
)

from core.config import resource_path

logger = logging.getLogger(__name__)

FACE_LANDMARKER_REL_PATH = Path("assets") / "models" / "face_landmarker.task"
FACE_LANDMARKER_URL = (
    "https://storage.googleapis.com/mediapipe-models/"
    "face_landmarker/face_landmarker/float16/1/"
    "face_landmarker.task"
)
YOLO_MODEL_REL_PATH = Path("assets") / "models" / "yolo11s.onnx"

LEFT_EYE_INDICES: tuple[int, ...] = (33, 160, 158, 133, 153, 144)
RIGHT_EYE_INDICES: tuple[int, ...] = (362, 385, 387, 263, 373, 380)
BLINK_BLENDSHAPE_NAMES: frozenset[str] = frozenset({"eyeBlinkLeft", "eyeBlinkRight"})

COCO_PERSON_CLASS = 0
COCO_CELL_PHONE_CLASS = 67
NMS_IOU_THRESHOLD = 0.45
DEFAULT_IDLE_INTERVAL_SEC = 0.35
DEFAULT_ACTIVE_INTERVAL_SEC = 0.20
SMALL_FACE_WIDTH_PX = 110
EYE_METRIC_EMA_ALPHA = 0.5
MAX_MISSED_FRAMES_FOR_EMA = 5


@dataclass(frozen=True)
class FaceEyeResult:
    """Structured MediaPipe face presence, blendshape blink, and EAR output."""

    face_detected: bool
    avg_ear: Optional[float]
    avg_blink: Optional[float] = None
    eye_landmarks: list[tuple[int, int]] = field(default_factory=list)
    face_box: Optional[tuple[int, int, int, int]] = None


@dataclass(frozen=True)
class ObjectDetectionResult:
    """Structured YOLO11s cell-phone and person detection output."""

    phone_detected: bool
    person_detected: bool
    phone_boxes: list[tuple[int, int, int, int]] = field(default_factory=list)
    person_boxes: list[tuple[int, int, int, int]] = field(default_factory=list)


def _download_file(url: str, destination: Path) -> Path:
    """Download a model file atomically via a temporary file."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = destination.with_suffix(f"{destination.suffix}.tmp")
    logger.info("Downloading model asset to %s ...", destination)
    try:
        with urllib.request.urlopen(url, timeout=60) as response:
            with tmp_path.open("wb") as out_file:
                shutil.copyfileobj(response, out_file)
        if not tmp_path.exists() or tmp_path.stat().st_size == 0:
            raise OSError("Downloaded model file is empty.")
        os.replace(tmp_path, destination)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        tmp_path.unlink(missing_ok=True)
        raise RuntimeError(
            f"Failed to download model from {url} to {destination}: {exc}"
        ) from exc
    return destination


def _resolve_model_path(
    model_path: Optional[str | Path], default_rel_path: Path
) -> Path:
    """Resolve an optional model path relative to the PyInstaller-safe asset root."""
    if model_path is None:
        return resource_path(default_rel_path)
    candidate = Path(model_path)
    return candidate if candidate.is_absolute() else resource_path(candidate)


def _to_contiguous_rgb(frame_bgr: np.ndarray) -> np.ndarray:
    """Convert an OpenCV image array to contiguous uint8 RGB."""
    if frame_bgr.ndim == 2:
        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_GRAY2RGB)
    elif frame_bgr.shape[2] == 4:
        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGRA2RGB)
    else:
        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
    return np.ascontiguousarray(rgb, dtype=np.uint8)


def _compute_eye_aspect_ratio(
    points: Sequence[tuple[float, float]]
) -> Optional[float]:
    """Compute EAR from 6 ordered eye landmarks [p1, p2, p3, p4, p5, p6]."""
    if len(points) != 6:
        return None
    p1, p2, p3, p4, p5, p6 = points
    horizontal = math.hypot(p1[0] - p4[0], p1[1] - p4[1])
    if horizontal <= 1e-6:
        return None
    vertical_1 = math.hypot(p2[0] - p6[0], p2[1] - p6[1])
    vertical_2 = math.hypot(p3[0] - p5[0], p3[1] - p5[1])
    return (vertical_1 + vertical_2) / (2.0 * horizontal)


def _extract_avg_blink(face_blendshapes: Any) -> Optional[float]:
    """Average eyeBlinkLeft and eyeBlinkRight blendshape scores if present."""
    if not face_blendshapes:
        return None
    categories = face_blendshapes[0]
    scores: list[float] = []
    for category in categories:
        name = getattr(category, "category_name", None)
        score = getattr(category, "score", None)
        if name in BLINK_BLENDSHAPE_NAMES and score is not None:
            scores.append(float(score))
    if not scores:
        return None
    return sum(scores) / len(scores)


class FaceEyeDetector:
    """MediaPipe Face Landmarker wrapper computing blink blendshapes and EAR."""

    def __init__(
        self,
        min_face_detection_confidence: float = 0.30,
        min_face_presence_confidence: float = 0.30,
        min_tracking_confidence: float = 0.30,
        model_path: Optional[str | Path] = None,
    ) -> None:
        """Initialize MediaPipe FaceLandmarker with blendshape output enabled."""
        self.model_path: Path = _resolve_model_path(
            model_path, FACE_LANDMARKER_REL_PATH
        )
        if not self.model_path.exists() or self.model_path.stat().st_size == 0:
            _download_file(FACE_LANDMARKER_URL, self.model_path)

        options = FaceLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=str(self.model_path)),
            running_mode=RunningMode.IMAGE,
            num_faces=1,
            min_face_detection_confidence=float(min_face_detection_confidence),
            min_face_presence_confidence=float(min_face_presence_confidence),
            min_tracking_confidence=float(min_tracking_confidence),
            output_face_blendshapes=True,
        )
        self._landmarker: Optional[FaceLandmarker] = FaceLandmarker.create_from_options(
            options
        )
        self._ema_blink: Optional[float] = None
        self._ema_ear: Optional[float] = None
        self._missed_frames: int = 0

    def _detect_single(self, frame_bgr: np.ndarray) -> FaceEyeResult:
        """Run FaceLandmarker on a single BGR frame and return frame-local results."""
        if self._landmarker is None:
            return FaceEyeResult(face_detected=False, avg_ear=None, avg_blink=None)

        height, width = frame_bgr.shape[:2]
        if height <= 0 or width <= 0:
            return FaceEyeResult(face_detected=False, avg_ear=None, avg_blink=None)

        mp_image = mp.Image(
            image_format=mp.ImageFormat.SRGB,
            data=_to_contiguous_rgb(frame_bgr),
        )
        result = self._landmarker.detect(mp_image)
        if not result.face_landmarks:
            return FaceEyeResult(face_detected=False, avg_ear=None, avg_blink=None)

        avg_blink = _extract_avg_blink(getattr(result, "face_blendshapes", None))
        landmarks = result.face_landmarks[0]
        max_eye_index = max(*LEFT_EYE_INDICES, *RIGHT_EYE_INDICES)
        if len(landmarks) <= max_eye_index:
            return FaceEyeResult(
                face_detected=True, avg_ear=None, avg_blink=avg_blink
            )

        left_pts = [
            (landmarks[i].x * width, landmarks[i].y * height) for i in LEFT_EYE_INDICES
        ]
        right_pts = [
            (landmarks[i].x * width, landmarks[i].y * height)
            for i in RIGHT_EYE_INDICES
        ]

        left_ear = _compute_eye_aspect_ratio(left_pts)
        right_ear = _compute_eye_aspect_ratio(right_pts)
        ear_values = [val for val in (left_ear, right_ear) if val is not None]
        avg_ear = sum(ear_values) / len(ear_values) if ear_values else None

        eye_landmarks: list[tuple[int, int]] = []
        for px, py in (*left_pts, *right_pts):
            cx = max(0, min(int(round(px)), width - 1))
            cy = max(0, min(int(round(py)), height - 1))
            eye_landmarks.append((cx, cy))

        xs = [max(0, min(int(round(lm.x * width)), width - 1)) for lm in landmarks]
        ys = [max(0, min(int(round(lm.y * height)), height - 1)) for lm in landmarks]
        x1, x2 = min(xs), max(xs)
        y1, y2 = min(ys), max(ys)
        face_box = (x1, y1, max(1, x2 - x1), max(1, y2 - y1))

        return FaceEyeResult(
            face_detected=True,
            avg_ear=avg_ear,
            avg_blink=avg_blink,
            eye_landmarks=eye_landmarks,
            face_box=face_box,
        )

    def _detect_from_person_roi(
        self,
        frame_bgr: np.ndarray,
        person_boxes: Sequence[tuple[int, int, int, int]],
    ) -> FaceEyeResult:
        """Zoom into the upper head/shoulders ROI of the largest detected person."""
        height, width = frame_bgr.shape[:2]
        bx, by, bw, bh = max(person_boxes, key=lambda b: b[2] * b[3])
        x1 = max(0, int(bx))
        y1 = max(0, int(by))
        x2 = min(width, int(bx + bw))
        y2 = min(height, int(by + bh))
        pw = x2 - x1
        ph = y2 - y1
        if pw <= 10 or ph <= 10:
            return FaceEyeResult(face_detected=False, avg_ear=None, avg_blink=None)

        head_y2 = y1 + int(round(ph * 0.55))
        pad_x = int(round(pw * 0.12))
        pad_top = int(round(ph * 0.12))
        crop_x1 = max(0, x1 - pad_x)
        crop_x2 = min(width, x2 + pad_x)
        crop_y1 = max(0, y1 - pad_top)
        crop_y2 = min(height, max(crop_y1 + 1, head_y2))

        crop_w = crop_x2 - crop_x1
        crop_h = crop_y2 - crop_y1
        if crop_w <= 10 or crop_h <= 10:
            return FaceEyeResult(face_detected=False, avg_ear=None, avg_blink=None)

        roi = frame_bgr[crop_y1:crop_y2, crop_x1:crop_x2]
        upscale = min(4.0, max(2.0, 320.0 / float(crop_w)))
        up_w = max(1, int(round(crop_w * upscale)))
        up_h = max(1, int(round(crop_h * upscale)))
        zoomed = cv2.resize(roi, (up_w, up_h), interpolation=cv2.INTER_LINEAR)

        roi_res = self._detect_single(zoomed)
        if not roi_res.face_detected:
            return roi_res

        scale_x = float(crop_w) / float(up_w)
        scale_y = float(crop_h) / float(up_h)

        remapped_eyes = [
            (
                max(0, min(width - 1, int(round(crop_x1 + lx * scale_x)))),
                max(0, min(height - 1, int(round(crop_y1 + ly * scale_y)))),
            )
            for lx, ly in roi_res.eye_landmarks
        ]

        remapped_box: Optional[tuple[int, int, int, int]] = None
        if roi_res.face_box is not None:
            fx, fy, fw, fh = roi_res.face_box
            full_fx = max(0, min(width - 1, int(round(crop_x1 + fx * scale_x))))
            full_fy = max(0, min(height - 1, int(round(crop_y1 + fy * scale_y))))
            full_fw = max(1, min(width - full_fx, int(round(fw * scale_x))))
            full_fh = max(1, min(height - full_fy, int(round(fh * scale_y))))
            remapped_box = (full_fx, full_fy, full_fw, full_fh)

        return FaceEyeResult(
            face_detected=True,
            avg_ear=roi_res.avg_ear,
            avg_blink=roi_res.avg_blink,
            eye_landmarks=remapped_eyes,
            face_box=remapped_box,
        )

    def _smooth_metrics(self, res: FaceEyeResult) -> FaceEyeResult:
        """Apply EMA smoothing (alpha=0.5) to blink and EAR metrics to cut jitter."""
        if not res.face_detected:
            self._missed_frames += 1
            if self._missed_frames > MAX_MISSED_FRAMES_FOR_EMA:
                self._ema_blink = None
                self._ema_ear = None
            return res

        self._missed_frames = 0
        if res.avg_blink is not None:
            self._ema_blink = (
                res.avg_blink
                if self._ema_blink is None
                else (
                    EYE_METRIC_EMA_ALPHA * res.avg_blink
                    + (1.0 - EYE_METRIC_EMA_ALPHA) * self._ema_blink
                )
            )
        if res.avg_ear is not None:
            self._ema_ear = (
                res.avg_ear
                if self._ema_ear is None
                else (
                    EYE_METRIC_EMA_ALPHA * res.avg_ear
                    + (1.0 - EYE_METRIC_EMA_ALPHA) * self._ema_ear
                )
            )

        return FaceEyeResult(
            face_detected=True,
            avg_ear=self._ema_ear if res.avg_ear is not None else res.avg_ear,
            avg_blink=self._ema_blink if res.avg_blink is not None else res.avg_blink,
            eye_landmarks=res.eye_landmarks,
            face_box=res.face_box,
        )

    def detect(
        self,
        frame_bgr: Optional[np.ndarray],
        person_boxes: Optional[Sequence[tuple[int, int, int, int]]] = None,
    ) -> FaceEyeResult:
        """Detect face/eyes on full frame, zooming person ROI on miss or small face."""
        if (
            self._landmarker is None
            or frame_bgr is None
            or not isinstance(frame_bgr, np.ndarray)
            or frame_bgr.size == 0
            or frame_bgr.ndim < 2
        ):
            return FaceEyeResult(face_detected=False, avg_ear=None, avg_blink=None)

        full_res = self._detect_single(frame_bgr)
        small_face = (
            full_res.face_detected
            and full_res.face_box is not None
            and full_res.face_box[2] < SMALL_FACE_WIDTH_PX
        )
        if (not full_res.face_detected or small_face) and person_boxes:
            roi_res = self._detect_from_person_roi(frame_bgr, person_boxes)
            chosen = roi_res if roi_res.face_detected else full_res
        else:
            chosen = full_res

        return self._smooth_metrics(chosen)

    def warmup(self, frame_bgr: Optional[np.ndarray] = None) -> None:
        """Run one dummy inference to initialize MediaPipe delegates before camera start."""
        sample = (
            np.zeros((240, 320, 3), dtype=np.uint8)
            if frame_bgr is None
            else frame_bgr
        )
        self.detect(sample)

    def close(self) -> None:
        """Release MediaPipe FaceLandmarker resources."""
        landmarker = self._landmarker
        self._landmarker = None
        if landmarker is not None:
            try:
                landmarker.close()
            except Exception as exc:  # pragma: no cover - defensive cleanup guard
                logger.warning("Error while closing FaceEyeDetector: %s", exc)

    def __enter__(self) -> FaceEyeDetector:
        """Return this detector instance on context manager entry."""
        return self

    def __exit__(
        self,
        exc_type: Optional[type[BaseException]],
        exc_val: Optional[BaseException],
        exc_tb: Optional[TracebackType],
    ) -> None:
        """Release FaceLandmarker resources on context manager exit."""
        self.close()


def _letterbox_preprocess(
    frame_bgr: np.ndarray, target_size: int
) -> tuple[np.ndarray, float, float, float]:
    """Resize with aspect-preserving letterbox padding and convert to NCHW float32 RGB."""
    src_h, src_w = frame_bgr.shape[:2]
    scale = min(target_size / max(1, src_w), target_size / max(1, src_h))
    new_w = int(round(src_w * scale))
    new_h = int(round(src_h * scale))

    dw = (target_size - new_w) / 2.0
    dh = (target_size - new_h) / 2.0
    top = int(round(dh - 0.1))
    bottom = int(round(dh + 0.1))
    left = int(round(dw - 0.1))
    right = int(round(dw + 0.1))

    if (src_w, src_h) != (new_w, new_h):
        resized = cv2.resize(frame_bgr, (new_w, new_h), interpolation=cv2.INTER_LINEAR)
    else:
        resized = frame_bgr

    padded = cv2.copyMakeBorder(
        resized, top, bottom, left, right, cv2.BORDER_CONSTANT, value=(114, 114, 114)
    )
    rgb = cv2.cvtColor(padded, cv2.COLOR_BGR2RGB)
    blob = rgb.transpose(2, 0, 1).astype(np.float32) * (1.0 / 255.0)
    return np.ascontiguousarray(blob[np.newaxis, ...]), scale, float(left), float(top)


def _filter_class_boxes(
    preds: np.ndarray,
    class_id: int,
    conf_threshold: float,
    scale: float,
    pad_x: float,
    pad_y: float,
    src_width: int,
    src_height: int,
) -> list[tuple[int, int, int, int]]:
    """Filter YOLO output rows for one COCO class, un-scale boxes, and apply NMS."""
    scores = preds[:, 4 + class_id]
    mask = scores >= conf_threshold
    if not np.any(mask):
        return []

    sel_boxes = preds[mask, :4]
    sel_scores = scores[mask]

    cx = sel_boxes[:, 0]
    cy = sel_boxes[:, 1]
    bw = sel_boxes[:, 2]
    bh = sel_boxes[:, 3]

    x1 = np.clip((cx - bw * 0.5 - pad_x) / scale, 0.0, float(src_width))
    y1 = np.clip((cy - bh * 0.5 - pad_y) / scale, 0.0, float(src_height))
    x2 = np.clip((cx + bw * 0.5 - pad_x) / scale, 0.0, float(src_width))
    y2 = np.clip((cy + bh * 0.5 - pad_y) / scale, 0.0, float(src_height))
    w_orig = np.maximum(0.0, x2 - x1)
    h_orig = np.maximum(0.0, y2 - y1)

    valid = (w_orig > 0.0) & (h_orig > 0.0)
    if not np.any(valid):
        return []

    nms_boxes = np.stack(
        [x1[valid], y1[valid], w_orig[valid], h_orig[valid]], axis=1
    ).tolist()
    nms_scores = sel_scores[valid].astype(float).tolist()

    indices = cv2.dnn.NMSBoxes(
        nms_boxes, nms_scores, score_threshold=conf_threshold, nms_threshold=NMS_IOU_THRESHOLD
    )
    if indices is None or len(indices) == 0:
        return []

    result_boxes: list[tuple[int, int, int, int]] = []
    for idx in np.asarray(indices).flatten().tolist():
        bx, by, bw_v, bh_v = nms_boxes[int(idx)]
        ix = max(0, min(int(round(bx)), src_width))
        iy = max(0, min(int(round(by)), src_height))
        iw = max(0, min(int(round(bw_v)), src_width - ix))
        ih = max(0, min(int(round(bh_v)), src_height - iy))
        if iw > 0 and ih > 0:
            result_boxes.append((ix, iy, iw, ih))
    return result_boxes


class ObjectDetector:
    """Rate-limited async ONNX Runtime YOLO11s detector for cell phone and person."""

    def __init__(
        self,
        phone_confidence: float = 0.25,
        person_confidence: float = 0.45,
        imgsz: int = 480,
        model_path: Optional[str | Path] = None,
        idle_interval_sec: float = DEFAULT_IDLE_INTERVAL_SEC,
        active_interval_sec: float = DEFAULT_ACTIVE_INTERVAL_SEC,
    ) -> None:
        """Load yolo11s.onnx via ONNX Runtime CPU provider and start worker thread."""
        cv2.setNumThreads(2)

        self.phone_confidence: float = float(phone_confidence)
        self.person_confidence: float = float(person_confidence)
        self.imgsz: int = max(32, int(imgsz))
        self.idle_interval_sec: float = max(0.05, float(idle_interval_sec))
        self.active_interval_sec: float = max(0.05, float(active_interval_sec))
        self.model_path: Path = _resolve_model_path(model_path, YOLO_MODEL_REL_PATH)

        if not self.model_path.is_file():
            raise FileNotFoundError(
                f"ONNX model not found at {self.model_path}. "
                "Run `python scripts/export_yolo_onnx.py` to generate it."
            )

        sess_options = ort.SessionOptions()
        sess_options.intra_op_num_threads = 2
        sess_options.inter_op_num_threads = 1
        sess_options.graph_optimization_level = (
            ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        )
        self._session = ort.InferenceSession(
            str(self.model_path),
            sess_options=sess_options,
            providers=["CPUExecutionProvider"],
        )
        self._input_name: str = self._session.get_inputs()[0].name
        self._output_name: str = self._session.get_outputs()[0].name

        self._lock = threading.Lock()
        self._frame_ready = threading.Event()
        self._stop_event = threading.Event()
        self._latest_frame: Optional[np.ndarray] = None
        self._target_interval_sec: float = self.idle_interval_sec
        self._last_submit_time: float = 0.0
        self._latest_result: ObjectDetectionResult = ObjectDetectionResult(
            phone_detected=False,
            person_detected=False,
        )
        self._worker: Optional[threading.Thread] = threading.Thread(
            target=self._worker_loop,
            daemon=True,
            name="ObjectDetectorWorker",
        )
        self._worker.start()

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> ObjectDetector:
        """Construct an ObjectDetector instance from a loaded configuration dict."""
        return cls(
            phone_confidence=float(config.get("phone_confidence", 0.25)),
            person_confidence=float(config.get("person_confidence", 0.45)),
        )

    def set_high_frequency(self, active: bool) -> None:
        """Switch between 0.20s active-timer polling and 0.35s calm studying rate."""
        interval = self.active_interval_sec if active else self.idle_interval_sec
        with self._lock:
            self._target_interval_sec = interval

    def update_thresholds(
        self, phone_confidence: float, person_confidence: float
    ) -> None:
        """Update confidence thresholds safely from live settings changes."""
        with self._lock:
            self.phone_confidence = float(phone_confidence)
            self.person_confidence = float(person_confidence)

    def _infer_frame(self, frame_bgr: np.ndarray) -> ObjectDetectionResult:
        """Run synchronous ONNX Runtime YOLO11s CPU inference on one BGR frame."""
        height, width = frame_bgr.shape[:2]
        blob, scale, pad_x, pad_y = _letterbox_preprocess(frame_bgr, self.imgsz)
        raw_out = self._session.run([self._output_name], {self._input_name: blob})[0]
        preds = np.squeeze(raw_out, axis=0)
        if preds.ndim == 2 and preds.shape[0] < preds.shape[1]:
            preds = preds.T

        with self._lock:
            phone_conf = self.phone_confidence
            person_conf = self.person_confidence

        phone_boxes = _filter_class_boxes(
            preds,
            COCO_CELL_PHONE_CLASS,
            phone_conf,
            scale,
            pad_x,
            pad_y,
            width,
            height,
        )
        person_boxes = _filter_class_boxes(
            preds,
            COCO_PERSON_CLASS,
            person_conf,
            scale,
            pad_x,
            pad_y,
            width,
            height,
        )

        return ObjectDetectionResult(
            phone_detected=len(phone_boxes) > 0,
            person_detected=len(person_boxes) > 0,
            phone_boxes=phone_boxes,
            person_boxes=person_boxes,
        )

    def _worker_loop(self) -> None:
        """Rate-limited background loop sleeping cleanly between ONNX inferences."""
        last_infer_end = 0.0
        while not self._stop_event.is_set():
            triggered = self._frame_ready.wait(timeout=0.2)
            if self._stop_event.is_set():
                break
            if not triggered:
                continue

            with self._lock:
                interval = self._target_interval_sec

            if last_infer_end > 0.0:
                elapsed = time.monotonic() - last_infer_end
                if elapsed < interval:
                    if self._stop_event.wait(timeout=interval - elapsed):
                        break

            with self._lock:
                frame = self._latest_frame
                self._latest_frame = None
                self._frame_ready.clear()

            if frame is None:
                continue

            try:
                result = self._infer_frame(frame)
            except Exception as exc:  # pragma: no cover - defensive worker guard
                logger.warning("ONNX worker inference error: %s", exc)
                continue

            last_infer_end = time.monotonic()
            if self._stop_event.is_set():
                break

            with self._lock:
                self._latest_result = result

    def warmup(self, frame_bgr: Optional[np.ndarray] = None) -> None:
        """Run one dummy CPU inference before camera start to warm ONNX Runtime."""
        sample = (
            np.zeros((self.imgsz, self.imgsz, 3), dtype=np.uint8)
            if frame_bgr is None
            else frame_bgr
        )
        self._infer_frame(sample)

    def reset_cache(self) -> None:
        """Clear pending frame slot and reset cached bounding boxes."""
        with self._lock:
            self._latest_frame = None
            self._last_submit_time = 0.0
            self._frame_ready.clear()
            self._latest_result = ObjectDetectionResult(
                phone_detected=False,
                person_detected=False,
            )

    def detect(self, frame_bgr: Optional[np.ndarray]) -> ObjectDetectionResult:
        """Submit the newest frame at rate-limited intervals and return cached detections."""
        if (
            self._stop_event.is_set()
            or frame_bgr is None
            or not isinstance(frame_bgr, np.ndarray)
            or frame_bgr.size == 0
            or frame_bgr.ndim < 2
        ):
            with self._lock:
                return self._latest_result

        now = time.monotonic()
        with self._lock:
            latest = self._latest_result
            should_copy = (now - self._last_submit_time) >= self._target_interval_sec
            if should_copy:
                self._last_submit_time = now

        if should_copy:
            frame_copy = frame_bgr.copy()
            with self._lock:
                self._latest_frame = frame_copy
            self._frame_ready.set()

        return latest

    def close(self, timeout: float = 2.0) -> None:
        """Stop the background worker thread cleanly."""
        self._stop_event.set()
        self._frame_ready.set()
        worker = self._worker
        self._worker = None
        if worker is not None and worker.is_alive():
            if threading.current_thread() is not worker:
                worker.join(timeout=timeout)
        with self._lock:
            self._latest_frame = None

    def __enter__(self) -> ObjectDetector:
        """Return this detector instance on context manager entry."""
        return self

    def __exit__(
        self,
        exc_type: Optional[type[BaseException]],
        exc_val: Optional[BaseException],
        exc_tb: Optional[TracebackType],
    ) -> None:
        """Stop the background worker thread on context manager exit."""
        self.close()
