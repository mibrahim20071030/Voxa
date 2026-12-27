"""What the answers about highlighted text mean, and reading VS Code's own note on the clipboard."""
import json
import struct

import pytest

from voxa.selection import MAX_CHARS, copied_highlight, read_selection
from voxa.types import Target, VoxaError

WORD = Target(1, "WINWORD.EXE", "Word", False)
VS_CODE = Target(2, "Code.exe", "VS Code", False)


def nothing():
    return None


def chromium_data(items):
    """The clipboard format Chromium uses, the way its Pickle class writes it."""
    def string(text):
        data = text.encode("utf-16-le")
        return struct.pack("<I", len(data) // 2) + data + bytes(-len(data) % 4)

    body = struct.pack("<I", len(items)) + b"".join(string(name) + string(value) for name, value in items.items())
    return struct.pack("<I", len(body)) + body


def vs_code_note(**changes):
    note = {"version": 1, "id": "1", "isFromEmptySelection": False, "isBlock": False, "multicursorText": None, "mode": "python"}
    return chromium_data({"odd": "x", "vscode-editor-data": json.dumps(note | changes)})


@pytest.mark.parametrize("answer", ["", "  \n"])
def test_a_blank_answer_from_vs_code_is_an_answer(answer):
    assert not read_selection(VS_CODE, lambda: answer, lambda: pytest.fail("Ctrl + C was pressed")).strip()


def test_text_of_the_longest_size_is_still_read():
    assert read_selection(WORD, lambda: "a" * MAX_CHARS, nothing) == "a" * MAX_CHARS


@pytest.mark.parametrize("text", ["a" * (MAX_CHARS + 1), "\N{GRINNING FACE}" * (MAX_CHARS // 2 + 1)], ids=["letters", "emoji"])
def test_too_much_text_is_a_plain_error_and_never_counts_as_nothing_highlighted(text):
    for target, automation, copy in [(WORD, lambda: text, nothing), (VS_CODE, nothing, lambda: text)]:
        with pytest.raises(VoxaError, match="too long"):
            read_selection(target, automation, copy)


def test_text_that_vs_code_shortened_is_not_edited():
    text = "first line\n\N{HORIZONTAL ELLIPSIS}last line"
    with pytest.raises(VoxaError, match="too long"):
        read_selection(VS_CODE, lambda: text, nothing)
    assert read_selection(WORD, lambda: text, nothing) == text


def test_line_ends_are_the_same_from_every_app():
    assert read_selection(WORD, lambda: "one\rtwo\r\nthree\n", nothing) == "one\ntwo\nthree\n"


def test_a_copy_of_highlighted_text_is_used():
    assert copied_highlight("the old words", vs_code_note()) == "the old words"


@pytest.mark.parametrize("custom", [
    vs_code_note(isFromEmptySelection=True),
    vs_code_note(isFromEmptySelection=None),
    vs_code_note(multicursorText=["one", "two"]),
    chromium_data({"other": "{}"}),
    chromium_data({"vscode-editor-data": "not json"}),
    chromium_data({"vscode-editor-data": "[]"}),
    None, b"", b"\x01", b"\xff" * 40,
], ids=["whole line", "not said", "several cursors", "no note", "not json", "a list", "no data", "empty", "short", "damaged"])
def test_a_copy_that_is_not_surely_highlighted_text_is_ignored(custom):
    assert copied_highlight("a whole line\n", custom) is None


def test_a_note_cut_off_anywhere_is_ignored():
    note = vs_code_note()
    assert all(copied_highlight("text", note[:length]) is None for length in range(len(note) - 4))
