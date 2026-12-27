"""Shortcut rules the acceptance tests do not cover. Nothing here asks Windows."""
import pytest

from voxa.shortcut_rules import KNOWN, _hotkey, problem_with

WRITE_KEYS = ("Left Ctrl", "Shift", "Alt")


def problem(keys, other=WRITE_KEYS):
    return problem_with(keys, other, claimed=lambda _: False)


def test_every_known_windows_shortcut_is_refused_in_one_sentence_that_names_the_keys():
    for known, use in KNOWN.items():
        message = problem(tuple(known))
        assert use in message and all(key in message for key in known)
        assert message.endswith(".") and message.count(".") == 1


@pytest.mark.parametrize("keys", [(), ("Left Ctrl", "Left Ctrl")])
def test_no_keys_or_one_key_twice_is_not_enough(keys):
    assert "two" in problem(keys)


def test_shortcuts_told_apart_by_an_ordinary_key_are_accepted_whichever_is_chosen_first():
    longer = (*WRITE_KEYS, "F9")
    assert problem(longer, WRITE_KEYS) == ""
    assert problem(WRITE_KEYS, longer) == ""


def test_the_same_keys_under_another_name_still_clash():
    assert "Voxa" in problem(("Left Ctrl", "Right Shift", "F9"), ("Left Ctrl", "Shift", "F9"))
    assert "Voxa" in problem(("Left Ctrl", "Left Alt"), WRITE_KEYS)
    assert problem(("Right Ctrl", "F9"), ("Left Ctrl", "F9")) == ""


def test_what_windows_is_asked():
    assert _hotkey(("Left Ctrl", "Shift", "F9")) == (0x4000 | 0x2 | 0x4, 0x78)
    assert _hotkey(("Windows", "Alt", "A")) == (0x4000 | 0x8 | 0x1, 0x41)
    assert _hotkey(WRITE_KEYS) is None  # only modifiers, so Windows cannot say
    assert _hotkey(("Left Ctrl", "A", "B")) is None
