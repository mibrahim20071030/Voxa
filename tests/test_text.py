"""Clean text: the odd cases the acceptance tests do not cover."""
import os
import threading
import time

import pytest

from voxa import text as text_module
from voxa.text import ProjectFiles, apply_dictionary, clean, fix_file_names, project_files, remove_fillers
from voxa.types import Snippet

WORDS = ["PySide6", "FastAPI", "Claude Code", "DeepSeek", "GitHub", "Redis", "Gemini Pro", "Gemini"]


@pytest.mark.parametrize("said, wanted", [
    ("I think, um... maybe.", "I think... maybe."),
    ("Um... yes.", "Yes."),
    ('He said, "um, yes."', 'He said, "yes."'),
    ("I — um — think so.", "I — think so."),
    ("First line.\nUm, second line.", "First line.\nSecond line."),
    ("Um, iPhone sales rose.", "iPhone sales rose."),
])
def test_ums_go_next_to_other_punctuation(said, wanted):
    assert remove_fillers(said) == wanted


@pytest.mark.parametrize("text", [
    "Uh-huh, that works.", "Uh huh.", "Uh oh.", "The UM campus is big.", 'The word "um" is short.', "Open um.py now.",
])
def test_words_that_only_look_like_ums_stay(text):
    assert remove_fillers(text) == text


@pytest.mark.parametrize("text", [
    "PySide 2 is old.",                     # another version
    "The fast APIs and the GitHubs.",       # another form of the word
    "Ask Claude to code it.",               # a word in between
    "Give Claude a code review.",
    "Claude codes well in Claude mode.",
    "Claude's code is short.",
    "Train a fast AI model.",
    "Red vs. blue, and the req is done.",   # looks like Redis
    "Open a Gemini PR.",                    # looks like Gemini Pro
    "See github.com, .github and fast_api.py.",      # an address and a file
])
def test_text_that_only_looks_like_a_dictionary_word_stays(text):
    assert apply_dictionary(text, WORDS) == text


def test_two_dictionary_words_that_fit_equally_leave_the_text():
    assert apply_dictionary("Ask Marka.", ["Marta", "Maria"]) == "Ask Marka."


@pytest.mark.parametrize("heard, word, wanted", [
    ("The fast api's docs.", "FastAPI", "The FastAPI's docs."),
    ("Save it to one drive.", "OneDrive", "Save it to OneDrive."),
    ("Use node js here.", "Node.js", "Use Node.js here."),
    ("A cubernetes cluster.", "Kubernetes", "A Kubernetes cluster."),
])
def test_names_are_fixed_and_the_rest_of_the_word_stays(heard, word, wanted):
    assert apply_dictionary(heard, [word]) == wanted


@pytest.mark.parametrize("said, wanted", [
    ("Open underscore underscore init underscore underscore dot py.", "Open __init__.py."),
    ("Open page two dot ts.", "Open page2.ts."),
    ("Unpack data dot tar dot gz.", "Unpack data.tar.gz."),
    ("Open main dot c p p.", "Open main.cpp."),
    ("Open dash board dot py.", "Open dash_board.py."),
])
def test_unusual_file_names(said, wanted):
    names = ["__init__.py", "page2.ts", "data.tar.gz", "main.c", "main.cpp", "dash_board.py"]
    assert fix_file_names(said, names) == wanted


@pytest.mark.parametrize("text", [
    "Turn the page. go on.", "We made progress. MD said no.", "See https://example.com/progress.md now.", "Open progress.md.bak.",
])
def test_text_that_only_looks_like_a_file_name_stays(text):
    assert fix_file_names(text, ["page.go", "progress.md", "Progress.txt"]) == text


def test_a_spoken_underscore_settles_it_between_two_files():
    assert fix_file_names("Open test underscore checks dot py.", ["test_checks.py", "test-checks.py"]) == "Open test_checks.py."


def test_exact_words_still_find_a_snippet_with_an_um_around_it():
    assert clean("Um, sign off.", exact=True, words=[], snippets=[Snippet("sign off", "Bye")], files=[]) == "Bye"


def test_an_unreadable_folder_is_skipped(tmp_path, monkeypatch):
    (tmp_path / "locked").mkdir()
    (tmp_path / "main.py").write_text("", encoding="utf-8")
    real = os.scandir

    def scandir(folder):
        if str(folder).endswith("locked"):
            raise PermissionError(folder)
        return real(folder)

    monkeypatch.setattr(text_module.os, "scandir", scandir)
    assert project_files(str(tmp_path)) == ["main.py"]


@pytest.mark.parametrize("text", ["dot " * 400 + "py", "underscore dash two " * 150 + "dot py", "um, " * 600 + "yes", "a-" * 600])
def test_strange_dictations_do_not_hang(text):
    start = time.perf_counter()
    clean(text, exact=False, words=WORDS, snippets=[], files=["dash.py", "two_dash.py"])
    assert time.perf_counter() - start < 2


def test_a_slow_project_folder_does_not_hold_up_a_paste():
    release = threading.Event()

    def scan(folder):
        release.wait(5)
        return ["app.py"]

    files = ProjectFiles(scan)
    files.refresh("Z:/slow")
    assert files.names("Z:/slow", wait_s=0) == []
    release.set()
    assert files.names("Z:/slow", wait_s=5) == ["app.py"]
    assert files.names("") == []
