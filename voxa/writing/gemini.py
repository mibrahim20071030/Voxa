"""Gemini, through generateContent: https://ai.google.dev/api/generate-content"""
from voxa.writing.base import CLOUD_MAX_TOKENS, Post, ask_cloud, read_reply

NAME = "Gemini"
MODEL = "gemini-3.5-flash-lite"  # the fastest: https://ai.google.dev/gemini-api/docs/choosing-a-model
URL = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"


class GeminiModel:
    def __init__(self, key: str, post: Post):
        self._key, self._post = key, post

    def complete(self, system: str, user: str) -> str:
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {
                "maxOutputTokens": CLOUD_MAX_TOKENS,
                "thinkingConfig": {"thinkingLevel": "MINIMAL"},  # it cannot be turned off completely
            },
        }
        # Google may answer a wrong key with 400 instead of 401.
        advice = "so check the API key on the Models page or try a shorter text"
        reply = ask_cloud(NAME, self._key, self._post, URL, {"x-goog-api-key": self._key}, body, advice)
        return read_reply(NAME, reply, _text, _reason)


def _text(reply: dict) -> str:
    parts = reply["candidates"][0]["content"]["parts"]
    return "".join(part["text"] for part in parts if not part.get("thought"))


def _reason(reply: dict) -> str:
    if not reply.get("candidates"):  # the whole request was blocked
        return reply["promptFeedback"]["blockReason"]
    return reply["candidates"][0]["finishReason"]
