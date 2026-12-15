"""Tray icon: closing the window leaves sifón running behind the icon that brings it back.

Two items only: open the window, quit sifón. `pystray` and Pillow do the work on Windows; without
either, there is no tray and closing the window quits sifón, which is what happened before.
"""
from __future__ import annotations

import logging

log = logging.getLogger("sifon.tray")

TOOLTIP = "Abrir página"
OPEN = "Abrir sifón"
QUIT = "Cerrar sifón"
SIZE = 64
BG = "#1f6feb"
FG = "#ffffff"


def _load_pystray():
    try:
        import pystray
    except ImportError:
        return None
    return pystray


def icon_image(path: str | None = None):
    """The bundled `sifon.ico` when it can be read, else a plain blue square with a white arrow.

    None when Pillow is missing: no image, no tray.
    """
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        return None
    if path:
        try:
            return Image.open(path)
        except OSError:
            log.warning("could not read the icon file; drawing one instead")
    image = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((4, 4, SIZE - 5, SIZE - 5), radius=12, fill=BG)
    # A down arrow: "sifón" is about bringing things down.
    draw.rectangle((SIZE // 2 - 4, 14, SIZE // 2 + 4, 34), fill=FG)
    draw.polygon([(20, 32), (SIZE - 20, 32), (SIZE // 2, 50)], fill=FG)
    return image


class Tray:
    """The tray icon and its menu. Nothing else lives here."""

    def __init__(self, on_open, on_quit, image=None):
        self.on_open = on_open
        self.on_quit = on_quit
        self._image = image
        self.icon = None
        self.started = False

    def start(self, pystray=None, image=None) -> bool:
        """Create the icon and run its loop in its own thread. False when it cannot be shown."""
        pystray = pystray if pystray is not None else _load_pystray()
        if pystray is None:
            return False
        picture = image if image is not None else (self._image or icon_image())
        if picture is None:
            return False
        try:
            self.icon = pystray.Icon(
                "sifon",
                picture,
                TOOLTIP,
                menu=pystray.Menu(
                    pystray.MenuItem(OPEN, lambda *_args: self.on_open(), default=True),
                    pystray.MenuItem(QUIT, lambda *_args: self.on_quit()),
                ),
            )
            self.icon.run_detached()
        except Exception as exc:  # noqa: BLE001 -- no tray is better than no window
            log.warning("could not start the tray icon: %s", type(exc).__name__)
            self.icon = None
            return False
        self.started = True
        return True

    def stop(self) -> None:
        icon, self.icon = self.icon, None
        self.started = False
        if icon is not None:
            try:
                icon.stop()
            except Exception as exc:  # noqa: BLE001
                log.warning("could not stop the tray icon: %s", type(exc).__name__)
