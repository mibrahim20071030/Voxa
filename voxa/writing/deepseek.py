"""DeepSeek, through chat completions: https://api-docs.deepseek.com/api/create-chat-completion"""
from voxa.writing.base import CLOUD_MAX_TOKENS, Post, ask_cloud, chat_reason, chat_text, read_reply

NAME = "DeepSeek"
MODEL = "deepseek-flash"  # the fastest: https://api-docs.deepseek.com/quick_start/pricing
URL = "https://api.deepseek.com/chat/completions"


class DeepSeekModel:
    def __init__(self, key: str, post: Post):
        self._key, self._post = key, post

    def complete(self, system: str, user: str) -> str:
        body = {
            "model": MODEL,
            "max_tokens": CLOUD_MAX_TOKENS,
            "thinking": {"type": "disabled"},  # it is on by default, and slower
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        }
        reply = ask_cloud(NAME, self._key, self._post, URL, {"Authorization": f"Bearer {self._key}"}, body)
        return read_reply(NAME, reply, chat_text, chat_reason)
