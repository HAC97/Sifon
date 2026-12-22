import re

AUDIO_CODECS = {"mp3": "mp3", "m4a": "m4a", "opus": "opus"}
CONTAINERS = ("mp4", "mkv")

# "best" or a pixel height. Sites list any height (144, 240, 1088...), so any is accepted.
HEIGHT_PATTERN = r"^(best|[1-9][0-9]{1,3})$"
# A language tag such as "es", "en-US" or "pt_BR". It ends up inside a yt-dlp format filter and
# in `subtitleslangs` (read as a regex), so nothing but letters, digits, "-" and "_" gets in.
LANGUAGE_PATTERN = r"^[A-Za-z]{2,3}([-_][A-Za-z0-9]{1,8}){0,3}$"
# The page a video was found on, sent as Referer. It becomes an HTTP header, so no whitespace
# (that includes CR/LF: no header injection).
REFERER_PATTERN = r"^https?://[^\s]{1,2040}$"

# ffmpeg is a child process with its own networking, so it can reach hosts without passing the
# egress proxy. This allow-list keeps it to plain http(s) and in particular refuses `httpproxy://`,
# which ffmpeg treats as "connect straight to this host:port". Cost: when ffmpeg itself (rare:
# SAMPLE-AES HLS, some live streams) must fetch https segments through our proxy it needs
# `httpproxy` internally, so those downloads fail instead of risking a direct connection.
FFMPEG_INPUT_PROTOCOLS = "http,https,tls,tcp,crypto,data"

# File name of the result. Lengths keep the full path under Windows' 260 limit even inside the
# temp dir; every job has its own folder, so two jobs never fight over one name.
OUTTMPLS = {
    "title_id": "%(title).120s [%(id)s].%(ext)s",
    "title": "%(title).150s.%(ext)s",
    "uploader_title": "%(uploader,channel|sin autor).60s - %(title).100s.%(ext)s",
    "date_title": "%(upload_date>%Y-%m-%d,release_date>%Y-%m-%d|sin fecha)s %(title).120s.%(ext)s",
}
OUTTMPL = OUTTMPLS["title_id"]


def _check(value: str, pattern: str, what: str) -> None:
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise ValueError(f"invalid {what}: {value!r}")


def video_selector(height: str = "best", audio_lang: str | None = None) -> str:
    _check(height, HEIGHT_PATTERN, "height")
    cap = "" if height == "best" else f"[height<={height}]"
    plain = f"bv*{cap}+ba/b{cap}"
    if audio_lang is None:
        return plain
    _check(audio_lang, LANGUAGE_PATTERN, "audio language")
    # The chosen dub when the site has it; otherwise yt-dlp's default, which prefers the original.
    return f"bv*{cap}+ba[language^={audio_lang}]/{plain}"


def audio_selector(audio_lang: str | None = None) -> str:
    if audio_lang is None:
        return "bestaudio/best"
    _check(audio_lang, LANGUAGE_PATTERN, "audio language")
    return f"ba[language^={audio_lang}]/bestaudio/best"


def session_options(referer: str | None = None, cookies_from_browser: tuple | None = None) -> dict:
    """What makes the site treat the request as coming from its own page (and its own user)."""
    opts = {}
    if referer is not None:
        _check(referer, REFERER_PATTERN, "referer")
        # Merged by yt-dlp over its default headers and sent with every request, segments included.
        opts["http_headers"] = {"Referer": referer}
    if cookies_from_browser is not None:
        opts["cookiesfrombrowser"] = cookies_from_browser
    return opts


def ytdlp_options(
    mode: str,
    height: str,
    audio_format: str,
    outtmpl: str,
    progress_hook,
    postprocessor_hook=None,
    proxy: str | None = None,
    match_filter=None,
    js_runtimes: dict | None = None,
    container: str = "mp4",
    subtitles: str | None = None,
    audio_lang: str | None = None,
    gentle: bool = False,
    logger=None,
    referer: str | None = None,
    cookies_from_browser: tuple | None = None,
    post_hook=None,
) -> dict:
    opts = {
        "outtmpl": outtmpl,
        "noplaylist": True,
        "playlist_items": "1",
        "quiet": True,
        "no_warnings": True,
        "windowsfilenames": True,
        "socket_timeout": 20,
        "retries": 3,
        "progress_hooks": [progress_hook],
        "external_downloader_args": {"ffmpeg_i": ["-protocol_whitelist", FFMPEG_INPUT_PROTOCOLS]},
    }
    if postprocessor_hook is not None:
        opts["postprocessor_hooks"] = [postprocessor_hook]
    if post_hook is not None:
        opts["post_hooks"] = [post_hook]  # called with the final path, after every postprocessor
    if proxy:
        opts["proxy"] = proxy
    if match_filter is not None:
        opts["match_filter"] = match_filter
    if js_runtimes is not None:
        opts["js_runtimes"] = js_runtimes
    if logger is not None:
        opts["logger"] = logger
    opts.update(session_options(referer, cookies_from_browser))
    if gentle:
        # Fewer requests per second and smaller ranges: slower, but sites (YouTube above all)
        # are less likely to answer 429 or to ask "are you a bot?".
        opts["sleep_interval_requests"] = 1
        opts["sleep_interval"] = 2
        opts["max_sleep_interval"] = 6
        opts["http_chunk_size"] = 10 * 1024 * 1024

    if mode == "video":
        if container not in CONTAINERS:
            raise ValueError(f"invalid container: {container!r}")
        opts["format"] = video_selector(height, audio_lang)
        if container == "mp4":
            # Resolution first, then prefer mp4/m4a so the mp4 merge is a plain remux when possible.
            opts["format_sort"] = ["res", "ext:mp4:m4a"]
        else:
            # mkv holds any codec: after resolution, yt-dlp's own order (AV1/VP9, Opus) decides.
            opts["format_sort"] = ["res"]
        opts["merge_output_format"] = container
        if subtitles is not None:
            _check(subtitles, LANGUAGE_PATTERN, "subtitle language")
            # Uploaded subtitles when they exist, the site's automatic ones otherwise.
            opts["writesubtitles"] = True
            opts["writeautomaticsub"] = True
            opts["subtitleslangs"] = [subtitles]
            # Embedded into the video; the separate subtitle file is deleted afterwards.
            opts["postprocessors"] = [{"key": "FFmpegEmbedSubtitle", "already_have_subtitle": False}]
    elif mode == "audio":
        if audio_format not in AUDIO_CODECS:
            raise ValueError(f"invalid audio format: {audio_format!r}")
        opts["format"] = audio_selector(audio_lang)
        processor = {"key": "FFmpegExtractAudio", "preferredcodec": AUDIO_CODECS[audio_format]}
        if audio_format == "mp3":
            processor["preferredquality"] = "192"
        opts["postprocessors"] = [processor]
    else:
        raise ValueError(f"invalid mode: {mode!r}")
    return opts
