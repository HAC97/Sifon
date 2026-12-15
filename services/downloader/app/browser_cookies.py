"""The person's browser session, used only when they ask for it ("Usar mi sesión de Zen").

Only Firefox-family browsers: yt-dlp reads their `cookies.sqlite` directly. Chrome, Edge and
other Chromium browsers on Windows encrypt cookies with a key bound to the browser itself
(app-bound encryption, Chrome 127 and later) that yt-dlp cannot read, so they are not offered.
The cookies never leave this machine except towards the sites they belong to, and are never logged.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from app.errors import DownloadFailure, ErrorCode

# Display name and profile folder under %APPDATA%, in the order shown when two are equally recent.
FIREFOX_FAMILY = (
    ("Zen", ("zen", "Profiles")),
    ("Firefox", ("Mozilla", "Firefox", "Profiles")),
    ("LibreWolf", ("librewolf", "Profiles")),
    ("Floorp", ("Floorp", "Profiles")),
    ("Waterfox", ("Waterfox", "Profiles")),
)


@dataclass(frozen=True)
class BrowserProfile:
    browser: str
    path: Path

    def ytdlp_option(self) -> tuple:
        """Value of yt-dlp's `cookiesfrombrowser`: a profile folder of a Firefox-like browser."""
        return ("firefox", str(self.path), None, None)


def find_profile(appdata: Path | None = None) -> BrowserProfile | None:
    """The profile whose cookies changed last: the one the person is using."""
    if appdata is None:
        value = os.environ.get("APPDATA")
        if not value:
            return None
        appdata = Path(value)
    best: tuple[float, BrowserProfile] | None = None
    for browser, parts in FIREFOX_FAMILY:
        root = appdata.joinpath(*parts)
        if not root.is_dir():
            continue
        for cookies in root.glob("*/cookies.sqlite"):
            try:
                changed = cookies.stat().st_mtime
            except OSError:
                continue
            if best is None or changed > best[0]:
                best = (changed, BrowserProfile(browser, cookies.parent))
    return best[1] if best else None


def cookies_option(wanted: bool, finder=find_profile) -> tuple | None:
    """yt-dlp's `cookiesfrombrowser` when the person asked for their session, else None."""
    if not wanted:
        return None
    profile = finder()
    if profile is None:
        raise DownloadFailure(ErrorCode.NO_BROWSER_SESSION)
    return profile.ytdlp_option()
