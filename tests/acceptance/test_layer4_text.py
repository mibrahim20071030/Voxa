"""Layer 4: dictated text comes out clean, with the right names, and never loses a word the user meant."""
import os
import re
import sys
import time
from itertools import product
from pathlib import Path

import pytest

from voxa.text import apply_dictionary, clean, fix_file_names, match_snippet, project_files, remove_fillers
from voxa.types import Snippet

ROOT = Path(__file__).resolve().parents[2]
WORDS = ["PySide6", "FastAPI", "Claude Code", "DeepSeek", "Gemini", "Qwen", "GitHub"]
FILES = ["test_checks.py", "progress.md", "requirements.txt", "README.md", "main_window.py"]
SNIPPETS = [Snippet("my address", "1 Example Street\nExample Town"), Snippet("sign off", "Um, thanks.\n  See the fast api notes. ")]


def script_sentences() -> list[str]:
    """What the human really dictates: the text of every line in the recording script."""
    lines = (ROOT / "benchmarks" / "recording_script.txt").read_text(encoding="utf-8").splitlines()
    return [line.split("|", 1)[1].strip() for line in lines if line.strip() and not line.startswith("#")]


def tidy(text: str, *, exact: bool = False) -> str:
    """clean() the way the app calls it, with a filled dictionary, snippets and a project folder."""
    return clean(text, exact=exact, words=WORDS, snippets=SNIPPETS, files=FILES)


def has_um(text: str) -> bool:
    return re.search(r"\b(um|uh)\b", text, re.IGNORECASE) is not None


# --- Ums ---

@pytest.mark.parametrize("said, wanted", [
    ("Um, I think we should, uh, start with the login page.", "I think we should start with the login page."),
    ("Um I think we should uh start with the login page.", "I think we should start with the login page."),
    ("So, um, the problem is that, um, the text pastes twice.", "So the problem is that the text pastes twice."),
    ("It works. Um, now run the tests.", "It works. Now run the tests."),
    ("Stop there, um.", "Stop there."),
    ("Is it done, uh?", "Is it done?"),
    ("I, uh, um, agree.", "I agree."),
    ("Ummm, uhhh, erm, yes.", "Yes."),
])
def test_ums_go_and_commas_spaces_and_capitals_are_repaired(said, wanted):
    assert remove_fillers(said) == wanted


@pytest.mark.parametrize("text", [
    "Put the umbrella next to the summer album.",
    "The human drummer hums a number.",
    "Well, I like it, so keep it as well.",
    "So, like, that is it.",
    "I know that that file is old.",
    "It was very, very slow.",
])
def test_real_words_and_repeated_words_stay(text):
    assert remove_fillers(text) == text


@pytest.mark.parametrize("text", ["Um.", "um, uh", "Uh, um, erm.", "Ummm", ""])
def test_a_dictation_of_only_ums_becomes_empty(text):
    assert remove_fillers(text) == ""


# --- Dictionary ---

@pytest.mark.parametrize("heard, wanted", [
    # Most of these are what the speech models really wrote in our test.
    ("We could use fast api for the back end.", "We could use FastAPI for the back end."),
    ("We could use Fast API for the back end.", "We could use FastAPI for the back end."),
    ("Use PySide 6 for the window.", "Use PySide6 for the window."),
    ("Use PySide Six for the window.", "Use PySide6 for the window."),
    ("Use pi side six for the window.", "Use PySide6 for the window."),
    ("Ask Claude Coe to compare them.", "Ask Claude Code to compare them."),
    ("Compare Gemini, deep-seek, and others.", "Compare Gemini, DeepSeek, and others."),
    ("Is it pyside six?", "Is it PySide6?"),
])
def test_dictionary_fixes_names_that_were_misheard(heard, wanted):
    assert apply_dictionary(heard, WORDS) == wanted


@pytest.mark.parametrize("text, word", [
    ("Read the last clause again.", "Claude"),
    ("The key is in my locker.", "Docker"),
    ("I cannot reach the shelf.", "React"),
    ("The cat lost a whisker.", "Whisper"),
])
def test_ordinary_words_that_look_like_a_dictionary_word_stay(text, word):
    assert apply_dictionary(text, [word]) == text


@pytest.mark.parametrize("text, word", [
    ("It was a rapid change.", "API"),               # inside another word
    ("Quinn found a coin.", "Qwen"),                 # under five letters, so no close matches
    ("Claude wrote the code.", "Claude Code"),       # only parts of the name
    ("It was fast. API calls failed.", "FastAPI"),   # two sentences, not one name
])
def test_dictionary_replaces_only_whole_names(text, word):
    assert apply_dictionary(text, [word]) == text


# --- Snippets ---

@pytest.mark.parametrize("said", ["my address", "My address.", "MY ADDRESS!", "My address?"])
def test_saying_just_the_phrase_gives_the_snippet_as_saved(said):
    assert match_snippet(said, SNIPPETS) == "1 Example Street\nExample Town"


@pytest.mark.parametrize("said", ["What is my address?", "My address is out of date.", "address", ""])
def test_a_sentence_that_only_contains_the_phrase_does_not_expand(said):
    assert match_snippet(said, SNIPPETS) is None


# --- File names ---

@pytest.mark.parametrize("said, wanted", [
    ("Add a test in test underscore checks dot py for empty files.", "Add a test in test_checks.py for empty files."),
    ("Add a test in test underscore checks.py for empty files.", "Add a test in test_checks.py for empty files."),
    ("Add a test in test checks.py for empty files.", "Add a test in test_checks.py for empty files."),
    ("Add a test in test_checks.py for empty files.", "Add a test in test_checks.py for empty files."),
    ("Update requirements. txt and then restart the server.", "Update requirements.txt and then restart the server."),
    ("Open progress dot md.", "Open progress.md."),
    ("Is it in readme dot md?", "Is it in README.md?"),
])
def test_spoken_and_half_written_file_names_come_out_in_full(said, wanted):
    assert fix_file_names(said, FILES) == wanted


