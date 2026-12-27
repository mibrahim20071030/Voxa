"""Storage promises the acceptance tests do not cover: deleted text, damaged files, upgrades and clock changes."""
import random
import sqlite3
from contextlib import closing
from datetime import UTC, date, datetime, timedelta, timezone

import pytest

from voxa.store import Store
from voxa.types import Entry, Mode, Settings, Snippet, VoxaError


@pytest.fixture
def path(tmp_path):
    return tmp_path / "voxa.db"


def everything_on_disk(path):
    return b"".join(file.read_bytes() for file in path.parent.iterdir())


def run_sql(path, sql):
    with closing(sqlite3.connect(path)) as db:
        db.execute(sql)
        db.commit()


def test_deleted_text_is_gone_from_the_disk_while_the_app_is_still_open(path):
    store = Store(path)
    chance = random.Random(23)  # with this order of adding and deleting, secure_delete alone leaves a text behind
    kept, deleted = {}, []
    for number in range(200):
        if kept and chance.random() < 0.5:
            entry_id = chance.choice(list(kept))
            store.delete_entry(entry_id)
            deleted.append(kept.pop(entry_id))
        else:
            mark = f"secret{number:04}!"
            kept[store.add_entry(Mode.DICTATE, "Word", mark * chance.choice([1, 3, 20, 100, 300]), 1.0).id] = mark
    on_disk = everything_on_disk(path)
    assert [mark for mark in deleted if mark.encode() in on_disk] == []
    assert all(mark.encode() in on_disk for mark in kept.values())
    store.clear_history()
    assert b"secret" not in everything_on_disk(path)


def test_the_counts_table_holds_no_text(path):
    store = Store(path)
    store.add_entry(Mode.DICTATE, "Word", "private words", 1.0)
    store.clear_history()
    assert b"private" not in everything_on_disk(path)
    assert store.stats("all").words == 2


def test_a_damaged_file_is_kept_under_another_name_and_the_app_starts_fresh(path):
    for number in (1, 2):
        path.write_bytes(b"this is not a database " * 100)
        store = Store(path)
        assert (store.settings(), store.history()) == (Settings(), [])
        store.close()
        assert (path.parent / f"voxa.damaged-{number}.db").read_bytes().startswith(b"this is not")


def test_damage_in_the_middle_of_the_file_is_noticed(path):
    store = Store(path)
    for number in range(200):
        store.add_entry(Mode.DICTATE, "Word", f"{number} " * 100, 1.0)
    store.close()
    content = bytearray(path.read_bytes())
    content[4096:] = b"\xff" * (len(content) - 4096)
    path.write_bytes(content)
    assert Store(path).history() == []
    assert (path.parent / "voxa.damaged-1.db").read_bytes() == content


def test_a_busy_file_is_not_mistaken_for_a_damaged_one(path, monkeypatch):
    Store(path).add_word("Voxa")
    real_connect = sqlite3.connect
    with closing(real_connect(path)) as other:
        other.execute("BEGIN EXCLUSIVE")
        monkeypatch.setattr(sqlite3, "connect", lambda *args, **options: real_connect(*args, timeout=0, **options))
        with pytest.raises(VoxaError):
            Store(path)
    assert Store(path).words() == ["Voxa"]
    assert [file.name for file in path.parent.iterdir()] == ["voxa.db"]


def test_a_file_from_a_newer_version_is_left_alone(path):
    Store(path).add_word("Voxa")
    run_sql(path, "PRAGMA user_version = 99")
    before = path.read_bytes()
    with pytest.raises(VoxaError, match="newer version"):
        Store(path)
    assert path.read_bytes() == before


@pytest.mark.parametrize("damage", ["NULLIF('a', 'b')", "1", "'true'", "CAST(x'ff' AS TEXT)", "x'ff'", "'[\"A\", 1]'"])
def test_every_kind_of_damaged_value_falls_back_alone(path, damage):
    store = Store(path)
    store.update_settings(history_days=30, dictate_keys=("Left Ctrl", "F9"), sounds=True)
    run_sql(path, f"UPDATE settings SET value = {damage} WHERE name IN ('history_days', 'dictate_keys')")
    assert store.settings() == Settings(sounds=True)


def test_a_wrong_value_is_refused_and_nothing_is_saved(path):
    store = Store(path)
    with pytest.raises(ValueError):
        store.update_settings(sounds=True, theme="blue")
    assert store.settings() == Settings()


def test_days_follow_the_local_date_when_the_clocks_change(path):
    winter, summer = timezone(timedelta(hours=1)), timezone(timedelta(hours=2))
    now = datetime(2026, 3, 29, 0, 30, tzinfo=winter)  # 23:30 the day before in UTC
    store = Store(path, lambda: now)
    store.add_entry(Mode.DICTATE, "Word", "one", 1.0)
    now = datetime(2026, 3, 30, 0, 30, tzinfo=summer)  # only 23 hours later, but the next day
    store.add_entry(Mode.DICTATE, "Word", "one two", 1.0)
    assert store.stats("week").days[-2:] == [(date(2026, 3, 29), 1), (date(2026, 3, 30), 2)]
    assert store.stats("today").words == 2


def test_history_is_in_order_when_the_clocks_go_back(path):
    now = datetime(2026, 10, 25, 2, 50, tzinfo=timezone(timedelta(hours=2)))
    store = Store(path, lambda: now)
    first = store.add_entry(Mode.DICTATE, "Word", "first", 1.0)
    now = datetime(2026, 10, 25, 2, 10, tzinfo=timezone(timedelta(hours=1)))  # 20 minutes later
    second = store.add_entry(Mode.DICTATE, "Word", "second", 1.0)
    assert store.history() == [second, first]


def test_pressing_undo_twice_does_no_harm(path):
    store = Store(path)
    entry = Entry(5, datetime(2026, 1, 1, tzinfo=UTC), Mode.WRITE, "Word", "text")
    store.restore_entries([entry])
    store.restore_entries([entry])
    assert store.history() == [entry]


def test_blank_and_accented_words_and_snippets_are_refused(path):
    store = Store(path)
    store.add_word("  Café ")
    for word in ("CAFÉ", "cafe\u0301", "   "):  # the second writes the accent as its own character
        with pytest.raises(VoxaError):
            store.add_word(word)
    for snippet in (Snippet("  ", "text"), Snippet("phrase", " \n")):
        with pytest.raises(VoxaError):
            store.save_snippet(snippet)
    assert (store.words(), store.snippets()) == (["Café"], [])


def test_an_edited_snippet_keeps_its_place_and_its_exact_text(path):
    store = Store(path)
    store.save_snippet(Snippet("first", "1"))
    store.save_snippet(Snippet("second", "2"))
    store.save_snippet(Snippet("First", " indented\n"), replaces="first")
    assert store.snippets() == [Snippet("second", "2"), Snippet("First", " indented\n")]
