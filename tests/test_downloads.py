"""What the acceptance tests leave open: real server answers, unpacking, and the two parts of the download."""
import hashlib
import io
import urllib.error
import zipfile
from types import SimpleNamespace

import pytest

from voxa import downloads, speech
from voxa.downloads import (
    LLAMA_RELEASE,
    LLAMA_ZIPS,
    LOST,
    RELEASE_FILE,
    SERVER_ERROR,
    SPEECH_FILES,
    WRITING_MODEL,
    ModelDownloads,
    ModelFile,
    download,
    read_from,
    size_text,
    unpack,
)
from voxa.types import VoxaError
from voxa.writing.server import PROGRAM_FILE

DATA = bytes(range(256)) * 10


def a_file(name, content=DATA):
    return ModelFile(name, f"https://example.com/{name}", len(content), hashlib.sha256(content).hexdigest())


def a_zip(names):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for name in names:
            archive.writestr(name, b"content of " + name.encode())
    return out.getvalue()


# --- What is downloaded ---

def test_the_speech_files_are_the_ones_the_speech_model_reads():
    assert tuple(file.name for file in SPEECH_FILES) == speech.MODEL_FILES


@pytest.mark.parametrize("file", [*SPEECH_FILES, WRITING_MODEL, *LLAMA_ZIPS], ids=lambda file: file.name)
def test_every_address_names_one_fixed_version(file):
    assert file.url.startswith(("https://huggingface.co/", "https://github.com/ggml-org/llama.cpp/releases/download/b13368/"))
    assert "/main/" not in file.url and file.url.endswith("/" + file.name)
    assert len(file.sha256) == 64 and file.size > 0


# --- One file ---

@pytest.mark.parametrize("error, message", [
    (urllib.error.HTTPError("https://example.com", 503, "busy", {}, None), SERVER_ERROR),
    (urllib.error.URLError("no connection"), LOST),
    (TimeoutError(), LOST),
])
def test_network_errors_become_a_plain_message(tmp_path, error, message):
    def fetch(url, start):
        raise error

    with pytest.raises(VoxaError) as shown:
        download(a_file("m"), tmp_path, fetch, lambda done, total: None)
    assert str(shown.value) == message


def test_a_leftover_that_is_too_large_starts_again(tmp_path):
    (tmp_path / "m.part").write_bytes(DATA + b"more")
    starts = []
    download(a_file("m"), tmp_path, lambda url, start: starts.append(start) or iter([DATA]), lambda done, total: None)
    assert starts == [0] and (tmp_path / "m").read_bytes() == DATA


def test_stopping_keeps_what_is_already_there(tmp_path):
    class Stop(Exception):
        pass

    def progress(done, total):
        if done:
            raise Stop

    with pytest.raises(Stop):
        download(a_file("m"), tmp_path, lambda url, start: iter([DATA[:100], DATA[100:]]), progress)
    assert (tmp_path / "m.part").read_bytes() == DATA[:100]


@pytest.mark.parametrize("size, text", [(912_147_414, "912 MB"), (3_396_964_048, "3.4 GB"), (250, "0 MB")])
def test_sizes_are_easy_to_read(size, text):
    assert size_text(size) == text


# --- What a server may answer ---

def answer(status, body, **headers):
    return SimpleNamespace(status=status, headers=headers, read=io.BytesIO(body).read)


def test_the_rest_of_a_file():
    assert b"".join(read_from(answer(206, DATA[100:], **{"Content-Range": "bytes 100-2559/2560"}), 100)) == DATA[100:]


def test_a_server_that_sends_the_whole_file_again(monkeypatch):
    monkeypatch.setattr(downloads, "CHUNK", 64)
    assert b"".join(read_from(answer(200, DATA), 100)) == DATA[100:]


def test_another_part_than_asked_is_refused():
    with pytest.raises(urllib.error.URLError):
        list(read_from(answer(206, DATA, **{"Content-Range": "bytes 0-2559/2560"}), 100))


@pytest.mark.parametrize("url", ["http://example.com/m", "file:///C:/m"])
def test_a_redirect_to_an_unsafe_address_is_refused(url):
    with pytest.raises(urllib.error.URLError):
        downloads._OnlyHttps().redirect_request(None, None, 302, "", {}, url)


# --- Unpacking ---

