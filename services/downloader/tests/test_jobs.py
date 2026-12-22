import json
import threading
import time

import pytest

from app.errors import DownloadFailure, ErrorCode
from app.jobs import JobManager


def wait_for(predicate, timeout=3.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("timed out waiting for condition")


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


@pytest.fixture
def make_manager(tmp_path):
    made = []

    def _make(runner, **kwargs):
        manager = JobManager(tmp_path / f"base{len(made)}", runner, **kwargs)
        made.append(manager)
        return manager

    yield _make
    for manager in made:
        manager.shutdown()


def ok_runner(job, on_progress):
    path = job.dir / "out.mp4"
    path.write_bytes(b"x")
    return path


def test_successful_job_ends_done_with_file(make_manager):
    manager = make_manager(ok_runner)
    job = manager.create("https://example.com/v", "video")
    wait_for(lambda: job.status == "done")
    assert job.filename == "out.mp4"
    assert job.percent == 100.0
    assert job.file_path.read_bytes() == b"x"
    assert job.snapshot()["error_code"] is None


def test_the_manager_tells_a_listener_when_a_job_ends(make_manager):
    seen = []
    manager = make_manager(ok_runner, on_finish=lambda job: seen.append((job.status, job.id)))
    job = manager.create("https://example.com/v", "video")
    wait_for(lambda: job.status == "done")
    wait_for(lambda: len(seen) == 1)
    assert seen == [("done", job.id)]


def test_a_broken_listener_never_breaks_the_job(make_manager):
    def boom(job):
        raise RuntimeError("listener exploded")

    manager = make_manager(ok_runner, on_finish=boom)
    job = manager.create("https://example.com/v", "video")
    wait_for(lambda: job.status == "done")
    assert job.filename == "out.mp4"


def test_download_failure_is_reported_with_its_code(make_manager):
    def runner(job, on_progress):
        raise DownloadFailure(ErrorCode.GEO_BLOCKED)

    manager = make_manager(runner)
    job = manager.create("https://example.com/v", "video")
    wait_for(lambda: job.status == "error")
    assert job.error_code == "GEO_BLOCKED"
    assert job.error_message


def test_unexpected_exception_becomes_unknown_error(make_manager):
    def runner(job, on_progress):
        raise RuntimeError("boom")

    manager = make_manager(runner)
    job = manager.create("https://example.com/v", "audio")
    wait_for(lambda: job.status == "error")
    assert job.error_code == "UNKNOWN"


def test_progress_is_mapped_and_percent_never_goes_back(make_manager):
    mid, first, second = threading.Event(), threading.Event(), threading.Event()

    def runner(job, on_progress):
        on_progress({"status": "downloading", "downloaded_bytes": 50, "total_bytes": 100, "speed": 10.0, "eta": 5})
        on_progress({"status": "downloading", "downloaded_bytes": 20, "total_bytes": 100, "speed": 8.0, "eta": 9})
        mid.set()
        first.wait(3)
        on_progress({"status": "processing"})
        second.wait(3)
        return ok_runner(job, on_progress)

    manager = make_manager(runner)
    job = manager.create("https://example.com/v", "video")
    assert mid.wait(3)
    snap = job.snapshot()
    assert snap["status"] == "downloading"
    assert snap["percent"] == 50.0
    assert snap["speed"] == 8.0
    assert snap["eta"] == 9
    first.set()
    wait_for(lambda: job.status == "processing")
    assert job.speed is None
    second.set()
    wait_for(lambda: job.status == "done")
    assert job.percent == 100.0


def test_estimated_total_is_used_and_percent_is_capped_below_100(make_manager):
    mid, release = threading.Event(), threading.Event()

    def runner(job, on_progress):
        on_progress({"status": "downloading", "downloaded_bytes": 100, "total_bytes_estimate": 100})
        mid.set()
        release.wait(3)
        return ok_runner(job, on_progress)

    manager = make_manager(runner)
    job = manager.create("https://example.com/v", "video")
    assert mid.wait(3)
    assert job.percent < 100.0
    release.set()
    wait_for(lambda: job.status == "done")


def test_at_most_max_workers_run_at_once(make_manager):
    release = threading.Event()

    def runner(job, on_progress):
        release.wait(3)
        return ok_runner(job, on_progress)

    manager = make_manager(runner, max_workers=2)
    jobs = [manager.create(f"https://example.com/{i}", "video") for i in range(3)]
    wait_for(lambda: sorted(j.status for j in jobs) == ["downloading", "downloading", "queued"])
    assert len({j.dir for j in jobs}) == 3
    release.set()
    wait_for(lambda: all(j.status == "done" for j in jobs))


def test_cleanup_removes_only_expired_finished_jobs(make_manager):
    clock = Clock()
    hold = threading.Event()

    def runner(job, on_progress):
        if job.url.endswith("/slow"):
            hold.wait(3)
        return ok_runner(job, on_progress)

    manager = make_manager(runner, ttl_seconds=100, clock=clock)
    fast = manager.create("https://example.com/fast", "video")
    slow = manager.create("https://example.com/slow", "audio")
    wait_for(lambda: fast.status == "done")

    clock.t += 99
    assert manager.cleanup() == 0
    assert fast.dir.exists()

    clock.t += 2
    assert manager.cleanup() == 1
    assert manager.get(fast.id) is None
    assert not fast.dir.exists()
    assert manager.get(slow.id) is not None
    assert slow.dir.exists()
    hold.set()


def test_get_unknown_job_returns_none(make_manager):
    assert make_manager(ok_runner).get("nope") is None


def test_finished_job_is_logged_without_the_full_url(make_manager, tmp_path):
    log = tmp_path / "jobs.log"
    manager = make_manager(ok_runner, log_path=log)
    job = manager.create("https://example.com/watch?v=secret", "video")
    wait_for(lambda: job.status == "done")
    text = log.read_text(encoding="utf-8")
    entry = json.loads(text.splitlines()[0])
    assert entry["host"] == "example.com"
    assert entry["status"] == "done"
    assert entry["mode"] == "video"
    assert entry["job_id"] == job.id
    assert "duration_s" in entry
    assert "secret" not in text


def test_failed_job_log_has_error_code(make_manager, tmp_path):
    def runner(job, on_progress):
        raise DownloadFailure(ErrorCode.NETWORK)

    log = tmp_path / "jobs.log"
    manager = make_manager(runner, log_path=log)
    job = manager.create("https://example.com/v", "audio")
    wait_for(lambda: job.status == "error")
    entry = json.loads(log.read_text(encoding="utf-8").splitlines()[0])
    assert entry["status"] == "error"
    assert entry["error_code"] == "NETWORK"


def test_crash_log_never_contains_the_url(make_manager, caplog):
    def leaking(job, on_progress):
        raise RuntimeError("https://secret.example/x?token=abc")

    manager = make_manager(leaking)
    with caplog.at_level("DEBUG"):
        job = manager.create("https://secret.example/x?token=abc", "video")
        wait_for(lambda: job.status == "error")
    assert "secret.example" not in caplog.text
    assert "token=abc" not in caplog.text
    assert "RuntimeError" in caplog.text


# --- where the file goes without a browser --------------------------------------------------------


def test_finished_file_is_moved_out_of_temp_into_the_output_folder(make_manager, tmp_path):
    manager = make_manager(ok_runner, output_dir=tmp_path / "descargas")
    job = manager.create("https://example.com/v", "video")
    wait_for(lambda: job.status == "done")

    assert job.file_path == tmp_path / "descargas" / "out.mp4"
    assert job.file_path.read_bytes() == b"x"
    assert job.saved is True
    assert not (job.dir / "out.mp4").exists()


def test_snapshot_says_where_the_file_is_and_whether_it_was_saved(make_manager, tmp_path):
    manager = make_manager(ok_runner, output_dir=tmp_path / "descargas")
    job = manager.create("https://example.com/v", "video")
    wait_for(lambda: job.status == "done")

    snap = job.snapshot()
    assert snap["saved"] is True
    assert snap["delivery"] == "saved" and snap["expires_at"] is None
    assert snap["path"] == str(tmp_path / "descargas" / "out.mp4")


def test_a_file_that_cannot_be_moved_stays_in_temp_and_says_so(make_manager, tmp_path):
    blocked = tmp_path / "bloqueada"
    blocked.write_bytes(b"")  # a file where the folder should go: the move cannot happen
    manager = make_manager(ok_runner, output_dir=blocked)
    job = manager.create("https://example.com/v", "video")
    wait_for(lambda: job.status == "done")

    snap = job.snapshot()
    assert snap["saved"] is False
    assert snap["delivery"] == "failed"
    assert snap["expires_at"] == job.finished_at + 1800
    assert snap["path"] == str(job.dir / "out.mp4")
    assert (job.dir / "out.mp4").read_bytes() == b"x"


def test_the_saved_copy_survives_the_ttl_cleanup(make_manager, tmp_path):
    clock = Clock()
    manager = make_manager(ok_runner, output_dir=tmp_path / "descargas", ttl_seconds=100, clock=clock)
    job = manager.create("https://example.com/v", "video")
    wait_for(lambda: job.status == "done")

    clock.t += 101
    assert manager.cleanup() == 0  # its record stays too: "Abrir carpeta" keeps working
    assert manager.get(job.id) is job
    assert not job.dir.exists()
    assert job.file_path.read_bytes() == b"x"


def test_discarding_a_saved_job_leaves_the_person_s_file_alone(make_manager, tmp_path):
    manager = make_manager(ok_runner, output_dir=tmp_path / "descargas")
    job = manager.create("https://example.com/v", "video")
    wait_for(lambda: job.status == "done")

    manager.cancel(job.id)

    assert manager.get(job.id) is None
    assert not job.dir.exists()
    assert job.file_path.read_bytes() == b"x"


# --- tracks and shutdown --------------------------------------------------------------------------


def test_each_track_counts_from_zero(make_manager):
    seen = []

    def runner(job, on_progress):
        for name, codecs, done in (("v.mp4", {"acodec": "none"}, 99), ("a.m4a", {"vcodec": "none"}, 5)):
            on_progress({"status": "downloading", "filename": name, "info_dict": codecs,
                         "downloaded_bytes": done, "total_bytes": 100})
            seen.append((job.track, job.percent))
        return ok_runner(job, on_progress)

    job = make_manager(runner).create("https://example.com/v", "video")
    wait_for(lambda: job.status == "done")
    assert seen == [("video", 99.0), ("audio", 5.0)]


def test_shutdown_cancels_and_waits_before_deleting_the_folder(tmp_path):
    folder_was_there = []

    def runner(job, on_progress):
        try:
            while True:
                on_progress({"status": "downloading"})
                time.sleep(0.01)
        finally:
            time.sleep(0.1)
            folder_was_there.append(job.dir.is_dir())

    manager = JobManager(tmp_path / "base", runner, max_workers=1)
    running = manager.create("https://example.com/v", "video")
    manager.create("https://example.com/w", "video")
    wait_for(lambda: running.status == "downloading")
    manager.shutdown()
    assert folder_was_there == [True] and running.status == "cancelled"
    assert not manager.base_dir.exists()
    with pytest.raises(DownloadFailure):
        manager.create("https://example.com/x", "video")


def test_shutdown_leaves_the_folder_of_a_job_that_cannot_stop(tmp_path):
    release = threading.Event()

    def runner(job, on_progress):
        release.wait(5)
        return ok_runner(job, on_progress)

    manager = JobManager(tmp_path / "base", runner)
    job = manager.create("https://example.com/v", "video")
    wait_for(lambda: job.status == "downloading")
    manager.shutdown(timeout=0.05)
    try:
        assert job.dir.is_dir()
    finally:
        release.set()
    job.future.result(5)
