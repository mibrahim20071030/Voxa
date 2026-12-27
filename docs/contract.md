# Voxa contract

How the pieces connect. Every agent follows these names, signatures and rules exactly. If something here is wrong or cannot be met, stop and report it; do not change it. Decisions and their reasons are in `progress.md`.

## Rules for every file

- Python 3.13, package `voxa/`, type hints, small functions, `ruff` clean.
- Every module imports on any computer. Windows calls, GPU libraries, the microphone and models are loaded inside functions, never at import.
- Outside things (Windows, microphone, models, network, clock, credential store) are passed in, so tests use fakes. No test touches the real clipboard, keyboard, microphone, registry, credential store or network.
- Audio stays in memory. No code writes audio to disk or sends it anywhere.
- Never log or show an API key, the text of a dictation, or the clipboard.
- Errors the user sees are one plain sentence that says what happened and what to do.
- Audio is a mono `numpy.float32` array from -1 to 1 at 16,000 Hz.

## `voxa/types.py` (written by the lead before the build)

```python
class Mode(StrEnum): DICTATE = "dictate"; PROMPT = "prompt"; WRITE = "write"; EDIT = "edit"

@dataclass(frozen=True)
class Target:                 # the window the user was in when recording started
    hwnd: int
    process: str              # "WindowsTerminal.exe"
    app: str                  # shown to the user: "Claude Code", "Word", "VS Code", "Browser"
    is_terminal: bool

class Phase(StrEnum): IDLE; RECORDING; WORKING; COPIED; FAILED    # values are the lower-case names

@dataclass(frozen=True)
class State:
    phase: Phase
    mode: Mode | None = None
    message: str = ""

@dataclass(frozen=True)
class Entry: id: int; created: datetime (timezone-aware); mode: Mode; app: str; text: str

@dataclass(frozen=True)
class Snippet: say: str; paste: str

@dataclass(frozen=True)
class Settings:
    theme: str = "light"                      # "light" | "dark"
    start_with_windows: bool = True
    sounds: bool = False
    microphone: str = ""                      # empty = the Windows default
    exact_words: bool = False
    prompt_mode: bool = False
    press_enter: bool = False
    project_folder: str = ""
    history_days: int = 7                     # 7 | 30 | 0 (forever)
    dictate_keys: tuple[str, ...] = ("Left Ctrl", "Windows")
    write_keys: tuple[str, ...] = ("Left Ctrl", "Shift", "Alt")
    writing_model: str = "local"              # "local" | "claude" | "gemini" | "deepseek"
    setup_done: bool = False
    used_dictate: bool = False
    used_write: bool = False

class VoxaError(Exception): ...               # str(error) is safe to show the user
class ModelError(VoxaError): ...
```

## Layer 1: basic dictation

`voxa/shortcuts.py`
```python
class ShortcutMatcher:
    def __init__(self, shortcuts: dict[str, tuple[str, ...]])      # {"dictate": keys, "write": keys}
    def feed(self, key: str, down: bool) -> str | None             # the action to run, or None
class KeyboardHook:                                                # Windows only, thin
    def __init__(self, matcher, on_action: Callable[[str], None], on_escape: Callable[[], None])
    def start(self) -> None; def stop(self) -> None
    active: bool                                                   # recording or working; Esc is taken only while True
```
- Physical key names: `Left Ctrl`, `Right Ctrl`, `Left Shift`, `Right Shift`, `Left Alt`, `Right Alt`, `Left Windows`, `Right Windows`, and `A`, `1`, `F5`, `Space` and so on.
- In a shortcut, `Shift` and `Windows` match either side. `Alt` matches only `Left Alt`, because AltGr on many keyboards arrives as Left Ctrl + Right Alt.
- A modifier-only shortcut fires when the first of its keys is released, if exactly those keys were held and nothing else was pressed since the first went down. So Ctrl + Windows + D still belongs to Windows, and Left Ctrl + Windows + Shift fires nothing.
- A shortcut with an ordinary key fires when that key goes down with exactly the other keys held.
- One press fires once. Key repeat fires nothing more. After firing, all keys must be released before anything can fire again.
- The hook sends a harmless unassigned key before a modifier-only release, so the Start menu, menu bars and the keyboard language do not react.
- The hook ignores simulated key presses, including Voxa's own. If a key looks held but Windows says it is not (after the lock screen or an administrator prompt), the hook starts again with nothing held.

