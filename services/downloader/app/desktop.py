"""Desktop entry point: what a double-click on sifon.exe does.

Picks a free port, starts the server in a thread, opens the browser, shows a small control
window (or runs headless with --no-window), checks for a newer yt-dlp in the background, and
shuts everything down in order. A second launch finds the running one and just opens the
browser. The logic lives here, without any GUI, so it can be tested; app/desktop_ui.py is the
thin tkinter shell on top.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import logging.handlers
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path
from typing import Callable

from app import __version__, app_window, paths
from app.ytdlp_update import UpdateResult, auto_update_enabled, install_update, update_if_due, write_prefs

log = logging.getLogger("videodownloader")

DEFAULT_PORT = 8000
PORT_SPAN = 20
INSTANCE_FILE = "instance.json"
STOP_FILE = "stop.request"  # headless mode: creating this file in the data folder asks for a clean exit
READY_TIMEOUT = 30.0


# --- port and single instance -------------------------------------------------------------------


def port_is_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        try:
            probe.bind(("127.0.0.1", port))
        except (OSError, OverflowError):
            return False
    return True


def choose_port(preferred: int = DEFAULT_PORT, span: int = PORT_SPAN, is_free: Callable[[int], bool] = port_is_free) -> int:
    """`preferred` if free, else the next free one in the span, else any free port the OS gives."""
    for port in range(preferred, preferred + span):
        if is_free(port):
            return port
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


# The server routes this whole process's proxy variables through its egress proxy (which refuses
# 127.0.0.1 on purpose), so talking to ourselves must never use any proxy.
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # a 3xx is "not sifon": never follow it to some other local service


_DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)


def fetch_health(port: int, timeout: float = 2.0) -> dict | None:
    try:
        with _DIRECT.open(f"http://127.0.0.1:{port}/api/health", timeout=timeout) as response:
            body = json.loads(response.read())
    except (OSError, ValueError):
        return None
    looks_like_sifon = isinstance(body, dict) and body.get("ok") is True and "ytdlp_version" in body and "version" in body
    return body if looks_like_sifon else None


def instance_path(data_dir: Path) -> Path:
    return data_dir / INSTANCE_FILE


def request_focus(port: int, timeout: float = 2.0) -> bool:
    """Ask the running sifon to bring its window to the front. False when it has none to show."""
    request = urllib.request.Request(f"http://127.0.0.1:{port}/api/app/focus", data=b"", method="POST")
    try:
        with _DIRECT.open(request, timeout=timeout) as response:
            body = json.loads(response.read())
    except (OSError, ValueError):
        return False
    return isinstance(body, dict) and body.get("ok") is True


def focus_running(
    port: int,
    open_browser: Callable[[str], object] = webbrowser.open,
    request: Callable[[int], bool] = request_focus,
) -> None:
    """Second launch: bring the running window to the front, and only when it has none to show
    (a headless run, or an older sifon) open the page in the browser as before."""
    if not request(port):
        open_browser(f"http://127.0.0.1:{port}")


def write_instance(data_dir: Path, port: int) -> None:
    instance_path(data_dir).write_text(json.dumps({"pid": os.getpid(), "port": port}), encoding="utf-8")


def clear_instance(data_dir: Path, owner_pid: int | None = None) -> None:
    """Remove instance.json. With `owner_pid`, only if it records that pid (never another run's file)."""
    path = instance_path(data_dir)
    try:
        if owner_pid is not None and int(json.loads(path.read_text(encoding="utf-8")).get("pid", -1)) != owner_pid:
            return
        path.unlink()
    except (OSError, ValueError, TypeError, AttributeError):
        pass


class SingleInstance:
    """A named Windows mutex per data folder: the OS decides who is first, so two quick
    double-clicks cannot both start a server (the instance file alone cannot guarantee that)."""

    ERROR_ALREADY_EXISTS = 183

    def __init__(self, data_dir: Path):
        self.name = "Local\\sifon-" + hashlib.sha1(str(data_dir.resolve()).lower().encode("utf-8")).hexdigest()[:20]
        self.acquired = True
        self._handle = None
        if sys.platform == "win32":
            import ctypes

            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.CreateMutexW.restype = ctypes.c_void_p
            kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
            self._handle = kernel32.CreateMutexW(None, 0, self.name)
            self.acquired = bool(self._handle) and ctypes.get_last_error() != self.ERROR_ALREADY_EXISTS

    def release(self) -> None:
        if self._handle and sys.platform == "win32":
            import ctypes

            ctypes.WinDLL("kernel32").CloseHandle(ctypes.c_void_p(self._handle))
            self._handle = None


def wait_for_running(data_dir: Path, timeout: float = 20.0, health: Callable[[int], dict | None] = fetch_health) -> int | None:
    """Port of the sifon that holds the mutex, waiting while it is still starting up."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        port = find_running(data_dir, health)
        if port is not None:
            return port
        time.sleep(0.25)
    return None


def find_running(data_dir: Path, health: Callable[[int], dict | None] = fetch_health) -> int | None:
    """Port of a sifon that is already running for this user, or None. A stale file is ignored."""
    try:
        port = int(json.loads(instance_path(data_dir).read_text(encoding="utf-8"))["port"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return port if health(port) else None


# --- the server in a thread ---------------------------------------------------------------------


class ServerThread:
    """Runs uvicorn in a background thread so the main thread can own the window."""

    def __init__(self, app_factory: Callable, port: int):
        import uvicorn

        self.port = port
        self._factory = app_factory
        self._config_kwargs = dict(host="127.0.0.1", port=port, log_config=None, access_log=False)
        self._uvicorn = uvicorn
        self.server = None
        self.app = None
        self._thread: threading.Thread | None = None
        self.error: BaseException | None = None

    def start(self) -> None:
        self.app = self._factory()
        self.server = self._uvicorn.Server(self._uvicorn.Config(self.app, **self._config_kwargs))
        self._thread = threading.Thread(target=self._run, name="server", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        try:
            self.server.run()
        except BaseException as exc:  # noqa: BLE001 - reported through wait_ready
            self.error = exc
            log.exception("server stopped with an error")

    def wait_ready(self, timeout: float = READY_TIMEOUT) -> bool:
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self.error is not None or (self._thread is not None and not self._thread.is_alive()):
                return False
            if self.server.started and fetch_health(self.port):
                return True
            time.sleep(0.1)
        return False

    @property
    def manager(self):
        return getattr(self.app.state, "manager", None) if self.app else None

    def active_jobs(self) -> int:
        manager = self.manager
        return manager.active_count() if manager is not None else 0

    def stop(self, timeout: float = 15.0) -> None:
        if self.server is not None:
            self.server.should_exit = True
        if self._thread is not None:
            self._thread.join(timeout)


# --- the application object (window-independent) -----------------------------------------------


class WindowFocus:
    """How the server asks the window to come to the front (a second launch, or the taskbar).

    The request arrives on the server's thread and Tk belongs to the main one, so this only raises
    a flag; the window's refresh loop, already running every REFRESH_MS, does the Tk work.
    """

    def __init__(self) -> None:
        self.requested = threading.Event()
        self.available = False  # set while a window exists to be shown

    def __call__(self) -> bool:
        if not self.available:
            return False
        self.requested.set()
        return True


class Desktop:
    def __init__(
        self,
        data_dir: Path,
        port: int,
        server: ServerThread,
        installed_ytdlp: str,
        argv: list[str] | None = None,
        focuser: WindowFocus | None = None,
    ):
        self.argv = list(argv or [])
        self.data_dir = data_dir
        self.port = port
        self.server = server
        self.installed_ytdlp = installed_ytdlp
        self.focuser = focuser
        self.update: UpdateResult | None = None
        self.checking = False
        self._lock = threading.Lock()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def open_browser(self) -> None:
        webbrowser.open(self.url)

    def check_for_update(self, force: bool = False, fetch=None, **kwargs) -> UpdateResult:
        """Look for a newer yt-dlp. Never raises. `force` ignores the once-a-day rule."""
        with self._lock:
            if self.checking:
                return UpdateResult("skipped", "ya se está buscando una actualización")
            self.checking = True
        try:
            extra = {"fetch": fetch} if fetch is not None else {}
            if force:
                result = install_update(self.data_dir, self.installed_ytdlp, **extra, **kwargs)
                if result.status != "failed":
                    write_prefs(self.data_dir, last_check=time.time())
            else:
                result = update_if_due(self.data_dir, self.installed_ytdlp, **extra, **kwargs)
            if result.status != "skipped":
                self.update = result
            return result
        finally:
            self.checking = False

    def check_in_background(self) -> threading.Thread:
        thread = threading.Thread(target=self.check_for_update, name="ytdlp-update", daemon=True)
        thread.start()
        return thread

    @property
    def restart_needed(self) -> bool:
        return self.update is not None and self.update.status == "updated"

    def set_auto_update(self, enabled: bool) -> None:
        write_prefs(self.data_dir, auto=bool(enabled))

    def shutdown(self) -> None:
        self.server.stop()
        clear_instance(self.data_dir, owner_pid=os.getpid())

    def restart(self, argv: list[str] | None = None) -> None:
        """Stop the server, then start a fresh copy of this program (used to apply an update)."""
        self.shutdown()
        command = [sys.executable] if paths.is_frozen() else [sys.executable, "-m", "app.desktop"]
        args = list(argv) if argv is not None else list(self.argv)
        if "--no-browser" not in args:
            args.append("--no-browser")  # the page is already open in the browser
        subprocess.Popen(command + args, close_fds=True)  # noqa: S603


# --- logging ------------------------------------------------------------------------------------


def setup_logging(data_dir: Path) -> Path:
    logs = data_dir / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    target = logs / "sifon.log"
    handler = logging.handlers.RotatingFileHandler(target, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.handlers = [h for h in root.handlers if not isinstance(h, logging.handlers.RotatingFileHandler)] + [handler]
    return target


# --- main ---------------------------------------------------------------------------------------


def port_number(text: str) -> int:
    value = int(text)
    if not 1024 <= value <= 65535:
        raise argparse.ArgumentTypeError("el puerto tiene que estar entre 1024 y 65535")
    return value


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="sifon", description="sifón: descargador local de video y audio")
    parser.add_argument("--no-window", action="store_true", help="sin ventana de control (se cierra con Ctrl+C)")
    parser.add_argument("--no-browser", action="store_true", help="no abrir el navegador")
    parser.add_argument("--browser", action="store_true", help="abrir la página en el navegador en vez de la ventana de sifón")
    parser.add_argument("--port", type=port_number, default=0, help="puerto fijo (por defecto el primero libre desde 8000)")
    return parser.parse_args(argv)


def choose_window(browser_only: bool, available: Callable[[], bool] = app_window.available) -> Callable | None:
    """The function that shows sifón's own window, or None when the browser path is the one.

    The browser path is the fallback: `--browser`, or a machine without the WebView2 runtime.
    """
    if browser_only or not available():
        log.info("opening the page in the browser (browser flag or no WebView2 runtime)")
        return None
    return app_window.show


def _stop_on_break_signal() -> None:
    """Closing a console window or Ctrl+Break must shut down in order, not kill the process.

    Python turns Ctrl+C into KeyboardInterrupt but leaves SIGBREAK (what Windows sends when the
    console window is closed) at its default, which ends the process without cleaning up.
    """
    import signal

    if hasattr(signal, "SIGBREAK") and threading.current_thread() is threading.main_thread():
        def raise_interrupt(signum, frame):
            raise KeyboardInterrupt

        signal.signal(signal.SIGBREAK, raise_interrupt)


def main(argv: list[str] | None = None, app_factory: Callable | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    data_dir = paths.data_dir()
    paths.prepend_bin_to_path()
    setup_logging(data_dir)

    instance = SingleInstance(data_dir)
    if not instance.acquired:
        running = wait_for_running(data_dir)
        log.info("sifon is already running on port %s", running)
        if running is not None and not args.no_browser:
            focus_running(running)
        return 0 if running is not None else 1

    focus = WindowFocus()
    if app_factory is None:
        from app.main import server_app

        def app_factory():
            return server_app(focuser=focus)
    if args.port:
        if not port_is_free(args.port):
            print(f"El puerto {args.port} está ocupado.", file=sys.stderr)
            return 2
        port = args.port
    else:
        port = choose_port()

    server = ServerThread(app_factory, port)
    server.start()
    if not server.wait_ready():
        log.error("the server did not start")
        server.stop(2)
        print("sifón no pudo iniciar; mirá el registro en " + str(data_dir / "logs" / "sifon.log"), file=sys.stderr)
        return 1
    stop = data_dir / STOP_FILE
    stop.unlink(missing_ok=True)  # a stale request from an earlier run; one sent from now on must count
    write_instance(data_dir, port)

    import yt_dlp.version

    desktop = Desktop(
        data_dir, port, server, yt_dlp.version.__version__,
        argv=sys.argv[1:] if argv is None else argv, focuser=focus,
    )
    log.info("sifon %s ready on %s (yt-dlp %s)", __version__, desktop.url, desktop.installed_ytdlp)
    if sys.stdout is not None:
        print(f"sifón {__version__} escucha en {desktop.url}", flush=True)
    if paths.is_frozen() or os.environ.get("SIFON_ENABLE_OVERLAY"):
        desktop.check_in_background()
    shower = None if args.no_window else choose_window(args.browser)
    if not args.no_browser and shower is None:
        desktop.open_browser()

    _stop_on_break_signal()
    try:
        if args.no_window:
            while server._thread.is_alive() and not stop.exists():
                time.sleep(0.3)
            stop.unlink(missing_ok=True)
        elif shower is not None:
            shower(desktop)  # blocks until the window is closed
        else:
            from app.desktop_ui import run_window

            run_window(desktop)
    except KeyboardInterrupt:
        pass
    finally:
        desktop.shutdown()
        instance.release()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
