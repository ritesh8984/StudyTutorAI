"""One-time export helper converting assets/models/yolo11s.pt to ONNX."""

from __future__ import annotations

import shutil
from pathlib import Path

from ultralytics import YOLO


def export_yolo_to_onnx(
    pt_path: Path | None = None,
    onnx_path: Path | None = None,
    imgsz: int = 480,
    opset: int = 12,
) -> Path:
    """Export YOLO11s PyTorch weights to a static ONNX model for runtime CPU inference."""
    repo_root = Path(__file__).resolve().parent.parent
    src_pt = (
        pt_path
        if pt_path is not None
        else repo_root / "assets" / "models" / "yolo11s.pt"
    )
    dst_onnx = (
        onnx_path
        if onnx_path is not None
        else repo_root / "assets" / "models" / "yolo11s.onnx"
    )

    if not src_pt.is_file():
        raise FileNotFoundError(f"Source PyTorch model not found: {src_pt}")

    model = YOLO(str(src_pt))
    exported = Path(
        model.export(
            format="onnx",
            imgsz=imgsz,
            opset=opset,
            simplify=False,
        )
    )
    dst_onnx.parent.mkdir(parents=True, exist_ok=True)
    if exported.resolve() != dst_onnx.resolve():
        shutil.move(str(exported), str(dst_onnx))

    return dst_onnx


if __name__ == "__main__":
    output_file = export_yolo_to_onnx()
    size_mb = output_file.stat().st_size / (1024 * 1024)
    print(f"Exported ONNX model to {output_file} ({size_mb:.2f} MB)")
