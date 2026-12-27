"""What the writing models share: one safe way to send a request, and plain words for each failure."""
import http.client
import json
import ssl
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import Protocol
from urllib.parse import urlsplit

from voxa.types import ModelError

THIS_LAPTOP = "127.0.0.1"
CLOUD_TIMEOUT_S = 60
CLOUD_MAX_TOKENS = 8192  # about 6,000 words; a limit, so a model that runs away cannot cost much

Post = Callable[[str, dict[str, str], dict, float], dict]  # url, headers, body, timeout -> JSON reply


class LanguageModel(Protocol):
    def complete(self, system: str, user: str) -> str:
        """The model's answer. Raises ModelError."""


class HttpError(Exception):
    """A request failed. Its text never holds the key or the user's words."""

    def __init__(self, status: int | None):
        super().__init__(f"HTTP status {status}" if status else "no answer")
        self.status = status  # None = no answer or a time-out


class _RefuseRedirects(urllib.request.HTTPRedirectHandler):
    """A redirect could carry the key and the user's words to another address, so it counts as a failure."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def opener_for(url: str) -> urllib.request.OpenerDirector:
    """Allows https anywhere and http only inside this laptop, where a Windows proxy setting is ignored."""
    parts = urlsplit(url)
    if parts.hostname == THIS_LAPTOP:
        return urllib.request.build_opener(_RefuseRedirects, urllib.request.ProxyHandler({}))
    if parts.scheme != "https":
        raise ModelError("Voxa only sends text over a secure connection, so nothing was sent.")
    return urllib.request.build_opener(_RefuseRedirects, urllib.request.HTTPSHandler(context=certificates()))


def certificates() -> ssl.SSLContext:
    """Windows fetches many of its certificates only when they are first needed, and Python alone does not ask for them,
    so on a new computer it may trust too few. `truststore` lets Windows decide."""
    import truststore

    return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)


def post_json(url: str, headers: dict[str, str], body: dict, timeout: float) -> dict:
    """Send `body` as JSON and return the JSON reply. Raises HttpError."""
    opener = opener_for(url)
    data = json.dumps(body).encode()
    status = None
    try:
        request = urllib.request.Request(url, data, {**headers, "Content-Type": "application/json"}, method="POST")
        with opener.open(request, timeout=timeout) as answer:
            return json.load(answer)
    except urllib.error.HTTPError as error:
        status = error.code
        error.close()
    except (OSError, http.client.HTTPException, ValueError):  # no connection, a time-out, or an answer that is not JSON
        pass
    raise HttpError(status)  # raised out here, so the original error and what it holds are not attached


def ask(post: Post, url: str, headers: dict[str, str], body: dict, timeout: float,
        explain: Callable[[int | None], str]) -> dict:
    """Send one request, and once more straight away after a server error or no answer."""
    status = None
    for _ in range(2):
        try:
            return post(url, headers, body, timeout)
        except HttpError as error:
            status = error.status
        if status is not None and status < 500:
            break
    raise ModelError(explain(status))


def ask_cloud(name: str, key: str, post: Post, url: str, headers: dict[str, str], body: dict,
              bad_request: str = "so try a shorter text") -> dict:
    """`ask` for a cloud service. `bad_request` is the advice after a status 400."""
    if not (key.isascii() and key.isprintable()):  # it cannot be put in a header, so it cannot be a real key
        raise ModelError(explain_cloud(name, 401, bad_request))
    return ask(post, url, headers, body, CLOUD_TIMEOUT_S, lambda status: explain_cloud(name, status, bad_request))


def explain_cloud(name: str, status: int | None, bad_request: str) -> str:
    if status is None:
        return f"Voxa could not reach {name}, so check the internet connection and try again."
    if status in (401, 403):
        return f"{name} refused the API key, so check it on the Models page."
    if status == 402:
        return f"The {name} account has no credit left, so add some or choose another model on the Models page."
    if status == 404:
        return f"{name} no longer offers the model Voxa asks for, so update Voxa or choose another model."
    if status == 429:
        return f"{name} says you reached a limit, so wait a little or check the limits of your {name} account."
    if status >= 500:
        return f"{name} is having problems, so try again in a few minutes."
    return f"{name} did not accept the request, {bad_request}."


def read_reply(name: str, reply: dict, text_of: Callable[[dict], str], reason_of: Callable[[dict], str]) -> str:
    """The answer inside `reply`. Part of an answer is an error, because pasting half a text loses the rest."""
    reason = _find(name, reply, reason_of)
    if reason.lower() in ("length", "max_tokens", "model_context_window_exceeded"):
        raise ModelError(f"{name} ran out of room for the text, so try a shorter one.")
    if reason.lower() not in ("stop", "end_turn", "stop_sequence"):
        raise ModelError(f"{name} stopped without finishing the text, so try saying it another way.")
    return _find(name, reply, text_of)


def _find(name: str, reply: dict, look: Callable[[dict], str]) -> str:
    try:
        found = look(reply)
    except (KeyError, IndexError, TypeError, AttributeError):
        found = None
    if not isinstance(found, str):
        raise ModelError(f"{name} sent an answer Voxa could not read, so try again.")
    return found


def chat_text(reply: dict) -> str:
    """The answer in the OpenAI chat shape. The thinking is in another field, `reasoning_content`."""
    return reply["choices"][0]["message"]["content"]


def chat_reason(reply: dict) -> str:
    return reply["choices"][0]["finish_reason"]
