"""Clean text: takes ums out and puts names, snippets and file names in, without touching any other word."""
import os
import re
import stat
import threading
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from itertools import accumulate, islice
from pathlib import Path
from typing import NamedTuple

from voxa.types import Snippet

NUMBERS = {word: str(number) for number, word in enumerate([
    "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve", "thirteen",
    "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen", "twenty"])}


def clean(text: str, *, exact: bool, words: list[str], snippets: list[Snippet], files: list[str]) -> str:
    """Everything that happens to a dictation before it is pasted. `exact` keeps the ums."""
    snippet = find_snippet(text, snippets)
    if snippet is not None:
        return snippet
    return fix_file_names(apply_dictionary(text if exact else remove_fillers(text), words), files)


def find_snippet(text: str, snippets: list[Snippet]) -> str | None:
    """The saved text when only its phrase was said, with or without ums."""
    if not snippets:
        return None
    found = match_snippet(text, snippets)
    return match_snippet(remove_fillers(text), snippets) if found is None else found


# --- Ums ---

UM = r"(?:u+m+|u+h+m*|e+r+m+)"
# Not part of a longer word, a path or an address, and not "uh-huh", "uh huh" or "uh oh", which mean something.
FILLER = re.compile(rf"(?<![\w'’/\\@])(?<!\w[.-]){UM}(?![\w'’/\\@]|[.-]\w|[ \t]+(?:huh|oh)\b)", re.IGNORECASE)
SPACES = " \t"
SENTENCE_END = ".!?…"
OPENING = re.compile(r"(?:^|[\s(\[{])[\"'“‘(\[{]+$|[“‘(\[{]$")
PLAIN_WORD = re.compile(r"[^\W\d_A-Z]+(?:['’][a-z]+)?(?![\w'’/\\@]|[.:][\w/])")


def remove_fillers(text: str) -> str:
    """Takes out um, uh and erm, and repairs the commas, spaces and capital around them."""
    result, rest = "", text
    shouting = text.isupper()
    start = 0
    while found := FILLER.search(rest, start):
        said = found.group()
        if (said.isupper() and not shouting) or _is_quoted(rest, found):  # "the UM campus", or talking about the word "um"
            start = found.end()
            continue
        result, rest = _join(result + rest[:found.start()], rest[found.end():], capital=said[0].isupper())
        start = 0
    return result + rest


def _is_quoted(text: str, found: re.Match) -> bool:
    before, after = text[:found.start()][-1:], text[found.end():][:1]
    return bool(before) and before in "\"'“‘" and bool(after) and after in "\"'”’"


def _join(before: str, after: str, capital: bool) -> tuple[str, str]:
    """The text on both sides of a removed um, ready to be put together."""
    gap = " " if before[-1:] in tuple(SPACES + ",") or after[:1] in tuple(SPACES + ",") else ""
    before, after = before.rstrip(SPACES + ","), after.lstrip(SPACES + ",")
    new_line = not before or before.endswith("\n")
    opening = bool(OPENING.search(before))
    sentence_start = new_line or opening or before[-1] in SENTENCE_END
    if sentence_start:
        after = after.lstrip(SENTENCE_END).lstrip(SPACES + ",")
        if capital and PLAIN_WORD.match(after):
            after = after[0].upper() + after[1:]
    if before[-1:] in tuple("–—") and after[:1] in tuple("–—"):  # "I — um — think" needs one dash
        after = after[1:].lstrip(SPACES)
    if new_line or opening or not after or after[0] in "\r\n.,!?…;:)]}”":
        return before, after
    return before + gap, after


# --- Snippets ---

def match_snippet(text: str, snippets: list[Snippet]) -> str | None:
    """The saved text, only when the phrase is all that was said."""
    said = _phrase(text)
    return next((snippet.paste for snippet in snippets if said and _phrase(snippet.say) == said), None)


def _phrase(text: str) -> str:
    return " ".join(text.casefold().split()).rstrip(" .,!?…;:")


# --- Dictionary ---

MIN_CLOSE = 5       # letters a word needs before a close misspelling counts
LONG = 10           # one long word may have two wrong letters instead of one
QUOTES = "\"'“”‘’()[]{}<>*"
CHUNK = re.compile(r"\S+")
WORD = re.compile(r"[^\W_]+(?:['’][^\W_]+)*")
TECHNICAL = re.compile(r"^\.\w|[/\\@_=#$~+]|\w[.:]\w|--")  # addresses, paths, code: replaced as a whole or not at all
GAP = re.compile(r"[^\S\r\n]+|[-‐‑]")                # what may stand between the parts of one name
PIECE = re.compile(r"\d+|[^\W\d_]+|[\W_]")
CAMEL = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[^A-Z]+")
# Letters that sound alike at the start of a word. "Kubernetes" is often heard with a C, but "Cython" is not "Python".
SOUND = {letter: group[0] for group in ("ckqszx", "fpv", "gj", "aeiou") for letter in group}