`voxa/audio.py`
```python
class Recorder:                               # protocol; MicrophoneRecorder is the real one
    def start(self, on_audio: Callable[[np.ndarray], None], on_level: Callable[[float], None]) -> None   # level 0..1
    def stop(self) -> None
```
Starting without a usable microphone raises `VoxaError`. `MicrophoneRecorder` calls its `on_lost`, which the controller sets, when no sound block has come for 2.5 s: the words so far are pasted, and the pill says what happened.

`voxa/desktop.py`
```python
class Desktop:                                # protocol; WindowsDesktop is the real one
    def foreground(self) -> Target
    def activate(self, target: Target) -> bool          # True only if target is now in front
    def press_paste(self) -> None; def press_enter(self) -> None
    def selection(self, target: Target) -> str | None   # layer 6; None = none, or the app does not say. VoxaError = no answer in time
class Clipboard:                              # protocol; WindowsClipboard is the real one
    def snapshot(self) -> object; def restore(self, snapshot: object) -> None
    def write_text(self, text: str) -> None; def read_text(self) -> str | None
def app_name(process: str, title: str) -> str
def is_terminal(process: str) -> bool
```
- `app_name`: a terminal whose title contains "claude" (any case) is `Claude Code`, another terminal is `Terminal`; `WINWORD.EXE` is `Word`; `Code.exe` is `VS Code`; Chrome, Edge, Firefox and Brave are `Browser`; anything else is the process name without `.exe`.
- Terminals: `WindowsTerminal.exe`, `powershell.exe`, `pwsh.exe`, `cmd.exe`, `conhost.exe`, `OpenConsole.exe`, `wezterm-gui.exe`, `alacritty.exe`. Process names compare without case.
- VS Code's built-in terminal counts as a terminal. `foreground` checks where the focus is inside `Code.exe`, and when it cannot tell, sets `is_terminal=True`, the safe answer.
- `activate` returns False for a window running as administrator, because Windows ignores simulated keys there.
- `press_paste`, `press_enter` and the VS Code copy first wait, for a short time, until the shortcut's own keys are released. Otherwise Ctrl + V could become Windows + V. `press_paste` uses Ctrl + Shift + V in Alacritty and WezTerm.
- After `activate`, `press_paste` and `press_enter` raise `OSError` and press nothing when another window has come to the front. `press_paste` also raises it when the app does not react for 3 s, because the old clipboard must not come back before the app has read the new one.
- The hook takes the ordinary key that completes a shortcut, with its repeats and release, so the app in front never sees it. Modifier keys always pass.
- `snapshot` reads text, files and HTML first and always, and other formats only within 0.5 s. `restore` skips a format that Windows refuses.
- `write_text` marks the text so Windows clipboard history does not keep it.

`voxa/paste.py`
```python
class PasteResult(StrEnum): PASTED = "pasted"; COPIED = "copied"
def paste(text: str, target: Target, desktop, clipboard, *, press_enter: bool = False,
          wait: Callable[[float], None] = time.sleep) -> PasteResult
```
- Goes back to `target` first. If that fails: the text is left on the clipboard, nothing is pressed, result `COPIED`.
- Otherwise: snapshot, write, paste, wait, restore, result `PASTED`. Restore only if the clipboard still holds our text, so something the user copied meanwhile survives.
- A clipboard that cannot be saved does not stop the paste. Just before the paste, the window is checked again: another window means `COPIED`, and a terminal in the same window (VS Code) follows the terminal rule below. An `OSError` from `press_paste` means `COPIED` with the text left on the clipboard. A refused Enter is still `PASTED`.
- For a terminal, trailing line breaks are removed first, also when the result is `COPIED`, because they could run a command. Line breaks inside the text stay. Enter is pressed only after `PASTED` and only when asked.

