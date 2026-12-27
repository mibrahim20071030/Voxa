"""Saving keys: tidy input, and errors that never show the key. The real credential store is not used here."""
import pytest

from voxa.keys import KeyStore
from voxa.types import VoxaError

KEY = "not-a-real-key"


class BrokenKeyring:
    def get_password(self, service, username):
        raise RuntimeError("no session")

    def set_password(self, service, username, password):
        raise RuntimeError(f"could not write {password}")


class MemoryKeyring:
    saved = None

    def get_password(self, service, username):
        return self.saved

    def set_password(self, service, username, password):
        self.saved = password


def test_spaces_and_line_breaks_around_a_pasted_key_are_dropped():
    keys = KeyStore(MemoryKeyring())
    keys.set("claude", f"  {KEY}\r\n")
    assert keys.get("claude") == KEY


def test_an_empty_key_is_refused():
    keys = KeyStore(MemoryKeyring())
    with pytest.raises(VoxaError, match="empty"):
        keys.set("claude", " \n")
    assert keys.get("claude") is None


def test_a_failing_store_is_a_plain_error_without_the_key():
    keys = KeyStore(BrokenKeyring())
    with pytest.raises(VoxaError) as caught:
        keys.set("claude", KEY)
    assert KEY not in str(caught.value)
    assert caught.value.__context__ is None  # the original error holds the key, so it is not attached
    with pytest.raises(VoxaError):
        keys.delete("claude")