class Token(NamedTuple):
    start: int
    end: int
    raw: str        # lower case, as heard
    number: str     # the same, with "six" as "6"
    ordinary: bool  # never changed by a close match
    technical: bool


@dataclass(frozen=True)
class Form:
    """One way a dictionary word can be written, without spaces and hyphens."""
    key: str
    word: str
    edges: frozenset[int]  # where its parts begin and end: Git|Hub
    parts: int             # how many words it is made of
    letters: int           # a bit for each letter, to rule most words out quickly


class Match(NamedTuple):
    first: int
    last: int
    distance: int
    end: int
    word: str


class Dictionary(NamedTuple):
    exact: dict[str, str]
    close: dict[tuple[str, int], list[Form]]  # by first sound and length
    longest: int


def apply_dictionary(text: str, words: list[str]) -> str:
    """Writes the user's own words the way they saved them."""
    book = _dictionary(tuple(words))
    if not book.exact:
        return text
    tokens = _tokens(text)
    matches = [match for first in range(len(tokens)) for match in _matches(text, tokens, first, book)]
    matches.sort(key=lambda match: (match.first - match.last, match.distance, match.first))
    taken: set[int] = set()
    chosen = []
    for match in matches:
        span = range(match.first, match.last + 1)
        if taken.isdisjoint(span):
            taken.update(span)
            chosen.append((tokens[match.first].start, match.end, match.word))
    return _replace(text, chosen)


def _replace(text: str, changes: list[tuple[int, int, str]]) -> str:
    for start, end, new in sorted(changes, reverse=True):
        text = text[:start] + new + text[end:]
    return text


@lru_cache(maxsize=1)
def _common_words() -> frozenset[str]:
    lines = Path(__file__).with_name("common_words.txt").read_text(encoding="utf-8").splitlines()
    return frozenset(line for line in lines if line and not line.startswith("#"))


@lru_cache(maxsize=4)
def _dictionary(words: tuple[str, ...]) -> Dictionary:
    exact: dict[str, str] = {}
    close: dict[tuple[str, int], list[Form]] = {}
    for word in words:
        for form in _forms(word.strip()):
            exact.setdefault(form.key, form.word)
            if len(form.key) >= MIN_CLOSE:
                close.setdefault((_sound(form.key), len(form.key)), []).append(form)
    return Dictionary(exact, close, max(map(len, exact), default=0))


def _forms(word: str) -> list[Form]:
    names = [name for name in re.split(r"[\s\-‐‑]+", word) if name]
    forms = {}
    for numbers in ({}, NUMBERS):
        pieces = [[numbers.get(piece.lower(), piece) for piece in _pieces(name)] for name in names]
        flat = [_lower(piece) for name in pieces for piece in name]
        key = "".join(flat)
        if key:
            forms[key] = Form(key, word, frozenset(accumulate(map(len, flat), initial=0)), len(names), _letters(key))
    return list(forms.values())


def _pieces(name: str) -> list[str]:
    """"PySide6" is Py, Side and 6."""
    return [part for piece in PIECE.findall(name) for part in CAMEL.findall(piece)]


def _lower(text: str) -> str:
    return text.lower().replace("’", "'")


def _sound(key: str) -> str:
    return SOUND.get(key[0], key[0])


def _letters(key: str) -> int:
    bits = 0
    for letter in key:
        bits |= 1 << (ord(letter) & 63)
    return bits


def _tokens(text: str) -> list[Token]:
    tokens = []
    for chunk in CHUNK.finditer(text):
        core = chunk.group().rstrip(QUOTES + ".,;:!?…").lstrip(QUOTES)
        if TECHNICAL.search(core):
            start = text.index(core, chunk.start())
            tokens.append(Token(start, start + len(core), _lower(core), _lower(core), True, True))
            continue
        for word in WORD.finditer(text, chunk.start(), chunk.end()):
            tokens.append(_token(word))
    return tokens


