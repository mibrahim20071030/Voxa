---
name: verify
description: How to check a change by really running this project, the way someone would use it. Follow it before saying a change works.
---

Voxa is a Windows app that needs a microphone, an NVIDIA graphics card and downloaded models. So there are two ways to check it.

Commands start with the venv's Python: `.venv/Scripts/python.exe` on Windows, `.venv/bin/python` elsewhere.

**Anywhere, also in a cloud session** (no screen, no models)
- **Install:** `-m pip install -r requirements.txt -r requirements-dev.txt`
- **Run:** `-m pytest -q tests/test_app.py` joins the whole app with stand-ins for the outside parts. To see a window, set `QT_QPA_PLATFORM=offscreen`, make it with a `Store` in a temporary folder and fake `Services` (see `tests/test_ui.py`), and save `window.grab()` as an image. Read the image.
- Say in the report that the models, the microphone and real pasting were not tried.

**On the human's laptop** (also `-m pip install -r requirements-speech.txt`)
- **Whole app, without touching what the human is doing:** `-m benchmarks.whole_app recordings/s02.wav recordings/l03.wav`, and with `--prompt` for prompt mode. It prints how long after the end of the speech the text was pasted. The target is 1 s. Close games first, because they share the graphics card.
- **Writing model answers:** `-m benchmarks.compare_writing`. Read the answers.
- **The real app:** `-m voxa`, ready when the icon near the clock is there and the first dictation comes back. It listens to the real keyboard and pastes into real apps, so the human tries it, not Claude.
- **Test data:** `recordings/`, which is only on the human's laptop and must never be committed.

For every change:
1. Go through the part that changed, the way a user would.
2. Try something that should fail, and check that it fails cleanly.
3. Show the output (or a screenshot) in your report. Don't just say it worked.
