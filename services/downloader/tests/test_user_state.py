"""What the page remembers between sessions: preferences and history.

They only lived in the browser's localStorage, which belongs to the origin (port included):
change the port and they were gone, and a second window never saw them. The server keeps two
JSON files in the data folder instead.
"""
import json

import pytest

from app.user_state import MAX_BYTES, NEVER_SAVED, Conflict, StateStore, TooLarge

DAY_MS = 24 * 60 * 60 * 1000


def test_a_store_without_files_starts_empty(tmp_path):
    store = StateStore(tmp_path / "ui")
    assert store.get("prefs") == {}
    assert store.get("history") == []


def test_what_is_put_comes_back_from_another_store_on_the_same_folder(tmp_path):
    StateStore(tmp_path / "ui").put("prefs", {"height": "720", "sites": {"example.com": "audio"}})
    assert StateStore(tmp_path / "ui").get("prefs") == {"height": "720", "sites": {"example.com": "audio"}}


def test_history_round_trips_as_a_list(tmp_path):
    entries = [{"url": "https://example.com/v", "title": "T", "at": 1}]
    store = StateStore(tmp_path / "ui", clock=lambda: 1)
    store.put("prefs", {"history": True})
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
    assert sorted(p.name for p in folder.iterdir()) == ["history.json", "prefs.json"]
    assert json.loads((folder / "prefs.json").read_text(encoding="utf-8")) == {"b": 2}


def test_never_saved_emptied_and_broken_are_told_apart(tmp_path):
    store = StateStore(tmp_path / "ui")
    assert store.read("history") == ([], NEVER_SAVED)
    store.put("prefs", {"height": "720"})  # history off: from now on it is empty on purpose
    assert store.read("history")[0] == [] and store.read("history")[1] != NEVER_SAVED
    (tmp_path / "ui" / "prefs.json").write_text("{not json", encoding="utf-8")
    assert store.read("prefs")[0] == {} and store.read("prefs")[1] != NEVER_SAVED


def test_turning_the_history_off_deletes_it_and_refuses_late_entries(tmp_path):
    store = StateStore(tmp_path / "ui", clock=lambda: 1)
    store.put("prefs", {"history": True})
    store.put("history", [{"at": 1}])
    store.put("prefs", {"history": False})
    assert json.loads((tmp_path / "ui" / "history.json").read_text(encoding="utf-8")) == []
    with pytest.raises(Conflict):
        store.put("history", [{"at": 1}])
    store.put("prefs", {"history": True})
    assert store.get("history") == []


def test_expired_entries_leave_the_disk_when_the_history_is_read(tmp_path):
    store = StateStore(tmp_path / "ui", clock=lambda: 31 * DAY_MS / 1000)
    store.put("prefs", {"history": True, "history_days": 30})
    fresh = {"title": "new", "at": 30 * DAY_MS}
    (tmp_path / "ui" / "history.json").write_text(json.dumps([fresh, {"title": "old", "at": 0}, "junk"]), encoding="utf-8")
    assert store.get("history") == [fresh]
    assert json.loads((tmp_path / "ui" / "history.json").read_text(encoding="utf-8")) == [fresh]


def test_a_write_over_an_old_revision_changes_nothing(tmp_path):
    store = StateStore(tmp_path / "ui")
    old = store.put("prefs", {"a": 1})
    new = store.put("prefs", {"a": 2}, old)
    with pytest.raises(Conflict):
        store.put("prefs", {"a": 3}, old)
    assert store.read("prefs") == ({"a": 2}, new)


def test_a_title_cut_in_the_middle_of_an_emoji_can_be_saved(tmp_path):
    store = StateStore(tmp_path / "ui")
    store.put("prefs", {"title": "x\ud83d"})
    assert store.get("prefs") == {"title": "x?"}


def test_the_page_and_the_server_agree_on_the_size_limit():
    from app.main import WEB_DIR

    assert MAX_BYTES == 512 * 1024
    assert "MAX_STATE_BYTES = 512 * 1024;" in (WEB_DIR / "app.js").read_text(encoding="utf-8")
