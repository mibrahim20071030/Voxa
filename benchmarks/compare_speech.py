"""Compare speech models on the human's own recordings (recordings/, made with tools/record_clips.py).

    python benchmarks/compare_speech.py run parakeet-v2    transcribe every clip, save runs/speech/<name>.json
    python benchmarks/compare_speech.py score              print the table and every mistake

Each model runs in its own process, so one model's memory cannot affect another's numbers. The libraries
are not project requirements: install onnx-asr[gpu,hub] with onnxruntime-gpu[cuda,cudnn], or qwen-asr,
or transformers[torch,audio]>=5.27 for Cohere, in separate environments, plus whisper-normalizer for the score. Everything runs on this computer.
"""
import json
import re
import subprocess
import sys
import time
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
from record_clips import OUT_DIR, read_script

RESULTS = ROOT / "runs" / "speech"
REPEATS = 5
# Left out of every score until it is recorded again: the clip does not hold the sentence in the script.
BAD_CLIPS = {"s01"}
FILLER = re.compile(r"\b(um+|uh+|umm+|uhm+|erm*)\b", re.IGNORECASE)


def load_clip(clip_id: str) -> np.ndarray:
    with wave.open(str(OUT_DIR / f"{clip_id}.wav")) as file:
        return np.frombuffer(file.readframes(file.getnframes()), dtype="int16").astype("float32") / 32768


def onnx_model(model_id: str, vad: bool = False, gpu_limit_gb: float = 0, cpu: bool = False):
    import onnx_asr
    import onnxruntime

    if cpu:
        model = onnx_asr.load_model(model_id, quantization="int8", providers=["CPUExecutionProvider"])
    else:
        onnxruntime.preload_dlls()
        # Without a limit, ONNX Runtime keeps the most memory any clip ever needed.
        options = {"arena_extend_strategy": "kSameAsRequested", "gpu_mem_limit": str(int(gpu_limit_gb * 1024**3))}
        gpu = ("CUDAExecutionProvider", options if gpu_limit_gb else {})
        model = onnx_asr.load_model(model_id, providers=[gpu, "CPUExecutionProvider"])
    if vad:
        with_vad = model.with_vad(onnx_asr.load_vad("silero-vad"), max_speech_duration_s=20)
        return lambda audio: " ".join(s.text for s in with_vad.recognize(audio, sample_rate=16_000))

    def transcribe(audio):
        result = model.recognize(audio, sample_rate=16_000)
        return getattr(result, "text", result)

    return transcribe


def cohere_model(model_id: str):
    import torch
    from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor

    processor = AutoProcessor.from_pretrained(model_id)
    model = AutoModelForSpeechSeq2Seq.from_pretrained(model_id, device_map="cuda:0", dtype=torch.bfloat16, use_kernels=False)

    def transcribe(audio):
        inputs = processor.apply_transcription_request(audio, language="en").to(model.device, dtype=model.dtype)
        chunks = inputs["audio_chunk_index"]
        outputs = model.generate(**inputs, max_new_tokens=512)
        return processor.decode(outputs, skip_special_tokens=True, audio_chunk_index=chunks)[0]

    return transcribe


def qwen_model(model_id: str):
    import torch
    from qwen_asr import Qwen3ASRModel

    model = Qwen3ASRModel.from_pretrained(model_id, dtype=torch.bfloat16, device_map="cuda:0", max_new_tokens=512)
    return lambda audio: model.transcribe(audio=(audio, 16_000), language="English")[0].text


MODELS = {
    "parakeet-v2": lambda: onnx_model("nemo-parakeet-tdt-0.6b-v2"),
    "parakeet-v2-vad": lambda: onnx_model("nemo-parakeet-tdt-0.6b-v2", vad=True),
    "parakeet-v2-gpu3": lambda: onnx_model("nemo-parakeet-tdt-0.6b-v2", gpu_limit_gb=3),
    "parakeet-v2-cpu": lambda: onnx_model("nemo-parakeet-tdt-0.6b-v2", cpu=True),
    "parakeet-v2-cpu-vad": lambda: onnx_model("nemo-parakeet-tdt-0.6b-v2", vad=True, cpu=True),
    "cohere-nano": lambda: cohere_model("CohereLabs/cohere-transcribe-2.0-nano"),
    "qwen-1.7b": lambda: qwen_model("Qwen/Qwen3-ASR-1.7B"),
}


