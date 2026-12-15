from __future__ import annotations

import re

import yt_dlp
from yt_dlp.utils import DownloadError

from app.errors import DownloadFailure, ErrorCode, map_error
from app.formats import LANGUAGE_PATTERN, session_options

# A longer list is cut here: the page lists every entry with a checkbox.
MAX_PLAYLIST_ENTRIES = 200


def _language(code) -> bool:
    return isinstance(code, str) and re.fullmatch(LANGUAGE_PATTERN, code) is not None


def _subtitle_tracks(raw: dict) -> list[dict]:
    tracks: dict[str, dict] = {}
    for code, items in (raw.get("subtitles") or {}).items():
        if not _language(code):  # also drops YouTube's "live_chat"
            continue
        name = next((item.get("name") for item in items or [] if item.get("name")), None)
        tracks[code] = {"code": code, "name": name, "automatic": False}
    spoken = raw.get("language")
    for code, items in (raw.get("automatic_captions") or {}).items():
        # YouTube machine-translates its automatic captions into ~100 languages; only the
        # spoken language is worth offering.
        if code in tracks or not _language(code) or not (code.endswith("-orig") or code == spoken):
            continue
        name = next((item.get("name") for item in items or [] if item.get("name")), None)
        tracks[code] = {"code": code, "name": name, "automatic": True}
    return sorted(tracks.values(), key=lambda track: (track["automatic"], track["code"]))


def _audio_languages(raw: dict) -> list[dict]:
    found: dict[str, dict] = {}
    for fmt in raw.get("formats") or []:
        code = fmt.get("language")
        if fmt.get("acodec") == "none" or not _language(code):
            continue
        original = "original" in (fmt.get("format_note") or "").lower() or (fmt.get("language_preference") or 0) >= 10
        entry = found.setdefault(code, {"code": code, "original": False})
        entry["original"] = entry["original"] or original
    return sorted(found.values(), key=lambda lang: (not lang["original"], lang["code"]))


def summarize_info(raw: dict) -> dict:
    heights = sorted(
        {
            int(fmt["height"])
            for fmt in raw.get("formats") or []
            if fmt.get("height") and fmt.get("vcodec") != "none"
        },
        reverse=True,
    )
    return {
        "kind": "video",
        "title": raw.get("title") or "video",
        "thumbnail": raw.get("thumbnail"),
        "duration": raw.get("duration"),
        "uploader": raw.get("uploader") or raw.get("channel"),
        "heights": heights,
        "subtitles": _subtitle_tracks(raw),
        "audio_languages": _audio_languages(raw),
        "entries": [],
    }


def _is_playlist(raw: dict) -> bool:
    return raw.get("_type") == "playlist" or "entries" in raw


def playlist_entries(raw: dict) -> list[dict]:
    entries = []
    for entry in raw.get("entries") or []:
        if not entry:
            continue
        url = entry.get("webpage_url") or entry.get("url")
        if not isinstance(url, str) or not url.startswith(("http://", "https://")):
            continue  # a bare id the page could not send back as a link
        entries.append({"url": url, "title": entry.get("title") or url, "duration": entry.get("duration")})
    return entries[:MAX_PLAYLIST_ENTRIES]


def summarize_playlist(raw: dict, entries: list[dict]) -> dict:
    return {
        "kind": "playlist",
        "title": raw.get("title") or "Lista de reproducción",
        "thumbnail": raw.get("thumbnail"),
        "duration": None,
        "uploader": raw.get("uploader") or raw.get("channel"),
        "heights": [],
        "subtitles": [],
        "audio_languages": [],
        "entries": entries,
    }


def fetch_info(
    url: str,
    ytdlp_cls=yt_dlp.YoutubeDL,
    proxy: str | None = None,
    js_runtimes: dict | None = None,
    referer: str | None = None,
    cookies_from_browser: tuple | None = None,
) -> dict:
    opts = {
        "quiet": True,
        "no_warnings": True,
        # A link to one video inside a list (watch?v=...&list=...) is that video; a link to the
        # list itself returns its entries, flat: titles and links only, no page per video.
        "noplaylist": True,
        "extract_flat": "in_playlist",
        "playlistend": MAX_PLAYLIST_ENTRIES,
        "skip_download": True,
        "socket_timeout": 20,
    }
    if proxy:
        opts["proxy"] = proxy
    if js_runtimes is not None:
        opts["js_runtimes"] = js_runtimes
    opts.update(session_options(referer, cookies_from_browser))
    try:
        with ytdlp_cls(opts) as ydl:
            raw = ydl.extract_info(url, download=False)
            if raw is None:
                raise DownloadFailure(ErrorCode.UNKNOWN)
            raw = ydl.sanitize_info(raw)
            if not _is_playlist(raw):
                return summarize_info(raw)
            entries = playlist_entries(raw)
            if not entries:
                raise DownloadFailure(ErrorCode.UNKNOWN)
            if len(entries) > 1:
                return summarize_playlist(raw, entries)
            # Some sites wrap a single video in a list: show it as the video it is.
            single = ydl.extract_info(entries[0]["url"], download=False)
            if single is None:
                raise DownloadFailure(ErrorCode.UNKNOWN)
            single = ydl.sanitize_info(single)
            if _is_playlist(single):
                return summarize_playlist(single, playlist_entries(single) or entries)
            return summarize_info(single)
    except DownloadError as error:
        raise DownloadFailure(map_error(str(error))) from error
