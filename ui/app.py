"""Restrained Windows 11 / Linear-inspired dark desktop UI for StudyTutorAI."""

from __future__ import annotations

import copy
import ctypes
import sys
import time
import tkinter.font as tkfont
from pathlib import Path
from tkinter import filedialog
from typing import Any, Callable, Optional

import customtkinter as ctk
from PIL import Image, ImageTk

from core.config import (
    MAX_TARGET_FPS,
    MIN_TARGET_FPS,
    clamp_target_fps,
    load_config,
    resource_path,
    save_config,
)
from core.monitor_service import MonitorService, ServiceStatus
from ui.tray import SystemTray, create_tray_icon_image

# Restrained Windows 11 / Linear dark palette
CANVAS_BG = "#0D0F12"
CARD_BG = "#14171D"
CARD_BORDER = "#232833"
ROW_BG = "#1A1E26"
ROW_BORDER = "#252B36"
VIEWPORT_BG = "#0A0C0F"
VIEWPORT_BORDER = "#1E232C"

TEXT_PRIMARY = "#F3F4F6"
TEXT_SECONDARY = "#8B949E"
TEXT_KICKER = "#7D8590"
TEXT_DISABLED = "#525B6B"

ACCENT = "#4F7DF3"
ACCENT_HOVER = "#3B68E0"
ACCENT_SOFT_BG = "#19243B"
ACCENT_SOFT_BORDER = "#27395E"
ACCENT_SOFT_HOVER = "#213050"
ACCENT_SOFT_TEXT = "#7DA4FF"

BTN_SECONDARY_BG = "#1D222B"
BTN_SECONDARY_HOVER = "#262C38"
BTN_SECONDARY_BORDER = "#2D3442"
BTN_GHOST_BG = "#222732"
BTN_GHOST_HOVER = "#2B313F"
BTN_GHOST_BORDER = "#2E3543"
BTN_DISABLED_BG = "#1B1F27"
BTN_DISABLED_BORDER = "#232833"

BTN_STOP_BG = "#261619"
BTN_STOP_HOVER = "#381C21"
BTN_STOP_BORDER = "#5C242B"
BTN_STOP_TEXT = "#F87171"

SLIDER_TRACK = "#252B36"

POLL_INTERVAL_MS = 66
SAVE_DEBOUNCE_MS = 250

# Tinted semantic status pills: (label, fill, border, text)
STATUS_PILL_STYLES: dict[str, tuple[str, str, str, str]] = {
    "IDLE": ("● Idle", "#1B1F27", "#2E3543", "#9CA3AF"),
    "LOADING": ("● Loading...", "#122138", "#1E447A", "#60A5FA"),
    "PAUSED": ("● Paused", "#1B1F27", "#2E3543", "#9CA3AF"),
    "STUDYING": ("● Studying", "#10281D", "#1E563B", "#4ADE80"),
    "PHONE": ("● Phone Detected", "#2C1F0E", "#6B4414", "#FBBF24"),
    "SLEEP": ("● Drowsy", "#2D1418", "#6E222B", "#F87171"),
    "AWAY": ("● Away", "#122138", "#1E447A", "#60A5FA"),
    "ERROR": ("● Camera Error", "#2D1418", "#6E222B", "#F87171"),
}

SOUND_SLOTS: tuple[tuple[str, str], ...] = (
    ("phone", "Phone Detected"),
    ("sleep", "Sleeping / Eyes Closed"),
    ("absence", "Left Seat / Away"),
)


def _pick_font_family(candidates: tuple[str, ...], available: set[str]) -> str:
    """Return the first installed font family from candidates, or the final fallback."""
    for name in candidates:
        if name in available:
            return name
    return candidates[-1]


def _format_sound_name(raw_path: str) -> str:
    """Format a configured sound file path into a compact display filename."""
    cleaned = str(raw_path or "").strip()
    if not cleaned:
        return "Default Tone"
    name = Path(cleaned).name or cleaned
    if len(name) > 22:
        return f"{name[:19]}..."
    return name


