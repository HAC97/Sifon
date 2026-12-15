import pytest
from yt_dlp.utils import DownloadError

from app.errors import DownloadFailure, ErrorCode
from app.extractor import MAX_PLAYLIST_ENTRIES, fetch_info, summarize_info

RAW = {
    "title": "Me at the zoo",
    "thumbnail": "https://img.example/t.jpg",
    "duration": 19,
    "uploader": "jawed",
    "formats": [
        {"format_id": "140", "height": None, "vcodec": "none"},
        {"format_id": "18", "height": 360, "vcodec": "avc1"},
        {"format_id": "22", "height": 720, "vcodec": "avc1"},
        {"format_id": "137", "height": 720, "vcodec": "avc1"},
        {"format_id": "x", "height": 1080, "vcodec": None},
    ],
}


def test_summarize_lists_unique_video_heights_descending():
    info = summarize_info(RAW)
    assert info == {
        "kind": "video",
        "title": "Me at the zoo",
        "thumbnail": "https://img.example/t.jpg",
        "duration": 19,
        "uploader": "jawed",
        "heights": [1080, 720, 360],
        "subtitles": [],
        "audio_languages": [],
        "entries": [],
    }


def test_summarize_fills_defaults_for_sparse_info():
    info = summarize_info({"formats": []})
    assert info["title"] == "video"
    assert info["heights"] == []
    assert info["thumbnail"] is None
    assert info["uploader"] is None


def test_summarize_uses_channel_when_uploader_missing():
    assert summarize_info({"title": "t", "channel": "chan"})["uploader"] == "chan"


def test_subtitles_offer_uploaded_tracks_and_only_the_spoken_automatic_one():
    raw = {
        "language": "en",
        "subtitles": {
            "es": [{"ext": "vtt", "name": "Spanish"}],
            "live_chat": [{"ext": "json"}],
            "x.*": [{"ext": "vtt"}],  # not a language tag: never reaches yt-dlp's regex
        },
        "automatic_captions": {
            "en": [{"name": "English"}],
            "fr": [{"name": "French"}],  # machine translation
            "es": [{"name": "Spanish"}],  # already uploaded
        },
    }
    assert summarize_info(raw)["subtitles"] == [
        {"code": "es", "name": "Spanish", "automatic": False},
        {"code": "en", "name": "English", "automatic": True},
    ]


def test_audio_languages_put_the_original_first():
    raw = {
        "formats": [
            {"acodec": "opus", "vcodec": "none", "language": "es", "format_note": "Spanish, medium"},
            {"acodec": "opus", "vcodec": "none", "language": "en", "format_note": "English original (default)"},
            {"acodec": "opus", "vcodec": "none", "language": "es"},
            {"acodec": "none", "vcodec": "avc1", "language": "de"},  # video only: no audio track
            {"acodec": "mp4a", "language": None},
        ]
    }
    assert summarize_info(raw)["audio_languages"] == [
        {"code": "en", "original": True},
        {"code": "es", "original": False},
    ]


FLAT_LIST = {
    "_type": "playlist",
    "title": "Mi lista",
    "uploader": "canal",
    "entries": [
        {"url": "https://www.youtube.com/watch?v=a", "title": "A", "duration": 10},
        None,
        {"url": "b", "title": "bare id"},  # not a link: cannot be sent back to /api/jobs
        {"url": "https://www.youtube.com/watch?v=c", "title": None},
    ],
}


def fake_ydl(raw=None, error=None, by_url=None):
    class FakeYDL:
        opts = None
        urls: list[str] = []

        def __init__(self, opts):
            FakeYDL.opts = opts

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def extract_info(self, url, download=False):
            FakeYDL.urls.append(url)
            if error is not None:
                raise error
            if by_url and url in by_url:
                return by_url[url]
            return raw

        def sanitize_info(self, info):
            return info

    return FakeYDL


def test_fetch_info_returns_summary_with_flat_playlists():
    cls = fake_ydl(raw=RAW)
    assert fetch_info("https://example.com/v", ytdlp_cls=cls)["title"] == "Me at the zoo"
    assert cls.opts["noplaylist"] is True  # a video inside a list stays that video
    assert cls.opts["extract_flat"] == "in_playlist"
    assert cls.opts["skip_download"] is True


def test_a_playlist_link_lists_its_videos():
    info = fetch_info("https://example.com/list", ytdlp_cls=fake_ydl(raw=FLAT_LIST))
    assert info["kind"] == "playlist"
    assert info["title"] == "Mi lista" and info["uploader"] == "canal"
    assert info["entries"] == [
        {"url": "https://www.youtube.com/watch?v=a", "title": "A", "duration": 10},
        {"url": "https://www.youtube.com/watch?v=c", "title": "https://www.youtube.com/watch?v=c", "duration": None},
    ]


def test_a_long_playlist_is_cut():
    raw = {"_type": "playlist", "entries": [{"url": f"https://e.example/{i}"} for i in range(MAX_PLAYLIST_ENTRIES + 5)]}
    assert len(fetch_info("https://e.example/list", ytdlp_cls=fake_ydl(raw=raw))["entries"]) == MAX_PLAYLIST_ENTRIES


def test_a_list_with_one_video_is_shown_as_that_video():
    single = {"_type": "playlist", "entries": [{"url": "https://e.example/v1", "title": "v1"}]}
    cls = fake_ydl(raw=single, by_url={"https://e.example/v1": RAW})
    info = fetch_info("https://e.example/list", ytdlp_cls=cls)
    assert info["kind"] == "video" and info["heights"] == [1080, 720, 360]
    assert cls.urls[-1] == "https://e.example/v1"


def test_empty_playlist_is_unknown_failure():
    with pytest.raises(DownloadFailure) as exc:
        fetch_info("https://e.example/list", ytdlp_cls=fake_ydl(raw={"_type": "playlist", "entries": []}))
    assert exc.value.code == ErrorCode.UNKNOWN


def test_fetch_info_maps_download_errors():
    cls = fake_ydl(error=DownloadError("ERROR: Unsupported URL: x"))
    with pytest.raises(DownloadFailure) as exc:
        fetch_info("https://example.com/v", ytdlp_cls=cls)
    assert exc.value.code == ErrorCode.UNSUPPORTED_SITE


def test_fetch_info_none_result_is_unknown_failure():
    with pytest.raises(DownloadFailure) as exc:
        fetch_info("https://example.com/v", ytdlp_cls=fake_ydl(raw=None))
    assert exc.value.code == ErrorCode.UNKNOWN
