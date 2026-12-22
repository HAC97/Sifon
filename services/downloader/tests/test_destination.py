"""Where a finished download goes when there is no browser to hand it over.

The server downloads into the temp folder; the page then asks for `/api/jobs/{id}/file` and the
browser writes the copy. Without a browser nobody does that last step, so the manager moves the
file into the person's Downloads folder (or `SIFON_OUTPUT_DIR`) as soon as the job finishes.
"""
import errno
import os
import threading
from pathlib import Path

import pytest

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


def another_drive(monkeypatch, source_folder):
    """Renames out of `source_folder` fail as they do between two drives."""
    for name in ("rename", "replace"):
        real = getattr(os, name)

        def fake(src, dst, real=real):
            if Path(src).parent == source_folder:
                raise OSError(errno.EXDEV, "not the same device")
            return real(src, dst)

        monkeypatch.setattr(destination.os, name, fake)


@pytest.mark.parametrize("cross_drive", [False, True])
def test_downloads_with_the_same_name_that_end_together_all_survive(tmp_path, monkeypatch, cross_drive):
    folder = tmp_path / "descargas"
    folder.mkdir()
    (folder / "clip.mp4").write_bytes(b"old")
    sources = []
    for i in range(2):
        source = tmp_path / f"job{i}" / "clip.mp4"
        source.parent.mkdir()
        source.write_bytes(b"new%d" % i)
        sources.append(source)
    if cross_drive:
        for source in sources:
            another_drive(monkeypatch, source.parent)

    both = threading.Barrier(2, timeout=5)
    real = destination.unique_path
    first = threading.local()

    def together(*args):
        target = real(*args)
        if not hasattr(first, "done"):  # both have chosen a name before either takes it
            first.done = True
            both.wait()
        return target

    monkeypatch.setattr(destination, "unique_path", together)
    targets = []
    threads = [threading.Thread(target=lambda s=s: targets.append(destination.move_into(s, folder))) for s in sources]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)

    assert len(set(targets)) == 2
    assert sorted(p.read_bytes() for p in folder.iterdir()) == [b"new0", b"new1", b"old"]
    assert (folder / "clip.mp4").read_bytes() == b"old"
    assert not any(source.exists() for source in sources)


def test_a_copy_cut_short_leaves_the_original_and_no_half_file(tmp_path, monkeypatch):
    source = tmp_path / "job" / "clip.mp4"
    source.parent.mkdir()
    source.write_bytes(b"complete")
    another_drive(monkeypatch, source.parent)

    def full_disk(src, dst):
        Path(dst).write_bytes(b"comp")
        raise OSError(errno.ENOSPC, "no space left")

    monkeypatch.setattr(destination.shutil, "copy2", full_disk)
    with pytest.raises(OSError):
        destination.move_into(source, tmp_path / "descargas")
    assert source.read_bytes() == b"complete"
    assert list((tmp_path / "descargas").iterdir()) == []