def _format_duration(seconds: float) -> str:
    """Format elapsed seconds as HH:MM:SS."""
    whole = max(0, int(seconds))
    hours, rem = divmod(whole, 3600)
    minutes, secs = divmod(rem, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def _format_fps_label(fps: int) -> str:
    """Format Target FPS readout with a subtle performance hint."""
    clamped = clamp_target_fps(fps)
    if clamped <= 10:
        hint = "Low CPU"
    elif clamped <= 18:
        hint = "Balanced"
    else:
        hint = "Smooth"
    return f"{clamped} FPS · {hint}"


class StudyTutorApp(ctk.CTk):
    """Main dark-mode desktop window coordinating MonitorService and SystemTray."""

    def __init__(self, config_path: Path | str = "config.json") -> None:
        """Initialize theme, Windows DWM dark chrome, layout, tray, and UI poll loop."""
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("dark-blue")
        super().__init__(fg_color=CANVAS_BG)

        available_fonts = set(tkfont.families())
        self._ui_font: str = _pick_font_family(
            ("Segoe UI Variable Text", "Segoe UI Variable", "Segoe UI"),
            available_fonts,
        )
        self._mono_font: str = _pick_font_family(
            ("Cascadia Mono", "Consolas"),
            available_fonts,
        )

        self._config_path: Path = Path(config_path)
        self._config: dict[str, Any] = load_config(self._config_path)
        self._service = MonitorService(config=self._config)

        self._is_quitting: bool = False
        self._is_hidden_to_tray: bool = False
        self._poll_after_id: Optional[str] = None
        self._save_after_id: Optional[str] = None

        self._session_elapsed_sec: float = 0.0
        self._last_timer_tick: Optional[float] = None
        self._blank_ctk_image: ctk.CTkImage = ctk.CTkImage(
            light_image=Image.new("RGB", (2, 2), (10, 12, 15)),
            size=(2, 2),
        )
        self._preview_ctk_image: Optional[ctk.CTkImage] = None
        self._window_icon_photo: Optional[ImageTk.PhotoImage] = None

        self._sound_labels: dict[str, ctk.CTkLabel] = {}
        self._timer_value_labels: dict[str, ctk.CTkLabel] = {}
        self._timer_sliders: dict[str, ctk.CTkSlider] = {}
        self._stat_labels: dict[str, ctk.CTkLabel] = {}

        self._configure_window()
        self._build_layout()
        self._apply_initial_controls()

        self._tray = SystemTray(
            on_open=lambda: self._schedule_on_ui(self.restore_from_tray),
            on_toggle_pause=lambda: self._schedule_on_ui(self.toggle_pause_resume),
            on_quit=lambda: self._schedule_on_ui(self.quit_app),
        )
        self._tray.start()

        self.protocol("WM_DELETE_WINDOW", self._on_close_requested)
        self.bind("<space>", self._on_space_key)
        self._poll_after_id = self.after(self._get_poll_interval_ms(), self._poll_ui)

    def _apply_windows_dark_titlebar(self) -> None:
        """Apply native Windows 10/11 DWM dark titlebar and matching caption color."""
        if not sys.platform.startswith("win"):
            return
        try:
            self.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(self.winfo_id()) or self.winfo_id()
            dwmapi = ctypes.windll.dwmapi
            dark_mode = ctypes.c_int(1)
            res = dwmapi.DwmSetWindowAttribute(
                hwnd, 20, ctypes.byref(dark_mode), ctypes.sizeof(dark_mode)
            )
            if res != 0:
                dwmapi.DwmSetWindowAttribute(
                    hwnd, 19, ctypes.byref(dark_mode), ctypes.sizeof(dark_mode)
                )
            # Match caption bar to CANVAS_BG (#0D0F12 -> COLORREF 0x00120F0D) on Win 11
            caption_color = ctypes.c_int(0x00120F0D)
            dwmapi.DwmSetWindowAttribute(
                hwnd, 35, ctypes.byref(caption_color), ctypes.sizeof(caption_color)
            )
        except Exception:
            pass

    def _configure_window(self) -> None:
        """Configure window title, geometry, bounds, dark titlebar, and custom icon."""
        self.title("StudyTutorAI")
        self.geometry("1040x660")
        self.minsize(920, 600)
        self.configure(fg_color=CANVAS_BG)
        try:
            ico_path = resource_path("assets/icon.ico")
            if ico_path.is_file():
                self.iconbitmap(default=str(ico_path))
            self._window_icon_photo = ImageTk.PhotoImage(create_tray_icon_image(32))
            self.iconphoto(True, self._window_icon_photo)
        except Exception:
            pass
        self._apply_windows_dark_titlebar()

    def _build_layout(self) -> None:
        """Build top header bar and balanced 55%/45% static two-column workspace."""
        self.grid_columnconfigure(0, weight=55, uniform="main_cols")
        self.grid_columnconfigure(1, weight=45, uniform="main_cols")
        self.grid_rowconfigure(1, weight=1)

        self._build_header()
        self._build_left_panel()
        self._build_right_panel()

    def _build_header(self) -> None:
        """Create sleek 56px header with title/subtitle, tinted status pill, timer & Tray."""
        header = ctk.CTkFrame(
            self,
            fg_color=CARD_BG,
            border_width=1,
            border_color=CARD_BORDER,
            corner_radius=12,
            height=56,
        )
        header.grid(
            row=0, column=0, columnspan=2, sticky="ew", padx=16, pady=(16, 12)
        )
        header.grid_columnconfigure(0, weight=1)
        header.grid_columnconfigure(1, weight=1)
        header.grid_columnconfigure(2, weight=1)
        header.grid_propagate(False)

        brand_box = ctk.CTkFrame(header, fg_color="transparent")
        brand_box.grid(row=0, column=0, sticky="w", padx=16)

        ctk.CTkLabel(
            brand_box,
            text="StudyTutorAI",
            font=ctk.CTkFont(family=self._ui_font, size=16, weight="bold"),
            text_color=TEXT_PRIMARY,
        ).pack(side="left")

        ctk.CTkLabel(
            brand_box,
            text="  ·  Focus Monitor",
            font=ctk.CTkFont(family=self._ui_font, size=12),
            text_color=TEXT_SECONDARY,
        ).pack(side="left", pady=(1, 0))

        self._status_pill = ctk.CTkFrame(
            header,
            fg_color="#1B1F27",
            border_width=1,
            border_color="#2E3543",
            corner_radius=14,
            height=28,
        )
        self._status_pill.grid(row=0, column=1)
        self._status_pill.grid_propagate(False)
        self._status_pill.configure(width=160)

        self._status_label = ctk.CTkLabel(
            self._status_pill,
            text="● Idle",
            font=ctk.CTkFont(family=self._ui_font, size=12, weight="bold"),
            text_color="#9CA3AF",
        )
        self._status_label.place(relx=0.5, rely=0.5, anchor="center")

        right_box = ctk.CTkFrame(header, fg_color="transparent")
        right_box.grid(row=0, column=2, sticky="e", padx=16)

        self._timer_label = ctk.CTkLabel(
            right_box,
            text="00:00:00",
            font=ctk.CTkFont(family=self._mono_font, size=16, weight="bold"),
            text_color=TEXT_PRIMARY,
        )
        self._timer_label.pack(side="left", padx=(0, 12))

        self._tray_btn = ctk.CTkButton(
            right_box,
            text="Tray",
            width=62,
            height=28,
            corner_radius=7,
            fg_color=BTN_SECONDARY_BG,
            hover_color=BTN_SECONDARY_HOVER,
            border_width=1,
            border_color=BTN_SECONDARY_BORDER,
            text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(family=self._ui_font, size=12),
            command=self.minimize_to_tray,
        )
        self._tray_btn.pack(side="left")

    def _build_left_panel(self) -> None:
        """Create camera viewport card, toggles, footer metrics, action buttons & stats."""
        left_card = ctk.CTkFrame(
            self,
            fg_color=CARD_BG,
            border_width=1,
            border_color=CARD_BORDER,
            corner_radius=12,
        )
        left_card.grid(row=1, column=0, sticky="nsew", padx=(16, 6), pady=(0, 16))
        left_card.grid_columnconfigure(0, weight=1)
        left_card.grid_rowconfigure(0, weight=1)

        self._preview_container = ctk.CTkFrame(
            left_card,
            fg_color=VIEWPORT_BG,
            border_width=1,
            border_color=VIEWPORT_BORDER,
            corner_radius=10,
        )
        self._preview_container.grid(
            row=0, column=0, sticky="nsew", padx=14, pady=(14, 10)
        )
        self._preview_container.grid_propagate(False)
        self._preview_container.grid_columnconfigure(0, weight=1)
        self._preview_container.grid_rowconfigure(0, weight=1)

        self._preview_image_label = ctk.CTkLabel(
            self._preview_container,
            text="",
            image=self._blank_ctk_image,
        )
        self._preview_status_label = ctk.CTkLabel(
            self._preview_container,
            text="Camera Preview Ready\nClick Start Monitoring to begin",
            font=ctk.CTkFont(family=self._ui_font, size=13),
            text_color=TEXT_SECONDARY,
            justify="center",
        )
        self._preview_status_label.grid(row=0, column=0, sticky="nsew", padx=12, pady=12)

        meta_row = ctk.CTkFrame(left_card, fg_color="transparent")
        meta_row.grid(row=1, column=0, sticky="ew", padx=14, pady=(0, 8))
        meta_row.grid_columnconfigure(2, weight=1)

        self._preview_switch = ctk.CTkSwitch(
            meta_row,
            text="Camera Preview",
            font=ctk.CTkFont(family=self._ui_font, size=12),
            text_color=TEXT_PRIMARY,
            progress_color=ACCENT,
            button_color=TEXT_PRIMARY,
            button_hover_color="#FFFFFF",
            switch_width=36,
            switch_height=18,
            command=self._on_preview_toggled,
        )
        self._preview_switch.grid(row=0, column=0, sticky="w", padx=(0, 14))

        self._overlay_switch = ctk.CTkSwitch(
            meta_row,
            text="AI Overlay",
            font=ctk.CTkFont(family=self._ui_font, size=12),
            text_color=TEXT_SECONDARY,
            progress_color=ACCENT,
            button_color=TEXT_PRIMARY,
            button_hover_color="#FFFFFF",
            switch_width=36,
            switch_height=18,
            command=self._on_overlay_toggled,
        )
        self._overlay_switch.grid(row=0, column=1, sticky="w")

        self._metrics_label = ctk.CTkLabel(
            meta_row,
            text="-- fps · Blink -- · EAR --",
            height=16,
            font=ctk.CTkFont(family=self._mono_font, size=11),
            text_color=TEXT_KICKER,
        )
        self._metrics_label.grid(
            row=1, column=0, columnspan=3, sticky="w", pady=(5, 0)
        )

        btn_row = ctk.CTkFrame(left_card, fg_color="transparent")
        btn_row.grid(row=2, column=0, sticky="ew", padx=14, pady=(0, 10))
        for col in range(3):
            btn_row.grid_columnconfigure(col, weight=1)

        self._start_btn = ctk.CTkButton(
            btn_row,
            text="Start Monitoring",
            fg_color=ACCENT,
            hover_color=ACCENT_HOVER,
            text_color="#FFFFFF",
            border_width=0,
            corner_radius=8,
            font=ctk.CTkFont(family=self._ui_font, size=13, weight="bold"),
            height=36,
            command=self.start_monitoring,
        )
        self._start_btn.grid(row=0, column=0, sticky="ew", padx=(0, 6))

        self._pause_btn = ctk.CTkButton(
            btn_row,
            text="Pause",
            fg_color=BTN_DISABLED_BG,
            hover_color=BTN_SECONDARY_HOVER,
            border_width=1,
            border_color=BTN_DISABLED_BORDER,
            text_color=TEXT_DISABLED,
            corner_radius=8,
            font=ctk.CTkFont(family=self._ui_font, size=13),
            height=36,
            state="disabled",
            command=self.toggle_pause_resume,
        )
        self._pause_btn.grid(row=0, column=1, sticky="ew", padx=4)

        self._stop_btn = ctk.CTkButton(
            btn_row,
            text="Stop",
            fg_color=BTN_DISABLED_BG,
            hover_color=BTN_STOP_HOVER,
            border_width=1,
            border_color=BTN_DISABLED_BORDER,
            text_color=TEXT_DISABLED,
            corner_radius=8,
            font=ctk.CTkFont(family=self._ui_font, size=13),
            height=36,
            state="disabled",
            command=self.stop_monitoring,
        )
        self._stop_btn.grid(row=0, column=2, sticky="ew", padx=(6, 0))

        stats_row = ctk.CTkFrame(left_card, fg_color="transparent")
        stats_row.grid(row=3, column=0, sticky="ew", padx=14, pady=(0, 14))
        for col in range(3):
            stats_row.grid_columnconfigure(col, weight=1)

        stat_specs = (
            ("phone", "Phone: 0", (0, 5)),
            ("sleep", "Sleep: 0", 4),
            ("absence", "Away: 0", (5, 0)),
        )
        for col_idx, (slot, initial_text, pad_x) in enumerate(stat_specs):
            pill = ctk.CTkFrame(
                stats_row,
                fg_color=ROW_BG,
                border_width=1,
                border_color=ROW_BORDER,
                corner_radius=8,
                height=30,
            )
            pill.grid(row=0, column=col_idx, sticky="ew", padx=pad_x)
            pill.grid_propagate(False)

            lbl = ctk.CTkLabel(
                pill,
                text=initial_text,
                font=ctk.CTkFont(family=self._mono_font, size=11),
                text_color=TEXT_SECONDARY,
            )
            lbl.place(relx=0.5, rely=0.5, anchor="center")
            self._stat_labels[slot] = lbl

    def _build_right_panel(self) -> None:
        """Create static, scrollbar-free right column for Alert Sounds and Timing."""
        right_panel = ctk.CTkFrame(self, fg_color="transparent")
        right_panel.grid(row=1, column=1, sticky="nsew", padx=(6, 16), pady=(0, 16))
        right_panel.grid_columnconfigure(0, weight=1)
        right_panel.grid_rowconfigure(0, weight=1)
        right_panel.grid_rowconfigure(1, weight=1)

        sounds_card = ctk.CTkFrame(
            right_panel,
            fg_color=CARD_BG,
            border_width=1,
            border_color=CARD_BORDER,
            corner_radius=12,
        )
        sounds_card.grid(row=0, column=0, sticky="nsew", pady=(0, 12))
        sounds_card.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            sounds_card,
            text="ALERT SOUNDS",
            height=16,
            font=ctk.CTkFont(family=self._ui_font, size=11, weight="bold"),
            text_color=TEXT_KICKER,
        ).grid(row=0, column=0, sticky="w", padx=14, pady=(12, 8))

        for idx, (slot, title) in enumerate(SOUND_SLOTS, start=1):
            row = ctk.CTkFrame(
                sounds_card,
                fg_color=ROW_BG,
                border_width=1,
                border_color=ROW_BORDER,
                corner_radius=8,
            )
            row.grid(row=idx, column=0, sticky="ew", padx=14, pady=(0, 6))
            row.grid_columnconfigure(0, weight=1)

            info_col = ctk.CTkFrame(row, fg_color="transparent")
            info_col.grid(row=0, column=0, sticky="w", padx=10, pady=6)

            ctk.CTkLabel(
                info_col,
                text=title,
                height=16,
                font=ctk.CTkFont(family=self._ui_font, size=12, weight="bold"),
                text_color=TEXT_PRIMARY,
            ).pack(anchor="w")

            file_lbl = ctk.CTkLabel(
                info_col,
                text="Default Tone",
                height=14,
                font=ctk.CTkFont(family=self._ui_font, size=11),
                text_color=TEXT_SECONDARY,
            )
            file_lbl.pack(anchor="w")
            self._sound_labels[slot] = file_lbl

            ctk.CTkButton(
                row,
                text="Choose File",
                width=84,
                height=26,
                corner_radius=6,
                fg_color=BTN_GHOST_BG,
                hover_color=BTN_GHOST_HOVER,
                border_width=1,
                border_color=BTN_GHOST_BORDER,
                text_color=TEXT_PRIMARY,
                font=ctk.CTkFont(family=self._ui_font, size=11),
                command=lambda s=slot: self._on_choose_sound(s),
            ).grid(row=0, column=1, padx=(4, 4))

            ctk.CTkButton(
                row,
                text="Test",
                width=48,
                height=26,
                corner_radius=6,
                fg_color=ACCENT_SOFT_BG,
                hover_color=ACCENT_SOFT_HOVER,
                border_width=1,
                border_color=ACCENT_SOFT_BORDER,
                text_color=ACCENT_SOFT_TEXT,
                font=ctk.CTkFont(family=self._ui_font, size=11, weight="bold"),
                command=lambda s=slot: self._on_test_sound(s),
            ).grid(row=0, column=2, padx=(0, 8))

        vol_row = ctk.CTkFrame(sounds_card, fg_color="transparent")
        vol_row.grid(row=4, column=0, sticky="ew", padx=14, pady=(4, 12))
        vol_row.grid_columnconfigure(0, weight=1)

        vol_header = ctk.CTkFrame(vol_row, fg_color="transparent")
        vol_header.grid(row=0, column=0, sticky="ew")
        vol_header.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            vol_header,
            text="Master Volume",
            height=16,
            font=ctk.CTkFont(family=self._ui_font, size=12),
            text_color=TEXT_PRIMARY,
        ).grid(row=0, column=0, sticky="w")

        self._volume_label = ctk.CTkLabel(
            vol_header,
            text="80%",
            height=16,
            font=ctk.CTkFont(family=self._mono_font, size=12),
            text_color=TEXT_SECONDARY,
        )
        self._volume_label.grid(row=0, column=1, sticky="e")

        self._volume_slider = ctk.CTkSlider(
            vol_row,
            from_=0,
            to=100,
            number_of_steps=100,
            fg_color=SLIDER_TRACK,
            progress_color=ACCENT,
            button_color=ACCENT,
            button_hover_color=ACCENT_HOVER,
            height=15,
            command=self._on_volume_changed,
        )
        self._volume_slider.grid(row=1, column=0, sticky="ew", pady=(4, 0))

        timers_card = ctk.CTkFrame(
            right_panel,
            fg_color=CARD_BG,
            border_width=1,
            border_color=CARD_BORDER,
            corner_radius=12,
        )
        timers_card.grid(row=1, column=0, sticky="nsew")
        timers_card.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            timers_card,
            text="DETECTION TIMING",
            height=16,
            font=ctk.CTkFont(family=self._ui_font, size=11, weight="bold"),
            text_color=TEXT_KICKER,
        ).grid(row=0, column=0, sticky="w", padx=14, pady=(10, 4))

        slider_specs = (
            ("phone_delay_sec", "Phone Delay", 1.0, 10.0, 90),
            ("sleep_delay_sec", "Sleep Delay", 1.5, 10.0, 85),
            ("absence_delay_sec", "Away Delay", 3.0, 30.0, 54),
            ("alert_cooldown_sec", "Alert Cooldown", 2.0, 20.0, 36),
        )
        for row_idx, (key, title, min_v, max_v, steps) in enumerate(
            slider_specs, start=1
        ):
            item = ctk.CTkFrame(timers_card, fg_color="transparent")
            item.grid(
                row=row_idx,
                column=0,
                sticky="ew",
                padx=14,
                pady=(1, 4),
            )
            item.grid_columnconfigure(0, weight=1)

            top = ctk.CTkFrame(item, fg_color="transparent")
            top.grid(row=0, column=0, sticky="ew")
            top.grid_columnconfigure(0, weight=1)

            ctk.CTkLabel(
                top,
                text=title,
                height=16,
                font=ctk.CTkFont(family=self._ui_font, size=12),
                text_color=TEXT_PRIMARY,
            ).grid(row=0, column=0, sticky="w")

            val_lbl = ctk.CTkLabel(
                top,
                text="0.0s",
                height=16,
                font=ctk.CTkFont(family=self._mono_font, size=12),
                text_color=TEXT_SECONDARY,
            )
            val_lbl.grid(row=0, column=1, sticky="e")
            self._timer_value_labels[key] = val_lbl

            slider = ctk.CTkSlider(
                item,
                from_=min_v,
                to=max_v,
                number_of_steps=steps,
                fg_color=SLIDER_TRACK,
                progress_color=ACCENT,
                button_color=ACCENT,
                button_hover_color=ACCENT_HOVER,
                height=14,
                command=lambda val, k=key: self._on_timer_changed(k, val),
            )
            slider.grid(row=1, column=0, sticky="ew", pady=(2, 0))
            self._timer_sliders[key] = slider

        fps_item = ctk.CTkFrame(timers_card, fg_color="transparent")
        fps_item.grid(
            row=len(slider_specs) + 1,
            column=0,
            sticky="ew",
            padx=14,
            pady=(2, 10),
        )
        fps_item.grid_columnconfigure(0, weight=1)

        fps_top = ctk.CTkFrame(fps_item, fg_color="transparent")
        fps_top.grid(row=0, column=0, sticky="ew")
        fps_top.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            fps_top,
            text="Target FPS",
            height=16,
            font=ctk.CTkFont(family=self._ui_font, size=12),
            text_color=TEXT_PRIMARY,
        ).grid(row=0, column=0, sticky="w")

        self._fps_value_label = ctk.CTkLabel(
            fps_top,
            text="15 FPS · Balanced",
            height=16,
            font=ctk.CTkFont(family=self._mono_font, size=12),
            text_color=TEXT_SECONDARY,
        )
        self._fps_value_label.grid(row=0, column=1, sticky="e")

        self._fps_slider = ctk.CTkSlider(
            fps_item,
            from_=MIN_TARGET_FPS,
            to=MAX_TARGET_FPS,
            number_of_steps=MAX_TARGET_FPS - MIN_TARGET_FPS,
            fg_color=SLIDER_TRACK,
            progress_color=ACCENT,
            button_color=ACCENT,
            button_hover_color=ACCENT_HOVER,
            height=14,
            command=self._on_fps_changed,
        )
        self._fps_slider.grid(row=1, column=0, sticky="ew", pady=(2, 0))

    def _apply_initial_controls(self) -> None:
        """Populate widgets from the loaded config.json dictionary."""
        if bool(self._config.get("show_preview", True)):
            self._preview_switch.select()
        else:
            self._preview_switch.deselect()

        if bool(self._config.get("show_ai_overlay", False)):
            self._overlay_switch.select()
        else:
            self._overlay_switch.deselect()

        sounds = self._config.get("sounds", {})
        for slot, _ in SOUND_SLOTS:
            path_str = str(sounds.get(slot, "") or "")
            self._sound_labels[slot].configure(text=_format_sound_name(path_str))

        vol_pct = int(
            round(max(0.0, min(1.0, float(self._config.get("volume", 0.8)))) * 100)
        )
        self._volume_slider.set(vol_pct)
        self._volume_label.configure(text=f"{vol_pct}%")

        timers = self._config.get("timers", {})
        defaults = {
            "phone_delay_sec": 2.5,
            "sleep_delay_sec": 3.5,
            "absence_delay_sec": 8.0,
            "alert_cooldown_sec": 5.0,
        }
        for key, default_val in defaults.items():
            val = float(timers.get(key, default_val))
            slider = self._timer_sliders[key]
            clamped = max(
                float(slider.cget("from_")), min(float(slider.cget("to")), val)
            )
            slider.set(clamped)
            self._timer_value_labels[key].configure(text=f"{clamped:.1f}s")

        fps_val = clamp_target_fps(self._config.get("target_fps", 15))
        self._fps_slider.set(fps_val)
        self._fps_value_label.configure(text=_format_fps_label(fps_val))

    def _schedule_on_ui(self, callback: Any) -> None:
        """Safely marshal a call from any background thread onto the Tk main loop."""
        if self._is_quitting:
            return
        try:
            self.after(0, callback)
        except Exception:
            pass

    def _persist_config_now(self) -> None:
        """Write current config dictionary immediately to config.json."""
        if self._save_after_id is not None:
            try:
                self.after_cancel(self._save_after_id)
            except Exception:
                pass
            self._save_after_id = None
        save_config(copy.deepcopy(self._config), self._config_path)

    def _schedule_config_save(self) -> None:
        """Debounce disk writes while dragging sliders."""
        if self._save_after_id is not None:
            try:
                self.after_cancel(self._save_after_id)
            except Exception:
                pass
        self._save_after_id = self.after(SAVE_DEBOUNCE_MS, self._persist_config_now)

    def _on_preview_toggled(self) -> None:
        """Persist camera preview visibility and update MonitorService live."""
        enabled = bool(self._preview_switch.get())
        self._config["show_preview"] = enabled
        self._service.update_config(self._config)
        self._persist_config_now()
        if not enabled:
            self._preview_ctk_image = None

    def _on_overlay_toggled(self) -> None:
        """Persist AI overlay visibility and update MonitorService live."""
        enabled = bool(self._overlay_switch.get())
        self._config["show_ai_overlay"] = enabled
        self._service.update_config(self._config)
        self._persist_config_now()

    def _on_choose_sound(self, slot: str) -> None:
        """Open file picker for .mp3/.wav/.ogg and persist selection."""
        chosen = filedialog.askopenfilename(
            parent=self,
            title=f"Select {slot.title()} Alert Sound",
            filetypes=[
                ("Audio Files", "*.mp3 *.wav *.ogg"),
                ("All Files", "*.*"),
            ],
        )
        if not chosen:
            return

        self._config.setdefault("sounds", {})[slot] = chosen
        self._sound_labels[slot].configure(text=_format_sound_name(chosen))
        self._service.update_config(self._config)
        self._persist_config_now()

    def _on_test_sound(self, slot: str) -> None:
        """Play the configured sound for the given slot immediately."""
        self._service.audio.test_sound(slot)

    def _on_volume_changed(self, value: float) -> None:
        """Update master volume live and schedule config persistence."""
        pct = max(0, min(100, int(round(value))))
        self._volume_label.configure(text=f"{pct}%")
        self._config["volume"] = round(pct / 100.0, 2)
        self._service.update_config(self._config)
        self._schedule_config_save()

    def _on_timer_changed(self, key: str, value: float) -> None:
        """Update debounce/cooldown timer setting live and schedule save."""
        rounded = round(float(value), 1)
        self._timer_value_labels[key].configure(text=f"{rounded:.1f}s")
        self._config.setdefault("timers", {})[key] = rounded
        self._service.update_config(self._config)
        self._schedule_config_save()

    def _on_fps_changed(self, value: float) -> None:
        """Update Target FPS (5-30) live, push to MonitorService, and save."""
        fps = clamp_target_fps(value)
        self._fps_value_label.configure(text=_format_fps_label(fps))
        self._config["target_fps"] = fps
        self._service.update_config(self._config)
        self._schedule_config_save()
        if self._poll_after_id is not None and not self._is_hidden_to_tray:
            try:
                self.after_cancel(self._poll_after_id)
            except Exception:
                pass
            self._poll_after_id = self.after(
                self._get_poll_interval_ms(), self._poll_ui
            )

    def _get_poll_interval_ms(self) -> int:
        """Return dynamic UI refresh interval matching target_fps or tray sleep."""
        if self._is_hidden_to_tray:
            return 250
        target_fps = clamp_target_fps(self._config.get("target_fps", 15))
        return max(33, int(1000 / target_fps))

    def _on_space_key(self, _event: Any) -> None:
        """Toggle Pause / Resume with Spacebar when monitoring is active."""
        status = self._service.get_status()
        if status.running and not status.loading:
            self.toggle_pause_resume()

    def start_monitoring(self) -> None:
        """Start background monitoring and reset session timer."""
        if self._service.is_running:
            return
        self._session_elapsed_sec = 0.0
        self._last_timer_tick = None
        self._timer_label.configure(text="00:00:00")
        self._service.update_config(self._config)
        self._service.start()

    def toggle_pause_resume(self) -> None:
        """Toggle between active monitoring and paused state."""
        status = self._service.get_status()
        if not status.running or status.loading:
            return
        if status.paused:
            self._service.resume()
        else:
            self._service.pause()

    def stop_monitoring(self) -> None:
        """Stop monitoring, release webcam, and reset timer and preview."""
        self._service.stop()
        self._session_elapsed_sec = 0.0
        self._last_timer_tick = None
        self._timer_label.configure(text="00:00:00")
        self._preview_ctk_image = None

    def minimize_to_tray(self) -> None:
        """Hide the desktop window to tray and disable UI preview frame copies."""
        self._is_hidden_to_tray = True
        self._service.set_ui_visible(False)
        self._preview_image_label.configure(image=self._blank_ctk_image)
        self._preview_ctk_image = None
        self.withdraw()

    def restore_from_tray(self) -> None:
        """Restore the desktop window from the Windows system tray or minimized state."""
        if self._is_quitting:
            return
        self._is_hidden_to_tray = False
        self._service.set_ui_visible(True)
        self.deiconify()
        try:
            if self.state() == "iconic":
                self.state("normal")
        except Exception:
            pass
        self._apply_windows_dark_titlebar()
        self.lift()
        try:
            self.attributes("-topmost", True)
            self.attributes("-topmost", False)
            self.focus_force()
        except Exception:
            pass

    def request_restore(self) -> None:
        """Thread-safe entry point to bring the window to the front from external threads."""
        self._schedule_on_ui(self.restore_from_tray)

    def _on_close_requested(self) -> None:
        """Minimize to the system tray during active sessions, or exit when IDLE."""
        if self._service.is_running:
            self.minimize_to_tray()
        else:
            self.quit_app()

    def _update_session_timer(self, status: ServiceStatus) -> None:
        """Advance or pause the HH:MM:SS session stopwatch."""
        if status.running and not status.loading and not status.paused:
            now = time.monotonic()
            if self._last_timer_tick is not None:
                self._session_elapsed_sec += max(0.0, now - self._last_timer_tick)
            self._last_timer_tick = now
        else:
            self._last_timer_tick = None
        self._timer_label.configure(text=_format_duration(self._session_elapsed_sec))

    def _update_controls_and_badge(self, status: ServiceStatus) -> None:
        """Update tinted status pill, restrained button hierarchy, metrics, and stat pills."""
        if status.loading:
            badge_key = "LOADING"
        elif not status.running:
            badge_key = "ERROR" if status.error else "IDLE"
        elif status.paused:
            badge_key = "PAUSED"
        else:
            badge_key = status.snapshot.state

        text, bg, border, fg = STATUS_PILL_STYLES.get(
            badge_key, STATUS_PILL_STYLES["IDLE"]
        )
        self._status_pill.configure(fg_color=bg, border_color=border)
        self._status_label.configure(text=text, text_color=fg)

        if status.loading:
            self._start_btn.configure(
                state="disabled",
                fg_color=BTN_DISABLED_BG,
                text_color=TEXT_DISABLED,
                border_width=1,
                border_color=BTN_DISABLED_BORDER,
            )
            self._pause_btn.configure(
                state="disabled",
                text="Pause",
                fg_color=BTN_DISABLED_BG,
                text_color=TEXT_DISABLED,
                border_color=BTN_DISABLED_BORDER,
            )
            self._stop_btn.configure(
                state="normal",
                fg_color=BTN_STOP_BG,
                text_color=BTN_STOP_TEXT,
                border_color=BTN_STOP_BORDER,
            )
        elif status.running:
            self._start_btn.configure(
                state="disabled",
                fg_color=BTN_DISABLED_BG,
                text_color=TEXT_DISABLED,
                border_width=1,
                border_color=BTN_DISABLED_BORDER,
            )
            self._pause_btn.configure(
                state="normal",
                text="Resume" if status.paused else "Pause",
                fg_color=BTN_SECONDARY_BG,
                text_color=TEXT_PRIMARY,
                border_color=BTN_SECONDARY_BORDER,
            )
            self._stop_btn.configure(
                state="normal",
                fg_color=BTN_STOP_BG,
                text_color=BTN_STOP_TEXT,
                border_color=BTN_STOP_BORDER,
            )
        else:
            self._start_btn.configure(
                state="normal",
                fg_color=ACCENT,
                text_color="#FFFFFF",
                border_width=0,
            )
            self._pause_btn.configure(
                state="disabled",
                text="Pause",
                fg_color=BTN_DISABLED_BG,
                text_color=TEXT_DISABLED,
                border_color=BTN_DISABLED_BORDER,
            )
            self._stop_btn.configure(
                state="disabled",
                fg_color=BTN_DISABLED_BG,
                text_color=TEXT_DISABLED,
                border_color=BTN_DISABLED_BORDER,
            )

        snap = status.snapshot
        if status.running and not status.loading:
            blink_str = f"{snap.blink:.2f}" if snap.blink is not None else "--"
            ear_str = f"{snap.ear:.2f}" if snap.ear is not None else "--"
            metrics_text = f"{status.fps:.1f} fps · Blink {blink_str} · EAR {ear_str}"

            timers_cfg = self._config.get("timers", {})
            if snap.away_timer > 0.1:
                limit = float(timers_cfg.get("absence_delay_sec", 8.0))
                metrics_text += f" · Away {snap.away_timer:.1f}/{limit:.1f}s"
            elif snap.phone_timer > 0.1:
                limit = float(timers_cfg.get("phone_delay_sec", 2.5))
                metrics_text += f" · Phone {snap.phone_timer:.1f}/{limit:.1f}s"
            elif snap.sleep_timer > 0.1:
                limit = float(timers_cfg.get("sleep_delay_sec", 3.5))
                metrics_text += f" · Sleep {snap.sleep_timer:.1f}/{limit:.1f}s"

            self._metrics_label.configure(text=metrics_text)
        else:
            self._metrics_label.configure(text="-- fps · Blink -- · EAR --")

        counts = status.alert_counts or {}
        phone_n = int(counts.get("phone", 0))
        sleep_n = int(counts.get("sleep", 0))
        away_n = int(counts.get("absence", 0))
        self._stat_labels["phone"].configure(
            text=f"Phone: {phone_n}",
            text_color="#FBBF24" if phone_n > 0 else TEXT_SECONDARY,
        )
        self._stat_labels["sleep"].configure(
            text=f"Sleep: {sleep_n}",
            text_color="#F87171" if sleep_n > 0 else TEXT_SECONDARY,
        )
        self._stat_labels["absence"].configure(
            text=f"Away: {away_n}",
            text_color="#60A5FA" if away_n > 0 else TEXT_SECONDARY,
        )

    def _show_preview_message(self, message: str, color: str) -> None:
        """Hide the video label safely and show a centered status message."""
        self._preview_image_label.configure(image=self._blank_ctk_image)
        self._preview_image_label.grid_remove()
        self._preview_ctk_image = None
        self._preview_status_label.configure(text=message, text_color=color)
        self._preview_status_label.grid(row=0, column=0, sticky="nsew", padx=12, pady=12)

    def _update_preview(self, status: ServiceStatus) -> None:
        """Render the latest RGB frame or show a calm status message in the viewport."""
        if status.loading:
            self._show_preview_message(
                "Loading AI models...\nWarming up Face Landmarker & YOLO11s",
                TEXT_PRIMARY,
            )
            return

        if not status.running:
            if status.error:
                self._show_preview_message(
                    f"Unable to start monitor:\n{status.error}",
                    BTN_STOP_TEXT,
                )
            else:
                self._show_preview_message(
                    "Camera Preview Ready\nClick Start Monitoring to begin",
                    TEXT_SECONDARY,
                )
            return

        if status.paused:
            self._show_preview_message(
                "Monitoring Paused\nPress Resume or Space to continue",
                TEXT_SECONDARY,
            )
            return

        if not bool(self._config.get("show_preview", True)):
            self._show_preview_message(
                "Monitoring Active — Preview Hidden\nFocus mode enabled",
                TEXT_SECONDARY,
            )
            return

        rgb_frame = self._service.get_latest_preview_frame()
        if rgb_frame is None:
            return

        avail_w = max(240, self._preview_container.winfo_width() - 8)
        avail_h = max(180, self._preview_container.winfo_height() - 8)
        src_h, src_w = rgb_frame.shape[:2]
        scale = min(avail_w / max(1, src_w), avail_h / max(1, src_h))
        disp_w = max(1, int(src_w * scale))
        disp_h = max(1, int(src_h * scale))

        pil_img = Image.fromarray(rgb_frame)
        ctk_img = ctk.CTkImage(
            light_image=pil_img,
            dark_image=pil_img,
            size=(disp_w, disp_h),
        )
        self._preview_status_label.grid_remove()
        self._preview_image_label.configure(image=ctk_img)
        self._preview_image_label.grid(row=0, column=0, sticky="nsew", padx=4, pady=4)
        self._preview_ctk_image = ctk_img

    def _poll_ui(self) -> None:
        """Periodic UI refresh scheduled safely on the CustomTkinter main thread."""
        if self._is_quitting:
            return

        status = self._service.get_status()
        self._update_session_timer(status)

        if not self._is_hidden_to_tray:
            self._update_controls_and_badge(status)
            self._update_preview(status)

        self._poll_after_id = self.after(self._get_poll_interval_ms(), self._poll_ui)

    def quit_app(self) -> None:
        """Stop monitoring, flush config, stop system tray, and close the app cleanly."""
        if self._is_quitting:
            return
        self._is_quitting = True

        for after_id in (self._poll_after_id, self._save_after_id):
            if after_id is not None:
                try:
                    self.after_cancel(after_id)
                except Exception:
                    pass
        self._poll_after_id = None
        self._save_after_id = None

        try:
            save_config(copy.deepcopy(self._config), self._config_path)
        except Exception:
            pass

        self._service.shutdown()
        self._tray.stop()
        try:
            self.destroy()
        except Exception:
            pass


def run_app(
    config_path: Path | str = "config.json",
    register_wake_callback: Optional[Callable[[Callable[[], None]], None]] = None,
) -> int:
    """Launch the StudyTutorAI CustomTkinter desktop application."""
    app = StudyTutorApp(config_path=config_path)
    if register_wake_callback is not None:
        register_wake_callback(app.request_restore)
    app.mainloop()
    return 0
