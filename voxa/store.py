"""Settings, history, words, snippets and counts, kept in one SQLite file on this computer."""
import json
import sqlite3
import threading
import unicodedata
import weakref
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, fields, replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from voxa.types import Entry, Mode, Settings, Snippet, VoxaError

TYPING_WORDS_PER_MINUTE = 40
SPOKEN_MODES = (Mode.DICTATE, Mode.PROMPT)  # the only modes where the text is what the user said
ALLOWED = {
    "theme": ("light", "dark"),
    "history_days": (7, 30, 0),
    "writing_model": ("local", "claude", "gemini", "deepseek"),
}
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
MICROSECOND = timedelta(microseconds=1)
DAMAGED_CODES = (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB)
DATA_PROBLEM = "Voxa could not use its data file, so check that the disk has free space and then restart Voxa."
NEWER_FILE = "Your Voxa data was saved by a newer version of Voxa, so install the latest version to open it."

# One script per schema version. To change the tables, add a script to the end; never edit one that has shipped.
# History ids are never reused (AUTOINCREMENT), so Undo cannot collide with a dictation made since the delete.
# `counts` holds numbers only, never text, because it outlives deleted history.
UPGRADES = [
    """
    CREATE TABLE settings (name TEXT PRIMARY KEY, value TEXT NOT NULL);
    CREATE TABLE history (id INTEGER PRIMARY KEY AUTOINCREMENT, created INTEGER NOT NULL, mode TEXT NOT NULL,
                          app TEXT NOT NULL, text TEXT NOT NULL);
    CREATE INDEX history_created ON history (created);
    CREATE TABLE words (id INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE, word TEXT NOT NULL);
    CREATE TABLE snippets (id INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE, say TEXT NOT NULL, paste TEXT NOT NULL);
    CREATE TABLE counts (day TEXT NOT NULL, app TEXT NOT NULL, words INTEGER NOT NULL, seconds REAL NOT NULL,
                         PRIMARY KEY (day, app));
    """,
]


@dataclass(frozen=True)
class Stats:
    words: int
    words_per_minute: int
    minutes_saved: int
    days: list[tuple[date, int]]  # the last seven days, oldest first
    apps: list[tuple[str, int]]  # whole percentages, largest first