def test_when_two_files_fit_equally_the_text_stays():
    said = "Open test checks dot py now."
    assert fix_file_names(said, ["test_checks.py", "test-checks.py"]) == said


@pytest.mark.parametrize("text", [
    "The dot on the map is red.",
    "Put an underscore between the two words.",
    "Connect the dots, then underscore the title.",
    "My test checks the login page.",          # test_checks.py exists, but no file was named
    "We made progress on the requirements.",
    "Open banana dot py.",                     # no such file in the project
])
def test_ordinary_sentences_are_not_turned_into_file_names(text):
    assert fix_file_names(text, FILES) == text


# --- The project folder ---

def add_file(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("", encoding="utf-8")


def link_folder(link: Path, target: Path) -> None:
    """A folder link. Windows uses a junction, because making a symbolic link there needs administrator rights."""
    if sys.platform == "win32":
        import _winapi
        _winapi.CreateJunction(str(target), str(link))
    else:
        os.symlink(target, link, target_is_directory=True)


def found(folder: Path) -> list[str]:
    return sorted(Path(name).name for name in project_files(str(folder)))


def test_project_files_finds_the_users_files_and_skips_tool_folders(tmp_path):
    add_file(tmp_path / "readme.md")
    add_file(tmp_path / "app" / "pages" / "login.py")
    for skipped in (".git", ".venv", "node_modules", "__pycache__", "dist", "build"):
        add_file(tmp_path / skipped / "skip_me.py")
        add_file(tmp_path / "app" / skipped / "deep" / "skip_me_too.py")
    assert found(tmp_path) == ["login.py", "readme.md"]


def test_project_files_stops_at_the_limit(tmp_path):
    for number in range(30):
        add_file(tmp_path / f"file{number}.txt")
    assert len(project_files(str(tmp_path), limit=10)) == 10


def test_project_files_does_not_follow_a_link_out_of_the_folder(tmp_path):
    add_file(tmp_path / "private" / "diary.txt")
    add_file(tmp_path / "project" / "main.py")
    link_folder(tmp_path / "project" / "shortcut", tmp_path / "private")
    assert "diary.txt" not in found(tmp_path / "project")
    assert "main.py" in found(tmp_path / "project")


def test_no_folder_or_a_missing_folder_gives_no_files(tmp_path):
    assert project_files(str(tmp_path / "gone")) == []
    assert project_files("") == []  # the setting before a folder is picked; it must not mean "the current folder"


# --- Everything together ---

@pytest.mark.parametrize("said, wanted", [
    ("Um, add a test in test underscore checks dot py for, uh, fast api.", "Add a test in test_checks.py for FastAPI."),
    ("We use pyside, um, six.", "We use PySide6."),                        # ums go before names are matched
    ("Open test underscore, uh, checks dot py.", "Open test_checks.py."),
    ("Sign off.", SNIPPETS[1].paste),                                      # a snippet comes back exactly as saved
    ("Um, uh.", ""),
])
def test_clean_applies_every_step_in_order(said, wanted):
    assert tidy(said) == wanted


@pytest.mark.parametrize("said, wanted", [
    ("Um, use fast api in test checks.py, uh, today.", "Um, use FastAPI in test_checks.py, uh, today."),
    ("Sign off.", SNIPPETS[1].paste),
])
def test_exact_words_keeps_ums_but_still_fixes_names_and_snippets(said, wanted):
    assert tidy(said, exact=True) == wanted


@pytest.mark.parametrize("exact", [False, True])
@pytest.mark.parametrize("sentence", [text for text in script_sentences() if not has_um(text)])
def test_script_sentences_without_ums_come_back_exactly_the_same(sentence, exact):
    assert tidy(sentence, exact=exact) == sentence


@pytest.mark.parametrize("sentence", [text for text in script_sentences() if has_um(text)])
def test_script_sentences_with_ums_lose_only_the_ums(sentence):
    def spoken(text: str) -> list[str]:
        return [word for word in re.findall(r"[\w']+", text.lower()) if word not in ("um", "uh")]

    result = tidy(sentence)
    assert not has_um(result)
    assert spoken(result) == spoken(sentence)


@pytest.mark.parametrize("text", [
    "It costs $4.50, or 20% less, e.g. on Fridays.",
    'They said, "leave it alone," and left.',
    "See https://example.com/a_b?c=d for more.",
    "Mera naam café wali list mein hai.",
    "First line.\nSecond line.",
    "Wait... what?",
])
def test_clean_leaves_punctuation_symbols_and_other_languages_alone(text):
    assert tidy(text) == text


def test_cleaning_a_one_minute_dictation_is_fast():
    # The target is 50 ms. The limit here is ten times that, and the best of three runs counts,
    # so a slow CI machine does not fail by accident. It still catches code that is far too slow.
    syllables = ["ba", "ko", "ri", "zu", "mel", "tov", "nax", "quil"]
    words = ["".join(parts).capitalize() for parts in product(syllables, repeat=3)][:500]
    files = [f"{first}_{second}_{number}.py" for first, second in product(syllables, repeat=2) for number in range(79)][:5000]
    assert (len(words), len(files)) == (500, 5000)
    dictation = max(script_sentences(), key=len)

    seconds = []
    for _ in range(3):
        start = time.perf_counter()
        clean(dictation, exact=False, words=words, snippets=SNIPPETS, files=files)
        seconds.append(time.perf_counter() - start)
    assert min(seconds) < 0.5
