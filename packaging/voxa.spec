# Builds dist/Voxa/Voxa.exe and the folder it needs. From the repo root:
#   .venv/Scripts/python.exe -m PyInstaller --noconfirm --clean packaging/voxa.spec
# Then packaging/voxa.iss makes the installer. Do not add an __init__.py to packaging/: it would hide the library with
# that name. The names below come from watching which modules and files a real start of the speech model uses.
import subprocess
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, collect_submodules, copy_metadata

ROOT = Path(SPECPATH).parent
ICON = ROOT / "build" / "voxa.ico"
subprocess.run([sys.executable, str(ROOT / "packaging" / "make_icon.py"), str(ICON)], check=True)

# transformers knows more than 500 kinds of models. These are the ones that Cohere's speech model needs.
MODELS = ("auto", "cohere_asr", "cohere_asr_v2", "encoder_decoder")


def is_needed(module: str) -> bool:
    parts = module.split(".")
    return parts[:2] != ["transformers", "models"] or len(parts) == 2 or parts[2] in MODELS


def other_models() -> list[str]:
    import transformers

    folder = Path(transformers.__file__).parent / "models"
    return [f"transformers.models.{path.name}" for path in folder.iterdir() if path.is_dir() and path.name not in MODELS]


datas = [
    (str(ROOT / "voxa" / "common_words.txt"), "voxa"),
    (str(ROOT / "voxa" / "ui" / "fonts"), "voxa/ui/fonts"),
    *collect_data_files("silero_vad", includes=["data/silero_vad.jit"]),
    *collect_data_files("_sounddevice_data", includes=["portaudio-binaries/libportaudio64bit.dll"]),
    *collect_data_files("kernels"),  # transformers imports it, although Voxa does not use it
]
# These look up versions, their own or of others, while they are imported.
for package in ("transformers", "accelerate", "torch", "silero-vad", "keyring"):
    datas += copy_metadata(package, recursive=True)

hiddenimports = [
    *collect_submodules("voxa"),  # app.py and others import inside functions
    *collect_submodules("transformers", filter=is_needed),
    *collect_submodules("win32ctypes"),  # Credential Manager, for keyring
    "keyring.backends.Windows",
    "comtypes.gen",  # part of the app, so that comtypes writes its generated code to %TEMP% and not next to the app
    "comtypes.stream",
    "silero_vad.data",
    "accelerate", "safetensors.torch", "sounddevice", "soundfile", "soxr", "tokenizers", "torchaudio", "truststore",
    "uiautomation",
]

analysis = Analysis(
    [str(ROOT / "packaging" / "start.py")],
    pathex=[str(ROOT)],
    binaries=collect_dynamic_libs("uiautomation"),
    datas=datas,
    hiddenimports=hiddenimports,
    # Only needed to work on Voxa, or for things it does not do.
    excludes=[*other_models(), "IPython", "markdown_pdf", "matplotlib", "onnxruntime", "pymupdf", "pytest", "tkinter"],
    # transformers finds its models by reading their source files, and torch reads some of its own.
    module_collection_mode={"transformers": "pyz+py", "torch": "pyz+py"},
)
exe = EXE(
    PYZ(analysis.pure),
    analysis.scripts,
    exclude_binaries=True,
    name="Voxa",
    icon=str(ICON),
    console=False,
    upx=False,  # packed files are slower to start, and virus scanners distrust them
)
COLLECT(exe, analysis.binaries, analysis.datas, name="Voxa", upx=False)