`voxa/controller.py`
```python
class Controller:
    def __init__(self, *, recorder, live, desktop, clipboard, store, writer, on_state: Callable[[State], None],
                 on_level: Callable[[float], None] = ..., run: Callable[[Callable[[], None]], None], clock=..., wait=...)
    state: State
    def handle(self, action: str) -> None      # "dictate" or "write"
    def cancel(self) -> None
```
- Idle, `COPIED` or `FAILED` + an action: remember `desktop.foreground()`, start recording. `dictate` is `PROMPT` when `settings.prompt_mode`, else `DICTATE`. `write` is `EDIT` when `desktop.selection(target)` has text that is not only spaces, else `WRITE`.
- Recording + any action: stop, go to `WORKING`, and give the rest to `run` (a background thread in the app, a direct call in tests).
- Working + an action: ignored. `cancel()` while recording or working: nothing is pasted or saved, back to `IDLE`.
- `recorder` audio goes to `live.feed` and `live` has the `LiveTranscriber` methods. File names come from `project_files(settings.project_folder)`. The entry's seconds are the recording time from `clock`, which returns seconds as a float.
- A `VoxaError` when recording starts ends in `FAILED` with its message.
- An empty transcript goes back to `IDLE` and pastes nothing.
- `DICTATE`: `clean(...)`, paste. `PROMPT`: cleaned text to `writer.prompt`; on `ModelError` paste the cleaned text instead. `WRITE`: `writer.write`; `EDIT`: `writer.edit`; on `ModelError` both go to `FAILED` with its message and paste nothing.
- A dictation that is only a snippet's phrase is pasted as saved in `PROMPT` too, without asking the model.
- The project's files are looked up in the background when recording starts (`ProjectFiles` in `voxa/text.py`). A paste waits for them at most 0.2 s, and else uses the names found last.
- A text that cannot be pasted is saved in the history, and the message says so. Settings, words and snippets that cannot be read are used as last known.
- `write` and `edit` get cleaned words too. A prompt that falls back to plain text is still saved as `PROMPT`. A `VoxaError` while working shows its own message.
- After `cancel()`, the old job must not touch a recording started since: no paste, no save, no `live` call. No lock is held during a model call, so cancelling never freezes.
- After a paste or a copy: `store.add_entry(...)` and mark the shortcut used. `PASTED` ends in `IDLE`, `COPIED` in `COPIED`. Any other exception ends in `FAILED` with a general message, never a crash.

## Layer 2: speed and accuracy

`voxa/speech.py`
```python
class Transcriber:                            # protocol; CohereTranscriber is the real one
    def load(self) -> None                    # load and warm up; safe to call twice
    def transcribe(self, audio: np.ndarray) -> str
class SpeechDetector:                         # protocol; SileroDetector is the real one
    def speech(self, audio: np.ndarray) -> list[tuple[int, int]]     # sample ranges, in order
```
`voxa/live.py`
```python
MAX_PART_S = 30
def split_at_pauses(ranges: list[tuple[int, int]], max_samples: int) -> list[tuple[int, int]]
class LiveTranscriber:
    def __init__(self, transcriber, detector, *, part_s: float = 12, run=...)
    def start(self) -> None; def feed(self, audio: np.ndarray) -> None
    def finish(self) -> str; def cancel(self) -> None
```
- `split_at_pauses` joins neighbouring speech ranges into parts no longer than `max_samples`, breaking only at pauses. One range longer than that is cut into pieces that fit. Nothing is lost or repeated.
- Once `part_s` seconds are waiting and there is a pause, the finished part is transcribed while the user is still talking. `finish()` does the rest and joins all parts in order with single spaces.
- A recording with no speech returns `""` without calling the transcriber. After `cancel()`, nothing from that recording appears in the next one.

`benchmarks/compare_speech.py` scores models on the human's recordings. Target: 1 s from stop to paste, for short clips and one-minute clips.

- `run` is given one job at a time and may do it at once; every job ends by itself. `feed` never raises and returns quickly. `finish` raises the model's error.
- `CohereTranscriber()` and `SileroDetector()` need no arguments. Model files are in `data_folder() / "models"`. `load()` raises `VoxaError` when they are missing or damaged, and never downloads anything. `use_kernels=False` is needed on Windows with the official library.
- The 4 acceptance tests that use the real model skip where the recordings, GPU or model files are missing. The lead checks that they really ran before layer 2 counts as done.

