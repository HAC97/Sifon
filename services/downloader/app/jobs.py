from __future__ import annotations

import json
import logging
import shutil
import threading
import time
import uuid
from concurrent.futures import Future, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit

from app import destination
from app.errors import USER_MESSAGES, DownloadFailure, ErrorCode

log = logging.getLogger("videodownloader")

ALIVE_FILE = ".alive"

Runner = Callable[["Job", Callable[[dict], None]], Path]


@dataclass
class Job:
    id: str
    url: str
    mode: str
    height: str
    audio_format: str
    dir: Path
    status: str = "queued"
    container: str = "mp4"
    subtitles: str | None = None
    audio_lang: str | None = None
    name_template: str = "title_id"
    gentle: bool = False
    referer: str | None = None
    use_browser_cookies: bool = False
    title: str | None = None  # names the file instead of yt-dlp's title (a bare stream has none)
    warning: str | None = None  # "INCOMPLETE": the site skipped parts of the stream; "CONTAINER": not the format asked for
    percent: float = 0.0  # of the track being downloaded; 0 while its size is unknown
    track: str | None = None  # "video" / "audio" when they come separately
    part: str | None = field(default=None, repr=False)  # file being downloaded, to notice the next track
    speed: float | None = None
    eta: float | None = None
    filename: str | None = None
    error_code: str | None = None
    error_message: str | None = None
    created_at: float = 0.0
    started_at: float | None = None
    finished_at: float | None = None
    file_path: Path | None = None
    saved: bool = False  # moved out of temp into the person's folder (nobody else will do it)
    delivery: str | None = None  # "saved", "temp" (as configured) or "failed" (it stayed in temp)
    expires_at: float | None = None  # when a file left in temp is deleted
    cancel_event: threading.Event = field(default_factory=threading.Event, repr=False)
    future: Future | None = field(default=None, repr=False)

    @property
    def active(self) -> bool:
        return self.status in ("queued", "downloading", "processing")

    def snapshot(self) -> dict:
        return {
            "status": self.status,
            "percent": self.percent,
            "track": self.track,
            "speed": self.speed,
            "eta": self.eta,
            "filename": self.filename,
            "path": str(self.file_path) if self.file_path is not None else None,
            "saved": self.saved,
            "delivery": self.delivery,
            "expires_at": self.expires_at,
            "warning": self.warning,
            "error_code": self.error_code,
            "error_message": self.error_message,
        }