def gpu_memory_mb() -> int:
    command = ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"]
    return int(subprocess.run(command, capture_output=True, text=True, check=True).stdout.split()[0])


def run(name: str) -> None:
    before = gpu_memory_mb()
    started = time.perf_counter()
    transcribe = MODELS[name]()
    transcribe(load_clip("s02"))  # the first call is slow; the app will do the same warm-up at launch
    result = {"model": name, "load_s": round(time.perf_counter() - started, 1), "clips": {}}
    for clip_id in read_script():
        audio = load_clip(clip_id)
        times = []
        for _ in range(REPEATS):
            started = time.perf_counter()
            text = transcribe(audio)
            times.append(time.perf_counter() - started)
        result["clips"][clip_id] = {"text": text.strip(), "audio_s": round(len(audio) / 16_000, 1), "times": times}
    result["gpu_mb"] = gpu_memory_mb() - before
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / f"{name}.json").write_text(json.dumps(result, indent=1), encoding="utf-8")
    print(name, "done")


def word_errors(expected: list[str], heard: list[str]) -> int:
    """Words that must be changed, added or removed to turn one list into the other."""
    row = list(range(len(heard) + 1))
    for i, word in enumerate(expected, 1):
        previous, row[0] = row[0], i
        for j, other in enumerate(heard, 1):
            previous, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, previous + (word != other))
    return row[-1]


def score() -> None:
    from whisper_normalizer.english import EnglishTextNormalizer

    normalizer = EnglishTextNormalizer()

    def words(text: str) -> list[str]:
        # File names count as right whether they are written "checks.py" or "checks dot py".
        text = re.sub(r"\b(dot|underscore)\b", " ", re.sub(r"[._](?=[a-z])", " ", text, flags=re.IGNORECASE))
        return normalizer(FILLER.sub(" ", text)).split()

    script = {clip_id: text for clip_id, text in read_script().items() if clip_id not in BAD_CLIPS}
    print(f"Left out: {', '.join(sorted(BAD_CLIPS)) or 'nothing'}")
    table = []
    for path in sorted(RESULTS.glob("*.json")):
        result = json.loads(path.read_text(encoding="utf-8"))
        errors = {"s": [0, 0], "l": [0, 0]}
        times = {"s": [], "l": []}
        print(f"\n{result['model']}")
        clips = {clip_id: clip for clip_id, clip in result["clips"].items() if clip_id in script}
        for clip_id, clip in clips.items():
            expected, heard = words(script[clip_id]), words(clip["text"])
            wrong = word_errors(expected, heard)
            errors[clip_id[0]][0] += wrong
            errors[clip_id[0]][1] += len(expected)
            times[clip_id[0]] += clip["times"]
            if wrong:
                print(f"  {clip_id} ({wrong}): {clip['text']}")
        ums = [len(FILLER.findall(t)) for t in (" ".join(c["text"] for c in clips.values()), " ".join(script.values()))]
        rate = [100 * errors[k][0] / errors[k][1] for k in "sl"]
        table.append(f"{result['model']:18} {rate[0]:6.1f}% {rate[1]:6.1f}% {np.median(times['s']) * 1000:7.0f} "
                     f"{np.percentile(times['s'], 95) * 1000:7.0f} {max(times['l']) * 1000:7.0f} {result['gpu_mb']:7} "
                     f"{result['load_s']:6} {ums[0]:4}/{ums[1]}")
    print(f"\n{'model':18} {'short':>7} {'long':>7} {'p50 ms':>7} {'p95 ms':>7} {'long ms':>7} {'GPU MB':>7} {'load s':>6}  ums")
    print("\n".join(table))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if sys.argv[1:] == ["score"]:
        score()
    elif len(sys.argv) == 3 and sys.argv[1] == "run" and sys.argv[2] in MODELS:
        run(sys.argv[2])
    else:
        sys.exit(f"{__doc__}\nModels: {', '.join(MODELS)}")
