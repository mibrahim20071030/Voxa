"""Downloads the models on the first launch, and says which files are still needed.

A download goes to `<name>.part` and gets its real name only when its size and SHA-256 are right, so a file under its
real name can be trusted. Nothing about the user is sent: a request holds only the address and the name Voxa.
"""
import hashlib
import http.client
import logging
import os
import shutil
import ssl
import time
import urllib.error
import urllib.request
import zipfile
from collections.abc import Callable, Iterable, Iterator
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from voxa.speech import MODEL_NAME
from voxa.types import VoxaError
from voxa.writing.server import MODEL_FILE, PROGRAM_FILE

log = logging.getLogger(__name__)

CHUNK = 256 * 1024
TIMEOUT_S = 30  # without a single byte

BAD_FILE = "Voxa was asked to download a file it does not trust, so install Voxa again."
LOST = "The download stopped, so check the internet connection and try again. It continues where it stopped."
SERVER_ERROR = "The download site is having problems, so try again later. The download continues where it stopped."
WRONG = "The downloaded file was damaged and has been deleted, so try again."
CANNOT_SAVE = "Windows did not let Voxa save the download, so restart Voxa and try again."


@dataclass(frozen=True)
class ModelFile:
    name: str
    url: str
    size: int  # bytes
    sha256: str


Fetch = Callable[[str, int], Iterator[bytes]]  # url, first byte -> the bytes from there
Progress = Callable[[int, int], None]  # done, total bytes

# What Voxa needs. Every address names one fixed version, and the SHA-256 makes sure that it stays the same file.
_COHERE = "https://huggingface.co/CohereLabs/cohere-transcribe-2.0-nano/resolve/d99838e261282b5198596c33d7a106ca66230ff0/"
SPEECH_FILES = tuple(ModelFile(name, _COHERE + name, size, sha256) for name, size, sha256 in (
    ("chat_template.jinja", 1_921, "54a355aeca36937a3152140f93316847497717c68bdcbd534ec0db154812746c"),
    ("config.json", 1_936, "257e3681520efc671c34dc065cb04efdb93cb0688ace7654ea2662e5ee506d95"),
    ("generation_config.json", 250, "66f1c7bee7c16a0ec29b660a9c178693aa3aebc527b5b49491eae5485f947bf4"),
    ("model.safetensors", 912_147_414, "4b59b6cec716eb988ac7e2e519293d42c5ddd6c615f58914849508f6d2bedc14"),
    ("processor_config.json", 1_187, "c6b8badb39b4621af0348edf9c2fca088ff178d8b6e664933c5023ced493b773"),
    ("tokenizer.json", 1_816_684, "e1d0e811976d86979b8d4320d26b52c626b45588b1d9bb39846613bdb054fee5"),
    ("tokenizer_config.json", 4_238, "9acb489676f6933e83f121cb0974d1f055b283dca5b7bf7c99cc647c7942abc3"),
))
WRITING_MODEL = ModelFile(
    MODEL_FILE, f"https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/resolve/e87f176479d0855a907a41277aca2f8ee7a09523/{MODEL_FILE}",
    2_740_937_888, "00fe7986ff5f6b463e62455821146049db6f9313603938a70800d1fb69ef11a4")
LLAMA_RELEASE = "b13368"
_LLAMA = f"https://github.com/ggml-org/llama.cpp/releases/download/{LLAMA_RELEASE}/"
LLAMA_ZIPS = tuple(ModelFile(name, _LLAMA + name, size, sha256) for name, size, sha256 in (
    (f"llama-{LLAMA_RELEASE}-bin-win-cuda-13.5-x64.zip", 229_711_961,
     "587ec596e095bfdfa796197e47a8cd7116e580bf654d853f46fa5dd6e4efe70e"),
    ("cudart-llama-bin-win-cuda-13.5-x64.zip", 426_314_199, "c2bf4cc202bfbaaa7a0b75f5082457c3811326947bb216059b72839d844e9cba"),
))
RELEASE_FILE = "voxa-release.txt"  # says which release of llama.cpp a folder holds, so an update of Voxa can replace it


def free_bytes(folder: Path) -> int:
    return shutil.disk_usage(folder).free


# One file


def missing(files: Iterable[ModelFile], folder: Path) -> list[ModelFile]:
    """The files that are not in `folder` with their full size."""
    return [file for file in files if _size(folder / file.name) != file.size]