## Layer 3: the app

`voxa/store.py` (SQLite, one file; safe to use from several threads)
```python
class Store:
    def __init__(self, path: Path | str, clock: Callable[[], datetime] = ...)
    def settings(self) -> Settings; def update_settings(self, **changes) -> Settings
    def add_entry(self, mode: Mode, app: str, text: str, seconds: float) -> Entry     # also counts words for stats
    def history(self, query: str = "") -> list[Entry]                 # newest first; text, mode or app contains query, any case
    def delete_entry(self, entry_id: int) -> None; def restore_entries(self, entries: list[Entry]) -> None
    def clear_history(self) -> list[Entry]                            # what was removed, for Undo
    def purge(self) -> int                                            # removes entries older than history_days; 0 keeps all
    def words(self) -> list[str]; def add_word(self, word: str) -> None; def remove_word(self, word: str) -> None
    def snippets(self) -> list[Snippet]; def save_snippet(self, snippet: Snippet, replaces: str | None = None) -> None
    def remove_snippet(self, say: str) -> None
    def stats(self, period: str) -> Stats                             # "today" | "week" | "all"
@dataclass(frozen=True)
class Stats: words: int; words_per_minute: int; minutes_saved: int; days: list[tuple[date, int]]; apps: list[tuple[str, int]]
```
- Newest words and snippets first. Adding a word or snippet phrase that exists (any case) raises `VoxaError`. Empty ones do too.
- Unknown settings names raise `TypeError`. A damaged or unknown stored value falls back to its default.
- Stats keep counts only, so deleting or purging history does not change them. `restore_entries` does not count words again.
- All stats count only `DICTATE` and `PROMPT`, because the rest is text the user did not say. App shares are shares of words. The clock returns a time with a time zone. Each setting is stored on its own, so one damaged value cannot take the others with it.
- Words, snippet phrases and snippet texts made only of spaces are refused.
- `week` is today and the six days before it, in local time. `days` is always those seven days, oldest first, with 0 for empty days. `apps` holds whole percentages, largest first, adding up to 100 when there is any data.
- `words_per_minute` = words / speaking minutes. `minutes_saved` = words / 40 minus speaking minutes, never below 0. Both rounded, and 0 without data.

`voxa/shortcut_rules.py`: `def problem_with(keys: tuple[str, ...], other: tuple[str, ...], claimed: Callable[[tuple[str, ...]], bool] = ...) -> str` returns "" when the keys can be saved. It refuses: fewer than two keys, no modifier, known Windows shortcuts (it names what they do), the other Voxa shortcut, a modifier-only shortcut that contains or is contained in the other one, and keys another app has claimed. A shortcut with an ordinary key may contain the other shortcut, because the two are told apart. Each message says the reason in plain words. Known Windows shortcuts: Ctrl with C copy, V paste, X cut, Z undo, Y redo, A select all, S save, F find, P print, N new, O open, W close, T new tab; Alt + Tab switch windows, Alt + F4 close; Windows with L lock, D desktop, E File Explorer, R Run, V clipboard history, Tab switch windows, I Settings, S search; Ctrl + Shift + Esc Task Manager; Ctrl + Alt + Delete.

`voxa/autostart.py`: `def set_autostart(enabled: bool, command: str, registry=...) -> None`, in the current user's Run key, value name `Voxa`. `registry` has `set(name: str, value: str)` and `delete(name: str)`; deleting a missing value is not an error (the registry raises `FileNotFoundError`).

