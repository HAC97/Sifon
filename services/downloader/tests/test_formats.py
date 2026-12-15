import pytest

from app.formats import OUTTMPL, OUTTMPLS, audio_selector, video_selector, ytdlp_options


def noop(_):
    pass


def test_best_selector_has_no_height_filter():
    assert video_selector("best") == "bv*+ba/b"


# 144 and 240 are what an old or small video offers; the page lists them, so they must work.
@pytest.mark.parametrize("height", ["144", "240", "360", "720", "1080", "2160", "4320"])
def test_height_selector_caps_resolution(height):
    assert video_selector(height) == f"bv*[height<={height}]+ba/b[height<={height}]"


@pytest.mark.parametrize("bad", ["0", "9", "12345", "", "1080p", "-1", "best; rm", "720]+ba/b[", None])
def test_invalid_height_rejected(bad):
    with pytest.raises(ValueError):
        video_selector(bad)


def test_audio_language_is_preferred_with_a_fallback_to_the_default_track():
    assert video_selector("720", "es") == "bv*[height<=720]+ba[language^=es]/bv*[height<=720]+ba/b[height<=720]"
    assert audio_selector("pt-BR") == "ba[language^=pt-BR]/bestaudio/best"
    assert audio_selector(None) == "bestaudio/best"


@pytest.mark.parametrize("bad", ["e", "es]/b[", "es.*", "español", "es us", ""])
def test_language_cannot_inject_into_the_format_filter(bad):
    with pytest.raises(ValueError):
        video_selector("best", bad)
    with pytest.raises(ValueError):
        ytdlp_options("video", "best", "mp3", "x", noop, subtitles=bad)


def test_subtitles_are_fetched_and_embedded_in_the_video():
    opts = ytdlp_options("video", "best", "mp3", "x", noop, subtitles="es")
    assert opts["writesubtitles"] is True and opts["writeautomaticsub"] is True
    assert opts["subtitleslangs"] == ["es"]
    assert opts["postprocessors"] == [{"key": "FFmpegEmbedSubtitle", "already_have_subtitle": False}]
    assert "writesubtitles" not in ytdlp_options("video", "best", "mp3", "x", noop)


def test_gentle_mode_spaces_requests_out():
    opts = ytdlp_options("video", "best", "mp3", "x", noop, gentle=True)
    assert opts["sleep_interval_requests"] >= 1 and opts["sleep_interval"] >= 1
    assert opts["max_sleep_interval"] >= opts["sleep_interval"]
    assert "sleep_interval" not in ytdlp_options("video", "best", "mp3", "x", noop)


def test_every_name_template_ends_with_the_extension_and_keeps_paths_short():
    for template in OUTTMPLS.values():
        assert template.endswith(".%(ext)s")
        assert "/" not in template and "\\" not in template
        assert "%(title)" in template and "%(title)s" not in template  # the title is always truncated


def test_the_page_is_sent_as_referer_and_the_session_only_when_given():
    opts = ytdlp_options("audio", "best", "mp3", "x", noop, referer="https://site.example/watch/1",
                         cookies_from_browser=("firefox", "C:/p", None, None))
    assert opts["http_headers"] == {"Referer": "https://site.example/watch/1"}
    assert opts["cookiesfrombrowser"] == ("firefox", "C:/p", None, None)
    plain = ytdlp_options("audio", "best", "mp3", "x", noop)
    assert "http_headers" not in plain and "cookiesfrombrowser" not in plain


@pytest.mark.parametrize("bad", ["https://a.example/\r\nX-Evil: 1", "https://a b", "ftp://a.example/", "javascript:x", ""])
def test_a_referer_cannot_inject_headers_or_other_schemes(bad):
    with pytest.raises(ValueError):
        ytdlp_options("video", "best", "mp3", "x", noop, referer=bad)


def test_video_options_merge_to_mp4_and_prefer_compatible_codecs():
    opts = ytdlp_options("video", "720", "mp3", "C:/t/%(title)s.%(ext)s", noop)
    assert opts["format"] == "bv*[height<=720]+ba/b[height<=720]"
    assert opts["merge_output_format"] == "mp4"
    assert opts["format_sort"] == ["res", "ext:mp4:m4a"]
    assert "postprocessors" not in opts


def test_mkv_merges_to_mkv_without_preferring_mp4_codecs():
    opts = ytdlp_options("video", "1080", "mp3", "x", noop, container="mkv")
    assert opts["format"] == "bv*[height<=1080]+ba/b[height<=1080]"
    assert opts["merge_output_format"] == "mkv"
    assert opts["format_sort"] == ["res"]



def test_mp3_audio_options_use_192k():
    opts = ytdlp_options("audio", "best", "mp3", "x", noop)
    assert opts["format"] == "bestaudio/best"
    assert opts["postprocessors"] == [
        {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "192"}
    ]


@pytest.mark.parametrize("fmt", ["m4a", "opus"])
def test_other_audio_formats_have_no_forced_bitrate(fmt):
    opts = ytdlp_options("audio", "best", fmt, "x", noop)
    assert opts["postprocessors"] == [{"key": "FFmpegExtractAudio", "preferredcodec": fmt}]


def test_playlists_are_limited_to_first_item():
    for mode in ("video", "audio"):
        opts = ytdlp_options(mode, "best", "mp3", "x", noop)
        assert opts["noplaylist"] is True
        assert opts["playlist_items"] == "1"


def test_hooks_and_outtmpl_are_wired():
    pp = lambda d: None  # noqa: E731
    opts = ytdlp_options("video", "best", "mp3", "OUT", noop, pp)
    assert opts["outtmpl"] == "OUT"
    assert opts["progress_hooks"] == [noop]
    assert opts["postprocessor_hooks"] == [pp]


def test_invalid_mode_and_audio_format_rejected():
    with pytest.raises(ValueError):
        ytdlp_options("gif", "best", "mp3", "x", noop)
    with pytest.raises(ValueError):
        ytdlp_options("audio", "best", "wav", "x", noop)
    with pytest.raises(ValueError):
        ytdlp_options("video", "best", "mp3", "x", noop, container="avi")


def test_outtmpl_truncates_title_and_includes_id():
    assert "%(title).120s" in OUTTMPL
    assert "[%(id)s]" in OUTTMPL
