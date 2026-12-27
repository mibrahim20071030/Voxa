"""How the speech model fails, without a GPU or model files. The real model is in the acceptance tests."""
import sys
import threading
import types

import numpy as np
import pytest

from voxa import speech
from voxa.speech import MODEL_FILES, MODEL_NAME, CohereTranscriber, SileroDetector
from voxa.types import ModelError, VoxaError


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")  # load() sets it, so let pytest put it back
    folder = tmp_path / "Voxa" / "models" / MODEL_NAME
    folder.mkdir(parents=True)
    for name in MODEL_FILES:
        (folder / name).write_text("{}", encoding="utf-8")
    return folder


@pytest.fixture
def fake_gpu(monkeypatch):
    """Stand-ins for the big libraries. Returns the fake torch."""
    torch = types.ModuleType("torch")
    torch.cuda = types.SimpleNamespace(is_available=lambda: True)
    torch.OutOfMemoryError = type("OutOfMemoryError", (RuntimeError,), {})
    monkeypatch.setitem(sys.modules, "torch", torch)
    monkeypatch.setitem(sys.modules, "transformers", types.ModuleType("transformers"))
    return torch


def test_model_files_are_plain_names():
    assert all("/" not in name and "\\" not in name for name in MODEL_FILES)  # downloads.py refuses folders


@pytest.mark.parametrize("name", MODEL_FILES)
def test_a_missing_file_is_a_plain_message(folder, name):
    (folder / name).unlink()
    with pytest.raises(VoxaError, match="not on this computer yet"):
        CohereTranscriber().load()


def test_a_computer_without_a_usable_gpu(folder, fake_gpu):
    fake_gpu.cuda.is_available = lambda: False
    with pytest.raises(VoxaError, match="NVIDIA"):
        CohereTranscriber().load()


def test_each_reason_for_not_opening_has_its_own_message(folder, fake_gpu, monkeypatch):
    # A wrong "damaged" would make the user download 900 MB again for nothing.
    reasons = [(ValueError("bad file"), "damaged"), (fake_gpu.OutOfMemoryError(), "free memory"),
               (ImportError("no such part"), "Install Voxa again")]
    for error, message in reasons:
        def fail(folder, error=error):
            raise error

        monkeypatch.setattr(speech, "_open_processor", fail)
        with pytest.raises(VoxaError, match=message):
            CohereTranscriber().load()


def test_a_blocked_library_file_says_to_install_again(folder, monkeypatch):
    class Blocked:
        def find_spec(self, name, *_):
            if name == "torch":
                raise OSError("a file is blocked")

    monkeypatch.delitem(sys.modules, "torch", raising=False)
    monkeypatch.setattr(sys, "meta_path", [Blocked(), *sys.meta_path])
    with pytest.raises(VoxaError, match="Install Voxa again"):
        CohereTranscriber().load()


@pytest.fixture
def small_model(folder, fake_gpu, monkeypatch):
    """A transcriber whose model is opened and used without the real libraries. Returns it and what was opened."""
    opened = []
    monkeypatch.setattr(speech, "_open_processor", lambda folder: "processor")
    monkeypatch.setattr(speech, "_open_model", lambda folder: opened.append(folder) or "model")
    monkeypatch.setattr(CohereTranscriber, "_transcribe", staticmethod(lambda processor, model, audio: "text"))
    return CohereTranscriber(), opened


def test_loading_from_two_threads_opens_the_model_once(small_model):
    transcriber, opened = small_model
    threads = [threading.Thread(target=transcriber.load) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(opened) == 1


def test_a_model_that_breaks_while_transcribing_is_a_model_error(small_model, monkeypatch):
    transcriber, _ = small_model
    transcriber.load()

    def broken(processor, model, audio):
        raise RuntimeError("CUDA error with technical details")

    monkeypatch.setattr(CohereTranscriber, "_transcribe", staticmethod(broken))
    with pytest.raises(ModelError, match="Try again") as raised:
        transcriber.transcribe(np.zeros(16_000, dtype=np.float32))
    assert "CUDA" not in str(raised.value)


def test_empty_audio_needs_no_model():
    assert CohereTranscriber().transcribe(np.zeros(0, dtype=np.float32)) == ""
    assert SileroDetector().speech(np.zeros(0, dtype=np.float32)) == []


def test_the_real_detector_hears_no_speech_in_silence():
    pytest.importorskip("silero_vad")
    assert SileroDetector().speech(np.zeros(16_000, dtype=np.float32)) == []