`voxa/ui/` (PySide6), following the approved mockup
```python
# main_window.py
class MainWindow(QMainWindow):
    def __init__(self, store: Store, services: Services)
    def show_page(self, name: str) -> None; def current_page(self) -> str   # "home", "dictionary", "snippets", "stats", "models", "settings"
    def refresh(self) -> None                                               # read the store again, for example after a dictation
# pill.py
class Pill(QWidget):
    cancelled = Signal()
    def __init__(self); def show_state(self, state: State) -> None; def set_level(self, level: float) -> None
# tray.py
class Tray(QSystemTrayIcon):
    opened = Signal(); settings_opened = Signal(); quit_requested = Signal(); prompt_toggled = Signal(bool)
    def __init__(self, store: Store)                                        # contextMenu() actions: Open Voxa, Prompt mode, Settings, Quit Voxa
    def refresh(self) -> None                                               # read prompt mode from the store again; `app.py` saves a change
# setup_window.py
class SetupWindow(QWidget):
    finished = Signal(bool)                                                 # False when skipped; both save setup_done=True
    def __init__(self, store: Store, services: Services); def step(self) -> int   # 0 microphone, 1 practice dictation, 2 practice write
# services.py
@dataclass
class Services:
    microphones: Callable[[], list[str]]
    has_key: Callable[[str], bool]                    # provider
    save_key: Callable[[str, str], None]              # provider, key
    set_autostart: Callable[[bool], None]
    shortcut_problem: Callable[[tuple[str, ...], tuple[str, ...]], str]    # keys, the other shortcut
    shortcuts_changed: Callable[[], None]
    choose_folder: Callable[[], str]                  # "" when the user cancels
    copy_text: Callable[[str], None]
```
- Object names used by tests: `nav_home`, `nav_dictionary`, `nav_snippets`, `nav_stats`, `nav_models`, `nav_settings`, `history_search`, `mode_dictate`, `mode_prompt`, `shortcut_hints`, `undo_button`, `word_input`, `word_add`, `snippet_say`, `snippet_paste`, `snippet_save`, `model_local`, `model_claude`, `model_gemini`, `model_deepseek`, `api_key`, `api_key_save`, `theme_light`, `theme_dark`, `keep_7`, `keep_30`, `keep_0`, `toggle_<settings field>`, `shortcut_dictate`, `shortcut_write`, `shortcut_save`, `shortcut_cancel`, `shortcut_reset`, `pill_label`, `pill_cancel`, `setup_next`, `setup_back`, `setup_skip`, and per item `history_<id>`, `history_copy_<id>`, `history_delete_<id>`, `word_remove_<word>`, `snippet_remove_<say>`.
- Toggles are checkable buttons and save at once. Clicking `shortcut_dictate` or `shortcut_write` starts listening for new keys; its method `capture(keys: tuple[str, ...])` is what the key listener calls. Nothing is saved until `shortcut_save`, which appears only when `shortcut_problem` returns "". `shortcut_reset` fills in the default keys, which are then saved the same way.
- `api_key` hides what is typed, is emptied after saving, and never shows a saved key. Choosing a cloud model without a key shows the key field and keeps the current model until a key is saved.
- `shortcut_hints` on Home shows only shortcuts not used yet, and is hidden once both are used. Finishing setup counts both as used; skipping it does not.
- More object names: `stats_today`, `stats_week`, `stats_all`, `microphone`, `project_folder`, `history_clear`, `setup_again`, `snippet_edit_<say>`, `word_error`, `snippet_error`.
- The pill never takes focus, stays on top, and is hidden when `IDLE`. Its label is `Dictate`, `Prompt`, `Write` or `Edit` while recording, `Working`, `Copied. Press Ctrl + V`, or the failure message.
- Closing the main window hides it. Only Quit in the tray menu ends the app, so `app.py` calls `setQuitOnLastWindowClosed(False)`.

`voxa/app.py`: `def main() -> int` joins everything. The lead writes it.

## Layer 4: clean text