class Store:
    """Everything Voxa remembers. One connection behind one lock, so any thread may use it."""

    def __init__(self, path: Path | str, clock: Callable[[], datetime] = lambda: datetime.now().astimezone()) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        try:
            self._db = _open(Path(path))
        except (sqlite3.Error, OSError) as error:
            raise VoxaError(DATA_PROBLEM) from error
        self._close = weakref.finalize(self, self._db.close)

    def close(self) -> None:
        """Let go of the file. Safe to call twice, and optional: everything is already saved."""
        with self._lock:
            self._close()

    # Settings

    def settings(self) -> Settings:
        with self._transaction() as db:
            return _read_settings(db)

    def update_settings(self, **changes) -> Settings:
        replace(Settings(), **changes)  # raises TypeError for an unknown name
        for name, value in changes.items():
            if not _is_valid(name, value):
                raise ValueError(f"not a valid value for the setting {name}")
        with self._transaction() as db:
            rows = [(name, json.dumps(value)) for name, value in changes.items()]
            db.executemany("INSERT OR REPLACE INTO settings (name, value) VALUES (?, ?)", rows)
            return _read_settings(db)

    # History

    def add_entry(self, mode: Mode, app: str, text: str, seconds: float) -> Entry:
        created = self._clock()
        with self._transaction() as db:
            sql = "INSERT INTO history (created, mode, app, text) VALUES (?, ?, ?, ?)"
            entry_id = db.execute(sql, (_to_number(created), mode.value, app, text)).lastrowid
            if mode in SPOKEN_MODES:
                _count(db, created.date(), app, len(text.split()), seconds)
        return Entry(entry_id, created, mode, app, text)

    def history(self, query: str = "") -> list[Entry]:
        with self._transaction() as db:
            rows = db.execute("SELECT id, created, mode, app, text FROM history ORDER BY created DESC, id DESC").fetchall()
        # Searched here and not in SQL, where LIKE has wildcards and only ignores the case of a to z.
        wanted = _fold(query)
        return [_entry(row) for row in rows if not wanted or any(wanted in _fold(value) for value in row[2:])]

    def delete_entry(self, entry_id: int) -> None:
        with self._transaction(erases=True) as db:
            db.execute("DELETE FROM history WHERE id = ?", (entry_id,))

    def restore_entries(self, entries: list[Entry]) -> None:
        rows = [(entry.id, _to_number(entry.created), entry.mode.value, entry.app, entry.text) for entry in entries]
        with self._transaction() as db:  # OR IGNORE, so pressing Undo twice does no harm
            db.executemany("INSERT OR IGNORE INTO history (id, created, mode, app, text) VALUES (?, ?, ?, ?, ?)", rows)

    def clear_history(self) -> list[Entry]:
        with self._transaction(erases=True) as db:
            rows = db.execute("SELECT id, created, mode, app, text FROM history ORDER BY created DESC, id DESC").fetchall()
            db.execute("DELETE FROM history")
        return [_entry(row) for row in rows]

    def purge(self) -> int:
        now = _to_number(self._clock())
        with self._transaction(erases=True) as db:
            days = _read_settings(db).history_days
            if not days:
                return 0
            oldest = now - timedelta(days=days) // MICROSECOND
            return db.execute("DELETE FROM history WHERE created < ?", (oldest,)).rowcount

    # Words and snippets

    def words(self) -> list[str]:
        with self._transaction() as db:
            return [word for (word,) in db.execute("SELECT word FROM words ORDER BY id DESC")]

    def add_word(self, word: str) -> None:
        word = word.strip()
        if not word:
            raise VoxaError("The word is empty, so type one first.")
        with self._transaction() as db:
            if _exists(db, "words", word):
                raise VoxaError(f'"{word}" is already in your dictionary, so there is no need to add it again.')
            db.execute("INSERT INTO words (key, word) VALUES (?, ?)", (_key(word), word))

    def remove_word(self, word: str) -> None:
        with self._transaction(erases=True) as db:
            db.execute("DELETE FROM words WHERE key = ?", (_key(word),))

    def snippets(self) -> list[Snippet]:
        with self._transaction() as db:
            return [Snippet(*row) for row in db.execute("SELECT say, paste FROM snippets ORDER BY id DESC")]

    def save_snippet(self, snippet: Snippet, replaces: str | None = None) -> None:
        """Add a snippet, or change the one whose phrase is `replaces` and keep its place in the list."""
        say = snippet.say.strip()
        if not say:
            raise VoxaError("The phrase is empty, so type what you will say.")
        if not snippet.paste.strip():
            raise VoxaError("The text is empty, so type what Voxa should paste.")
        old_key = None if replaces is None else _key(replaces)
        with self._transaction(erases=True) as db:
            if _key(say) != old_key and _exists(db, "snippets", say):
                raise VoxaError(f'You already have a snippet for "{say}", so choose another phrase.')
            new = (_key(say), say, snippet.paste)
            if not db.execute("UPDATE snippets SET key = ?, say = ?, paste = ? WHERE key = ?", (*new, old_key)).rowcount:
                db.execute("INSERT INTO snippets (key, say, paste) VALUES (?, ?, ?)", new)

    def remove_snippet(self, say: str) -> None:
        with self._transaction(erases=True) as db:
            db.execute("DELETE FROM snippets WHERE key = ?", (_key(say),))

    # Stats

    def stats(self, period: str) -> Stats:
        today = self._clock().date()
        week = [today - timedelta(days=ago) for ago in range(6, -1, -1)]
        first, last = {"today": (today, today), "week": (week[0], today), "all": (date.min, date.max)}[period]
        with self._transaction() as db:
            per_day = dict(_totals(db, "day", week[0], today))
            per_app = _totals(db, "app", first, last)
            sql = "SELECT total(seconds) FROM counts WHERE day BETWEEN ? AND ?"
            (seconds,) = db.execute(sql, (first.isoformat(), last.isoformat())).fetchone()
        words, minutes = sum(count for _, count in per_app), seconds / 60
        return Stats(
            words=words,
            words_per_minute=_round(words / minutes) if minutes else 0,
            minutes_saved=_round(max(0, words / TYPING_WORDS_PER_MINUTE - minutes)),
            days=[(day, per_day.get(day.isoformat(), 0)) for day in week],
            apps=_percentages(per_app),
        )

    @contextmanager
    def _transaction(self, *, erases: bool = False) -> Iterator[sqlite3.Connection]:
        """Everything inside is saved together or not at all. `erases` also wipes what was deleted from the file."""
        try:
            with self._lock:
                with self._db:
                    self._db.execute("BEGIN IMMEDIATE")
                    before = self._db.total_changes
                    yield self._db
                if erases and self._db.total_changes > before:
                    _wipe(self._db)
        except sqlite3.Error as error:
            raise VoxaError(DATA_PROBLEM) from error


# Opening the file


