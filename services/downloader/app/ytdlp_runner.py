from __future__ import annotations

import os
import re
import shutil
from pathlib import Path

import yt_dlp
from yt_dlp.utils import DownloadError

from app.browser_cookies import cookies_option, find_profile
from app.errors import DownloadFailure, ErrorCode, map_error
from app.formats import OUTTMPLS, ytdlp_options
from app.mp4_repair import remux_to, repair_mp4
from app.runtimes import js_runtimes_option

_PARTIAL_SUFFIXES = (".part", ".ytdl", ".temp")
_UNSAFE_IN_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED_NAMES = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


def rename_to_title(path: Path, title: str) -> Path:
    """Give the file a human name (the page's title) when yt-dlp only had a bare stream."""
    stem = _UNSAFE_IN_NAME.sub("_", title).strip(" .")[:120].rstrip(" .")
    if not stem or stem.upper() in _RESERVED_NAMES:
        return path
    target = path.with_name(stem + path.suffix)
    if target == path:
        return path
    os.replace(path, target)
    return target


class _SkipWatcher:
    """yt-dlp logger that only notices skipped stream fragments. It keeps no message: they can
    hold the full URL, which this app never logs."""

    def __init__(self) -> None:
        self.skipped = False

    def debug(self, message: str) -> None:
        # yt-dlp reports a missing HLS/DASH piece on screen ("Skipping fragment 12 ...") and goes
        # on, so the file can come out shorter than the video without any error.
        if "Skipping fragment" in message:
            self.skipped = True

    def info(self, message: str) -> None:
        self.debug(message)

    def warning(self, message: str) -> None:
        self.debug(message)

    def error(self, message: str) -> None:
        pass


def find_output(job_dir: Path) -> Path:
    candidates = [
        p for p in job_dir.iterdir() if p.is_file() and not p.name.endswith(_PARTIAL_SUFFIXES)
    ]
    if not candidates:
        raise DownloadFailure(ErrorCode.UNKNOWN)
    return max(candidates, key=lambda p: p.stat().st_size)


def run_download(
    job,
    on_progress,
    ytdlp_cls=yt_dlp.YoutubeDL,
    which=shutil.which,
    proxy: str | None = None,
    max_duration_s: float | None = None,
    profile_finder=find_profile,
) -> Path:
    if which("ffmpeg") is None:
        raise DownloadFailure(ErrorCode.FFMPEG_MISSING)

    rejected: list[str] = []

    def match_filter(info: dict, *, incomplete: bool = False):
        # yt-dlp skips a rejected video without raising; `rejected` is how we notice afterwards.
        if info.get("is_live"):
            rejected.append("live")
            return "live stream"
        duration = info.get("duration")
        if max_duration_s and duration and duration > max_duration_s:
            rejected.append("long")
            return "too long"
        return None

    def postprocessor_hook(data: dict) -> None:
        if data.get("status") == "started":
            on_progress({"status": "processing"})

    finished: list[str] = []  # where yt-dlp says it left the file
    watcher = _SkipWatcher()
    opts = ytdlp_options(
        job.mode,
        job.height,
        job.audio_format,
        str(job.dir / OUTTMPLS[job.name_template]),
        on_progress,
        postprocessor_hook,
        proxy=proxy,
        match_filter=match_filter,
        js_runtimes=js_runtimes_option(which),
        container=job.container,
        subtitles=job.subtitles,
        audio_lang=job.audio_lang,
        gentle=job.gentle,
        logger=watcher,
        referer=job.referer,
        cookies_from_browser=cookies_option(job.use_browser_cookies, profile_finder),
        post_hook=finished.append,
    )
    try:
        with ytdlp_cls(opts) as ydl:
            ydl.download([job.url])
    except DownloadError as error:
        raise DownloadFailure(map_error(str(error))) from error
    if rejected:
        raise DownloadFailure(ErrorCode.TOO_LONG)
    output = Path(finished[-1]) if finished and Path(finished[-1]).is_file() else find_output(job.dir)
    if job.mode == "video" and output.suffix.lower() != f".{job.container}":
        # yt-dlp only applies the container when it merges two tracks, not to a single ready-made file.
        on_progress({"status": "processing"})
        remuxed = remux_to(output, job.container)
        if remuxed is None:
            on_progress({"status": "warning", "warning": "CONTAINER"})
        else:
            output = remuxed
    if job.mode == "video" and output.suffix.lower() == ".mp4":
        repair_mp4(output)
    if watcher.skipped:
        on_progress({"status": "warning", "warning": "INCOMPLETE"})
    if job.title:
        output = rename_to_title(output, job.title)
    return output
