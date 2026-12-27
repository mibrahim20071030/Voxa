"""Layer 3: settings, history, words, snippets and stats are kept safely, bad shortcuts are refused, and autostart works."""
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from datetime import date, datetime, timedelta

import pytest

from voxa.autostart import set_autostart
from voxa.shortcut_rules import problem_with
from voxa.store import Store
from voxa.types import Mode, Settings, Snippet, VoxaError

NOW = datetime(2026, 1, 14, 12, 0).astimezone()  # noon on a Wednesday, in this computer's time zone
DICTATE_KEYS = ("Left Ctrl", "Windows")
WRITE_KEYS = ("Left Ctrl", "Shift", "Alt")


class FakeClock:
    """A clock that only moves when a test moves it."""

    def __init__(self):
        self.now = NOW

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def path(tmp_path):
    return tmp_path / "voxa.db"


@pytest.fixture
def store(path, clock):
    return Store(path, clock)


def words(count):
    return " ".join(["word"] * count)


# Settings


def test_a_new_user_gets_the_approved_defaults(store):
    settings = store.settings()
    assert settings.theme == "light"
    assert settings.history_days == 7
    assert settings.sounds is False
    assert settings.start_with_windows is True
    assert settings.exact_words is False
    assert settings.prompt_mode is False
    assert settings.press_enter is False
    assert settings.writing_model == "local"
    assert settings.dictate_keys == DICTATE_KEYS
    assert settings.write_keys == WRITE_KEYS
    assert settings.setup_done is False


def test_settings_survive_reopening_the_app(store, path, clock):
    changes = {
        "theme": "dark", "start_with_windows": False, "sounds": True, "microphone": "Desk microphone", "exact_words": True,
        "prompt_mode": True, "press_enter": True, "project_folder": r"C:\Projects\Example", "history_days": 0,
        "dictate_keys": ("Left Ctrl", "F9"), "write_keys": ("Alt", "F10"), "writing_model": "gemini", "setup_done": True,
        "used_dictate": True, "used_write": True,
    }
    assert store.update_settings(**changes) == Settings(**changes)
    assert Store(path, clock).settings() == Settings(**changes)


def test_an_unknown_setting_name_is_refused_and_changes_nothing(store):
    with pytest.raises(TypeError):
        store.update_settings(colour="dark")
    assert store.settings() == Settings()


@pytest.mark.parametrize(
    ("field", "saved", "damaged"),
    [("theme", "dark", "oops"), ("writing_model", "claude", "oops"), ("history_days", 30, "99"), ("history_days", 30, "oops")],
)
def test_a_damaged_setting_falls_back_to_its_default_and_the_others_stay(store, path, clock, field, saved, damaged):
    store.update_settings(sounds=True, **{field: saved})
    damage_file(path, str(saved), damaged)
    assert Store(path, clock).settings() == replace(Settings(), sounds=True)