def download(file: ModelFile, folder: Path, fetch: Fetch, on_progress: Progress,
             free_space: Callable[[Path], int] = free_bytes) -> Path:
    """Get one file, or the rest of it. Raises VoxaError. An error from `on_progress` stops it and passes through."""
    _refuse_unsafe(file)
    part = folder / f"{file.name}.part"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        done, digest = _kept(part, file.size)
        _need_space(file.size - done, folder, free_space)
        on_progress(done, file.size)
        if done < file.size:
            done = _receive(file, part, done, digest, fetch, on_progress)
        if done < file.size:
            raise VoxaError(LOST)
        if done > file.size or digest.hexdigest() != file.sha256:
            part.unlink()
            raise VoxaError(WRONG)
        return part.replace(folder / file.name)
    except OSError as error:
        raise VoxaError(CANNOT_SAVE) from error


def _refuse_unsafe(file: ModelFile) -> None:
    address = urlsplit(file.url)
    if address.scheme != "https" or not address.hostname or not _is_plain(file.name):
        raise VoxaError(BAD_FILE)


def _is_plain(name: str) -> bool:
    """Whether it is only a name, so that it cannot point outside the folder it belongs in."""
    return name not in ("", ".", "..") and not any(sign in name for sign in "/\\:\0")


def _size(path: Path) -> int | None:
    try:
        return path.stat().st_size if path.is_file() else None
    except OSError:
        return None


def _kept(part: Path, size: int):
    """How much an earlier try left behind, and the hash of it so far."""
    digest = hashlib.sha256()
    kept = _size(part) or 0
    if kept > size:
        part.unlink()
        return 0, digest
    if kept:
        with part.open("rb") as file:
            while chunk := file.read(CHUNK):
                digest.update(chunk)
    return kept, digest


def _need_space(needed: int, folder: Path, free_space: Callable[[Path], int]) -> None:
    short = needed - free_space(folder)
    if short > 0:
        raise VoxaError(f"The disk is too full, so free {size_text(short + 100_000_000)} and try again.")


def _receive(file: ModelFile, part: Path, done: int, digest, fetch: Fetch, on_progress: Progress) -> int:
    """Add what the server sends to `part`. Returns the new size, which is too large when the server sent too much."""
    with part.open("ab") as out:
        for chunk in _sent(fetch, file.url, done):
            done += len(chunk)
            if done > file.size:
                break
            out.write(chunk)
            digest.update(chunk)
            on_progress(done, file.size)
        out.flush()
        os.fsync(out.fileno())  # so a power cut cannot leave an empty file under the real name
    return done


def _sent(fetch: Fetch, url: str, start: int) -> Iterator[bytes]:
    """What `fetch` gives. Its errors become a VoxaError here, apart from errors while saving."""
    try:
        yield from fetch(url, start)
    except urllib.error.HTTPError as error:
        error.close()
        log.warning("A download was answered with status %s", error.code)
        raise VoxaError(SERVER_ERROR) from error
    except (OSError, http.client.HTTPException) as error:
        log.warning("A download stopped: %s", type(error).__name__)
        raise VoxaError(LOST) from error


def size_text(size: int) -> str:
    """Like Windows and download sites show it: "912 MB" or "3.4 GB"."""
    return f"{size / 1e9:.1f} GB" if size >= 999_500_000 else f"{size / 1e6:.0f} MB"


# The real internet


