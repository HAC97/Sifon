"""What the page remembers between sessions: preferences and history.

They only lived in the browser's localStorage, which belongs to the origin (port included):
changing the port lost them, and a second window never saw them. Now the server keeps two JSON
documents in the data folder; the page still keeps its localStorage copy so it can paint with
them before the round trip, and syncs with these.
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path

__all__ = ["StateStore", "TooLarge", "MAX_BYTES"]

MAX_BYTES = 512 * 1024  # a full history (500 entries) is around 150 KB
_DOCUMENTS = {"prefs": dict, "history": list}


class TooLarge(ValueError):
    """The document does not fit in MAX_BYTES."""


class StateStore:
    """`<folder>/<name>.json` for the two documents the page owns."""

    MAX_BYTES = MAX_BYTES

    def __init__(self, folder: Path):
        self._folder = Path(folder)
        self._lock = threading.Lock()

    def _file(self, name: str) -> Path:
        return self._folder / f"{name}.json"

    def _empty(self, name: str):
        return _DOCUMENTS[name]()

    def get(self, name: str):
        """The stored document, or the empty one when there is nothing readable."""
        try:
            value = json.loads(self._file(name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return self._empty(name)
        return value if isinstance(value, _DOCUMENTS[name]) else self._empty(name)

    def put(self, name: str, value) -> None:
        """Store the document, replacing the file in one step. Raises TypeError / TooLarge."""
        if not isinstance(value, _DOCUMENTS[name]):
            raise TypeError(f"{name} must be a {_DOCUMENTS[name].__name__}")
        text = json.dumps(value, ensure_ascii=False)
        if len(text.encode("utf-8")) > MAX_BYTES:
            raise TooLarge(name)
        with self._lock:
            self._folder.mkdir(parents=True, exist_ok=True)
            target = self._file(name)
            temp = target.with_suffix(".tmp")
            temp.write_text(text, encoding="utf-8")
            os.replace(temp, target)
