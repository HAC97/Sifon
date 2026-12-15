"""Where a finished download goes.

The server downloads into the temp folder and the page then asks for `/api/jobs/{id}/file`, so the
browser writes the copy. Without a browser nobody does that last step: the manager moves the file
into the person's Downloads folder (`SIFON_OUTPUT_DIR` chooses another one) as soon as the job
finishes.
"""
from __future__ import annotations

import os
import shutil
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
    target = unique_path(folder, Path(source).name)
    shutil.move(str(source), str(target))
    return Path(target)
