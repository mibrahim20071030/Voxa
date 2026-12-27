"""Paste into real apps, and find highlighted text in them.

    python -m benchmarks.real_apps

Opens windows of its own for Edge, VS Code, Word and a terminal, with temporary profiles and files, and closes them
again. It takes about a minute. Do not type meanwhile, because these windows come to the front. Keys are only sent while
the right test window is in front, and the clipboard comes back at the end.
"""
import ctypes
import faulthandler
import os
import subprocess
import sys
import tempfile
import time
from ctypes import wintypes
from pathlib import Path

from voxa.desktop import WindowsClipboard, WindowsDesktop, send_keys, user32
from voxa.paste import PasteResult, paste
from voxa.types import Target, VoxaError

CTRL, A, L, BACKTICK = 0xA2, 0x41, 0x4C, 0xC0
WM_CLOSE = 0x10
VS_CODE = Path(os.environ["LOCALAPPDATA"], "Programs", "Microsoft VS Code", "Code.exe")
EDGE = Path(os.environ["ProgramFiles(x86)"], "Microsoft", "Edge", "Application", "msedge.exe")
PAGE = """<title>voxa-test-page</title><textarea id=t rows=8 cols=60 autofocus>old words</textarea><script>
t.focus(); t.select(); t.oninput = () => document.title = 'voxa-test-page ' + JSON.stringify(t.value)</script>"""
SETTINGS = """{"workbench.startupEditor": "none", "security.workspace.trust.enabled": false, "update.mode": "none",
"telemetry.telemetryLevel": "off", "files.autoSave": "afterDelay", "files.autoSaveDelay": 100}"""
# Notes every character the terminal gets, for six seconds, and stops.
LISTENER = """import ctypes, msvcrt, sys, time
ctypes.windll.kernel32.SetConsoleTitleW("voxa-test-terminal")
end, got = time.time() + 6, ""
while time.time() < end:
    if msvcrt.kbhit(): got += msvcrt.getwch()
    else: time.sleep(0.01)
open(sys.argv[1], "w", encoding="utf-8").write(got)
"""
WORD = """$word = New-Object -ComObject Word.Application; $word.Visible = $true
$document = $word.Documents.Add(); $word.Caption = 'voxa-test-word'; $word.Selection.TypeText('old words')
$word.Selection.WholeStory(); $word.Activate()
while (-not (Test-Path '{stop}')) {{ Start-Sleep -Milliseconds 100 }}
[IO.File]::WriteAllText('{result}', $document.Content.Text); $document.Close([ref]$false); $word.Quit([ref]$false)"""

desktop, clipboard = WindowsDesktop(), WindowsClipboard()
failed: list[str] = []
first = desktop.foreground()  # what the user was looking at


def check(what: str, good: bool, seen: object = "") -> None:
    print(f"{'ok  ' if good else 'FAIL'}  {what}" + ("" if good else f": {seen!r}"), flush=True)
    if not good:
        failed.append(what)


def wait_for(find, limit_s: float = 20.0):
    end = time.monotonic() + limit_s
    while time.monotonic() < end:
        if found := find():
            return found
        time.sleep(0.1)
    return None


def all_windows() -> list[int]:
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def note(hwnd, _):
        if ctypes.windll.user32.IsWindowVisible(hwnd):
            found.append(hwnd)
        return True

    ctypes.windll.user32.EnumWindows(note, 0)
    return found


def window(title: str) -> int:
    """The test window with this in its title, brought to the front."""
    hwnd = wait_for(lambda: next((one for one in all_windows() if title in desktop._screen.title(one)), 0))
    if not hwnd or not desktop.activate(Target(hwnd, desktop._process(hwnd), "", False)):
        raise RuntimeError(f"the window {title} did not come to the front")
    time.sleep(0.5)
    return hwnd


def go_back() -> None:
    desktop.activate(first)
    time.sleep(0.3)


def press(hwnd: int, *keys: int) -> None:
    if desktop._screen.front() != hwnd:
        raise RuntimeError("another window came to the front, so nothing was pressed")
    send_keys(*((key, True) for key in keys), *((key, False) for key in reversed(keys)))
    time.sleep(0.4)


def highlighted(target: Target) -> str | None:
    try:
        return desktop.selection(target)
    except VoxaError:  # an app may be slow the first time it is asked, and Voxa then says to try again
        time.sleep(1)
        return desktop.selection(target)


def title(hwnd: int) -> str:
    return desktop._screen.title(hwnd)


