"""What the page remembers between sessions: preferences and history.

They only lived in the browser's localStorage, which belongs to the origin (port included):
change the port and they were gone, and a second window never saw them. The server keeps two
JSON files in the data folder instead.
"""
import json

import pytest

from app.user_state import StateStore, TooLarge


def test_a_store_without_files_starts_empty(tmp_path):
    store = StateStore(tmp_path / "ui")
    assert store.get("prefs") == {}
    assert store.get("history") == []


def test_what_is_put_comes_back_from_another_store_on_the_same_folder(tmp_path):
    StateStore(tmp_path / "ui").put("prefs", {"height": "720", "sites": {"example.com": "audio"}})
    assert StateStore(tmp_path / "ui").get("prefs") == {"height": "720", "sites": {"example.com": "audio"}}


def test_history_round_trips_as_a_list(tmp_path):
    entries = [{"url": "https://example.com/v", "title": "T", "at": 1}]
    store = StateStore(tmp_path / "ui")
    store.put("history", entries)
    assert store.get("history") == entries


def test_a_corrupt_or_foreign_file_is_read_as_empty(tmp_path):
    folder = tmp_path / "ui"
    folder.mkdir()
    (folder / "prefs.json").write_text("{not json", encoding="utf-8")
    (folder / "history.json").write_text('{"not": "a list"}', encoding="utf-8")
    store = StateStore(folder)
    assert store.get("prefs") == {}
    assert store.get("history") == []


def test_a_document_of_the_wrong_type_is_refused(tmp_path):
    store = StateStore(tmp_path / "ui")
    with pytest.raises(TypeError):
        store.put("prefs", ["not", "an", "object"])
    with pytest.raises(TypeError):
        store.put("history", {"not": "a list"})


def test_an_oversized_document_is_refused_and_nothing_is_written(tmp_path):
    store = StateStore(tmp_path / "ui")
    big = {"text": "x" * (StateStore.MAX_BYTES + 1)}
    with pytest.raises(TooLarge):
        store.put("prefs", big)
    assert store.get("prefs") == {}
    assert not (tmp_path / "ui" / "prefs.tmp").exists()


def test_the_file_is_replaced_in_one_step_and_no_temp_file_is_left(tmp_path):
    store = StateStore(tmp_path / "ui")
    store.put("prefs", {"a": 1})
    store.put("prefs", {"b": 2})
    folder = tmp_path / "ui"
    assert [p.name for p in folder.iterdir()] == ["prefs.json"]
    assert json.loads((folder / "prefs.json").read_text(encoding="utf-8")) == {"b": 2}
