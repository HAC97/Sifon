import os

import pytest

from app.browser_cookies import BrowserProfile, cookies_option, find_profile
from app.errors import DownloadFailure, ErrorCode


def make_profile(appdata, parts, name, mtime):
    folder = appdata.joinpath(*parts, name)
    folder.mkdir(parents=True)
    cookies = folder / "cookies.sqlite"
    cookies.write_bytes(b"")
    os.utime(cookies, (mtime, mtime))
    return folder


def test_the_profile_used_last_wins_across_browsers(tmp_path):
    make_profile(tmp_path, ("Mozilla", "Firefox", "Profiles"), "old.default", 1_000)
    zen = make_profile(tmp_path, ("zen", "Profiles"), "abc.Default (release)", 2_000)
    make_profile(tmp_path, ("zen", "Profiles"), "older", 500)
    assert find_profile(tmp_path) == BrowserProfile("Zen", zen)


def test_profiles_without_cookies_and_no_browsers_mean_no_session(tmp_path):
    (tmp_path / "zen" / "Profiles" / "empty").mkdir(parents=True)
    assert find_profile(tmp_path) is None


def test_the_option_points_yt_dlp_at_the_profile_folder(tmp_path):
    profile = BrowserProfile("Zen", tmp_path)
    assert cookies_option(True, lambda: profile) == ("firefox", str(tmp_path), None, None)


def test_no_session_is_used_unless_asked(tmp_path):
    def finder():
        raise AssertionError("looked for a profile without being asked")

    assert cookies_option(False, finder) is None


def test_asking_for_a_session_without_a_profile_says_so():
    with pytest.raises(DownloadFailure) as exc:
        cookies_option(True, lambda: None)
    assert exc.value.code == ErrorCode.NO_BROWSER_SESSION
