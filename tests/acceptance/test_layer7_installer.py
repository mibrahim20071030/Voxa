"""Layer 7: models download safely on first launch, and Voxa installs and uninstalls like a normal app."""
import hashlib
import re
from pathlib import Path

import pytest

from voxa.downloads import ModelFile, download, missing
from voxa.paths import data_folder
from voxa.types import VoxaError

ROOT = Path(__file__).resolve().parents[2]
CONTENT = bytes(range(256)) * 40  # a pretend model of 10,240 bytes
SIZE = len(CONTENT)
CHUNK = 1000


def model(name="speech.onnx", url="https://example.com/speech.onnx"):
    return ModelFile(name=name, url=url, size=SIZE, sha256=hashlib.sha256(CONTENT).hexdigest())


class FakeServer:
    """Sends `content` in chunks. With `drop_after`, the connection breaks after that many chunks."""

    def __init__(self, content=CONTENT, drop_after=None):
        self.content = content
        self.drop_after = drop_after
        self.requests = []  # (url, first byte)

    def fetch(self, url, start):
        self.requests.append((url, start))
        return self.send(start)

    def send(self, start):
        for position in range(start, len(self.content), CHUNK):
            if self.drop_after is not None:
                if self.drop_after == 0:
                    raise ConnectionError("the connection was lost")
                self.drop_after -= 1
            yield self.content[position:position + CHUNK]


def get(folder, server, file=None, on_progress=lambda done, total: None, free=100 * SIZE):
    return download(file or model(), folder, server.fetch, on_progress, free_space=lambda path: free)


def names_in(folder):
    return sorted(path.name for path in folder.iterdir())


# --- Downloading ---

def test_a_download_ends_as_one_complete_file(tmp_path):
    server = FakeServer()
    path = get(tmp_path, server)
    assert path == tmp_path / "speech.onnx"
    assert path.read_bytes() == CONTENT
    assert names_in(tmp_path) == ["speech.onnx"]
    assert server.requests == [("https://example.com/speech.onnx", 0)]


def test_a_broken_download_continues_where_it_stopped(tmp_path):
    with pytest.raises((VoxaError, ConnectionError)):
        get(tmp_path, FakeServer(drop_after=3))
    assert names_in(tmp_path) == ["speech.onnx.part"]

    server = FakeServer()
    assert get(tmp_path, server).read_bytes() == CONTENT
    assert server.requests[0][1] == 3 * CHUNK


def test_a_download_that_only_missed_its_new_name_is_finished(tmp_path):
    (tmp_path / "speech.onnx.part").write_bytes(CONTENT)
    assert get(tmp_path, FakeServer()).read_bytes() == CONTENT
    assert names_in(tmp_path) == ["speech.onnx"]


def test_the_real_name_never_appears_before_the_file_is_complete(tmp_path):
    seen = []

    class WatchingServer(FakeServer):
        def send(self, start):
            for chunk in super().send(start):
                seen.append((tmp_path / "speech.onnx").exists())
                yield chunk

    get(tmp_path, WatchingServer())
    assert seen and not any(seen)


@pytest.mark.parametrize("content", [CONTENT[:-1] + b"?", CONTENT + b"?"], ids=["one byte changed", "one byte too many"])
def test_a_wrong_file_is_deleted_and_refused(tmp_path, content):
    with pytest.raises(VoxaError):
        get(tmp_path, FakeServer(content))
    assert names_in(tmp_path) == []


def test_a_file_that_ends_too_early_is_not_accepted(tmp_path):
    with pytest.raises(VoxaError):
        get(tmp_path, FakeServer(CONTENT[:-1]))
    assert not (tmp_path / "speech.onnx").exists()


def test_a_server_that_never_stops_sending_is_cut_off(tmp_path):
    class EndlessServer(FakeServer):
        def send(self, start):
            for sent in range(0, 5 * SIZE, CHUNK):
                yield b"x" * CHUNK
            pytest.fail("the download kept going long after the expected size")

    with pytest.raises(VoxaError):
        get(tmp_path, EndlessServer())
    assert names_in(tmp_path) == []


