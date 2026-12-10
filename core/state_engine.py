"""Debounce state machine and distraction priority resolver for StudyTutorAI."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Literal, Optional

MonitorState = Literal["IDLE", "PAUSED", "STUDYING", "PHONE", "SLEEP", "AWAY"]
AlertType = Literal["phone", "sleep", "absence"]


@dataclass(frozen=True)
class MonitorSnapshot:
    """Immutable snapshot of the monitor state emitted after each frame update."""

    state: MonitorState
    ear: Optional[float]
    phone_timer: float
    sleep_timer: float
    away_timer: float
    should_play_alert: Optional[AlertType]
    blink: Optional[float] = None


def _update_grace_timer(
    current_timer: float,
    last_active_time: Optional[float],
    is_active: bool,
    grace_sec: float,
    now: float,
) -> tuple[float, Optional[float]]:
    """Advance wall-clock timer when active and hold across brief flicker gaps."""
    if is_active:
        if last_active_time is None:
            return 0.0, now
        return current_timer + max(0.0, now - last_active_time), now

    if last_active_time is not None and (now - last_active_time) > grace_sec:
        return 0.0, None
    return current_timer, last_active_time


class StateEngine:
    """Tracks continuous distraction durations using monotonic wall-clock time."""

    def __init__(
        self,
        ear_threshold: float = 0.14,
        blink_threshold: float = 0.45,
        phone_delay_sec: float = 2.5,
        sleep_delay_sec: float = 3.5,
        absence_delay_sec: float = 8.0,
        alert_cooldown_sec: float = 5.0,
        phone_grace_sec: float = 1.0,
        sleep_grace_sec: float = 0.85,
    ) -> None:
        """Initialize threshold, debounce delay, grace-buffer, and cooldown settings."""
        self.ear_threshold: float = float(ear_threshold)
        self.blink_threshold: float = float(blink_threshold)
        self.phone_delay_sec: float = max(0.0, float(phone_delay_sec))
        self.sleep_delay_sec: float = max(0.0, float(sleep_delay_sec))
        self.absence_delay_sec: float = max(0.0, float(absence_delay_sec))
        self.alert_cooldown_sec: float = max(0.0, float(alert_cooldown_sec))
        self.phone_grace_sec: float = max(0.0, float(phone_grace_sec))
        self.sleep_grace_sec: float = max(0.0, float(sleep_grace_sec))

        self._paused: bool = False
        self._last_update_time: Optional[float] = None

        self._phone_timer: float = 0.0
        self._phone_last_seen_time: Optional[float] = None

        self._sleep_timer: float = 0.0
        self._sleep_last_closed_time: Optional[float] = None

        self._away_timer: float = 0.0
        self._away_active: bool = False

        self._last_alert_times: dict[AlertType, float] = {}
        self._current_state: MonitorState = "IDLE"

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> StateEngine:
        """Construct a StateEngine instance from a loaded configuration dict."""
        timers = config.get("timers", {})
        if not isinstance(timers, dict):
            timers = {}
        return cls(
            ear_threshold=float(config.get("ear_threshold", 0.14)),
            blink_threshold=float(config.get("blink_threshold", 0.45)),
            phone_delay_sec=float(timers.get("phone_delay_sec", 2.5)),
            sleep_delay_sec=float(timers.get("sleep_delay_sec", 3.5)),
            absence_delay_sec=float(timers.get("absence_delay_sec", 8.0)),
            alert_cooldown_sec=float(timers.get("alert_cooldown_sec", 5.0)),
        )

    @property
    def is_paused(self) -> bool:
        """Return True when monitoring is currently paused."""
        return self._paused

    def update_settings(self, config: dict[str, Any]) -> None:
        """Apply updated thresholds and delay timers from config without resetting state."""
        timers = config.get("timers", {})
        if not isinstance(timers, dict):
            timers = {}
        self.ear_threshold = float(config.get("ear_threshold", self.ear_threshold))
        self.blink_threshold = float(
            config.get("blink_threshold", self.blink_threshold)
        )
        self.phone_delay_sec = max(
            0.0, float(timers.get("phone_delay_sec", self.phone_delay_sec))
        )
        self.sleep_delay_sec = max(
            0.0, float(timers.get("sleep_delay_sec", self.sleep_delay_sec))
        )
        self.absence_delay_sec = max(
            0.0, float(timers.get("absence_delay_sec", self.absence_delay_sec))
        )
        self.alert_cooldown_sec = max(
            0.0, float(timers.get("alert_cooldown_sec", self.alert_cooldown_sec))
        )

    def set_paused(self, paused: bool) -> None:
        """Pause or resume monitoring; pausing immediately resets active timers."""
        self._paused = bool(paused)
        if self._paused:
            self._reset_timers()
            self._last_alert_times.clear()
            self._last_update_time = None
            self._current_state = "PAUSED"
        else:
            self._reset_timers()
            self._last_update_time = None
            self._current_state = "IDLE"

    def reset(self) -> None:
        """Reset all timers, cooldowns, and timestamps back to IDLE."""
        self._paused = False
        self._reset_timers()
        self._last_alert_times.clear()
        self._last_update_time = None
        self._current_state = "IDLE"

    def _reset_timers(self) -> None:
        """Zero out all distraction duration timers and grace state."""
        self._phone_timer = 0.0
        self._phone_last_seen_time = None
        self._sleep_timer = 0.0
        self._sleep_last_closed_time = None
        self._away_timer = 0.0
        self._away_active = False

    def _update_phone_timer(self, phone_detected: bool, now: float) -> None:
        """Advance phone timer while detected and preserve across brief gaps."""
        self._phone_timer, self._phone_last_seen_time = _update_grace_timer(
            self._phone_timer,
            self._phone_last_seen_time,
            bool(phone_detected),
            self.phone_grace_sec,
            now,
        )

    def _update_sleep_timer(
        self,
        face_detected: bool,
        avg_ear: Optional[float],
        avg_blink: Optional[float],
        now: float,
    ) -> None:
        """Advance sleep timer when blink or EAR indicates closed eyes, with 0.85s grace."""
        eyes_closed = bool(face_detected) and (
            (avg_blink is not None and avg_blink >= self.blink_threshold)
            or (avg_ear is not None and avg_ear < self.ear_threshold)
        )
        self._sleep_timer, self._sleep_last_closed_time = _update_grace_timer(
            self._sleep_timer,
            self._sleep_last_closed_time,
            eyes_closed,
            self.sleep_grace_sec,
            now,
        )

    def _update_away_timer(self, is_present: bool, dt: float) -> None:
        """Advance absence timer only when both face and person are absent."""
        if not is_present:
            if self._away_active:
                self._away_timer += dt
            else:
                self._away_active = True
                self._away_timer = 0.0
        else:
            self._away_active = False
            self._away_timer = 0.0

    def _resolve_state(self) -> MonitorState:
        """Resolve highest-priority active state per architecture priority order."""
        if self._away_timer >= self.absence_delay_sec:
            return "AWAY"
        if self._phone_timer >= self.phone_delay_sec:
            return "PHONE"
        if self._sleep_timer >= self.sleep_delay_sec:
            return "SLEEP"
        return "STUDYING"

    def _resolve_alert(self, state: MonitorState, now: float) -> Optional[AlertType]:
        """Emit alert event when threshold is active and cooldown has elapsed."""
        state_to_alert: dict[MonitorState, AlertType] = {
            "AWAY": "absence",
            "PHONE": "phone",
            "SLEEP": "sleep",
        }
        alert_type = state_to_alert.get(state)
        if alert_type is None:
            self._last_alert_times.clear()
            return None

        last_sent = self._last_alert_times.get(alert_type)
        if last_sent is None or (now - last_sent) >= self.alert_cooldown_sec:
            self._last_alert_times[alert_type] = now
            return alert_type
        return None

    def update(
        self,
        *,
        face_detected: bool,
        person_detected: bool,
        phone_detected: bool,
        avg_ear: Optional[float],
        avg_blink: Optional[float] = None,
        now: Optional[float] = None,
    ) -> MonitorSnapshot:
        """Update timers from frame detections and return a MonitorSnapshot."""
        current_time = time.monotonic() if now is None else float(now)

        if self._paused:
            self._current_state = "PAUSED"
            return MonitorSnapshot(
                state="PAUSED",
                ear=avg_ear,
                blink=avg_blink,
                phone_timer=0.0,
                sleep_timer=0.0,
                away_timer=0.0,
                should_play_alert=None,
            )

        dt = (
            0.0
            if self._last_update_time is None
            else max(0.0, current_time - self._last_update_time)
        )
        self._last_update_time = current_time

        is_present = bool(face_detected or person_detected)
        self._update_away_timer(is_present=is_present, dt=dt)
        self._update_phone_timer(phone_detected=bool(phone_detected), now=current_time)
        self._update_sleep_timer(
            face_detected=bool(face_detected),
            avg_ear=avg_ear,
            avg_blink=avg_blink,
            now=current_time,
        )

        state = self._resolve_state()
        self._current_state = state
        should_play_alert = self._resolve_alert(state=state, now=current_time)

        return MonitorSnapshot(
            state=state,
            ear=avg_ear,
            blink=avg_blink,
            phone_timer=round(self._phone_timer, 3),
            sleep_timer=round(self._sleep_timer, 3),
            away_timer=round(self._away_timer, 3),
            should_play_alert=should_play_alert,
        )