def test_only_programs_and_licenses_are_unpacked_and_never_a_path(tmp_path):
    names = ["llama-server.exe", "ggml.dll", "LICENSE-LLVM-OpenMP", "readme.txt", "../evil.dll", "sub/evil.dll", "C:evil.dll"]
    (tmp_path / "a.zip").write_bytes(a_zip(names))
    unpack([tmp_path / "a.zip"], tmp_path / "llama", tmp_path / "new", "b1")
    assert sorted(path.name for path in tmp_path.rglob("*") if path.is_file()) == [
        "LICENSE-LLVM-OpenMP", "a.zip", "ggml.dll", "llama-server.exe", RELEASE_FILE]


def test_an_unpack_that_fails_leaves_the_old_folder_alone(tmp_path):
    (tmp_path / "llama").mkdir()
    (tmp_path / "llama" / "old.dll").write_bytes(b"old")
    (tmp_path / "good.zip").write_bytes(a_zip(["llama-server.exe"]))
    (tmp_path / "bad.zip").write_bytes(b"not a zip")
    with pytest.raises(VoxaError):
        unpack([tmp_path / "good.zip", tmp_path / "bad.zip"], tmp_path / "llama", tmp_path / "new", "b1")
    assert [path.name for path in (tmp_path / "llama").iterdir()] == ["old.dll"]


def test_a_full_disk_stops_the_unpacking(tmp_path):
    (tmp_path / "a.zip").write_bytes(a_zip(["llama-server.exe"]))
    with pytest.raises(VoxaError, match="disk"):
        unpack([tmp_path / "a.zip"], tmp_path / "llama", tmp_path / "new", "b1", free_space=lambda path: 3)
    assert not (tmp_path / "llama").exists()


# --- The two parts ---

@pytest.fixture
def world(tmp_path):
    """Small stand-ins for the real files, and the names that were asked for."""
    content = {"a.json": b"a" * 100, "b.bin": b"b" * 300, "model.gguf": b"m" * 1000,
               "one.zip": a_zip([PROGRAM_FILE]), "two.zip": a_zip(["cublas.dll"])}
    asked = []

    def fetch(url, start):
        name = url.rsplit("/", 1)[1]
        asked.append(name)
        yield content[name][start:]

    def files(*names):
        return [a_file(name, content[name]) for name in names]

    made = ModelDownloads(tmp_path, speech=files("a.json", "b.bin"), model=files("model.gguf")[0],
                          llama=files("one.zip", "two.zip"), fetch=fetch)
    return SimpleNamespace(downloads=made, asked=asked, folder=tmp_path)


def test_progress_counts_all_files_of_a_part_together(world):
    progress = []
    world.downloads.get("speech", lambda done, total: progress.append((done, total)))
    assert progress == [(0, 400), (100, 400), (100, 400), (400, 400)]
    assert not world.downloads.missing("speech") and world.downloads.missing("writing")
    assert (world.folder / "models" / speech.MODEL_NAME / "b.bin").is_file()


def test_the_writing_part_ends_unpacked_and_without_zips(world):
    world.downloads.get("writing", lambda done, total: None)
    assert not world.downloads.missing("writing")
    assert sorted(path.name for path in (world.folder / "llama").iterdir()) == ["cublas.dll", PROGRAM_FILE, RELEASE_FILE]
    assert [path.name for path in (world.folder / "models").iterdir()] == ["model.gguf"]


def test_only_what_is_missing_is_downloaded(world):
    world.downloads.get("writing", lambda done, total: None)
    (world.folder / "models" / "model.gguf").unlink()
    world.asked.clear()
    progress = []
    world.downloads.get("writing", lambda done, total: progress.append(done / total))
    assert world.asked == ["model.gguf"] and progress[-1] == 1


def test_another_release_of_llama_is_replaced(world):
    world.downloads.get("writing", lambda done, total: None)
    (world.folder / "llama" / RELEASE_FILE).write_text("b1", encoding="utf-8")
    (world.folder / "llama" / "old.dll").write_bytes(b"old")
    assert world.downloads.missing("writing")
    world.downloads.get("writing", lambda done, total: None)
    assert (world.folder / "llama" / RELEASE_FILE).read_text(encoding="utf-8") == LLAMA_RELEASE
    assert not (world.folder / "llama" / "old.dll").exists()