@pytest.mark.parametrize("url", ["http://example.com/m", "ftp://example.com/m", "file:///C:/m", "example.com/m"])
def test_only_https_addresses_are_used(tmp_path, url):
    server = FakeServer()
    with pytest.raises(VoxaError):
        get(tmp_path, server, model(url=url))
    assert server.requests == []


@pytest.mark.parametrize("name", ["..", "../m.onnx", "..\\m.onnx", "sub/m.onnx", "sub\\m.onnx", "/m.onnx", "C:\\m.onnx", "C:m.onnx"])
def test_a_name_with_a_path_in_it_is_refused(tmp_path, name):
    server = FakeServer()
    folder = tmp_path / "models"
    folder.mkdir()
    with pytest.raises(VoxaError):
        get(folder, server, model(name=name))
    assert server.requests == []
    assert names_in(tmp_path) == ["models"] and names_in(folder) == []


def test_too_little_disk_space_stops_before_anything_is_downloaded(tmp_path):
    server = FakeServer()
    with pytest.raises(VoxaError):
        get(tmp_path, server, free=SIZE - 1)
    assert server.requests == []


@pytest.mark.parametrize("already", [0, 4 * CHUNK], ids=["from the start", "continued"])
def test_progress_only_goes_up_and_ends_at_the_total(tmp_path, already):
    if already:
        (tmp_path / "speech.onnx.part").write_bytes(CONTENT[:already])
    progress = []
    get(tmp_path, FakeServer(), on_progress=lambda done, total: progress.append((done, total)))
    done = [step for step, _ in progress]
    assert progress[-1] == (SIZE, SIZE)
    assert {total for _, total in progress} == {SIZE}
    assert done == sorted(done) and done[0] >= already
    assert len(done) > 2  # it moves along the way, not only at the end


# --- Which files are still needed, and where they go ---

def test_missing_lists_absent_unfinished_and_wrong_size_files(tmp_path):
    ready, absent, unfinished, too_small = files = [model(name) for name in ("ready", "absent", "unfinished", "too_small")]
    (tmp_path / "ready").write_bytes(CONTENT)
    (tmp_path / "unfinished.part").write_bytes(CONTENT)
    (tmp_path / "too_small").write_bytes(CONTENT[:-1])
    assert missing(files, tmp_path) == [absent, unfinished, too_small]
    assert missing([ready], tmp_path) == []


def test_every_file_is_missing_on_the_first_launch(tmp_path):
    assert missing([model()], tmp_path / "not made yet") == [model()]


def test_data_is_kept_in_the_users_own_app_data_folder(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert data_folder() == tmp_path / "Voxa"


# --- The Inno Setup script. These only read its text; trying the real installer is a check by hand. ---

def installer_sections():
    """The script as {section name: its lines}, without comment lines."""
    sections, current = {}, ""
    for line in (ROOT / "packaging" / "voxa.iss").read_text(encoding="utf-8-sig").splitlines():
        header = re.fullmatch(r"\[(\w+)\]", line.strip())
        if header:
            current = header[1].lower()
        elif not line.strip().startswith((";", "//")):
            sections[current] = sections.get(current, "") + line.strip() + "\n"
    return sections


def test_the_installer_needs_no_administrator_rights():
    # Inno Setup asks for administrator rights unless this line says otherwise.
    assert re.search(r"^PrivilegesRequired\s*=\s*lowest$", installer_sections()["setup"], re.MULTILINE | re.IGNORECASE)


def test_the_uninstaller_asks_before_removing_the_users_history():
    sections = installer_sections()
    # Anything listed in [UninstallDelete] is removed without a question, so the data folder must not be there.
    assert not re.search(r"\{localappdata\}\\Voxa", sections.get("uninstalldelete", ""), re.IGNORECASE)
    code = sections["code"]
    assert "CurUninstallStepChanged" in code or "InitializeUninstall" in code
    assert re.search(r"MsgBox\(.*?MB_YESNO", code, re.DOTALL)
    assert "DelTree(" in code