def _token(word: re.Match) -> Token:
    heard = _lower(word.group()).removesuffix("'s")  # the name in "Claude's" is Claude
    number = NUMBERS.get(heard, heard)
    ordinary = len(heard) == 1 or number.isdigit() or "'" in heard or heard in _common_words()
    return Token(word.start(), word.start() + len(heard), heard, number, ordinary, False)


def _matches(text: str, tokens: list[Token], first: int, book: Dictionary) -> list[Match]:
    """Every dictionary word that could start at this token."""
    found = []
    raw = number = ""
    for last in range(first, len(tokens)):
        if last > first and not GAP.fullmatch(text, tokens[last - 1].end, tokens[last].start):
            break
        raw += tokens[last].raw
        number += tokens[last].number
        if len(number) > book.longest + 2:
            break
        if number.isdigit():  # "two" is not a name, even with "2" in the dictionary
            continue
        heard = tokens[first:last + 1]
        match = _exact(text, raw, number, heard, book) or _close(raw, number, heard, text, book)
        if match:
            distance, end, word = match
            found.append(Match(first, last, distance, end, word))
    return found


def _exact(text: str, raw: str, number: str, heard: list[Token], book: Dictionary) -> tuple[int, int, str] | None:
    end = heard[-1].end
    if _lower(text[end:end + 2]) == "'s" and raw + "'s" in book.exact:  # a name like McDonald's
        return 0, end + 2, book.exact[raw + "'s"]
    word = book.exact.get(raw) or book.exact.get(number)
    return (0, end, word) if word else None


def _close(raw: str, number: str, heard: list[Token], text: str, book: Dictionary) -> tuple[int, int, str] | None:
    """The one dictionary word this is a misspelling of. Two that fit equally well count as none."""
    if len(raw) < MIN_CLOSE or all(token.ordinary for token in heard) or any(token.technical for token in heard):
        return None
    best: dict[str, int] = {}
    for key, spoken in {raw: [token.raw for token in heard], number: [token.number for token in heard]}.items():
        limit = 2 if len(heard) == 1 and len(key) >= LONG else 1
        letters = _letters(key)
        for size in range(max(MIN_CLOSE, len(key) - limit), len(key) + limit + 1):
            for form in book.close.get((_sound(key), size), ()):
                if (letters ^ form.letters).bit_count() > 2 * limit:
                    continue
                distance = _distance(key, form.key)
                if distance <= limit and _is_misspelling(key, spoken, heard, form, distance, text):
                    best[form.word] = min(distance, best.get(form.word, distance))
    if not best:
        return None
    nearest = min(best.values())
    words = [word for word, distance in best.items() if distance == nearest]
    return (nearest, heard[-1].end, words[0]) if len(words) == 1 else None


def _is_misspelling(key: str, spoken: list[str], heard: list[Token], form: Form, distance: int, text: str) -> bool:
    """False when the text says something else that only looks similar."""
    if re.findall(r"\d", key) != re.findall(r"\d", form.key):  # "PySide2" is not "PySide6"
        return False
    if key.startswith(form.key) and key[len(form.key):] != form.key[-1]:  # another form of the word: "GitHubs"
        return False
    if len(heard) > max(1, len(form.edges) - 1):  # Redis has one part, so "red vs" is not it
        return False
    offset = 0
    for word, token in zip(spoken, heard, strict=True):
        written = text[token.start:token.end]
        acronym = form.parts > 1 and len(written) > 1 and written.isupper()  # "Gemini PR" is not "Gemini Pro"
        if (token.ordinary or acronym) and not _in_place(word, offset, form, distance):
            return False
        offset += len(word)
    return True


def _in_place(word: str, offset: int, form: Form, distance: int) -> bool:
    """Whether the name has this word at this spot, so that only the words around it change."""
    for start in range(max(0, offset - distance), offset + distance + 1):
        end = start + len(word)
        if form.key[start:end] == word and {start, end} <= form.edges:
            return True
    return False


def _distance(first: str, second: str) -> int:
    """How many letters must be added, dropped or changed to turn one into the other."""
    row = list(range(len(second) + 1))
    for i, a in enumerate(first, 1):
        diagonal, row[0] = row[0], i
        for j, b in enumerate(second, 1):
            diagonal, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, diagonal + (a != b))
    return row[-1]


# --- File names ---

NAME_PART = re.compile(r"[^\W_]+")
SPOKEN = {"dot": ".", "underscore": "", "dash": "", "hyphen": ""}
SIGNS = {"dot": ".", "underscore": "_", "dash": "-", "hyphen": "-"}
STEM_GAP = re.compile(r"[^\S\r\n]+|[^\S\r\n]?_+[^\S\r\n]?|-+|\.")
BAD_BEFORE = re.compile(r"[\w/\\@.:~$-]$")
BAD_AFTER = re.compile(r"[\w/\\@]|[.-]\w|\s+dot\s+\w", re.IGNORECASE)
MAX_READINGS = 16


