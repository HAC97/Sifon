"""Show a finished file to the person: in the file manager, or opened with its program.

The path always comes from a job record, never from the request, so there is nothing to sanitise:
the worst a caller can do is show a file this app just downloaded.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Callable

__all__ = ["reveal", "open_default"]


def reveal(
    path: Path,
    spawn: Callable[[list[str]], object] | None = None,
    platform: str | None = None,
) -> None:
    """Open the folder that holds `path` with the file selected where the system allows it."""
    spawn = spawn or subprocess.Popen
    platform = sys.platform if platform is None else platform
    path = Path(path)
    if platform == "win32":
        # Explorer wants the switch and the path as one argument; it exits 1 even when it works.
        spawn(["explorer", f"/select,{path}"])
    elif platform == "darwin":
        spawn(["open", "-R", str(path)])
    else:
        spawn(["xdg-open", str(path.parent)])


def open_default(
    path: Path,
    start: Callable[[str], object] | None = None,
    spawn: Callable[[list[str]], object] | None = None,
    platform: str | None = None,
) -> None:
    """Open the file with whatever program the system uses for it."""
    platform = sys.platform if platform is None else platform
    path = Path(path)
    if platform == "win32":
        start = start or os.startfile
        start(str(path))
    else:
        spawn = spawn or subprocess.Popen
        spawn(["open", str(path)] if platform == "darwin" else ["xdg-open", str(path)])