class _OnlyHttps(urllib.request.HTTPRedirectHandler):
    """Both sites send the browser on to another address, which must be as safe as the first."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urlsplit(newurl).scheme != "https":
            raise urllib.error.URLError("redirected to an address that is not https")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch_https(url: str, start: int) -> Iterator[bytes]:
    """The real `Fetch`."""
    if urlsplit(url).scheme != "https":
        raise VoxaError(BAD_FILE)
    headers = {"User-Agent": "Voxa"} | ({"Range": f"bytes={start}-"} if start else {})
    opener = urllib.request.build_opener(_OnlyHttps, urllib.request.HTTPSHandler(context=_certificates()))
    with opener.open(urllib.request.Request(url, headers=headers), timeout=TIMEOUT_S) as answer:
        yield from read_from(answer, start)


def read_from(answer, start: int) -> Iterator[bytes]:
    """The body of an answer from byte `start` on, also when the server ignored that and sent the whole file."""
    skip = start if answer.status == 200 else 0
    if answer.status == 206 and not answer.headers.get("Content-Range", "").startswith(f"bytes {start}-"):
        raise urllib.error.URLError("the server sent another part of the file")
    while chunk := answer.read(CHUNK):
        rest, skip = chunk[skip:], max(0, skip - len(chunk))
        if rest:
            yield rest


def _certificates() -> ssl.SSLContext:
    """Windows fetches many of its certificates only when they are first needed, and Python alone does not ask for them,
    so on a new computer it may trust too few. `truststore`, which comes with the speech libraries, lets Windows decide."""
    try:
        import truststore
    except ImportError:
        return ssl.create_default_context()
    return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)


# Unpacking llama.cpp


def unpack(zips: Iterable[Path], folder: Path, workshop: Path, release: str,
           free_space: Callable[[Path], int] = free_bytes, wait: Callable[[float], None] = time.sleep) -> None:
    """Unpack into `workshop`, which then becomes `folder` in one step. So `folder` is never half finished."""
    zips = list(zips)
    try:
        shutil.rmtree(workshop, ignore_errors=True)
        workshop.mkdir(parents=True)
        for path in zips:
            _unpack_one(path, workshop, free_space)
        (workshop / RELEASE_FILE).write_text(release, encoding="utf-8")
        _put_in_place(workshop, folder, wait)
    except (OSError, zipfile.BadZipFile) as error:
        raise VoxaError(CANNOT_SAVE) from error


def _unpack_one(path: Path, workshop: Path, free_space: Callable[[Path], int]) -> None:
    with zipfile.ZipFile(path) as archive:
        wanted = [item for item in archive.infolist() if _is_wanted(item.filename)]
        _need_space(sum(item.file_size for item in wanted), workshop, free_space)
        for item in wanted:
            with archive.open(item) as source, (workshop / item.filename).open("wb") as out:
                shutil.copyfileobj(source, out, CHUNK)


def _is_wanted(name: str) -> bool:
    return _is_plain(name) and (name.lower().endswith((".dll", ".exe")) or name.lower().startswith("license"))


def _put_in_place(workshop: Path, folder: Path, wait: Callable[[float], None], tries: int = 5) -> None:
    for left in reversed(range(tries)):
        try:
            if folder.exists():
                shutil.rmtree(folder)
            workshop.rename(folder)
            return
        except OSError:  # Windows Security is often still looking at the new files
            if not left:
                raise
            wait(1)


# Everything Voxa needs, in two parts: "speech" first, and then "writing"


class ModelDownloads:
    """`get` takes long, so call it on a background thread. After an error, call it again to continue."""

    def __init__(self, data: Path, *, speech: Iterable[ModelFile] = SPEECH_FILES, model: ModelFile = WRITING_MODEL,
                 llama: Iterable[ModelFile] = LLAMA_ZIPS, fetch: Fetch = fetch_https,
                 free_space: Callable[[Path], int] = free_bytes):
        self._models, self._llama = data / "models", data / "llama"
        self._speech, self._model, self._zips = tuple(speech), model, tuple(llama)
        self._fetch, self._free_space = fetch, free_space

    def missing(self, part: str) -> bool:
        """Whether something of "speech" or "writing" still has to be downloaded."""
        if part == "speech":
            return bool(missing(self._speech, self._models / MODEL_NAME))
        return bool(missing([self._model], self._models)) or not self._has_llama()

    def get(self, part: str, on_progress: Progress) -> None:
        """Download what is missing of one part. `on_progress` counts all of its files together. Raises VoxaError."""
        if part == "speech":
            self._get(self._speech, self._speech, self._models / MODEL_NAME, on_progress)
            return
        everything = (self._model, *self._zips)
        self._get((self._model,) if self._has_llama() else everything, everything, self._models, on_progress)
        zips = [self._models / file.name for file in self._zips]
        if not self._has_llama():
            unpack(zips, self._llama, self._models / "llama-new", LLAMA_RELEASE, self._free_space)
        for path in zips:
            with suppress(OSError):  # it only takes up space
                path.unlink(missing_ok=True)

    def _get(self, needed: tuple[ModelFile, ...], everything: tuple[ModelFile, ...], folder: Path, on_progress: Progress) -> None:
        total = sum(file.size for file in everything)
        todo = missing(needed, folder)
        before = total - sum(file.size for file in todo)
        for file in todo:
            download(file, folder, self._fetch, lambda done, _, before=before: on_progress(before + done, total), self._free_space)
            before += file.size

    def _has_llama(self) -> bool:
        try:
            release = (self._llama / RELEASE_FILE).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return False
        return release == LLAMA_RELEASE and (self._llama / PROGRAM_FILE).is_file()
