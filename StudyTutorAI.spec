# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller specification for StudyTutorAI (--onedir --noconsole)."""

import json
import sys
from pathlib import Path

from PyInstaller.utils.hooks import (
    collect_data_files,
    collect_dynamic_libs,
    collect_submodules,
)

PROJECT_ROOT = Path(SPECPATH).resolve()
sys.path.insert(0, str(PROJECT_ROOT))
from core.config import DEFAULT_CONFIG  # noqa: E402

# Generate a sanitized default config.json template without personal local paths
SANITIZED_DIR = PROJECT_ROOT / "build" / "sanitized_config"
SANITIZED_DIR.mkdir(parents=True, exist_ok=True)
SANITIZED_CONFIG = SANITIZED_DIR / "config.json"
SANITIZED_CONFIG.write_text(
    json.dumps(DEFAULT_CONFIG, indent=2) + "\n",
    encoding="utf-8",
)

datas = [
    (str(PROJECT_ROOT / "assets" / "models" / "face_landmarker.task"), "assets/models"),
    (str(PROJECT_ROOT / "assets" / "models" / "yolo11s.onnx"), "assets/models"),
    (str(PROJECT_ROOT / "assets" / "sounds" / "default_alert.wav"), "assets/sounds"),
    (str(PROJECT_ROOT / "assets" / "icon.ico"), "assets"),
    (str(SANITIZED_CONFIG), "."),
]
datas += collect_data_files("customtkinter")
datas += collect_data_files("mediapipe")
datas += collect_data_files("onnxruntime")

binaries = []
binaries += collect_dynamic_libs("mediapipe")
binaries += collect_dynamic_libs("onnxruntime")

hiddenimports = [
    "PIL._tkinter_finder",
    "pystray._win32",
    "onnxruntime",
    "mediapipe.tasks.python.vision",
]
hiddenimports += collect_submodules("customtkinter")

excludes = [
    "torch",
    "torchvision",
    "ultralytics",
    "scipy",
    "pandas",
    "IPython",
    "pytest",
    "polars",
    "sympy",
    "onnx",
    "tkinter.test",
]

a = Analysis(
    [str(PROJECT_ROOT / "main.py")],
    pathex=[str(PROJECT_ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="StudyTutorAI",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(PROJECT_ROOT / "assets" / "icon.ico"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="StudyTutorAI",
)
