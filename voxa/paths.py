"""Where Voxa keeps its data."""
import os
from pathlib import Path


def data_folder() -> Path:
    """History, settings and models. Local, so Windows never syncs it to another computer."""
    return Path(os.environ["LOCALAPPDATA"]) / "Voxa"
