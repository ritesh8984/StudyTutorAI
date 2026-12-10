"""Configuration management and PyInstaller-safe path helpers for StudyTutorAI."""

from __future__ import annotations

import copy
import json
import logging
import os
import sys
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

MIN_TARGET_FPS = 5
MAX_TARGET_FPS = 30
DEFAULT_TARGET_FPS = 15

DEFAULT_CONFIG: dict[str, Any] = {
    "camera_index": 0,
    "frame_width": 640,
    "frame_height": 480,
    "target_fps": DEFAULT_TARGET_FPS,
    "yolo_frame_stride": 4,
    "ear_threshold": 0.14,
    "blink_threshold": 0.45,
    "phone_confidence": 0.25,
    "person_confidence": 0.45,
    "timers": {
        "phone_delay_sec": 2.5,
        "sleep_delay_sec": 3.5,
        "absence_delay_sec": 8.0,
        "alert_cooldown_sec": 5.0,
    },
    "sounds": {
        "phone": "",
        "sleep": "",
        "absence": "",
    },
    "volume": 0.8,
    "show_preview": True,
    "show_ai_overlay": False,
}


def get_app_root() -> Path:
    """Return the writable application root directory.

    Uses ``%APPDATA%/StudyTutorAI`` when packaged as a frozen Windows ``.exe``
    so configuration remains writable, and the repository root in development.
    """
    if getattr(sys, "frozen", False):
        appdata = os.environ.get("APPDATA")
        if appdata:
            return Path(appdata) / "StudyTutorAI"
        return Path.home() / "AppData" / "Roaming" / "StudyTutorAI"
    return Path(__file__).resolve().parent.parent


def resource_path(relative_path: str | Path) -> Path:
    """Resolve a bundled asset path safely in development and PyInstaller builds."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base / Path(relative_path)


def clamp_target_fps(value: Any, default: int = DEFAULT_TARGET_FPS) -> int:
    """Clamp target_fps safely to an integer within [MIN_TARGET_FPS, MAX_TARGET_FPS]."""
    if isinstance(value, bool):
        return default
    try:
        parsed = int(round(float(value)))
    except (TypeError, ValueError):
        return default
    if parsed != parsed:  # defensive NaN guard
        return default
    return max(MIN_TARGET_FPS, min(MAX_TARGET_FPS, parsed))


def _resolve_config_path(path: Path | str) -> Path:
    """Resolve relative config paths against the application root."""
    candidate = Path(path)
    if candidate.is_absolute():
        return candidate
    return get_app_root() / candidate


def _deep_merge(defaults: dict[str, Any], overrides: dict[str, Any]) -> dict[str, Any]:
    """Recursively merge user overrides onto default settings without mutating inputs."""
    merged = copy.deepcopy(defaults)
    for key, value in overrides.items():
        if key in merged and isinstance(merged[key], dict):
            if isinstance(value, dict):
                merged[key] = _deep_merge(merged[key], value)
            else:
                logger.warning(
                    "Ignoring invalid non-object value for config section '%s'.", key
                )
        else:
            merged[key] = copy.deepcopy(value)
    return merged


def _seed_frozen_config(config_path: Path, template_name: str) -> dict[str, Any]:
    """Seed writable user config on first frozen launch from bundled defaults."""
    seeded = copy.deepcopy(DEFAULT_CONFIG)
    bundled_template = resource_path(template_name)
    if bundled_template.is_file():
        try:
            parsed = json.loads(bundled_template.read_text(encoding="utf-8"))
            if isinstance(parsed, dict):
                seeded = _deep_merge(DEFAULT_CONFIG, parsed)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            logger.warning("Ignoring invalid bundled config template (%s).", exc)

    seeded["target_fps"] = clamp_target_fps(seeded.get("target_fps"))
    try:
        save_config(seeded, config_path)
    except OSError as exc:
        logger.warning("Could not seed user config at %s (%s).", config_path, exc)
    return seeded


def load_config(path: Path | str = "config.json") -> dict[str, Any]:
    """Load configuration from JSON, deep-merging missing keys from DEFAULT_CONFIG.

    In frozen mode, seeds ``%APPDATA%/StudyTutorAI/config.json`` on first launch
    from the bundled default template. Falls back cleanly to DEFAULT_CONFIG if
    the file is missing, unreadable, or contains invalid JSON.
    """
    config_path = _resolve_config_path(path)
    if not config_path.exists():
        if getattr(sys, "frozen", False):
            return _seed_frozen_config(config_path, Path(path).name)
        logger.info("Config file not found at %s; using defaults.", config_path)
        return copy.deepcopy(DEFAULT_CONFIG)

    try:
        raw_text = config_path.read_text(encoding="utf-8")
        parsed = json.loads(raw_text)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        logger.warning(
            "Failed to read config from %s (%s); falling back to defaults.",
            config_path,
            exc,
        )
        return copy.deepcopy(DEFAULT_CONFIG)

    if not isinstance(parsed, dict):
        logger.warning(
            "Config root in %s must be a JSON object; falling back to defaults.",
            config_path,
        )
        return copy.deepcopy(DEFAULT_CONFIG)

    merged = _deep_merge(DEFAULT_CONFIG, parsed)
    merged["target_fps"] = clamp_target_fps(merged.get("target_fps"))
    return merged


def save_config(config: dict[str, Any], path: Path | str = "config.json") -> None:
    """Persist configuration as formatted JSON, ensuring default keys exist."""
    config_path = _resolve_config_path(path)
    config_path.parent.mkdir(parents=True, exist_ok=True)
    normalized = _deep_merge(DEFAULT_CONFIG, config)
    normalized["target_fps"] = clamp_target_fps(normalized.get("target_fps"))

    temp_path = config_path.with_suffix(f"{config_path.suffix}.tmp")
    payload = json.dumps(normalized, indent=2) + "\n"
    try:
        temp_path.write_text(payload, encoding="utf-8")
        os.replace(temp_path, config_path)
    except OSError:
        if temp_path.exists():
            temp_path.unlink(missing_ok=True)
        raise


class ConfigManager:
    """Stateful helper around load_config and save_config."""

    def __init__(self, path: Path | str = "config.json") -> None:
        """Initialize the manager for the given config file path."""
        self.path: Path = _resolve_config_path(path)
        self.data: dict[str, Any] = load_config(self.path)

    def reload(self) -> dict[str, Any]:
        """Reload configuration from disk and return the merged dictionary."""
        self.data = load_config(self.path)
        return self.data

    def save(self) -> None:
        """Write the current in-memory configuration to disk."""
        save_config(self.data, self.path)