class JobManager:
    def __init__(
        self,
        base_dir: Path,
        runner: Runner,
        max_workers: int = 2,
        ttl_seconds: float = 1800,
        clock: Callable[[], float] = time.time,
        log_path: Path | None = None,
        max_queue: int = 10,
        max_filesize_bytes: int | None = None,
        min_free_disk_bytes: int = 0,
        disk_usage: Callable[[Path], object] = shutil.disk_usage,
        output_dir: Path | None = None,
        deliver: Callable[[Path, Path], Path] = destination.move_into,
        on_finish: Callable[["Job"], object] | None = None,
    ):
        self._base = Path(base_dir)
        self._base.mkdir(parents=True, exist_ok=True)
        self._runner = runner
        self._ttl = ttl_seconds
        self._clock = clock
        self._log_path = Path(log_path) if log_path else None
        self._max_queue = max_queue
        self._max_filesize = max_filesize_bytes
        self._min_free = min_free_disk_bytes
        self._disk_usage = disk_usage
        self._output_dir = Path(output_dir) if output_dir is not None else None
        self._deliver = deliver
        self._on_finish = on_finish
        self._last_disk_check = 0.0
        self._jobs: dict[str, Job] = {}
        self._undeleted: set[Path] = set()  # folders Windows would not let us delete yet (file in use)
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="job")
        self._stop = threading.Event()
        self._sweeper: threading.Thread | None = None
        self.touch_alive()

    @property
    def base_dir(self) -> Path:
        return self._base

    def _free_bytes(self) -> int:
        return self._disk_usage(self._base).free

    def create(
        self,
        url: str,
        mode: str,
        height: str = "best",
        audio_format: str = "mp3",
        container: str = "mp4",
        subtitles: str | None = None,
        audio_lang: str | None = None,
        name_template: str = "title_id",
        gentle: bool = False,
        referer: str | None = None,
        use_browser_cookies: bool = False,
        title: str | None = None,
    ) -> Job:
        if self._min_free and self._free_bytes() < self._min_free:
            raise DownloadFailure(ErrorCode.DISK_FULL)
        job_id = uuid.uuid4().hex
        job = Job(
            id=job_id,
            url=url,
            mode=mode,
            height=height,
            audio_format=audio_format,
            container=container,
            subtitles=subtitles,
            audio_lang=audio_lang,
            name_template=name_template,
            gentle=gentle,
            referer=referer,
            use_browser_cookies=use_browser_cookies,
            title=title,
            dir=self._base / job_id,
            created_at=self._clock(),
        )
        with self._lock:
            if self._stop.is_set():
                raise DownloadFailure(ErrorCode.CANCELLED)
            # Checked and inserted under one lock, so concurrent requests cannot overshoot the cap.
            if sum(1 for other in self._jobs.values() if other.active) >= self._max_queue:
                raise DownloadFailure(ErrorCode.QUEUE_FULL)
            job.dir.mkdir(parents=True)
            self._jobs[job_id] = job
            job.future = self._pool.submit(self._run, job)
        return job

    def cancel(self, job_id: str) -> Job | None:
        """Stop an active job, or discard a finished one with its file. None if unknown."""
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return None
            active = job.active
            if not active:
                del self._jobs[job_id]
        if not active:
            self._discard(job.dir)
            return job
        job.cancel_event.set()
        # Still waiting in the pool: it never starts, so finish it here.
        if job.future is not None and job.future.cancel():
            self._finish(job, "cancelled", ErrorCode.CANCELLED, USER_MESSAGES[ErrorCode.CANCELLED])
        return job

    def active_count(self) -> int:
        """Jobs that are queued or running (what a user would lose by closing the app)."""
        with self._lock:
            return sum(1 for job in self._jobs.values() if job.active)

    @property
    def output_dir(self) -> Path | None:
        """Folder the finished files are moved to, or None when they stay in temp."""
        return self._output_dir

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def cleanup(self) -> int:
        """Forget the jobs whose file in temp expired. A saved file never expires, so its record
        stays: "Abrir carpeta" works for as long as sifón runs."""
        now = self._clock()
        with self._lock:
            expired_ids = [
                job_id
                for job_id, job in self._jobs.items()
                if job.finished_at is not None and not job.saved and now - job.finished_at > self._ttl
            ]
            expired = [self._jobs.pop(job_id) for job_id in expired_ids]
        for job in expired:
            self._discard(job.dir)
        self._retry_undeleted()
        return len(expired)

    def _discard(self, path: Path) -> None:
        """Delete a job folder. On Windows a file a client is still reading cannot be deleted:
        remember the folder and try again on the next sweep instead of leaving it until exit."""
        shutil.rmtree(path, ignore_errors=True)
        if path.exists():
            with self._lock:
                self._undeleted.add(path)

    def _retry_undeleted(self) -> None:
        with self._lock:
            pending = list(self._undeleted)
        for path in pending:
            shutil.rmtree(path, ignore_errors=True)
            if not path.exists():
                with self._lock:
                    self._undeleted.discard(path)

    def start_sweeper(self, interval: float = 60.0) -> None:
        if self._sweeper is not None:
            return

        def loop():
            self.touch_alive()
            while not self._stop.wait(interval):
                self.touch_alive()
                self.cleanup()

        self._sweeper = threading.Thread(target=loop, name="sweeper", daemon=True)
        self._sweeper.start()

    def touch_alive(self) -> None:
        """Heartbeat file: a later run deletes this directory only if the heartbeat went stale."""
        try:
            (self._base / ALIVE_FILE).touch()
        except OSError:
            log.exception("could not write heartbeat")

    def shutdown(self, timeout: float = 10.0) -> None:
        """Take no more jobs, cancel the ones there are and wait for them before deleting the folder.

        A conversion or a copy cannot be interrupted: past `timeout` the folder is left in place
        for the next start to sweep, rather than deleted under a worker that is using it.
        """
        with self._lock:
            self._stop.set()
            jobs = [job for job in self._jobs.values() if job.active]
        for job in jobs:
            job.cancel_event.set()
        self._pool.shutdown(wait=False, cancel_futures=True)
        _, running = wait([job.future for job in jobs if not job.future.done()], timeout)
        if running:
            log.warning("%d jobs still working at shutdown; their folder is left for the next start", len(running))
            return
        shutil.rmtree(self._base, ignore_errors=True)

    def _run(self, job: Job) -> None:
        if job.cancel_event.is_set():
            self._finish(job, "cancelled", ErrorCode.CANCELLED, USER_MESSAGES[ErrorCode.CANCELLED])
            return
        job.started_at = self._clock()
        job.status = "downloading"
        try:
            path = Path(self._runner(job, lambda d: self._on_progress(job, d)))
        except DownloadFailure as failure:
            if failure.code is ErrorCode.CANCELLED:
                self._finish(job, "cancelled", failure.code, failure.message)
            else:
                self._finish(job, "error", failure.code, failure.message)
        except Exception as exc:
            # Type name only: the message and traceback of yt-dlp errors embed the full URL.
            log.error("job %s crashed (%s)", job.id, type(exc).__name__)
            self._finish(job, "error", ErrorCode.UNKNOWN, USER_MESSAGES[ErrorCode.UNKNOWN])
        else:
            if job.cancel_event.is_set():  # cancelled while ffmpeg was post-processing
                self._finish(job, "cancelled", ErrorCode.CANCELLED, USER_MESSAGES[ErrorCode.CANCELLED])
            else:
                self._finish(job, "done", path=self._save(job, path))

    def _save(self, job: Job, path: Path) -> Path:
        """Move the finished file out of temp when a folder was configured.

        A failure here never costs the download: the file stays in temp and the job reports
        `saved: false` with its temp path, so the page (or the person) can still take it.
        """
        if self._output_dir is None:
            job.delivery = "temp"
            return path
        try:
            target = Path(self._deliver(path, self._output_dir))
        except OSError as exc:
            # Type name only: the message would carry the person's folder and user name.
            log.warning("job %s could not be saved into the output folder (%s)", job.id, type(exc).__name__)
            job.delivery = "failed"
            return path
        job.saved = True
        job.delivery = "saved"
        self._discard(job.dir)
        return target

    def _check_limits(self, job: Job, data: dict) -> None:
        """Raise from inside yt-dlp's progress hook to abort the download."""
        if job.cancel_event.is_set():
            raise DownloadFailure(ErrorCode.CANCELLED)
        if self._max_filesize:
            total = data.get("total_bytes") or data.get("total_bytes_estimate") or 0
            if max(total, data.get("downloaded_bytes") or 0) > self._max_filesize:
                raise DownloadFailure(ErrorCode.TOO_LARGE)
        if self._min_free:
            now = time.monotonic()
            if now - self._last_disk_check >= 2.0:
                self._last_disk_check = now
                if self._free_bytes() < self._min_free:
                    raise DownloadFailure(ErrorCode.DISK_FULL)

    def _on_progress(self, job: Job, data: dict) -> None:
        status = data.get("status")
        if status == "downloading":
            self._check_limits(job, data)
            total = data.get("total_bytes") or data.get("total_bytes_estimate")
            if data.get("filename") != job.part:  # the next track starts from zero
                job.part = data.get("filename")
                job.percent = 0.0
                codecs = data.get("info_dict") or {}
                job.track = (
                    "audio" if codecs.get("vcodec") == "none" else "video" if codecs.get("acodec") == "none" else None
                )
            if total:
                percent = min(data.get("downloaded_bytes", 0) / total * 100.0, 99.9)
                job.percent = max(job.percent, percent)
            job.speed = data.get("speed")
            job.eta = data.get("eta")
            job.status = "downloading"
        elif status == "processing":
            job.speed = None
            job.eta = None
            job.status = "processing"
        elif status == "warning":
            job.warning = data.get("warning")

    def _finish(
        self,
        job: Job,
        status: str,
        code: ErrorCode | None = None,
        message: str | None = None,
        path: Path | None = None,
    ) -> None:
        job.finished_at = self._clock()
        job.error_code = code.value if code else None
        job.error_message = message
        job.speed = None
        job.eta = None
        if status != "done":
            # Nothing is left to download, so a failed or cancelled job frees its partial files now.
            self._discard(job.dir)
        if path is not None:
            job.file_path = path
            job.filename = path.name
            job.percent = 100.0
            if not job.saved:
                job.expires_at = job.finished_at + self._ttl
        self._log(job, status)
        # Status flips last: anyone who sees "done"/"error" also sees a complete record and log line.
        job.status = status
        if self._on_finish is not None:
            try:
                self._on_finish(job)
            except Exception as exc:  # noqa: BLE001 -- a listener must never break the record
                log.warning("on_finish listener failed: %s", type(exc).__name__)

    def _log(self, job: Job, status: str) -> None:
        if self._log_path is None:
            return
        started = job.started_at if job.started_at is not None else job.finished_at
        entry = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "job_id": job.id,
            "mode": job.mode,
            "status": status,
            "duration_s": round(job.finished_at - started, 2),
            "error_code": job.error_code,
            "host": urlsplit(job.url).hostname,
        }
        try:
            with self._log_path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(entry) + "\n")
        except OSError:
            log.exception("could not write jobs log")
