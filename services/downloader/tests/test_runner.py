import shutil
import subprocess
from pathlib import Path

import pytest
from yt_dlp.utils import DownloadError

from app.errors import DownloadFailure, ErrorCode
from app.jobs import Job
from app.ytdlp_runner import find_output, run_download


def make_job(tmp_path, mode="video"):
    return Job(id="j", url="https://example.com/v", mode=mode, height="best", audio_format="mp3", dir=tmp_path)


def fake_ydl(error=None, screen=()):
    class FakeYDL:
        instances = []

        def __init__(self, opts):
            self.opts = opts
            FakeYDL.instances.append(self)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def download(self, urls):
            if error is not None:
                raise error
            for line in screen:  # what yt-dlp's to_screen hands a configured logger
                self.opts["logger"].debug(line)
            out = Path(self.opts["outtmpl"]).parent / "Title [abc].mp4"
            self.opts["progress_hooks"][0]({"status": "downloading", "downloaded_bytes": 1, "total_bytes": 2})
            self.opts["postprocessor_hooks"][0]({"status": "started"})
            out.write_bytes(b"x")

    return FakeYDL


def has_ffmpeg(_name):
    return "ffmpeg"


def test_run_download_returns_output_and_forwards_progress(tmp_path):
    events = []
    cls = fake_ydl()
    path = run_download(make_job(tmp_path), events.append, ytdlp_cls=cls, which=has_ffmpeg)
    assert path == tmp_path / "Title [abc].mp4"
    assert [e["status"] for e in events] == ["downloading", "processing"]
    assert cls.instances[0].opts["outtmpl"].startswith(str(tmp_path))


def test_skipped_fragments_mark_the_file_incomplete(tmp_path):
    events = []
    cls = fake_ydl(screen=["[download] fragment not found; Skipping fragment 12 ..."])
    run_download(make_job(tmp_path), events.append, ytdlp_cls=cls, which=has_ffmpeg)
    assert events[-1] == {"status": "warning", "warning": "INCOMPLETE"}


def test_a_complete_stream_has_no_warning(tmp_path):
    events = []
    cls = fake_ydl(screen=["[download] Destination: x.mp4", "[hlsnative] Total fragments: 3"])
    run_download(make_job(tmp_path), events.append, ytdlp_cls=cls, which=has_ffmpeg)
    assert all(e["status"] != "warning" for e in events)


def test_the_chosen_name_template_is_used(tmp_path):
    cls = fake_ydl()
    job = make_job(tmp_path)
    job.name_template = "uploader_title"
    run_download(job, lambda d: None, ytdlp_cls=cls, which=has_ffmpeg)
    assert cls.instances[0].opts["outtmpl"].endswith("%(uploader,channel|sin autor).60s - %(title).100s.%(ext)s")


@pytest.mark.parametrize(
    "title, name",
    [
        ("Mi video: parte 1/2?", "Mi video_ parte 1_2_.mp4"),
        ("  .. ", "Title [abc].mp4"),  # nothing usable: yt-dlp's name stays
        ("CON", "Title [abc].mp4"),  # a reserved Windows name
        ("x" * 300, "x" * 120 + ".mp4"),
    ],
)
def test_a_page_title_names_the_file(tmp_path, title, name):
    job = make_job(tmp_path)
    job.title = title
    path = run_download(job, lambda d: None, ytdlp_cls=fake_ydl(), which=has_ffmpeg)
    assert path.name == name and path.read_bytes() == b"x"
    assert [p.name for p in tmp_path.iterdir()] == [name]


def test_the_session_is_read_only_when_the_job_asks_for_it(tmp_path):
    from app.browser_cookies import BrowserProfile

    profile = BrowserProfile("Zen", tmp_path)
    cls = fake_ydl()
    run_download(make_job(tmp_path), lambda d: None, ytdlp_cls=cls, which=has_ffmpeg, profile_finder=lambda: profile)
    assert "cookiesfrombrowser" not in cls.instances[0].opts

    job = make_job(tmp_path)
    job.use_browser_cookies = True
    job.referer = "https://site.example/v"
    run_download(job, lambda d: None, ytdlp_cls=cls, which=has_ffmpeg, profile_finder=lambda: profile)
    assert cls.instances[1].opts["cookiesfrombrowser"] == ("firefox", str(tmp_path), None, None)
    assert cls.instances[1].opts["http_headers"] == {"Referer": "https://site.example/v"}


