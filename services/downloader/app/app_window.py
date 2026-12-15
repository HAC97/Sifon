"""sifón's own window: the page inside a WebView2 box, with no browser in between.

A browser tab meant another profile (another localStorage, another copy of the prefs), closing
the tab did not close sifón, and the app had no window of its own. The page stays the same —
FastAPI + `web/` — only the shell changes. When pywebview or Microsoft's WebView2 runtime is
missing, `desktop.choose_window` falls back to the browser path, which still works.

Everything here is thin on purpose: what the window asks pywebview for is checked by
`tests/test_app_window.py` with a fake `webview` module, since a real window cannot be asserted on.
"""
from __future__ import annotations

import importlib.util
import logging
import sys
import threading
from pathlib import Path

from app import paths, tray
from app.tray import Tray

log = logging.getLogger("sifon.window")

APP_TITLE = "sifón"
WEBVIEW2_CLIENT = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
FOCUS_INTERVAL = 0.3


def available() -> bool:
    """pywebview installed and the WebView2 runtime present: sifón can show its own window."""
    if importlib.util.find_spec("webview") is None:
        return False
    return webview2_available()


def webview2_available(winreg=None) -> bool:
    """Whether the Edge WebView2 runtime is installed for this machine or for this user.

    The registry is the documented check (the same one Microsoft's installer uses): the
    per-machine key is under WOW6432Node even on 64-bit Windows; the per-user key lives in HKCU.
    A `pv` of `0.0.0.0` means the client is registered but the runtime is not there.
    """
    if winreg is None:
        if sys.platform != "win32":
            return False
        import winreg as _winreg

        winreg = _winreg
    candidates = (
        (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{WEBVIEW2_CLIENT}"),
        (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\Microsoft\EdgeUpdate\Clients\{WEBVIEW2_CLIENT}"),
        (winreg.HKEY_CURRENT_USER, rf"Software\Microsoft\EdgeUpdate\Clients\{WEBVIEW2_CLIENT}"),
    )
    for root, path in candidates:
        try:
            with winreg.OpenKey(root, path) as key:
                version, _ = winreg.QueryValueEx(key, "pv")
        except OSError:
            continue
        if isinstance(version, str) and version and version != "0.0.0.0":
            return True
    return False


def icon_file() -> str | None:
    """The bundled `sifon.ico` when the package has one (development has none)."""
    candidate = paths.resource_dir() / "sifon.ico"
    return str(candidate) if candidate.is_file() else None


def serve_focus_requests(window, focuser, stop: threading.Event, interval: float = FOCUS_INTERVAL) -> None:
    """Bring the window forward whenever the server gets `POST /api/app/focus`.

    Runs in its own thread (pywebview starts it from `start(func=...)`): pywebview's
    `restore()`/`show()` marshal to the UI thread themselves. A failure is logged and the watcher
    goes on; a focus request is never worth closing the window over.
    """
    while not stop.wait(interval):
        if not focuser.requested.is_set():
            continue
        focuser.requested.clear()
        try:
            window.restore()
            window.show()
            window.on_top = True
            window.on_top = False
        except Exception as exc:  # noqa: BLE001
            log.warning("could not bring the window to the front: %s", type(exc).__name__)


def _show_again(window) -> None:
    """Tray click or focus request: the window comes back, restored and in front."""
    try:
        window.restore()
        window.show()
    except Exception as exc:  # noqa: BLE001
        log.warning("could not bring the window back: %s", type(exc).__name__)


def show(desktop) -> None:
    """The page in sifón's own window. Returns when sifón is closed for good.

    Closing the window hides it to the tray, where "Cerrar sifón" really quits; without a tray
    (pystray or Pillow missing) closing the window quits, as a plain window would.
    """
    import webview

    window = webview.create_window(
        APP_TITLE, desktop.url, width=1100, height=780, min_size=(760, 540),
        text_select=True,  # titles and errors are worth copying
    )
    focuser = getattr(desktop, "focuser", None)
    stop = threading.Event()
    watcher = None
    if focuser is not None:
        focuser.available = True
        watcher = threading.Thread(
            target=serve_focus_requests, args=(window, focuser, stop), daemon=True, name="sifon-focus",
        )
    tray_icon = Tray(on_open=lambda: _show_again(window), on_quit=window.destroy, image=tray.icon_image(icon_file()))
    tray_icon.start()

    def on_closing():
        if tray_icon.started:
            window.hide()
            return False  # cancel: sifón keeps running behind the tray icon
        return True

    window.events.closing += on_closing
    try:
        webview.start(
            func=watcher.start if watcher is not None else None,
            gui="edgechromium",
            private_mode=False,  # the page keeps its localStorage between runs
            storage_path=str(Path(desktop.data_dir) / "webview"),
            icon=icon_file(),
        )
    finally:
        stop.set()
        tray_icon.stop()
        if focuser is not None:
            focuser.available = False