class FileIndex(NamedTuple):
    names: dict[str, list[str]]
    extensions: frozenset[str]
    longest: int


def fix_file_names(text: str, names: list[str]) -> str:
    """Turns "test checks dot py" into the real name of that file, when the extension was said."""
    index = _file_index(tuple(names))
    words = list(NAME_PART.finditer(text))
    found = [match for at in range(1, len(words)) for match in _file_match(text, words, at, index)]
    found.sort(key=lambda match: (match[0] - match[1], match[0]))
    chosen: list[tuple[int, int, str]] = []
    for start, end, name in found:
        if all(end <= other[0] or start >= other[1] for other in chosen):
            chosen.append((start, end, name))
    return _replace(text, chosen)


@lru_cache(maxsize=4)
def _file_index(names: tuple[str, ...]) -> FileIndex:
    found: dict[str, list[str]] = {}
    extensions = set()
    for name in dict.fromkeys(names):
        stem, _, extension = name.rpartition(".")
        parts = NAME_PART.findall(stem.lower())
        # Without an extension it can never be named, and odd signs are never spoken.
        if not parts or not extension.isalnum() or extension.isdigit() or re.search(r"[^\w .-]", stem):
            continue
        extensions.add(extension.lower())
        for key in _name_keys(stem.lower(), extension.lower()):
            found.setdefault(key, []).append(name)
    return FileIndex(found, frozenset(extensions), max(map(len, found), default=0))


def _name_keys(stem: str, extension: str) -> set[str]:
    pieces = re.findall(r"[^\W_]+|\.", stem.lstrip("._- "))
    return {"".join(numbers.get(piece, piece) for piece in pieces) + "." + extension for numbers in ({}, NUMBERS)}


def _file_match(text: str, words: list[re.Match], at: int, index: FileIndex) -> list[tuple[int, int, str]]:
    """The longest file name whose extension starts at this word, or nothing."""
    stem = _stem_end(text, words, at)
    if stem is None:
        return []
    matches = []
    for end, extension in _extensions(text, words, at, index):
        if BAD_AFTER.match(text, end):
            continue
        if fit := _longest_name(text, words, stem, "." + extension, index):
            first, names = fit
            start = _with_leading_signs(text, words, first, names)
            name = _pick(text[start:end], names)
            if name and not BAD_BEFORE.search(text[:start]):
                matches.append((start, end, name))
    return matches


def _stem_end(text: str, words: list[re.Match], at: int) -> int | None:
    """The last word before the dot, if there is a written or spoken dot right before this word."""
    gap = text[words[at - 1].end():words[at].start()]
    if words[at - 1].group().lower() == "dot" and at > 1 and gap.strip(SPACES) == "":
        return at - 2 if STEM_GAP.fullmatch(text, words[at - 2].end(), words[at - 1].start()) else None
    if gap == ".":
        return at - 1
    extension = words[at].group()  # "requirements. txt", but not "Turn the page. go on" or "We made progress. MD said"
    if gap.strip(SPACES) == "." and extension.islower() and extension not in _common_words():
        return at - 1
    return None


def _extensions(text: str, words: list[re.Match], at: int, index: FileIndex) -> list[tuple[int, str]]:
    """Extensions starting at this word, also spelled out: "p y"."""
    found = []
    letters = ""
    for word in words[at:at + 5]:
        spelled = len(word.group()) == 1
        if letters and not (spelled and text[word.start() - 1] == " " and text[word.start() - 2].isalnum()):
            break
        letters += word.group().lower()
        if letters in index.extensions:
            found.append((word.end(), letters))
        if not spelled:
            break
    return found


def _longest_name(text: str, words: list[re.Match], stem: int, ending: str, index: FileIndex) -> tuple[int, list[str]] | None:
    """Reads backwards from the dot. A word like "dash" or "two" can be itself or a sign or digit, so all readings are kept."""
    best = None
    readings = {ending}
    for first in range(stem, -1, -1):
        if first < stem:
            gap = STEM_GAP.fullmatch(text, words[first].end(), words[first + 1].start())
            if not gap:
                break
            if gap.group() == ".":
                readings = {"." + reading for reading in readings}
        word = words[first].group().lower()
        as_name = {part + reading for part in {word, NUMBERS.get(word, word)} for reading in readings}
        names = [name for key in as_name for name in index.names.get(key, ())]
        if names:
            best = first, list(dict.fromkeys(names))
        if word in SPOKEN:
            as_name |= {SPOKEN[word] + reading for reading in readings}
        readings = {reading for reading in as_name if len(reading) <= index.longest}
        if not readings or len(readings) > MAX_READINGS:
            break
    return best


