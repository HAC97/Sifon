"""sifón's own window: the page inside a WebView2 box instead of a browser tab.

A browser tab meant: another profile (so another localStorage and another copy of the prefs),
closing the tab did not close sifón, and the "app" had no window of its own. The page is the same
— FastAPI + web/ stays — only the shell changes, and falls back to the browser when WebView2 or
pywebview is missing.
"""
import sys
import threading
import time
import types

import pytest

from app import app_window, desktop

CLIENT = app_window.WEBVIEW2_CLIENT


class FakeEvent:
    def __init__(self):
        self.handlers = []

    def __iadd__(self, handler):
        self.handlers.append(handler)
        return self


class FakeWindow:
    def __init__(self):
        self.events = types.SimpleNamespace(closing=FakeEvent())
        self.on_top = False
        self.restore_calls = 0
        self.show_calls = 0
        self.hide_calls = 0
        self.destroy_calls = 0
        self.waiting = 0  # downloads the page has not sent yet

    def evaluate_js(self, script):
        assert script == "waiting.length"
        return self.waiting

    def restore(self):
        self.restore_calls += 1

    def show(self):
        self.show_calls += 1

    def hide(self):
        self.hide_calls += 1

    def destroy(self):
        """Like pywebview's: it closes the form, which raises `closing`, and any handler can veto it."""
        if all(handler() is not False for handler in self.events.closing.handlers):
            self.destroy_calls += 1


class FakeWebview(types.ModuleType):
    """Enough of pywebview to see what show() asks for, without opening anything."""

    def __init__(self, on_start=None):
        super().__init__("webview")
        self.created = []
        self.started = []
        self.on_start = on_start
        self.window = FakeWindow()
        self.settings = {"ALLOW_DOWNLOADS": False}

    def create_window(self, *args, **kwargs):
        self.created.append((args, kwargs))
        return self.window

    def start(self, **kwargs):
        self.started.append(kwargs)
        if self.on_start is not None:
            self.on_start()


class FakeTray:
    """A tray that records instead of sitting in the notification area."""

    instances = []

    def __init__(self, on_open, on_quit, image=None):
        self.on_open = on_open
        self.on_quit = on_quit
        self.image = image
        self.started = False
        self.calls = []
        FakeTray.instances.append(self)

    def start(self, *args, **kwargs):
        self.calls.append("start")
        self.started = True
        return True

    def stop(self):
        self.calls.append("stop")
        self.started = False


@pytest.fixture(autouse=True)
def fake_tray(monkeypatch):
    """No real tray icon from unit tests: pystray would keep a message loop until exit."""
    FakeTray.instances = []
    monkeypatch.setattr(app_window, "Tray", FakeTray)
    return FakeTray


def desktop_stub(tmp_path, focuser=None, active=lambda: 0):
    server = types.SimpleNamespace(active_jobs=active)
    return types.SimpleNamespace(url="http://127.0.0.1:8123", data_dir=tmp_path, focuser=focuser, server=server)


