"""Showing a finished file to the person: in the file manager with it selected, or opening it.

The commands are built here and run through an injected `spawn`/`start`, so the tests check the
arguments without opening a window.
"""
from app import file_actions


def test_reveal_selects_the_file_in_windows_explorer(tmp_path):
    calls = []

    file_actions.reveal(tmp_path / "v.mp4", spawn=calls.append, platform="win32")

    assert calls == [["explorer", f"/select,{tmp_path / 'v.mp4'}"]]


def test_reveal_opens_the_folder_with_the_file_selected_on_macos(tmp_path):
    calls = []

    file_actions.reveal(tmp_path / "v.mp4", spawn=calls.append, platform="darwin")

    assert calls == [["open", "-R", str(tmp_path / "v.mp4")]]


def test_reveal_opens_the_folder_itself_where_there_is_no_select(tmp_path):
    calls = []

    file_actions.reveal(tmp_path / "v.mp4", spawn=calls.append, platform="linux")

    assert calls == [["xdg-open", str(tmp_path)]]


def test_open_default_starts_the_file_with_its_program_on_windows(tmp_path):
    started = []

    file_actions.open_default(tmp_path / "v.mp4", start=started.append, spawn=None, platform="win32")

    assert started == [str(tmp_path / "v.mp4")]


def test_open_default_uses_the_desktop_opener_elsewhere(tmp_path):
    calls = []

    file_actions.open_default(tmp_path / "v.mp4", start=None, spawn=calls.append, platform="linux")

    assert calls == [["xdg-open", str(tmp_path / "v.mp4")]]