def _with_leading_signs(text: str, words: list[re.Match], first: int, names: list[str]) -> int:
    """Takes in the underscores in front of a name like __init__.py, written or spoken."""
    start = words[first].start()
    for _ in range(max(len(name) - len(name.lstrip("_-")) for name in names)):
        first -= 1
        if text[:start].endswith(("_", "-")):
            start -= 1
            first += 1
        elif (first >= 0 and SIGNS.get(words[first].group().lower(), ".") != "."
              and text[words[first].end():start].strip(SPACES) == ""):
            start = words[first].start()
        else:
            break
    return start


def _pick(said: str, names: list[str]) -> str | None:
    """The one file that was meant, or None. A spoken "underscore" can settle it between two."""
    if said in names:
        return said
    if len(names) == 1:
        return names[0]
    written = re.sub(r"\s*\b(dot|underscore|dash|hyphen)\b\s*", lambda sign: SIGNS[sign.group(1).lower()], said, flags=re.IGNORECASE)
    fitting = [name for name in names if name.lower() == written.lower()]
    return fitting[0] if len(fitting) == 1 else None


# --- The project folder ---

SKIPPED_FOLDERS = {".venv", "node_modules", "__pycache__", "dist", "build"}
LOOK_AT_MOST = 20  # entries looked at per file wanted, so a huge folder of repeated names cannot hold up a prompt


def project_files(folder: str, limit: int = 5000) -> list[str]:
    """The names of the files in the user's project, those nearest the top first."""
    if not folder.strip():
        return []
    names: dict[str, None] = {}
    waiting = deque([folder])
    seen, most = 0, limit * LOOK_AT_MOST
    while waiting:
        for entry in _entries(waiting.popleft(), most - seen + 1):
            seen += 1
            if len(names) >= limit or seen > most:
                return list(names)
            if _is_file(entry):
                names[entry.name] = None
            elif _is_open_folder(entry):
                waiting.append(entry.path)
    return list(names)


class ProjectFiles:
    """The file names of the project, looked up while the user talks, so that a slow folder never holds up a paste."""

    def __init__(self, scan: Callable[[str], list[str]] = project_files):
        self._scan, self._lock = scan, threading.Lock()
        self._found: dict[str, list[str]] = {}
        self._running: dict[str, threading.Event] = {}

    def refresh(self, folder: str) -> None:
        """Start looking, and return at once. Does nothing while the last look at this folder still runs."""
        with self._lock:
            if not folder.strip() or folder in self._running:
                return
            self._running[folder] = threading.Event()
        threading.Thread(target=self._look, args=(folder,), name="voxa-files", daemon=True).start()

    def names(self, folder: str, wait_s: float = 0.2) -> list[str]:
        """The names found last. Waits a moment when a look is under way."""
        if folder not in self._found:
            self.refresh(folder)
        running = self._running.get(folder)
        if running:
            running.wait(wait_s)
        return self._found.get(folder, [])

    def _look(self, folder: str) -> None:
        try:
            self._found[folder] = self._scan(folder)
        finally:
            with self._lock:
                self._running.pop(folder).set()


def _entries(folder: str, most: int) -> list[os.DirEntry]:
    try:
        with os.scandir(folder) as entries:
            return sorted(islice(entries, most), key=lambda entry: entry.name)
    except (OSError, ValueError):  # missing, or not ours to read
        return []


def _is_file(entry: os.DirEntry) -> bool:
    try:
        return entry.is_file(follow_symlinks=False)
    except OSError:
        return False


def _is_open_folder(entry: os.DirEntry) -> bool:
    """A real folder of the user's own: not hidden, not a tool's, and not a link to somewhere else."""
    if entry.name.startswith(".") or entry.name.lower() in SKIPPED_FOLDERS:
        return False
    try:
        if entry.is_symlink() or entry.is_junction() or not entry.is_dir(follow_symlinks=False):
            return False
        attributes = getattr(entry.stat(follow_symlinks=False), "st_file_attributes", 0)  # Windows only
        return not attributes & stat.FILE_ATTRIBUTE_HIDDEN
    except OSError:
        return False
