"""Where a finished download goes.

The server downloads into the temp folder and the page then asks for `/api/jobs/{id}/file`, so the
browser writes the copy. Without a browser nobody does that last step: the manager moves the file
into the person's Downloads folder (`SIFON_OUTPUT_DIR` chooses another one) as soon as the job
finishes.
"""
from __future__ import annotations

import errno
import os
import shutil
import uuid
from pathlib import Path
from typing import Mapping

__all__ = ["DEFAULT_FOLDER_NAME", "default_output_dir", "output_dir", "unique_path", "move_into"]

DEFAULT_FOLDER_NAME = "Downloads"
OFF = "off"


def default_output_dir(home: Path | None = None) -> Path:
    """`<home>/Downloads`, the folder a browser would have used."""
    return (Path(home) if home is not None else Path.home()) / DEFAULT_FOLDER_NAME


def output_dir(env: Mapping[str, str] | None = None) -> Path | None:
    """Where finished files are saved.

    `SIFON_OUTPUT_DIR` chooses the folder; unset or blank means the user's Downloads folder, which
    is where a browser would have put the file. The literal `off` keeps the file in the temp
    folder, as the page-only flow expected (the page then offers the download itself).
    """
    env = os.environ if env is None else env
    raw = (env.get("SIFON_OUTPUT_DIR") or "").strip()
    if raw.lower() == OFF:
        return None
    return Path(raw).expanduser() if raw else default_output_dir()


def unique_path(folder: Path, name: str) -> Path:
    """`folder/name`, or `folder/name (1)`, `folder/name (2)`… when the name is already taken.

    A download never overwrites something the person already has.
    """
    stem, suffix = Path(name).stem, Path(name).suffix
    candidate = folder / name
    counter = 1
    while candidate.exists():
        candidate = folder / f"{stem} ({counter}){suffix}"
        counter += 1
    return candidate


def move_into(source: Path, folder: Path) -> Path:
    """Move `source` into `folder` (created if needed) and return where it ended up."""
    folder.mkdir(parents=True, exist_ok=True)
    source = Path(source)
    try:
        return _publish(source, folder, source.name)
    except OSError as exc:
        if exc.errno == errno.ENOENT:
            raise
    # Another drive (or a rename the system refused): copy under a name of our own first, so a
    # copy that is cut short never looks like a finished file and the original is still there.
    temp = folder / f".sifon-{uuid.uuid4().hex}.part"
    try:
        shutil.copy2(source, temp)
        target = _publish(temp, folder, source.name)
    finally:
        temp.unlink(missing_ok=True)
    try:
        source.unlink()
    except OSError:
        pass  # still open somewhere: the job's temp folder is swept later
    return target


def _publish(source: Path, folder: Path, name: str) -> Path:
    """Rename `source` to a free name in `folder` (same drive) without ever replacing a file."""
    while True:
        target = unique_path(folder, name)
        try:
            if os.name == "nt":
                os.rename(source, target)  # refuses an existing target
            else:
                # Here a rename replaces silently: take the name first, then replace our own empty file.
                target.open("xb").close()
                try:
                    os.replace(source, target)
                except OSError:
                    target.unlink()
                    raise
        except FileExistsError:
            continue  # another download took the name in between
        return target