def test_missing_ffmpeg_fails_before_touching_yt_dlp(tmp_path):
    cls = fake_ydl()
    with pytest.raises(DownloadFailure) as exc:
        run_download(make_job(tmp_path), lambda d: None, ytdlp_cls=cls, which=lambda _n: None)
    assert exc.value.code == ErrorCode.FFMPEG_MISSING
    assert cls.instances == []


def test_download_error_is_mapped(tmp_path):
    cls = fake_ydl(DownloadError("ERROR: Unsupported URL: https://example.com/v"))
    with pytest.raises(DownloadFailure) as exc:
        run_download(make_job(tmp_path), lambda d: None, ytdlp_cls=cls, which=has_ffmpeg)
    assert exc.value.code == ErrorCode.UNSUPPORTED_SITE


def test_audio_job_passes_audio_options(tmp_path):
    cls = fake_ydl()
    run_download(make_job(tmp_path, "audio"), lambda d: None, ytdlp_cls=cls, which=has_ffmpeg)
    assert cls.instances[0].opts["postprocessors"][0]["preferredcodec"] == "mp3"


def test_find_output_ignores_partial_files_and_picks_largest(tmp_path):
    (tmp_path / "a.mp4.part").write_bytes(b"x" * 500)
    (tmp_path / "a.ytdl").write_bytes(b"x" * 500)
    (tmp_path / "small.mp4").write_bytes(b"x")
    (tmp_path / "big.mp4").write_bytes(b"xxxx")
    assert find_output(tmp_path) == tmp_path / "big.mp4"


def test_find_output_without_files_is_unknown_failure(tmp_path):
    (tmp_path / "only.part").write_bytes(b"x")
    with pytest.raises(DownloadFailure) as exc:
        find_output(tmp_path)
    assert exc.value.code == ErrorCode.UNKNOWN


# --- the container that was asked for -------------------------------------------------------------


def ydl_leaving(make_file):
    """A yt-dlp that ends with one ready-made file (no merge) and reports where it is."""

    class ReadyMade:
        def __init__(self, opts):
            self.opts = opts

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def download(self, urls):
            folder = Path(self.opts["outtmpl"]).parent
            (folder / "extra.json").write_bytes(b"x" * 1_000_000)  # bigger than the video, and not it
            self.opts["post_hooks"][0](str(make_file(folder)))

    return ReadyMade


def clip(name, *codecs):
    def make(folder):
        target = folder / name
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=64x64:rate=5:duration=1",
             "-f", "lavfi", "-i", "sine=duration=1", "-shortest", *codecs, str(target)], check=True)
        return target
    return make


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
@pytest.mark.parametrize(
    "asked, source, name, warns",
    [
        ("mp4", clip("v.mkv", "-c:v", "mpeg4", "-c:a", "aac"), "v.mp4", False),
        ("mkv", clip("v.mp4", "-c:v", "mpeg4", "-c:a", "aac"), "v.mkv", False),
        ("mp4", clip("v.avi", "-c:v", "wmv2", "-c:a", "aac"), "v.avi", True),  # no ffmpeg version puts wmv2 in an mp4
        ("mp4", clip("v.m4a", "-map", "1:a", "-c:a", "aac"), "v.m4a", True),  # no video at all
    ],
)
def test_a_single_file_ends_in_the_container_that_was_asked_for(tmp_path, asked, source, name, warns):
    job, events = make_job(tmp_path), []
    job.container = asked
    path = run_download(job, events.append, ytdlp_cls=ydl_leaving(source), which=has_ffmpeg)
    assert path == tmp_path / name and path.is_file()
    assert ({"status": "warning", "warning": "CONTAINER"} in events) is warns
    head = path.read_bytes()[:12]
    if name.endswith(".mp4"):
        assert head[4:8] == b"ftyp"
    if name.endswith(".mkv"):
        assert head[:4] == b"\x1aE\xdf\xa3"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["extra.json", name]
