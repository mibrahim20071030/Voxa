"""The writing model on this laptop, through llama.cpp's llama-server. Nothing leaves the laptop."""
import re

from voxa.writing.base import Post, ask, chat_reason, chat_text, read_reply

NAME = "The writing model on this laptop"
TIMEOUT_S = 60
MAX_TOKENS = 4096  # half of the server's context, so there is always room for the user's text
THINKING = re.compile(r"\A\s*<think>.*?</think>", re.DOTALL)


class LocalModel:
    def __init__(self, base_url: str, token: str, post: Post):
        self._url, self._token, self._post = f"{base_url}/v1/chat/completions", token, post

    def complete(self, system: str, user: str) -> str:
        body = {
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "max_tokens": MAX_TOKENS,
            "chat_template_kwargs": {"enable_thinking": False},  # works for both Qwen3.5 and Gemma 4
            # Low, because the job is to keep what was said, not to be inventive.
            "temperature": 0.3, "top_p": 0.8, "top_k": 20,
        }
        headers = {"Authorization": f"Bearer {self._token}"}
        reply = ask(self._post, self._url, headers, body, TIMEOUT_S, _explain)
        return THINKING.sub("", read_reply(NAME, reply, chat_text, chat_reason))


def _explain(status: int | None) -> str:
    if status == 400:  # llama-server says this when the text does not fit in its context
        return "The text is too long for the writing model on this laptop, so try a shorter one."
    return f"{NAME} did not answer, so try again."
