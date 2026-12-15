"""Where a finished download goes when there is no browser to hand it over.

The server downloads into the temp folder; the page then asks for `/api/jobs/{id}/file` and the
browser writes the copy. Without a browser nobody does that last step, so the manager moves the
file into the person's Downloads folder (or `SIFON_OUTPUT_DIR`) as soon as the job finishes.
"""
from pathlib import Path

from app import destination


def test_by_default_files_go_to_the_downloads_folder_of_the_user(monkeypatch):
    monkeypatch.delenv("SIFON_OUTPUT_DIR", raising=False)
    assert destination.output_dir() == destination.default_output_dir() == Path.home() / "Downloads"


def test_a_blank_env_variable_also_means_downloads(monkeypatch):
    monkeypatch.setenv("SIFON_OUTPUT_DIR", "   ")
    assert destination.output_dir() == destination.default_output_dir()


def test_the_env_variable_wins_over_downloads(monkeypatch, tmp_path):
    monkeypatch.setenv("SIFON_OUTPUT_DIR", str(tmp_path / "descargas"))
    assert destination.output_dir() == tmp_path / "descargas"


def test_off_keeps_the_file_in_temp_like_the_browser_only_page_expects(monkeypatch):
    for value in ("off", "OFF", " off "):
        monkeypatch.setenv("SIFON_OUTPUT_DIR", value)
        assert destination.output_dir() is None


def test_move_takes_the_file_out_of_temp_and_keeps_its_name(tmp_path):
    source = tmp_path / "temp" / "Título ñ [abc].mp4"
    source.parent.mkdir()
    source.write_bytes(b"data")

    target = destination.move_into(source, tmp_path / "descargas")

    assert target == tmp_path / "descargas" / "Título ñ [abc].mp4"
    assert target.read_bytes() == b"data"
    assert not source.exists()


def test_move_never_overwrites_a_file_that_is_already_in_the_folder(tmp_path):
    folder = tmp_path / "descargas"
    folder.mkdir()
    (folder / "v.mp4").write_bytes(b"old")
    (folder / "v (1).mp4").write_bytes(b"older")
    source = tmp_path / "v.mp4"
    source.write_bytes(b"new")

    assert destination.move_into(source, folder) == folder / "v (2).mp4"
    assert (folder / "v.mp4").read_bytes() == b"old"
    assert (folder / "v (1).mp4").read_bytes() == b"older"
    assert (folder / "v (2).mp4").read_bytes() == b"new"


def test_move_creates_the_folder_when_it_does_not_exist_yet(tmp_path):
    source = tmp_path / "v.mp3"
    source.write_bytes(b"a")

    target = destination.move_into(source, tmp_path / "a" / "b")

    assert target.is_file() and target.parent == tmp_path / "a" / "b"