`voxa/text.py`
```python
def remove_fillers(text: str) -> str
def apply_dictionary(text: str, words: list[str]) -> str
def match_snippet(text: str, snippets: list[Snippet]) -> str | None
def fix_file_names(text: str, names: list[str]) -> str
def project_files(folder: str, limit: int = 5000) -> list[str]
def clean(text: str, *, exact: bool, words: list[str], snippets: list[Snippet], files: list[str]) -> str
```
- `remove_fillers` removes um, uh, erm and their longer spellings, with the commas around them, and repairs spacing and the capital at the start of a sentence. It never touches real words ("umbrella", "like", "so", "well"), and keeps an immediately repeated word ("that that").
- `apply_dictionary` replaces whole words only: a match that ignores case, spaces, hyphens and number words ("pyside six" becomes `PySide6`), or a close misspelling of a word with at least five letters ("claude coe" becomes `Claude Code`). An ordinary English word is never replaced by a close match, and neither is a phrase made only of ordinary words. The word list ships with the app. Matches never cross the end of a sentence.
- A file name is only replaced when its extension was said or written. The longest name that fits wins.
- `match_snippet` matches only when the whole dictation is the phrase, ignoring case and end punctuation, so ordinary sentences never expand.
- `fix_file_names` turns spoken or half-written names into real ones: "test underscore checks dot py", "test checks.py" and "test_checks.py" all become `test_checks.py`. When two files fit, the text stays as it was.
- `project_files` skips hidden folders, `.venv`, `node_modules`, `__pycache__`, `dist` and `build`, does not follow folder links (Windows junctions too, which `os.walk` does follow), returns bare names without repeats, and returns `[]` for a missing folder or an empty name.
- `clean` order: snippet (returned as saved, also when an um was said around the phrase), fillers, dictionary, file names. `exact=True` keeps fillers but still does the rest. All of it takes under 50 ms for a one-minute dictation with 500 words in the dictionary and 5,000 files.

## Layer 5: prompt and write modes

`voxa/writing/`
```python
# base.py
class LanguageModel:                          # protocol
    def complete(self, system: str, user: str) -> str            # raises ModelError
Post = Callable[[str, dict[str, str], dict, float], dict]        # url, headers, body, timeout -> JSON reply
class HttpError(Exception):                                      # its text never holds the key or the user's words
    def __init__(self, status: int | None)                       # .status; None = no answer or a time-out
def post_json(url: str, headers: dict[str, str], body: dict, timeout: float) -> dict     # the real Post; refuses redirects
# local.py, claude.py, gemini.py, deepseek.py
class LocalModel:    def __init__(self, base_url: str, token: str, post: Post)
class ClaudeModel:   def __init__(self, key: str, post: Post)     # GeminiModel and DeepSeekModel are the same
# server.py (Windows, thin): starts llama.cpp's llama-server on 127.0.0.1 with a random port and token, and stops it with the app
# writer.py
class Writer:
    def __init__(self, store: Store, keys: KeyStore, local: Callable[[], LanguageModel], post: Post)
    def prompt(self, text: str, files: list[str]) -> str; def write(self, request: str) -> str
    def edit(self, selected: str, instruction: str) -> str
# voxa/keys.py
class KeyStore:                               # Windows Credential Manager, service name "Voxa"
    def __init__(self, backend=None)          # backend has the `keyring` package's get_password, set_password, delete_password
    def get(self, provider: str) -> str | None; def set(self, provider: str, key: str) -> None; def delete(self, provider: str) -> None
```
- `Writer` reads `settings().writing_model` on every call. With `local`, no request goes to any host but 127.0.0.1, even if keys are saved and even if the local model fails. A cloud failure never switches to another provider.
- A cloud model without a key raises `ModelError` that says to add one on the Models page. 401 and 403 say the key was refused, 429 says to wait or check the account's limits, `None` says it could not be reached. No message contains the key or the user's text.
- Each call makes one request, plus exactly one retry, straight away, after 5xx or no answer. 429 is not retried, because waiting is what helps. The user's words and the highlighted text go in the user message, marked as text to work on, never in the system message.
- Endpoints: Claude `POST https://api.anthropic.com/v1/messages`; Gemini `POST https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent` with the key in the `x-goog-api-key` header, never in the address; DeepSeek `POST https://api.deepseek.com/chat/completions`; llama-server `POST {base_url}/v1/chat/completions` with a Bearer token. The model's thinking is never pasted. A 400 from Gemini also says to check the key, because Google may answer a wrong key that way. A 400 from Claude says the key must be made for one workspace, because Claude refuses a key for a whole organization that way.
- `KeyStore.delete` checks that the key exists first; deleting a missing one does nothing.
- Replies are stripped of quotes and code fences around the whole reply, and of a first line that starts like "Here is" or "Here's", ends with a colon and is followed by more text. An empty reply raises `ModelError`. In `write`, a blank such as `[Date]` is taken out with the small words before it; the rest of the sentence stays.
- `prompt` keeps the meaning, adds no requirement the user did not say, and answers nothing. Only file names that appear in the text are sent, never the whole list.