def damage_file(path, old, new):
    """Swap a saved value for a bad one wherever it is in the file, so the test does not depend on the table layout."""
    changed = 0
    with closing(sqlite3.connect(path)) as db:
        tables = [name for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
        for table in tables:
            for column in [row[1] for row in db.execute(f'PRAGMA table_info("{table}")')]:
                sql = f'UPDATE "{table}" SET "{column}" = replace("{column}", ?, ?) WHERE instr("{column}", ?)'
                changed += db.execute(sql, (old, new, old)).rowcount
        db.commit()
    assert changed, f"the test could not find {old!r} in the file"


# History


def test_history_words_snippets_and_stats_survive_reopening_the_app(store, path, clock):
    entry = store.add_entry(Mode.PROMPT, "VS Code", "Add a test for the parser.", 4.0)
    store.add_word("PySide6")
    store.save_snippet(Snippet("run the checks", "Run all the checks and show me the output."))
    assert (entry.created, entry.mode, entry.app, entry.text) == (NOW, Mode.PROMPT, "VS Code", "Add a test for the parser.")
    reopened = Store(path, clock)
    assert reopened.history() == [entry]
    assert reopened.words() == ["PySide6"]
    assert reopened.snippets() == [Snippet("run the checks", "Run all the checks and show me the output.")]
    assert reopened.stats("all") == store.stats("all")


@pytest.mark.parametrize(
    ("query", "found"),
    [
        ("", ["Meet me at the café", "Open test_checks.py", "Fix the login page"]),  # newest first
        ("LOGIN", ["Fix the login page"]),
        ("CAFÉ", ["Meet me at the café"]),
        ("vs code", ["Open test_checks.py"]),  # the app
        ("Write", ["Meet me at the café"]),  # the mode
        ("_", ["Open test_checks.py"]),  # an ordinary character, not a wildcard
        ("nothing like this", []),
    ],
)
def test_history_is_newest_first_and_search_ignores_case(store, clock, query, found):
    store.add_entry(Mode.DICTATE, "Claude Code", "Fix the login page", 2.0)
    clock.now += timedelta(minutes=1)
    store.add_entry(Mode.PROMPT, "VS Code", "Open test_checks.py", 2.0)
    clock.now += timedelta(minutes=1)
    store.add_entry(Mode.WRITE, "Word", "Meet me at the café", 2.0)
    assert [entry.text for entry in store.history(query)] == found


def test_undoing_a_delete_brings_back_the_same_entry_even_after_a_new_dictation(store, clock):
    first = store.add_entry(Mode.DICTATE, "Word", "first", 1.0)
    clock.now += timedelta(minutes=1)
    deleted = store.add_entry(Mode.EDIT, "Browser", "deleted by mistake", 1.0)
    store.delete_entry(deleted.id)
    assert store.history() == [first]
    clock.now += timedelta(minutes=1)
    newest = store.add_entry(Mode.DICTATE, "Word", "said before pressing Undo", 1.0)
    store.restore_entries([deleted])
    assert store.history() == [newest, deleted, first]


def test_undoing_a_cleared_history_brings_everything_back(store, clock):
    for text in ("one", "two", "three"):
        store.add_entry(Mode.DICTATE, "Word", text, 1.0)
        clock.now += timedelta(minutes=1)
    before = store.history()
    removed = store.clear_history()
    assert store.history() == []
    store.restore_entries(removed)
    assert store.history() == before


@pytest.mark.parametrize(
    ("history_days", "kept"),
    [
        (7, ["now", "exactly 7 days"]),
        (30, ["now", "exactly 7 days", "over 7 days", "exactly 30 days"]),
        (0, ["now", "exactly 7 days", "over 7 days", "exactly 30 days", "over 30 days"]),  # 0 means forever
    ],
)
def test_only_entries_older_than_the_chosen_limit_are_removed(store, clock, history_days, kept):
    second = timedelta(seconds=1)
    ages = {
        "over 30 days": timedelta(days=30) + second, "exactly 30 days": timedelta(days=30),
        "over 7 days": timedelta(days=7) + second, "exactly 7 days": timedelta(days=7), "now": timedelta(0),
    }
    store.update_settings(history_days=0)
    for text, age in ages.items():
        clock.now = NOW - age
        store.add_entry(Mode.DICTATE, "Word", text, 1.0)
    store.update_settings(history_days=history_days)
    assert store.purge() == len(ages) - len(kept)
    assert [entry.text for entry in store.history()] == kept


# Words and snippets


def test_words_are_newest_first_can_be_removed_and_refuse_duplicates_and_blanks(store):
    store.add_word("Voxa")
    store.add_word("PySide6")
    for refused in ("voxa", "PYSIDE6", ""):
        with pytest.raises(VoxaError):
            store.add_word(refused)
    assert store.words() == ["PySide6", "Voxa"]
    store.remove_word("PySide6")
    assert store.words() == ["Voxa"]


def test_snippets_are_newest_first_can_be_removed_and_refuse_duplicates_and_blanks(store):
    checks = Snippet("run the checks", "Run all the checks.")
    explain = Snippet("explain simply", "Explain this in plain language.")
    store.save_snippet(checks)
    store.save_snippet(explain)
    for refused in ("Run The Checks", ""):
        with pytest.raises(VoxaError):
            store.save_snippet(Snippet(refused, "Something else."))
    assert store.snippets() == [explain, checks]
    store.remove_snippet("explain simply")
    assert store.snippets() == [checks]


def test_a_snippet_can_be_edited_but_not_renamed_to_one_that_exists(store):
    store.save_snippet(Snippet("run the checks", "Run them."))
    store.save_snippet(Snippet("explain simply", "Explain this."))
    store.save_snippet(Snippet("run the checks", "Run all of them."), replaces="run the checks")
    store.save_snippet(Snippet("check it", "Run all of them."), replaces="run the checks")
    with pytest.raises(VoxaError):
        store.save_snippet(Snippet("Explain Simply", "Run all of them."), replaces="check it")
    saved = {snippet.say: snippet.paste for snippet in store.snippets()}
    assert saved == {"check it": "Run all of them.", "explain simply": "Explain this."}


# Stats


def test_stats_cover_today_the_last_seven_days_and_all_time(store, clock):
    for when, count in [
        (datetime(2026, 1, 7, 23, 59), 40),  # one minute too old for the week
        (datetime(2026, 1, 8, 0, 1), 20),  # the first day of the week
        (datetime(2026, 1, 13, 23, 59), 5),  # late yesterday
        (datetime(2026, 1, 14, 0, 1), 10),  # early today
    ]:
        clock.now = when.astimezone()
        store.add_entry(Mode.DICTATE, "Word", words(count), 10.0)
    clock.now = NOW
    assert [store.stats(period).words for period in ("today", "week", "all")] == [10, 35, 75]
    last_seven_days = [(date(2026, 1, 8 + day), count) for day, count in enumerate([20, 0, 0, 0, 0, 5, 10])]
    for period in ("today", "week", "all"):
        assert store.stats(period).days == last_seven_days


def test_stats_do_not_change_when_history_is_purged_deleted_cleared_or_restored(store, clock):
    clock.now = NOW - timedelta(days=8)
    store.add_entry(Mode.DICTATE, "Browser", words(30), 20.0)
    clock.now = NOW
    newest = store.add_entry(Mode.PROMPT, "Word", words(12), 6.0)

    def all_stats():
        return [store.stats(period) for period in ("today", "week", "all")]

    before = all_stats()
    assert before[2].words == 42
    assert store.purge() == 1
    assert all_stats() == before
    store.delete_entry(newest.id)
    assert all_stats() == before
    store.restore_entries([newest])
    assert all_stats() == before
    store.restore_entries(store.clear_history())
    assert all_stats() == before


@pytest.mark.parametrize(
    ("dictations", "words_per_minute", "minutes_saved"),
    [
        ([(360, 120), (120, 60)], 160, 9),  # 480 words in 3 minutes; typing takes 480 / 40 = 12, and 12 - 3 = 9
        ([(100, 45)], 133, 2),  # 100 / 0.75 = 133.3; typing takes 2.5, and 2.5 - 0.75 = 1.75
        ([(10, 60)], 10, 0),  # slower than typing, so nothing is saved, never less than nothing
        ([], 0, 0),
    ],
)
def test_speed_and_time_saved_match_numbers_worked_out_by_hand(store, dictations, words_per_minute, minutes_saved):
    for count, seconds in dictations:
        store.add_entry(Mode.DICTATE, "Word", words(count), seconds)
    stats = store.stats("all")
    assert (stats.words_per_minute, stats.minutes_saved) == (words_per_minute, minutes_saved)


def test_prompts_count_towards_speed_and_time_saved_but_text_the_model_wrote_does_not(store):
    store.add_entry(Mode.DICTATE, "Word", words(360), 120)
    store.add_entry(Mode.PROMPT, "Word", words(120), 60)
    store.add_entry(Mode.WRITE, "Word", words(900), 5)
    store.add_entry(Mode.EDIT, "Word", words(900), 5)
    stats = store.stats("all")
    assert (stats.words_per_minute, stats.minutes_saved) == (160, 9)


@pytest.mark.parametrize("uses", [[1], [2, 1], [1, 1, 1], [5, 3, 1], [1] * 7])
def test_app_percentages_are_largest_first_and_add_up_to_100(store, uses):
    for number, times in enumerate(uses):
        for _ in range(times):  # always 10 words, so counting words or dictations gives the same share
            store.add_entry(Mode.DICTATE, f"App {number}", words(10), 5)
    percentages = dict(store.stats("all").apps)
    assert sum(percentages.values()) == 100
    assert list(percentages.values()) == sorted(percentages.values(), reverse=True)
    assert len(percentages) == len(uses)
    for number, times in enumerate(uses):
        assert abs(percentages[f"App {number}"] - 100 * times / sum(uses)) < 1


def test_stats_are_empty_before_the_first_dictation(store):
    stats = store.stats("week")
    assert (stats.words, stats.apps) == (0, [])
    assert stats.days == [(date(2026, 1, 8 + day), 0) for day in range(7)]


# Several threads


def test_nothing_is_lost_when_several_threads_save_at_once(store):
    switches = ["sounds", "exact_words", "prompt_mode", "press_enter", "setup_done", "used_dictate", "used_write"]

    def save(number):
        store.add_entry(Mode.DICTATE, "Word", f"dictation number {number}", 1.0)
        store.add_word(f"Word{number}")
        store.update_settings(**{switches[number % len(switches)]: True})
        store.history("number")

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(save, range(80)))  # list() raises any error a thread hit
    assert {entry.text for entry in store.history()} == {f"dictation number {number}" for number in range(80)}
    assert len({entry.id for entry in store.history()}) == 80
    assert set(store.words()) == {f"Word{number}" for number in range(80)}
    assert store.stats("all").words == 240
    assert store.settings() == replace(Settings(), **dict.fromkeys(switches, True))


