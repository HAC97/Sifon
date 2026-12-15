"""Windows notifications when a download ends, raised by the server.

The page used to do it with `new Notification`, which needs a granted permission per browser
profile and only fires while that tab is open. The server raises the toast: one place, works in
the app window and in a browser alike, and nothing leaves the machine.
"""
import threading
from pathlib import Path
from types import SimpleNamespace

from app import notify


def job(status="done", filename="Video.mp4", title="Video", file_path=None, error_message=None):
    return SimpleNamespace(
        status=status, filename=filename, title=title,
        file_path=Path(file_path) if file_path else None, error_message=error_message,
        url="https://secret.example/x?token=AAA",
    )


def test_a_finished_job_gets_a_toast_naming_the_file():
    assert notify.toast_for(job(file_path="C:/Users/x/Downloads/Video.mp4")) == ("Descarga lista", "Video.mp4")


def test_a_failed_job_gets_a_toast_with_its_title_and_never_the_url():
    result = notify.toast_for(job(status="error", filename=None, title="Una charla"))
    assert result == ("Falló la descarga", "Una charla")
    title, body = result or ("", "")
    assert "secret.example" not in title + body and "AAA" not in title + body


def test_a_failed_job_without_a_title_does_not_fall_back_to_the_url():
    result = notify.toast_for(job(status="error", filename=None, title=None))
    assert result is not None
    title, body = result
    assert title == "Falló la descarga" and "secret.example" not in body


def test_cancelled_jobs_are_silent():
    assert notify.toast_for(job(status="cancelled")) is None


def test_send_uses_the_toast_library_under_sifon_s_name():
    class FakeNotification:
        last = None

        def __init__(self, **kwargs):
            self.kwargs = kwargs
            self.show_called = False
            FakeNotification.last = self

        def show(self):
            self.show_called = True

    assert notify.send("Descarga lista", "Video.mp4", launch="C:/x/Video.mp4", notification_cls=FakeNotification) is True
    assert FakeNotification.last.kwargs == {
        "app_id": "sifón", "title": "Descarga lista", "msg": "Video.mp4", "launch": "C:/x/Video.mp4",
    }
    assert FakeNotification.last.show_called is True


def test_send_never_raises_when_the_toast_fails_or_is_missing():
    class Boom:
        def __init__(self, **kwargs):
            raise RuntimeError("no hay shell")

    assert notify.send("t", "b", notification_cls=Boom) is False


def test_announce_toasts_the_file_so_clicking_it_opens_it():
    seen = []
    target = Path("C:/x/Video.mp4")
    done = notify.announce(job(file_path=target), sender=lambda *a, **k: seen.append((a, k)) or True)
    assert done is True
    assert seen == [(("Descarga lista", "Video.mp4"), {"launch": str(target)})]


def test_announce_is_false_for_a_cancelled_job():
    seen = []
    assert notify.announce(job(status="cancelled"), sender=lambda *a, **k: seen.append(a) or True) is False
    assert seen == []


def test_the_listener_stays_quiet_unless_the_page_asked_for_notices():
    called = []
    listener = notify.listener(lambda job: called.append(job), wants=lambda: False)
    listener(job())
    assert called == []
    listener = notify.listener(lambda job: called.append(job), wants=lambda: True)
    listener(job())
    assert len(called) == 1


def test_the_listener_does_nothing_without_a_notifier():
    notify.listener(None, wants=lambda: True)(job())  # must not raise


def test_a_notice_runs_off_the_job_thread():
    seen = {}
    done = threading.Event()

    def slow(job):
        seen["thread"] = threading.current_thread().name
        seen["id"] = threading.get_ident()
        done.set()

    notify.in_background(slow)(job())
    assert done.wait(2), "the toast must run in its own thread"
    assert seen["id"] != threading.get_ident()