def edge(folder: Path) -> None:
    page = folder / "page.html"
    page.write_text(PAGE, encoding="utf-8")
    subprocess.Popen([EDGE, f"--user-data-dir={folder / 'edge'}", "--no-first-run", "--disable-sync", f"--app={page.as_uri()}"])
    hwnd = window("voxa-test-page")
    try:
        time.sleep(1)
        target = desktop.foreground()
        check("browser: the highlighted text is found", highlighted(target) == "old words", highlighted(target))
        go_back()  # the user looks at something else while Voxa works
        result = paste("two lines,\nwith é and 你好 and 🙂", target, desktop, clipboard)
        wait_for(lambda: "lines" in title(hwnd), 3)
        check("browser: several lines and special letters arrive",
              result == PasteResult.PASTED and "two lines,\\nwith é and 你好 and 🙂" in title(hwnd), (result, title(hwnd)))
    finally:
        user32().PostMessageW(hwnd, WM_CLOSE, 0, 0)
    wait_for(lambda: not desktop._process(hwnd), 5)
    check("a closed window: the text is copied", paste("kept", target, desktop, clipboard) == PasteResult.COPIED
          and clipboard.read_text() == "kept")


def vs_code(folder: Path) -> None:
    file, user = folder / "voxa_test_code.py", folder / "code" / "User"
    line = "print(services, dependencies)\n"
    file.write_text(line, encoding="utf-8")
    user.mkdir(parents=True)
    (user / "settings.json").write_text(SETTINGS, encoding="utf-8")
    subprocess.Popen([VS_CODE, "--user-data-dir", folder / "code", "--extensions-dir", folder / "extensions", "--new-window",
                      "--skip-welcome", "--skip-release-notes", "-g", f"{file}:1:1"],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    hwnd = window("voxa_test_code")
    try:
        time.sleep(4)
        target = desktop.foreground()
        check("VS Code: the editor is not taken for a terminal", not target.is_terminal)
        check("VS Code: nothing highlighted", highlighted(target) is None)
        press(hwnd, CTRL, L)
        check("VS Code: the highlighted line is found", highlighted(target) == line, highlighted(target))
        paste("print(dependencies)\n", target, desktop, clipboard)
        wait_for(lambda: file.read_text(encoding="utf-8") != line, 3)
        check("VS Code: the highlight is replaced", file.read_text(encoding="utf-8") == "print(dependencies)\n",
              file.read_text(encoding="utf-8"))
        press(hwnd, CTRL, BACKTICK)
        time.sleep(3)
        clipboard.write_text("before")
        number = clipboard.sequence()
        check("VS Code: its terminal is recognised", desktop.foreground().is_terminal)
        check("VS Code: its terminal is never copied from",
              highlighted(desktop.foreground()) in (None, "") and clipboard.sequence() == number)
    finally:
        user32().PostMessageW(hwnd, WM_CLOSE, 0, 0)
        time.sleep(1.5)


def terminal(folder: Path) -> None:
    script, result = folder / "listener.py", folder / "typed.txt"
    script.write_text(LISTENER, encoding="utf-8")
    subprocess.Popen(["conhost.exe", sys.executable, script, result])
    window("voxa-test-terminal")
    target = desktop.foreground()
    check("terminal: recognised", target.is_terminal, target)
    paste("echo hello\n", target, desktop, clipboard)
    wait_for(result.exists, 10)
    time.sleep(0.2)
    check("terminal: the text arrives without a line break", result.read_text(encoding="utf-8") == "echo hello",
          result.read_text(encoding="utf-8"))


def word(folder: Path) -> None:
    stop, result = folder / "stop", folder / "word.txt"
    process = subprocess.Popen(["powershell", "-NoProfile", "-Command", WORD.format(stop=stop, result=result)])
    try:
        window("voxa-test-word")
        time.sleep(1)
        target = desktop.foreground()
        found = highlighted(target) or ""
        check("Word: the highlighted text is found", found.strip() == "old words", found)
        paste("New words.", target, desktop, clipboard)
        time.sleep(0.5)
    finally:
        stop.touch()
        process.wait(20)
    check("Word: the highlight is replaced", result.read_text(encoding="utf-8").strip() == "New words.",
          result.read_text(encoding="utf-8"))


def main() -> int:
    faulthandler.dump_traceback_later(100, exit=True)  # never hang with a test window open
    before = clipboard.snapshot()
    desktop.warm_up()
    with tempfile.TemporaryDirectory(prefix="voxa-apps-", ignore_cleanup_errors=True) as name:
        for test in (terminal, edge, word, vs_code):
            try:
                test(Path(name))
            except Exception as error:  # noqa: BLE001 - the other apps can still be tried
                check(test.__name__, False, f"{type(error).__name__}: {error}")
        time.sleep(1)
    clipboard.restore(before)
    go_back()
    print(f"{len(failed)} failed" if failed else "all good")
    return bool(failed)


if __name__ == "__main__":
    sys.exit(main())