# Choosing shortcuts


@pytest.mark.parametrize(
    ("keys", "reason"),
    [
        (("F9",), "two"),
        (("A", "B"), "ctrl"),  # no Ctrl, Shift, Alt or Windows
        (("Left Ctrl", "C"), "copy"),
        (("C", "Left Ctrl"), "copy"),  # the order does not matter
        (("Right Ctrl", "V"), "paste"),
        (("Left Ctrl", "X"), "cut"),
        (("Left Ctrl", "Z"), "undo"),
        (("Left Ctrl", "A"), "select"),
        (("Left Ctrl", "S"), "sav"),  # save or saving
        (("Alt", "Tab"), "switch"),
        (("Alt", "F4"), "clos"),  # close or closing
        (("Windows", "L"), "lock"),
        (("Windows", "D"), "desktop"),
        (("Alt", "Left Ctrl", "Shift"), "voxa"),  # the other Voxa shortcut, in another order
        (("Left Ctrl", "Shift"), "voxa"),  # part of the other Voxa shortcut
        (("Left Ctrl", "Shift", "Alt", "Windows"), "voxa"),  # contains the other Voxa shortcut
    ],
)
def test_a_bad_shortcut_is_refused_with_the_reason(keys, reason):
    assert reason in problem_with(keys, WRITE_KEYS, claimed=lambda _: False).lower()


