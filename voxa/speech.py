"""The speech model (Cohere Transcribe 2.0 Nano, on the GPU) and the speech detector (Silero, on the processor).

Everything heavy is imported inside load(), so this file imports on any computer. Nothing here uses the network.
"""
import os
import threading
from pathlib import Path
from typing import Protocol

import numpy as np

from voxa.paths import data_folder
from voxa.types import ModelError, VoxaError

RATE = 16_000
MODEL_NAME = "cohere-transcribe-2.0-nano"  # the folder's name in data_folder() / "models"
MODEL_FILES = (
    "chat_template.jinja",
    "config.json",
    "generation_config.json",
    "model.safetensors",
    "processor_config.json",
    "tokenizer.json",
    "tokenizer_config.json",
)
WARM_UP_S = (1, 5, 15, 30)  # the first run at a new length is slow, so load() does it instead of the user
SHORTEST = RATE // 4  # the model cannot measure loudness on almost nothing, so shorter audio gets silence added

MISSING = "The speech model is not on this computer yet. Open Voxa and let it download the model."
DAMAGED = "The speech model could not be opened, so its files may be damaged. Download the model again."
NO_LIBRARIES = "Parts of Voxa needed for speech are missing. Install Voxa again."
NO_GPU = "Voxa needs an NVIDIA graphics card for speech. If this computer has one, update its driver and restart Voxa."
GPU_FULL = "The graphics card does not have enough free memory. Close other programs that use it and try again."
STOPPED = "The speech model stopped working. Try again, and restart Voxa if it keeps happening."
NO_DETECTOR = "The part of Voxa that notices speech could not be opened. Install Voxa again."


class Transcriber(Protocol):
    def load(self) -> None: ...

    def transcribe(self, audio: np.ndarray) -> str: ...


class SpeechDetector(Protocol):
    def speech(self, audio: np.ndarray) -> list[tuple[int, int]]: ...


class CohereTranscriber:
    """Safe to use from several threads: one loads or transcribes at a time."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._processor = None
        self._model = None

    def load(self) -> None:
        """Load and warm up the model. Does nothing when that is already done."""
        with self._lock:
            if self._model is None:
                self._load(data_folder() / "models" / MODEL_NAME)

    def transcribe(self, audio: np.ndarray) -> str:
        if not len(audio):
            return ""
        with self._lock:
            self.load()
            try:
                return self._transcribe(self._processor, self._model, audio)
            except Exception as error:
                raise ModelError(GPU_FULL if _is_gpu_full(error) else STOPPED) from error

    def _load(self, folder: Path) -> None:
        if not all((folder / name).is_file() for name in MODEL_FILES):
            raise VoxaError(MISSING)
        os.environ["HF_HUB_OFFLINE"] = "1"  # read when the library is imported; the files are never fetched here
        try:
            import torch
            import transformers  # noqa: F401
        except (ImportError, OSError) as error:  # OSError when Windows or an antivirus blocks one of its files
            raise VoxaError(NO_LIBRARIES) from error
        if not torch.cuda.is_available():
            raise VoxaError(NO_GPU)
        problem = DAMAGED
        try:
            processor, model = _open_processor(folder), _open_model(folder)
            problem = STOPPED  # the files are fine from here on
            for seconds in WARM_UP_S:
                self._transcribe(processor, model, _quiet_noise(seconds))
        except ImportError as error:  # transformers imports most of itself only when it is used
            raise VoxaError(NO_LIBRARIES) from error
        except Exception as error:
            raise VoxaError(GPU_FULL if _is_gpu_full(error) else problem) from error
        self._processor, self._model = processor, model

    @staticmethod
    def _transcribe(processor, model, audio: np.ndarray) -> str:
        audio = np.pad(audio, (0, max(0, SHORTEST - len(audio))))
        inputs = processor.apply_transcription_request(audio, language="en").to(model.device, dtype=model.dtype)
        chunks = inputs["audio_chunk_index"]
        # Fast speech is about 8 tokens a second. The limit stops a model that repeats itself for ever.
        limit = 64 + 15 * len(audio) // RATE
        outputs = model.generate(**inputs, max_new_tokens=limit)
        return processor.decode(outputs, skip_special_tokens=True, audio_chunk_index=chunks)[0].strip()


class SileroDetector:
    """The model ships inside the silero-vad package. It keeps state while it listens, so one thread at a time."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._model = None

    def load(self) -> None:
        """Optional: speech() loads the model by itself, which makes the first call slow."""
        with self._lock:
            if self._model is None:
                try:
                    from silero_vad import load_silero_vad

                    self._model = load_silero_vad()
                except Exception as error:
                    raise VoxaError(NO_DETECTOR) from error
                self.speech(np.zeros(RATE, dtype=np.float32))

    def speech(self, audio: np.ndarray) -> list[tuple[int, int]]:
        if not len(audio):
            return []
        with self._lock:
            self.load()
            import torch
            from silero_vad import get_speech_timestamps

            with torch.inference_mode():
                # 100 ms keeps words as short as "a". The margin around speech is added in live.py.
                found = get_speech_timestamps(torch.from_numpy(np.array(audio, dtype=np.float32)), self._model,
                                              min_speech_duration_ms=100, min_silence_duration_ms=100, speech_pad_ms=0)
        return [(speech["start"], speech["end"]) for speech in found]


def _open_processor(folder: Path):
    from transformers import AutoFeatureExtractor, AutoTokenizer, CohereAsrV2Processor

    features = AutoFeatureExtractor.from_pretrained(folder, local_files_only=True)
    tokenizer = AutoTokenizer.from_pretrained(folder, local_files_only=True)
    # The third part only times words, which Voxa does not use. Its own file sits in a subfolder under a name that
    # is taken (tokenizer.json), and a download may not hold folders, so the main tokenizer stands in for it.
    return CohereAsrV2Processor(features, tokenizer, tokenizer, chat_template=tokenizer.chat_template)


def _open_model(folder: Path):
    import torch
    from transformers import AutoModelForSpeechSeq2Seq
    from transformers.utils import logging

    logging.disable_progress_bar()  # a windowed app has no console to draw it in
    logging.set_verbosity_error()
    fast = torch.cuda.is_bf16_supported(including_emulation=False)
    return AutoModelForSpeechSeq2Seq.from_pretrained(
        folder, local_files_only=True, device_map="cuda:0", dtype=torch.bfloat16 if fast else torch.float16,
        use_kernels=False,  # an optional add-on that needs a package Windows does not have
    )


def _quiet_noise(seconds: int) -> np.ndarray:
    return np.random.default_rng(0).normal(0, 0.001, seconds * RATE).astype(np.float32)


def _is_gpu_full(error: Exception) -> bool:
    import torch

    return isinstance(error, torch.OutOfMemoryError)
