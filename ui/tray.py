"""Windows system tray integration for StudyTutorAI using pystray."""

from __future__ import annotations

import logging
import threading
from typing import Callable, Optional

import pystray
from PIL import Image, ImageDraw

logger = logging.getLogger(__name__)


def create_tray_icon_image(size: int = 64) -> Image.Image:
    """Create an anti-aliased indigo focus-ring icon programmatically with Pillow."""
    scale = 4
    hi = size * scale
    image = Image.new("RGBA", (hi, hi), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)

    pad = max(4, hi // 16)
    radius = max(16, hi // 4)
    draw.rounded_rectangle(
        (pad, pad, hi - pad, hi - pad),
        radius=radius,
        fill=(20, 23, 29, 255),
        outline=(45, 53, 72, 255),
        width=max(4, hi // 24),
    )

    ring_pad = int(hi * 0.25)
    draw.ellipse(
        (ring_pad, ring_pad, hi - ring_pad, hi - ring_pad),
        outline=(79, 125, 243, 255),
        width=max(6, hi // 12),
    )

    center_pad = int(hi * 0.41)
    draw.ellipse(
        (center_pad, center_pad, hi - center_pad, hi - center_pad),
        fill=(243, 244, 246, 255),
    )
    return image.resize((size, size), Image.Resampling.LANCZOS)


class SystemTray:
    """Manages the Windows system tray icon and menu on a daemon thread."""

    def __init__(
        self,
        on_open: Callable[[], None],
        on_toggle_pause: Callable[[], None],
        on_quit: Callable[[], None],
    ) -> None:
        """Store action callbacks and prepare tray state."""
        self._on_open = on_open
        self._on_toggle_pause = on_toggle_pause
        self._on_quit = on_quit

        self._lock = threading.Lock()
        self._icon: Optional[pystray.Icon] = None
        self._thread: Optional[threading.Thread] = None

    @property
    def is_running(self) -> bool:
        """Return True when the tray daemon thread is alive."""
        with self._lock:
            return self._thread is not None and self._thread.is_alive()

    def _handle_open(
        self, icon: pystray.Icon, item: pystray.MenuItem
    ) -> None:
        """Invoke the restore-window callback."""
        self._on_open()

    def _handle_toggle_pause(
        self, icon: pystray.Icon, item: pystray.MenuItem
    ) -> None:
        """Invoke the pause/resume toggle callback."""
        self._on_toggle_pause()

    def _handle_quit(
        self, icon: pystray.Icon, item: pystray.MenuItem
    ) -> None:
        """Invoke the clean-exit callback."""
        self._on_quit()

    def _run_icon(self, icon: pystray.Icon) -> None:
        """Run the pystray event loop inside a daemon thread."""
        try:
            icon.run()
        except Exception as exc:  # pragma: no cover - defensive tray guard
            logger.warning("System tray stopped unexpectedly: %s", exc)

    def start(self) -> None:
        """Create and start the system tray icon once in a background daemon thread."""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return

            menu = pystray.Menu(
                pystray.MenuItem(
                    "Open StudyTutorAI", self._handle_open, default=True
                ),
                pystray.MenuItem(
                    "Pause / Resume Monitoring", self._handle_toggle_pause
                ),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("Quit", self._handle_quit),
            )
            icon = pystray.Icon(
                name="StudyTutorAI",
                icon=create_tray_icon_image(64),
                title="StudyTutorAI",
                menu=menu,
            )
            self._icon = icon
            thread = threading.Thread(
                target=self._run_icon,
                args=(icon,),
                daemon=True,
                name="SystemTrayWorker",
            )
            self._thread = thread
        thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        """Stop the system tray icon cleanly and join its worker thread."""
        with self._lock:
            icon = self._icon
            thread = self._thread
            self._icon = None
            self._thread = None

        if icon is not None:
            try:
                icon.visible = False
                icon.stop()
            except Exception as exc:  # pragma: no cover - defensive tray guard
                logger.warning("Error stopping system tray icon: %s", exc)

        if thread is not None and thread.is_alive():
            if threading.current_thread() is not thread:
                thread.join(timeout=timeout)
