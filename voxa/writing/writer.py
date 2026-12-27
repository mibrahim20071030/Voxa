"""Prompt, write and edit with the model chosen in settings."""
import re
from collections.abc import Callable

from voxa.keys import KeyStore
from voxa.types import ModelError, VoxaError
from voxa.writing import claude, deepseek, gemini, prompts
from voxa.writing.base import LanguageModel, Post

CLOUD = {
    "claude": (claude.NAME, claude.ClaudeModel),
    "gemini": (gemini.NAME, gemini.GeminiModel),
    "deepseek": (deepseek.NAME, deepseek.DeepSeekModel),
}
INTRODUCTION = re.compile(r"\Ahere(?:['’]s| is| are)\b[^\n]*:[ \t]*\n\s*(?=\S)", re.IGNORECASE)
FENCE = re.compile(r"\A```[^\n`]*\n(.*)```\Z", re.DOTALL)
QUOTES = ('""', "“”")
# "[Your Name]" and the like. Not "[x]", "[1]", a link, or anything else that may belong to the text.
BLANK = r"\[(?:[\w'’]+ ){0,3}(?:names?|date|day|time|title|company|address|number|position|phone|email|location|reason)\](?!\()"
BLANK_ALONE = re.compile(rf"^[ \t]*(?:{BLANK}[ \t,.]*)+$\n?", re.IGNORECASE | re.MULTILINE)
GREETING = re.compile(rf"^([^\n.!?\[]*?)[ \t]*{BLANK}(?=,?[ \t]*$)", re.IGNORECASE | re.MULTILINE)  # "Dear Professor [Name],"
INTRODUCING = re.compile(rf"\b(?:my name is|this is|i am|i['’]m)[ \t]+{BLANK}(?:[ \t]+and\b|[,.!])?[ \t]*", re.IGNORECASE)
_LEADS_TO = (r"(?:(?:on|at|by|in|for|to|from|of|until|till|before|after|since|around|with|and|or|the|your|my|our)[ \t]+)*")
BLANK_FIRST = re.compile(rf"^([ \t]*){_LEADS_TO}{BLANK}[ \t,]*", re.IGNORECASE | re.MULTILINE)
BLANK_INSIDE = re.compile(rf"[ \t]+{_LEADS_TO}{BLANK}|{BLANK}", re.IGNORECASE)  # with the small words before it: " by [Date]"


class Writer:
    """`local` gives the model on this laptop, and is only called when the user chose it."""

    def __init__(self, store, keys: KeyStore, local: Callable[[], LanguageModel], post: Post):
        self._store, self._keys, self._local, self._post = store, keys, local, post

    def prompt(self, text: str, files: list[str]) -> str:
        return self._ask(prompts.PROMPT_SYSTEM, prompts.prompt_message(text, mentioned(files, text)), unwrap)

    def write(self, request: str) -> str:
        return self._ask(prompts.WRITE_SYSTEM, prompts.write_message(request), lambda reply: without_blanks(unwrap(reply)))

    def edit(self, selected: str, instruction: str) -> str:
        """The spaces and line breaks around the highlight stay, so it still fits where it was."""
        wrapped = unwrap(selected) != selected.strip()  # its own quotes or code fence belong to the text, so they stay
        changed = self._ask(prompts.EDIT_SYSTEM, prompts.edit_message(selected, instruction), str.strip if wrapped else unwrap)
        start = selected[:len(selected) - len(selected.lstrip())]
        end = selected[len(selected.rstrip()):]
        return f"{start}{changed}{end}"

    def _ask(self, system: str, user: str, tidy: Callable[[str], str]) -> str:
        text = tidy(self._model().complete(system, user))
        if not text.strip():
            raise ModelError("The writing model sent back an empty text, so try again.")
        return text

    def _model(self) -> LanguageModel:
        """Read on every call, so a change in settings applies at once. Never falls back to another provider."""
        choice = self._store.settings().writing_model
        if choice not in CLOUD:
            return self._local()
        name, model = CLOUD[choice]
        return model(self._key(choice, name), self._post)

    def _key(self, provider: str, name: str) -> str:
        problem = f"There is no API key for {name} yet, so add one on the Models page."
        try:
            key = self._keys.get(provider)
        except VoxaError as error:
            key, problem = None, str(error)
        if not key:
            raise ModelError(problem)
        return key


def mentioned(files: list[str], text: str) -> list[str]:
    """The file names that appear in `text` as whole names. The other names are nobody else's business."""
    lowered = text.lower()
    likely = [name for name in files if name.lower() in lowered]  # quick, for thousands of names
    return [name for name in likely if re.search(rf"(?<![\w.-]){re.escape(name)}(?![\w-]|\.\w)", text, re.IGNORECASE)]


def without_blanks(text: str) -> str:
    """Take out the blanks that models leave for the user to fill in, because the text is pasted without a check.

    Only the blank and the small words that lead to it go. The rest of the sentence may hold what the user asked for.
    """
    if not re.search(BLANK, text, re.IGNORECASE):
        return text
    for blank, rest in ((BLANK_ALONE, ""), (GREETING, r"\1"), (INTRODUCING, ""), (BLANK_FIRST, r"\1"), (BLANK_INSIDE, "")):
        text = blank.sub(rest, text)
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+$", "", text, flags=re.MULTILINE)).strip()


def unwrap(reply: str) -> str:
    """Remove what models put around an answer. Quotes and code that belong to the answer stay."""
    text = INTRODUCTION.sub("", reply.strip())
    fenced = FENCE.match(text)
    if fenced and "```" not in fenced[1]:
        return fenced[1].strip("\n")  # keeps the spaces before the first line of code
    for opening, closing in QUOTES:
        inside = text[1:-1]
        if len(text) > 1 and text[0] == opening and text[-1] == closing and not {opening, closing} & set(inside):
            return inside.strip()
    return text
