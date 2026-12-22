"""What the page remembers between sessions: preferences and history.

They only lived in the browser's localStorage, which belongs to the origin (port included):
changing the port lost them, and a second window never saw them. The server keeps two JSON
documents in the data folder and is the only one that decides what is in them.

Every document has a revision. A window sends back the one it read, so a stale window gets a
`Conflict` instead of overwriting what another one saved or bringing back what it deleted.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from pathlib import Path
from typing import Callable

__all__ = ["StateStore", "Conflict", "TooLarge", "MAX_BYTES", "NEVER_SAVED"]

MAX_BYTES = 512 * 1024  # a full history (500 entries) is around 150 KB
NEVER_SAVED = "none"  # revision of a document that was never written: the only one worth migrating into
HISTORY_DAYS = (7, 30, 90)
DEFAULT_HISTORY_DAYS = 30
_DAY_MS = 24 * 60 * 60 * 1000
_DOCUMENTS = {"prefs": dict, "history": list}


class TooLarge(ValueError):
    """The document does not fit in MAX_BYTES."""


class Conflict(ValueError):
    """The document changed since it was read, or the history is turned off."""


def _dump(value) -> bytes:
    # Same separators as JSON.stringify, so the page can measure the size before sending.
    # "replace": a title cut in the middle of an emoji must not make the whole document unsavable.
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8", "replace")


class StateStore:
    """`<folder>/<name>.json` for the two documents the page owns."""

    MAX_BYTES = MAX_BYTES

    def __init__(self, folder: Path, clock: Callable[[], float] = time.time):
        self._folder = Path(folder)
        self._clock = clock
        self._lock = threading.RLock()

    def _file(self, name: str) -> Path:
        return self._folder / f"{name}.json"

    def _load(self, name: str):
        """(stored document, was it ever saved). An unreadable file raises OSError; one that
        cannot be parsed counts as saved and empty, so nobody mistakes it for a first run."""
        try:
            value = json.loads(self._file(name).read_bytes())
        except FileNotFoundError:
            return _DOCUMENTS[name](), False
        except ValueError:
            return _DOCUMENTS[name](), True
        return (value if isinstance(value, _DOCUMENTS[name]) else _DOCUMENTS[name]()), True

    def _write(self, name: str, data: bytes) -> None:
        self._folder.mkdir(parents=True, exist_ok=True)
        target = self._file(name)
        temp = target.with_suffix(".tmp")
        temp.write_bytes(data)
        os.replace(temp, target)

    def _kept(self, entries: list) -> list:
        """The entries the preferences still allow: none when the history is off."""
        prefs, _ = self._load("prefs")
        if prefs.get("history") is not True:
            return []
        days = prefs.get("history_days")
        oldest = self._clock() * 1000 - (days if days in HISTORY_DAYS else DEFAULT_HISTORY_DAYS) * _DAY_MS
        return [
            entry for entry in entries
            if isinstance(entry, dict) and isinstance(entry.get("at"), (int, float)) and entry["at"] >= oldest
        ]

    def read(self, name: str) -> tuple[object, str]:
        """The document and its revision. What expired is also deleted from the disk."""
        with self._lock:
            value, saved = self._load(name)
            if not saved:
                return value, NEVER_SAVED
            if name == "history":
                kept = self._kept(value)
                if kept != value:
                    try:
                        self._write(name, _dump(kept))
                    except OSError:
                        pass  # not deleted yet, but it is not shown either; the next read tries again
                value = kept
            return value, hashlib.sha256(_dump(value)).hexdigest()[:16]

    def get(self, name: str):
        return self.read(name)[0]

    def put(self, name: str, value, revision: str | None = None) -> str:
        """Store the document in one step and return its new revision.

        Raises TypeError, TooLarge, or Conflict when `revision` is given and is not the current one.
        """
        if not isinstance(value, _DOCUMENTS[name]):
            raise TypeError(f"{name} must be a {_DOCUMENTS[name].__name__}")
        data = _dump(value)
        if len(data) > MAX_BYTES:
            raise TooLarge(name)
        with self._lock:
            if revision is not None and revision != self.read(name)[1]:
                raise Conflict(name)
            if name == "history" and value and self._load("prefs")[0].get("history") is not True:
                raise Conflict(name)  # a window that did not notice the history was turned off
            self._write(name, data)
            if name == "prefs" and value.get("history") is not True:
                self._write("history", b"[]")  # off means deleted, and never migrated into again
            return self.read(name)[1]