def _open(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        return _connect(path)
    except sqlite3.DatabaseError as error:
        # Only real damage. A locked file or a full disk also ends up here, and that data is fine.
        if (getattr(error, "sqlite_errorcode", 0) & 0xFF) not in DAMAGED_CODES:
            raise
    _set_aside(path)
    return _connect(path)


def _connect(path: Path) -> sqlite3.Connection:
    db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
    try:
        db.text_factory = lambda raw: raw.decode("utf-8", "replace")  # one bad byte must not hide everything else
        db.execute("PRAGMA secure_delete = ON")  # overwrite deleted text with zeros
        db.execute("PRAGMA temp_store = MEMORY")  # no text in temporary files
        # Not WAL: its extra file would keep deleted text until some later moment. This journal is deleted on every save.
        db.execute("PRAGMA journal_mode = DELETE")
        _check(db)
        _upgrade(db)
    except BaseException:
        db.close()
        raise
    return db


def _check(db: sqlite3.Connection) -> None:
    (result,) = db.execute("PRAGMA quick_check(1)").fetchone()
    if result != "ok":
        error = sqlite3.DatabaseError("the file is damaged")
        error.sqlite_errorcode = sqlite3.SQLITE_CORRUPT
        raise error


def _upgrade(db: sqlite3.Connection) -> None:
    (version,) = db.execute("PRAGMA user_version").fetchone()
    if version > len(UPGRADES):
        raise VoxaError(NEWER_FILE)
    for number, script in enumerate(UPGRADES[version:], start=version + 1):
        try:
            db.executescript(f"BEGIN IMMEDIATE; {script} PRAGMA user_version = {number}; COMMIT;")
        except sqlite3.Error:
            if db.in_transaction:
                db.rollback()
            raise


def _set_aside(path: Path) -> None:
    """Rename a damaged file, for example to voxa.damaged-1.db, so nothing is thrown away."""
    number = 1
    while (kept := path.with_name(f"{path.stem}.damaged-{number}{path.suffix}")).exists():
        number += 1
    path.rename(kept)
    journal = path.with_name(f"{path.name}-journal")
    if journal.exists():  # left behind, SQLite would apply it to the new file
        journal.replace(kept.with_name(f"{kept.name}-journal"))


def _wipe(db: sqlite3.Connection) -> None:
    """Rebuild the file from what is still saved. secure_delete can miss copies made when SQLite moved rows around."""
    with suppress(sqlite3.Error):  # the delete itself is already saved, and the next one tries again
        db.execute("VACUUM")


# Settings


def _read_settings(db: sqlite3.Connection) -> Settings:
    saved = dict(db.execute("SELECT name, value FROM settings"))
    good = {}
    for field in fields(Settings):
        value = _parse(saved.get(field.name))
        if _is_valid(field.name, value):
            good[field.name] = value
    return Settings(**good)


def _parse(saved: object) -> object:
    """The saved value, or None (never a valid setting) when it is missing or damaged."""
    try:
        value = json.loads(saved)
    except (TypeError, ValueError):
        return None
    return tuple(value) if isinstance(value, list) else value


def _is_valid(name: str, value: object) -> bool:
    default = getattr(Settings(), name)
    if type(value) is not type(default):  # not isinstance, because True is also an int
        return False
    if isinstance(value, tuple):
        return len(value) >= 2 and all(isinstance(key, str) and key for key in value)
    return name not in ALLOWED or value in ALLOWED[name]


# History, words and snippets


def _entry(row: tuple) -> Entry:
    entry_id, created, mode, app, text = row
    return Entry(entry_id, (EPOCH + created * MICROSECOND).astimezone(), Mode(mode), app, text)


def _to_number(moment: datetime) -> int:
    """Whole microseconds since 1970, so sorting and comparing do not depend on the time zone."""
    return (moment - EPOCH) // MICROSECOND


def _fold(text: str) -> str:
    """Text for comparing: any case, and an accented letter typed as one character or two."""
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", text).casefold())


def _key(text: str) -> str:
    return " ".join(_fold(text).split())


def _exists(db: sqlite3.Connection, table: str, text: str) -> bool:
    return db.execute(f"SELECT 1 FROM {table} WHERE key = ?", (_key(text),)).fetchone() is not None


# Stats


def _count(db: sqlite3.Connection, day: date, app: str, words: int, seconds: float) -> None:
    """Add to the day's numbers. The local date is saved, so a clock change or a trip cannot move it later."""
    sql = """INSERT INTO counts (day, app, words, seconds) VALUES (?, ?, ?, ?)
             ON CONFLICT (day, app) DO UPDATE SET words = words + excluded.words, seconds = seconds + excluded.seconds"""
    db.execute(sql, (day.isoformat(), app, words, seconds))


def _totals(db: sqlite3.Connection, column: str, first: date, last: date) -> list[tuple[str, int]]:
    """Words per day or per app, largest first."""
    sql = f"""SELECT {column}, sum(words) FROM counts WHERE day BETWEEN ? AND ?
              GROUP BY {column} HAVING sum(words) > 0 ORDER BY sum(words) DESC, {column}"""
    return db.execute(sql, (first.isoformat(), last.isoformat())).fetchall()


def _percentages(per_app: list[tuple[str, int]]) -> list[tuple[str, int]]:
    """Whole percentages that add up to 100: round down, then give what is left to those that lost the most."""
    total = sum(count for _, count in per_app)
    shares = [divmod(100 * count, total) for _, count in per_app]
    left = 100 - sum(whole for whole, _ in shares)
    lucky = sorted(range(len(shares)), key=lambda index: -shares[index][1])[:left]
    return [(app, shares[index][0] + (index in lucky)) for index, (app, _) in enumerate(per_app)]


def _round(value: float) -> int:
    """Halves go up. Python's own round() turns 2.5 into 2."""
    return int(value + 0.5)
