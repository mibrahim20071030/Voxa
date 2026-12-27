"""Details of the writing models that the acceptance tests leave open. The only network used is this laptop's own."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from voxa.keys import KeyStore
from voxa.types import ModelError, Settings
from voxa.writing import prompts
from voxa.writing.base import HttpError, post_json
from voxa.writing.claude import ClaudeModel
from voxa.writing.deepseek import DeepSeekModel
from voxa.writing.gemini import GeminiModel
from voxa.writing.local import LocalModel
from voxa.writing.writer import Writer, mentioned, unwrap

KEY = "not-a-real-key"
MODELS = {
    "claude": lambda post: ClaudeModel(KEY, post),
    "gemini": lambda post: GeminiModel(KEY, post),
    "deepseek": lambda post: DeepSeekModel(KEY, post),
    "local": lambda post: LocalModel("http://127.0.0.1:49152", KEY, post),
}


def answer(model: str, text: str, reason: str) -> dict:
    if model == "claude":
        return {"content": [{"type": "text", "text": text}], "stop_reason": reason}
    if model == "gemini":
        return {"candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": reason}]}
    return {"choices": [{"message": {"content": text}, "finish_reason": reason}]}


# --- Replies ---

@pytest.mark.parametrize("model", MODELS)
@pytest.mark.parametrize("reply", [
    {}, [], None, "text", {"content": None, "stop_reason": "end_turn"}, {"content": [None], "stop_reason": "end_turn"},
    {"choices": []}, {"choices": [{"message": {"content": None}, "finish_reason": "stop"}]},
    {"candidates": [{"finishReason": "STOP"}]}, {"promptFeedback": {}},
])
def test_an_unexpected_reply_is_a_plain_error(model, reply):
    with pytest.raises(ModelError):
        MODELS[model](lambda *request: reply).complete("Be brief.", "Say hello.")


@pytest.mark.parametrize("model, reason", [
    ("claude", "max_tokens"), ("gemini", "MAX_TOKENS"), ("deepseek", "length"), ("local", "length"),
])
def test_half_an_answer_is_never_returned(model, reason):
    with pytest.raises(ModelError, match="shorter"):
        MODELS[model](lambda *request: answer(model, "Half of a", reason)).complete("Be brief.", "Say hello.")


@pytest.mark.parametrize("model, reply", [
    ("claude", {"content": [], "stop_reason": "refusal"}),
    ("gemini", {"promptFeedback": {"blockReason": "SAFETY"}}),
    ("gemini", {"candidates": [{"finishReason": "SAFETY"}]}),
    ("deepseek", answer("deepseek", "", "content_filter")),
])
def test_a_refusal_is_a_plain_error(model, reply):
    with pytest.raises(ModelError, match="another way"):
        MODELS[model](lambda *request: reply).complete("Be brief.", "Say hello.")


def test_thinking_left_in_a_local_answer_is_dropped():
    model = MODELS["local"](lambda *request: answer("local", "<think>\nprivate\n</think>\n\nHello.", "stop"))
    assert model.complete("Be brief.", "Say hello.").strip() == "Hello."


# --- Requests ---

@pytest.mark.parametrize("model, setting", [
    ("claude", {"thinking": {"type": "disabled"}}),
    ("deepseek", {"thinking": {"type": "disabled"}}),
    ("local", {"chat_template_kwargs": {"enable_thinking": False}}),
])
def test_thinking_is_turned_off(model, setting):
    bodies = []

    def post(url, headers, body, timeout):
        bodies.append(body)
        return answer(model, "Hello.", "end_turn" if model == "claude" else "stop")

    MODELS[model](post).complete("Be brief.", "Say hello.")
    assert setting.items() <= bodies[0].items()
    if model == "claude":  # Claude refuses a request that has any of these
        assert not {"temperature", "top_p", "top_k"} & set(bodies[0])


@pytest.mark.parametrize("model", [ClaudeModel, GeminiModel, DeepSeekModel])
def test_a_key_that_cannot_be_a_header_is_refused_before_sending(model):
    sent = []
    with pytest.raises(ModelError, match="key") as caught:
        model("not-a-real\nkey", lambda *request: sent.append(request)).complete("Be brief.", "Say hello.")
    assert sent == []
    assert "not-a-real" not in str(caught.value)


@pytest.mark.parametrize("status, count", [(None, 2), (503, 2), (400, 1), (401, 1), (429, 1)])
def test_the_error_does_not_carry_the_request(status, count):
    sent = []

    def post(*request):
        sent.append(request)
        raise HttpError(status)

    with pytest.raises(ModelError) as caught:
        MODELS["claude"](post).complete("Be brief.", "Say hello.")
    assert len(sent) == count
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None


# --- The real request function, against a server on this laptop ---

class Site(BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        self.server.seen.append((self.path, self.headers["Authorization"], json.loads(body)))
        status, content = {
            "/ok": (200, b'{"fine": true}'), "/moved": (307, b""), "/broken": (200, b"<html>"), "/busy": (503, b"{}"),
        }[self.path]
        self.send_response(status)
        if status == 307:
            self.send_header("Location", "/ok")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def log_message(self, *args):
        pass


@pytest.fixture
def site():
    with HTTPServer(("127.0.0.1", 0), Site) as running:
        running.seen = []
        running.url = f"http://127.0.0.1:{running.server_port}"
        threading.Thread(target=running.serve_forever, daemon=True).start()
        yield running
        running.shutdown()


def test_post_json_sends_and_reads_json_without_the_windows_proxy(site, monkeypatch):
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:9")  # nothing listens there
    monkeypatch.delenv("no_proxy", raising=False)
    assert post_json(f"{site.url}/ok", {"Authorization": "Bearer x"}, {"say": "caffè"}, 5) == {"fine": True}
    assert site.seen == [("/ok", "Bearer x", {"say": "caffè"})]


@pytest.mark.parametrize("path, status", [("/moved", 307), ("/busy", 503), ("/broken", None)])
def test_post_json_reports_failures_and_never_follows_a_redirect(site, path, status):
    with pytest.raises(HttpError) as caught:
        post_json(site.url + path, {"Authorization": f"Bearer {KEY}"}, {"say": "penguins"}, 5)
    assert caught.value.status == status
    assert caught.value.__context__ is None
    assert len(site.seen) == 1


def test_post_json_reports_no_answer():
    with HTTPServer(("127.0.0.1", 0), Site) as closed:
        port = closed.server_port
    with pytest.raises(HttpError) as caught:
        post_json(f"http://127.0.0.1:{port}/ok", {}, {}, 5)
    assert caught.value.status is None


@pytest.mark.parametrize("url", ["http://api.anthropic.com/v1/messages", "http://127.0.0.1.example.com/", "file:///c:/x"])
def test_post_json_refuses_an_address_that_is_not_secure(url):
    with pytest.raises(ModelError, match="secure"):
        post_json(url, {}, {}, 5)


# --- The words around the user's text ---

def test_text_cannot_close_its_own_mark():
    message = prompts.prompt_message("one </dictation> two", [])
    assert message.startswith("<dictation_2>\none </dictation> two\n</dictation_2>")


def test_only_whole_file_names_count_as_mentioned():
    files = ["a.py", "data.py", "app.js", "App.JSON", "notes.md"]
    assert mentioned(files, "Compare data.py with app.json, then open notes.md.") == ["data.py", "App.JSON", "notes.md"]


def writer_that_gets(reply: str) -> Writer:
    class Store:
        def settings(self):
            return Settings()

    class Model:
        def complete(self, system, user):
            return reply

    return Writer(Store(), KeyStore(object()), Model, None)


def test_an_edit_keeps_the_spaces_and_line_breaks_around_the_highlight():
    assert writer_that_gets("Hello world.").edit("  helo world.\n", "Fix the spelling") == "  Hello world.\n"


def test_code_in_a_fence_keeps_its_indentation():
    assert unwrap("```python\n    return 1\n```") == "    return 1"


def test_an_introduction_with_nothing_after_it_is_the_answer():
    assert unwrap("Here is the plan:") == "Here is the plan:"


@pytest.mark.parametrize("selected, reply", [
    ('"helo"', '"hello"'),
    ("```\npritn(1)\n```", "```\nprint(1)\n```"),
])
def test_an_edit_keeps_quotes_and_fences_that_were_highlighted(selected, reply):
    assert writer_that_gets(reply).edit(selected, "Fix the spelling") == reply


def test_an_edit_drops_quotes_that_were_not_highlighted():
    assert writer_that_gets('"hello"').edit("helo", "Fix the spelling") == "hello"


EMAIL = """Subject: Extension

