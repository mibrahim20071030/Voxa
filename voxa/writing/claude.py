"""Claude, through the Messages API: https://platform.claude.com/docs/en/api/messages/create"""
from voxa.writing.base import CLOUD_MAX_TOKENS, Post, ask_cloud, read_reply

NAME = "Claude"
MODEL = "claude-haiku-5-5"  # the fastest: https://platform.claude.com/docs/en/models/overview
URL = "https://api.anthropic.com/v1/messages"
VERSION = "2026-10-21"


class ClaudeModel:
    def __init__(self, key: str, post: Post):
        self._key, self._post = key, post

    def complete(self, system: str, user: str) -> str:
        headers = {"Authorization": f"Bearer {self._key}", "anthropic-version": VERSION}
        body = {
            "model": MODEL,
            "max_tokens": CLOUD_MAX_TOKENS,
            "thinking": {"type": "disabled"},  # it is on by default, and slower
            "system": system,
            "messages": [{"role": "user", "content": user}],
        }
        # A key for a whole organization gets a 400, because Voxa does not say which workspace to use.
        advice = "so check that the API key was made for one workspace, or try a shorter text"
        reply = ask_cloud(NAME, self._key, self._post, URL, headers, body, advice)
        return read_reply(NAME, reply, _text, lambda reply: reply["stop_reason"])


def _text(reply: dict) -> str:
    return "".join(block["text"] for block in reply["content"] if block["type"] == "text")