def test_keys_another_app_has_claimed_are_refused():
    taken = ("Left Ctrl", "Shift", "F9")
    assert "app" in problem_with(taken, WRITE_KEYS, claimed=lambda keys: set(keys) == set(taken)).lower()
    assert problem_with(taken, WRITE_KEYS, claimed=lambda _: False) == ""


def test_the_two_default_shortcuts_are_accepted_together():
    assert problem_with(DICTATE_KEYS, WRITE_KEYS, claimed=lambda _: False) == ""
    assert problem_with(WRITE_KEYS, DICTATE_KEYS, claimed=lambda _: False) == ""


# Starting with Windows


class FakeRegistry:
    """Like the real registry, it complains when asked to delete a value that is not there."""

    def __init__(self):
        self.values = {"Another app": "other.exe"}

    def set(self, name, value):
        self.values[name] = value

    def delete(self, name):
        if name not in self.values:
            raise FileNotFoundError(name)
        del self.values[name]


def test_start_with_windows_can_be_switched_on_and_off_and_off_again():
    registry = FakeRegistry()
    command = r'"C:\Apps\Voxa\Voxa.exe" --hidden'
    set_autostart(True, command, registry=registry)
    assert registry.values == {"Another app": "other.exe", "Voxa": command}
    set_autostart(False, command, registry=registry)
    assert registry.values == {"Another app": "other.exe"}
    set_autostart(False, command, registry=registry)
    assert registry.values == {"Another app": "other.exe"}