## Layer 6: voice editing

`WindowsDesktop.selection` asks the app through Windows UI Automation. If the app does not answer and is VS Code, it may copy with Ctrl + C, restore the clipboard, and ignore the copy when VS Code marks it as made with nothing selected. It never sends Ctrl + C to a terminal, and gives up after 300 ms, or after 800 ms in VS Code, where the copy waits until the shortcut is released. No answer in time is an error the user sees, not "nothing highlighted", because new text would replace the highlight. A blank answer counts as an answer, so nothing is copied, except from VS Code's editor, which always gives a blank one: there it counts as no answer. A password box is never copied from. A browser or VS Code that was just opened first shows only an empty frame, so it is asked again for 200 ms. The decision lives in `voxa/selection.py`:
```python
def read_selection(target: Target, automation: Callable[[], str | None], copy: Callable[[], str | None]) -> str | None
```
Edited text replaces the highlight by pasting over it. In a terminal it is pasted at the cursor. The old text stays reachable with the app's own undo.

## Layer 7: installer

First launch shows the model download, then setup (`voxa/ui/download_window.py`, with progress, and a plain message and Try again when it fails).

`voxa/downloads.py`
```python
@dataclass(frozen=True)
class ModelFile: name: str; url: str; size: int; sha256: str
Fetch = Callable[[str, int], Iterator[bytes]]                    # url, first byte -> the bytes from there
def missing(files: list[ModelFile], folder: Path) -> list[ModelFile]
def download(file: ModelFile, folder: Path, fetch: Fetch, on_progress: Callable[[int, int], None],     # done, total bytes
             free_space: Callable[[Path], int] = ...) -> Path
```
- Downloads go to `<name>.part`, continue where they stopped, and are renamed only after the size and SHA-256 match. A wrong file is deleted and raises `VoxaError`. Only `https` addresses are allowed. Names with a path in them are refused. A refused address or name, a lost connection and a server that sends too much all raise `VoxaError`. A lost or short download keeps its `.part` file. The real `fetch` refuses a redirect to an address that is not `https`. `download` creates the folder. Too little disk space for the bytes still needed raises `VoxaError` before anything is downloaded.

`voxa/paths.py` (written by the lead before the build, because other layers need it): `def data_folder() -> Path` is `%LOCALAPPDATA%\Voxa`. `voxa/single.py`: `def claim(name: str, on_second_start: Callable[[], None]) -> bool` is False when Voxa already runs, after telling that one to show its window.
`packaging/voxa.spec` (PyInstaller, one folder) and `packaging/voxa.iss` (Inno Setup, per user, no administrator rights). Uninstalling asks before removing history and models.

## Who builds what

| Layer | Builder files | Acceptance tests |
|---|---|---|
| 1a | `shortcuts.py` | `test_layer1_dictation.py` |
| 1b | `audio.py`, `desktop.py`, `paste.py` | same |
| 1c | `controller.py` | same |
| 2 | `speech.py`, `live.py` | `test_layer2_speed.py` |
| 3a | `store.py`, `shortcut_rules.py`, `autostart.py` | `test_layer3_store.py` |
| 3b | `ui/` | `test_layer3_app.py` |
| 4 | `text.py` | `test_layer4_text.py` |
| 5 | `writing/`, `keys.py` | `test_layer5_writing.py` |
| 6 | `selection.py`, `WindowsDesktop.selection` | `test_layer6_editing.py` |
| 7 | `downloads.py`, `single.py`, `ui/download_window.py`, `packaging/` | `test_layer7_installer.py` |

Layers 1 to 5 are built at the same time. 6 follows 1 and 5, and 7 comes last.
