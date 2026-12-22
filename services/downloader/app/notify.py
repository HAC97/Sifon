"""Windows notifications when a download ends, raised by the server.

The page used to do it with `new Notification`, which needs a granted permission per browser
profile and only fires while that tab is open. The server raises the toast instead: one place,
works in the app window and in a browser alike, and nothing leaves the machine. Without
`winotify` (other systems, tests) it is quietly a no-op: a notice is never worth an error.
"""
from __future__ import annotations

import logging
import threading
from typing import Callable

log = logging.getLogger("sifon.notify")

APP_ID = "sifón"


def toast_for(job) -> tuple[str, str] | None:
    """(title, body) for a job that ended, or None when nobody should be told.

    The video title or the file name, never the URL or anything else the page was given.
    """
    if job.status == "done":
        return "Descarga lista", job.filename or job.title or "Listo"
    if job.status == "error":
        return "Falló la descarga", job.title or "Mirá la página para ver el motivo."
    return None


def send(title: str, body: str, launch: str | None = None, notification_cls=None) -> bool:
    """Raise a Windows toast. False when it could not be shown; never raises."""
    if notification_cls is None:
        try:
            from winotify import Notification as notification_cls  # noqa: N813
        except ImportError:
            return False
    try:
        notification_cls(app_id=APP_ID, title=title, msg=body, launch=launch or "").show()
    except Exception as exc:  # noqa: BLE001
        log.warning("could not show a notification: %s", type(exc).__name__)
        return False
    return True


def announce(job, sender: Callable[..., bool] = send) -> bool:
    """Toast for a finished job, with the file as the toast's target so a click opens it."""
    text = toast_for(job)
    if text is None:
        return False
    launch = str(job.file_path) if job.status == "done" and job.file_path is not None else None
    return bool(sender(*text, launch=launch))


def listener(notifier: Callable | None, wants: Callable[[], bool]) -> Callable:
    """The JobManager hook: announce only when the page's "Avisarme cuando terminen" is on."""

    def on_finished(job) -> None:
        try:
            if notifier is None or not wants():
                return
        except OSError as exc:  # the preferences could not be read: nobody asked for a notice
            log.warning("could not read the notification preference: %s", type(exc).__name__)
            return
        notifier(job)

    return on_finished


def in_background(callback: Callable) -> Callable:
    """Run the callback off the job's thread: a toast shells out to PowerShell and takes a moment."""

    def run(job) -> None:
        threading.Thread(target=callback, args=(job,), daemon=True, name="sifon-notify").start()

    return run