def wait_for(predicate, timeout=3.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("timed out waiting for condition")


# --- which shell to use -------------------------------------------------------------------------


def test_with_webview2_the_page_opens_in_the_app_s_own_window():
    assert desktop.choose_window(False, available=lambda: True) is app_window.show


def test_without_webview2_the_browser_path_is_the_one():
    assert desktop.choose_window(False, available=lambda: False) is None


def test_browser_flag_forces_the_browser_even_when_the_window_could_be_used():
    assert desktop.choose_window(True, available=lambda: True) is None


def test_browser_flag_is_a_command_line_flag():
    assert desktop.parse_args(["--browser"]).browser is True
    assert desktop.parse_args([]).browser is False


def test_available_needs_pywebview_and_the_runtime(monkeypatch):
    monkeypatch.setattr(app_window, "webview2_available", lambda: True)
    monkeypatch.setattr(app_window.importlib.util, "find_spec", lambda name: object())
    assert app_window.available() is True

    monkeypatch.setattr(app_window, "webview2_available", lambda: False)
    assert app_window.available() is False

    monkeypatch.setattr(app_window, "webview2_available", lambda: True)
    monkeypatch.setattr(app_window.importlib.util, "find_spec", lambda name: None)
    assert app_window.available() is False


# --- looking for the WebView2 runtime -----------------------------------------------------------


class FakeWinreg:
    HKEY_LOCAL_MACHINE = "HKLM"
    HKEY_CURRENT_USER = "HKCU"

    def __init__(self, installed: dict):
        self.installed = installed  # {(root, path): value}

    class _Key:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def OpenKey(self, root, path):
        if (root, path) in self.installed:
            return FakeWinreg._Key()
        raise FileNotFoundError(path)

    def QueryValueEx(self, key, name):
        assert name == "pv"
        return (next(iter(self.installed.values())), 1)


def test_webview2_is_found_in_the_machine_wide_key():
    path = rf"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{CLIENT}"
    winreg = FakeWinreg({("HKLM", path): "158.0.4370.61"})
    assert app_window.webview2_available(winreg) is True


def test_webview2_is_found_in_the_per_user_key():
    path = rf"Software\Microsoft\EdgeUpdate\Clients\{CLIENT}"
    winreg = FakeWinreg({("HKCU", path): "158.0.4370.61"})
    assert app_window.webview2_available(winreg) is True


def test_webview2_is_missing_when_no_key_or_a_zero_version_is_there():
    assert app_window.webview2_available(FakeWinreg({})) is False
    path = rf"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{CLIENT}"
    assert app_window.webview2_available(FakeWinreg({("HKLM", path): "0.0.0.0"})) is False


# --- the window itself --------------------------------------------------------------------------


def test_the_window_loads_the_page_and_keeps_its_own_storage(tmp_path, monkeypatch):
    fake = FakeWebview()
    monkeypatch.setitem(sys.modules, "webview", fake)
    desk = desktop_stub(tmp_path)

    app_window.show(desk)

    (title, url), _ = fake.created[0]
    assert title == "sifón" and url == desk.url
    started = fake.started[0]
    assert started["gui"] == "edgechromium"
    assert started["private_mode"] is False, "the page keeps localStorage between runs"
    assert started["storage_path"] == str(tmp_path / "webview")
    assert fake.settings["ALLOW_DOWNLOADS"] is True, "Guardar una copia must work in the window"


def test_the_window_is_focusable_while_it_exists_and_not_after(tmp_path, monkeypatch):
    seen = []
    focuser = desktop.WindowFocus()
    fake = FakeWebview(on_start=lambda: seen.append(focuser.available))
    monkeypatch.setitem(sys.modules, "webview", fake)

    app_window.show(desktop_stub(tmp_path, focuser=focuser))

    assert seen == [True]
    assert focuser.available is False


def test_a_focus_request_restores_and_shows_the_window():
    calls = []
    focuser = desktop.WindowFocus()
    focuser.available = True
    window = types.SimpleNamespace(
        restore=lambda: calls.append("restore"),
        show=lambda: calls.append("show"),
        on_top=False,
    )
    stop = threading.Event()
    watcher = threading.Thread(
        target=app_window.serve_focus_requests, args=(window, focuser, stop),
        kwargs={"interval": 0.01}, daemon=True,
    )
    watcher.start()
    try:
        assert focuser() is True
        deadline = time.monotonic() + 2
        while not calls and time.monotonic() < deadline:
            time.sleep(0.01)
        assert calls[:2] == ["restore", "show"]
        assert not focuser.requested.is_set()
    finally:
        stop.set()
        watcher.join(2)


def test_a_window_that_cannot_come_forward_does_not_kill_the_watcher():
    attempts = []
    stop = threading.Event()
    focuser = desktop.WindowFocus()
    focuser.available = True

    def restore():
        attempts.append(1)
        raise RuntimeError("born dead")

    window = types.SimpleNamespace(restore=restore, show=lambda: None, on_top=False)
    watcher = threading.Thread(
        target=app_window.serve_focus_requests, args=(window, focuser, stop),
        kwargs={"interval": 0.01}, daemon=True,
    )
    watcher.start()
    try:
        focuser()
        deadline = time.monotonic() + 2
        while len(attempts) < 2 and time.monotonic() < deadline:
            focuser()
            time.sleep(0.02)
        assert len(attempts) >= 2, "the watcher must survive a failing restore()"
    finally:
        stop.set()
        watcher.join(2)


def test_the_icon_is_only_used_when_the_bundle_has_one(tmp_path, monkeypatch):
    fake = FakeWebview()
    monkeypatch.setitem(sys.modules, "webview", fake)
    monkeypatch.setattr(app_window, "icon_file", lambda: None)
    app_window.show(desktop_stub(tmp_path))
    assert fake.started[0]["icon"] is None


# --- the tray icon ------------------------------------------------------------------------------


def test_closing_the_window_hides_it_to_the_tray_and_the_tray_brings_it_back(tmp_path, monkeypatch):
    fake = FakeWebview()
    monkeypatch.setitem(sys.modules, "webview", fake)

    app_window.show(desktop_stub(tmp_path))

    tray_icon = FakeTray.instances[0]
    window = fake.window
    assert tray_icon.calls == ["start", "stop"]
    assert window.events.closing.handlers, "the window must ask before closing"
    # show() returned in the fake, which stops the tray; while sifón is running the tray is up.
    tray_icon.started = True
    assert window.events.closing.handlers[0]() is False, "closing hides, it does not quit"
    assert window.hide_calls == 1

    tray_icon.on_open()
    assert (window.restore_calls, window.show_calls) == (1, 1)

    tray_icon.on_quit()
    wait_for(lambda: window.destroy_calls == 1)
    assert window.hide_calls == 1, "quitting must not end up hiding the window again"


def test_without_a_tray_closing_the_window_quits(tmp_path, monkeypatch):
    class DeadTray(FakeTray):
        def start(self, *args, **kwargs):
            self.calls.append("start")
            return False

    FakeTray.instances = []
    fake = FakeWebview()
    monkeypatch.setitem(sys.modules, "webview", fake)
    monkeypatch.setattr(app_window, "Tray", DeadTray)

    app_window.show(desktop_stub(tmp_path))

    fake.window.events.closing.handlers[0]()
    wait_for(lambda: fake.window.destroy_calls == 1)
    assert FakeTray.instances[0].calls == ["start", "stop"]


# --- leaving with downloads unfinished ----------------------------------------------------------


def quit_with(answer, active, waiting=0):
    window = FakeWindow()
    window.waiting = waiting
    asked = []
    leave = app_window.Quit(window, lambda: active[0], ask=lambda n: asked.append(n) or answer[0], interval=0.01)
    return window, asked, leave


def test_nothing_running_quits_without_asking():
    window, asked, leave = quit_with(["stay"], [0])
    leave.request()
    wait_for(lambda: window.destroy_calls == 1)
    assert asked == [] and leave.leaving


def test_the_question_counts_what_the_page_has_not_sent_and_staying_changes_nothing():
    window, asked, leave = quit_with(["stay"], [2], waiting=3)
    leave.request()
    wait_for(lambda: asked == [5])
    time.sleep(0.05)
    assert window.destroy_calls == 0 and not leave.leaving


def test_quitting_now_does_not_wait_for_the_downloads():
    window, _, leave = quit_with(["now"], [2])
    leave.request()
    wait_for(lambda: window.destroy_calls == 1)


def test_quitting_when_they_end_waits_for_the_server_and_for_the_page():
    active = [1]
    window, _, leave = quit_with(["wait"], active, waiting=1)
    leave.request()
    time.sleep(0.05)
    active[0] = 0
    time.sleep(0.05)
    assert window.destroy_calls == 0, "the page still has one to send"
    window.waiting = 0
    wait_for(lambda: window.destroy_calls == 1)


def test_waiting_to_quit_can_be_taken_back():
    active, answer = [1], ["wait"]
    window, asked, leave = quit_with(answer, active)
    leave.request()
    wait_for(lambda: len(asked) == 1)
    answer[0] = "stay"
    leave.request()
    wait_for(lambda: len(asked) == 2)
    time.sleep(0.05)
    active[0] = 0
    time.sleep(0.05)
    assert window.destroy_calls == 0


def test_a_page_that_does_not_answer_does_not_block_the_exit():
    window, _, leave = quit_with(["stay"], [0])
    window.evaluate_js = lambda script: 1 / 0
    leave.request()
    wait_for(lambda: window.destroy_calls == 1)