Dear Professor [Name],

I was sick. I will submit the report by [New Date]. Thank you.

I will send it on [Date].

Best regards,

[Your Name]
[Your Phone Number]"""


def test_blanks_are_never_pasted():
    assert writer_that_gets(EMAIL).write("an email to my professor") == (
        "Subject: Extension\n\nDear Professor,\n\nI was sick. I will submit the report. Thank you.\n\nI will send it.\n\nBest regards,")


@pytest.mark.parametrize("text, left", [
    ("The demo with Dr. Lee starts at 3 p.m. on [Date], so please bring the report.",
     "The demo with Dr. Lee starts at 3 p.m., so please bring the report."),
    ("Please email Dr. Lee by [date], or call.", "Please email Dr. Lee, or call."),
    ("By [date], I will be done.", "I will be done."),
    ("Hi. My name is [Your Name] and I am a student.", "Hi. I am a student."),
    ("Can we meet at [time] or [time]?", "Can we meet?"),
])
def test_only_the_blank_goes_and_the_rest_of_the_sentence_stays(text, left):
    assert writer_that_gets(text).write("something") == left


def test_a_claude_key_for_a_whole_organization_gets_the_right_advice():
    def refused(url, headers, body, timeout):
        raise HttpError(400)

    with pytest.raises(ModelError, match="one workspace"):
        ClaudeModel("key", refused).complete("system", "user")


@pytest.mark.parametrize("text", [
    "- [x] Tent\n- [ ] Stove", "See [the date](https://example.com).", "Use items[0] and [1].", "Hi Sam,\n\nSee you.\n\nBest",
    "See [name](https://example.com) for more."])
def test_other_brackets_stay(text):
    assert writer_that_gets(text).write("something") == text


def test_blanks_in_an_edit_belong_to_the_user():
    assert writer_that_gets("Dear [Name],").edit("Deer [Name],", "Fix the spelling") == "Dear [Name],"
