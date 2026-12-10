"""Custom alert audio playback engine built on pygame.mixer."""

from __future__ import annotations

import logging
from pathlib import Path
from types import TracebackType
from typing import Any, Optional

import pygame

from core.config import resource_path

logger = logging.getLogger(__name__)

ALERT_SLOTS: tuple[str, ...] = ("phone", "sleep", "absence")
SUPPORTED_AUDIO_EXTENSIONS: frozenset[str] = frozenset({".mp3", ".wav", ".ogg"})
DEFAULT_ALERT_REL_PATH = Path("assets") / "sounds" / "default_alert.wav"


def _clamp_volume(volume: float) -> float:
    """Clamp audio volume into [0.0, 1.0]."""
    return max(0.0, min(1.0, float(volume)))


class AudioManager:
    """Non-blocking custom sound manager with fallback tone and overlap protection."""

    def __init__(
        self,
        config: Optional[dict[str, Any]] = None,
        sounds: Optional[dict[str, Any]] = None,
        volume: Optional[float] = None,
    ) -> None:
        """Initialize pygame.mixer once and load configured sound paths and volume."""
        cfg = config if isinstance(config, dict) else {}
        cfg_sounds = cfg.get("sounds", {})
        if not isinstance(cfg_sounds, dict):
            cfg_sounds = {}
        merged_sounds = dict(cfg_sounds)
        if isinstance(sounds, dict):
            merged_sounds.update(sounds)

        self._sound_paths: dict[str, str] = {
            slot: str(merged_sounds.get(slot, "") or "").strip()
            for slot in ALERT_SLOTS
        }

        raw_volume = cfg.get("volume", 0.8) if volume is None else volume
        try:
            self.volume: float = _clamp_volume(float(raw_volume))
        except (TypeError, ValueError):
            self.volume = 0.8

        self._available: bool = False
        try:
            if not pygame.mixer.get_init():
                pygame.mixer.init()
            pygame.mixer.music.set_volume(self.volume)
            self._available = True
        except (pygame.error, OSError) as exc:
            logger.warning(
                "Audio mixer initialization failed (%s); continuing without audio.",
                exc,
            )

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> AudioManager:
        """Construct an AudioManager from a loaded configuration dictionary."""
        return cls(config=config)

    @property
    def is_available(self) -> bool:
        """Return True when pygame.mixer initialized cleanly."""
        return self._available

    @property
    def is_playing(self) -> bool:
        """Return True when pygame.mixer.music is actively playing a sound."""
        if not self._available:
            return False
        try:
            return bool(pygame.mixer.get_init() and pygame.mixer.music.get_busy())
        except pygame.error:
            return False

    def _default_sound_path(self) -> Optional[Path]:
        """Return the bundled default alert WAV path if present and non-empty."""
        default_path = resource_path(DEFAULT_ALERT_REL_PATH)
        if default_path.is_file() and default_path.stat().st_size > 0:
            return default_path
        logger.warning("Default fallback sound missing at %s.", default_path)
        return None

    def _resolve_custom_path(self, alert_type: str) -> Optional[Path]:
        """Validate and resolve a user-selected sound file path if configured."""
        raw_path = self._sound_paths.get(alert_type, "").strip()
        if not raw_path:
            return None

        candidate = Path(raw_path)
        if not candidate.is_absolute() and not candidate.is_file():
            candidate = resource_path(candidate)

        if candidate.suffix.lower() not in SUPPORTED_AUDIO_EXTENSIONS:
            logger.warning(
                "Unsupported audio format for '%s' (%s); using default tone.",
                alert_type,
                candidate,
            )
            return None

        if not candidate.is_file() or candidate.stat().st_size == 0:
            logger.warning(
                "Configured sound file for '%s' not found or empty (%s); using default tone.",
                alert_type,
                candidate,
            )
            return None

        return candidate

    def _play_with_fallback(self, alert_type: str) -> bool:
        """Load and play the slot's sound file, falling back to default_alert.wav on error."""
        if not self._available:
            return False

        custom_path = self._resolve_custom_path(alert_type)
        default_path = self._default_sound_path()
        candidates: list[Path] = []
        if custom_path is not None:
            candidates.append(custom_path)
        if default_path is not None and default_path not in candidates:
            candidates.append(default_path)

        for path in candidates:
            try:
                pygame.mixer.music.load(str(path))
                pygame.mixer.music.set_volume(self.volume)
                pygame.mixer.music.play()
                return True
            except pygame.error as exc:
                logger.warning(
                    "Failed to play '%s' from %s (%s); trying fallback if available.",
                    alert_type,
                    path,
                    exc,
                )
        return False

    def play_alert(self, alert_type: str) -> bool:
        """Play alert sound non-blockingly unless audio is already playing."""
        if not self._available:
            return False
        if alert_type not in ALERT_SLOTS:
            logger.warning("Unknown alert slot '%s'; ignoring play_alert.", alert_type)
            return False
        if self.is_playing:
            return False
        return self._play_with_fallback(alert_type)

    def test_sound(self, alert_type: str) -> bool:
        """Stop any current playback and immediately preview the requested alert slot."""
        if not self._available:
            return False
        if alert_type not in ALERT_SLOTS:
            logger.warning("Unknown alert slot '%s'; ignoring test_sound.", alert_type)
            return False
        self.stop()
        return self._play_with_fallback(alert_type)

    def stop(self) -> None:
        """Stop active audio playback gracefully."""
        if not self._available:
            return
        try:
            if pygame.mixer.get_init():
                pygame.mixer.music.stop()
        except pygame.error as exc:
            logger.warning("Error stopping audio playback: %s", exc)

    def set_volume(self, volume: float) -> float:
        """Clamp volume to [0.0, 1.0], store it, and apply immediately to mixer."""
        self.volume = _clamp_volume(volume)
        if self._available:
            try:
                if pygame.mixer.get_init():
                    pygame.mixer.music.set_volume(self.volume)
            except pygame.error as exc:
                logger.warning("Error setting audio volume: %s", exc)
        return self.volume

    def update_sound_path(self, alert_type: str, file_path: str | Path) -> None:
        """Update an alert slot's sound path in memory."""
        if alert_type not in ALERT_SLOTS:
            logger.warning(
                "Unknown alert slot '%s'; ignoring update_sound_path.", alert_type
            )
            return
        self._sound_paths[alert_type] = str(file_path).strip()

    def get_sound_path(self, alert_type: str) -> str:
        """Return the configured sound path string for an alert slot."""
        return self._sound_paths.get(alert_type, "")

    def close(self) -> None:
        """Stop active playback and shut down pygame.mixer cleanly."""
        self.stop()
        self._available = False
        if pygame.mixer.get_init():
            if hasattr(pygame.mixer.music, "unload"):
                try:
                    pygame.mixer.music.unload()
                except pygame.error:
                    pass
            try:
                pygame.mixer.quit()
            except pygame.error as exc:
                logger.warning("Error closing audio mixer: %s", exc)

    def __enter__(self) -> AudioManager:
        """Return this AudioManager on context manager entry."""
        return self

    def __exit__(
        self,
        exc_type: Optional[type[BaseException]],
        exc_val: Optional[BaseException],
        exc_tb: Optional[TracebackType],
    ) -> None:
        """Close the audio mixer on context manager exit."""
        self.close()
