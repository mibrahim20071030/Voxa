# Progress log

The layer plan, the human's checklist, and one entry per working session, newest first.

## Layer plan

Outline and decisions approved by the human on 2026-12-26.

| # | Layer | What it delivers | How done is checked | Build | Status |
|---|---|---|---|---|---|
| 1 | Basic dictation | Left Ctrl + Windows starts and stops recording; speech becomes text on the laptop and pastes into the box the human started in. Starter speech model. | Dictating into Claude Code, VS Code, a browser and Word lands in each | Single: each step depends on the one before | Not started |
| 2 | Speed and accuracy | Test set of the human's recordings, speech model comparison, silence trimming, model kept loaded | Table of word error rate and delay; the chosen model pastes within 1 s; one-minute dictations work | Parallel: scoring and model runners are separate | Not started |
| 3 | The app | Window with settings and history, recording pill, automatic Enter option | Settings change and past dictations are found without a terminal | Parallel: window, pill and storage are separate | Not started |
| 4 | Clean text | Ums removed, exact-words option, learned words, snippets, full file names from a chosen folder | Example sentences with known correct results, still within 1 s | Parallel: each feature is a separate text step | Not started |
| 5 | Prompt and write modes | Prompt mode, and write mode on Left Ctrl + Shift + Alt, with Claude, Gemini, DeepSeek or a local model | Rambling examples scored on keeping the meaning; a test proves nothing is sent when a local model is chosen | Parallel: each model connection is separate | Not started |
| 6 | Voice editing | Highlight text, say the change, and it is replaced | Edits work in the same four apps where text can be edited | Single: small, reuses layer 5 | Not started |
| 7 | Installer | Installs like a normal Windows app and opens from its icon | Installs and works on a Windows account without Python or the project files | Single | Not started |

### How the layers fit together

Layer 1 builds the full path from voice to pasted text. Layer 2 makes that path fast and accurate, and layer 3 puts an app around it. Layers 4 and 5 add steps between the transcript and the paste. Layer 6 uses layer 5's models on highlighted text, and layer 7 packages everything.

### How this project is built

The human chose to decide everything first and then build all the layers with subagents on Opus 5.6, instead of one layer at a time.

1. Settle the decisions for every layer, then a contract that says how the layers connect.
2. Test agents write the acceptance tests for each layer. The human approves them all together.
3. Builder agents, as many as a layer needs, build on separate branches in separate copies of the repo. Layers 1 to 5 can run at the same time; layer 6 needs 1 and 5, and layer 7 needs the finished app.
4. The lead agent joins the layers on an `integration` branch and runs all the checks. The human tries the real app, then ships it to `main`.

### Decisions

| Area | Decision | Why | Rejected |
|---|---|---|---|
| Cost | Local models by default; cloud models are optional with the user's own key, and tested with fake replies | Everything is free for now | Paid test calls |
| App | Python 3.13 with PySide6 | The speech tools are in Python, so it stays one app | A separate web interface |
| Speech model | Cohere Transcribe 2.0 Nano on the GPU (see the results below) | Ties for accuracy, fast, and 1.6 GB leaves room for the writing model | Parakeet 0.6B v2 (4.2 to 5.3 GB on the GPU, or 0.7 s per short clip on the processor); Qwen3-ASR 1.7B (up to 6.8 s on a long clip) |
| Language model | Qwen3.5-4B, compared with Gemma 4 E4B, run with llama.cpp inside the app | About 2.7 GB, so it fits next to the speech model in 8 GB | Qwen3.5-9B (about 5.7 GB); Ollama (a separate install for users) |
| Shortcuts | Left Ctrl + Windows: dictate, or prompt when prompt mode is on. Left Ctrl + Shift + Alt: write, or edit when text is highlighted | Two shortcuts to remember | Left Ctrl + Windows + Alt for write (contains the dictation shortcut) |
| Highlight unknown | If an app does not report highlighted text, use write mode. The pill shows "Write" or "Edit". Never send Ctrl+C to a terminal to find out, because it interrupts the running program | The human can see the mode | Guessing |
| Pasting | Clipboard and Ctrl+V, then restore the clipboard | Faster than typing each letter | Typing characters |
| Switched windows | Go back to the original window; if that fails, keep the text on the clipboard and say so | Words are never lost or pasted in the wrong place | Pasting wherever the cursor is |
| Long recordings | Silero voice activity detection finds pauses, and finished phrases are transcribed while the human is still talking | Cohere needs parts of 35 s or less, and took 1.3 s for 45 s of speech in one go | One long pass |
| Snippets | Expand only when the whole dictation is the phrase | Ordinary sentences never expand by accident | Expanding inside sentences |
| CI | Runs on Windows once there is app code | Voxa is a Windows app | Linux |
| Privacy | History is text only, stored on the laptop; audio is never saved by the app. API keys go in Windows Credential Manager | Private | Saving audio; keys in a file |
| Removing ums | Fixed rules | Instant, and cannot reword | A language model |
| Learned words | Added by hand on the Dictionary page | Learning automatically would mean reading other apps | Automatic learning |
| Model failure | Prompt mode pastes the plain transcript; write and edit modes show an error and paste nothing | Pasting a spoken request would not help | Failing silently |
| Look | Full app window with its own design: a left sidebar (Home, Dictionary, Snippets, Stats, Models, Settings) and light and dark themes, light by default and switched in Settings, with an orange accent. A small dark pill at the bottom center shows a live wave and the mode. | The human's choice. Show information only when the user looks for it, and make it easy to find | Top tabs; teal, blue and plum themes |
| Installer | PyInstaller and Inno Setup, unsigned, with models downloaded on first launch | Smaller installer, free | A paid signing certificate |

### Speech model results

27 clips of the human's voice on the K66 microphone, RTX 5060 laptop, 5 timed runs per clip. Made with `benchmarks/compare_speech.py`. "Wrong" is word error rate with ums ignored.

| Model | Short clips wrong | Long clips wrong | Short clip, typical | Short clip, slow (p95) | Slowest long clip | GPU memory |
|---|---|---|---|---|---|---|
| Cohere Transcribe 2.0 Nano | 4.2% | 0.9% | 162 ms | 211 ms | 1.3 s | 1.6 GB |
| Qwen3-ASR 1.7B | 4.7% | 0.4% | 516 ms | 659 ms | 6.8 s | 4.7 GB |
| Parakeet 0.6B v2 | 6.8% | 0.7% | 42 ms | 85 ms | 0.3 s | 5.3 GB (4.2 GB with a 3 GB limit set) |
| Parakeet, processor only | 7.6% | 0.9% | 688 ms | 825 ms | 1.8 s | none |

The short clips hold too few words to call the accuracy differences between the top models real, so speed and memory decided. Many of the misses are names ("PySide6", "Claude Code"), which the Dictionary is meant to fix.

### App behavior

Chosen by the human on 2026-12-26. Ask before adding or changing anything in the interface. Every piece of text belongs to a control, a row or a labelled group, and the window works at small sizes (the sidebar shrinks to icons).

| Area | Decision |
|---|---|
| First launch | Three setup steps: microphone, practice dictation, practice write mode. The speech model downloads first, because practice needs it. Setup can be skipped, and run again from Settings |
| Learning the shortcuts | If setup is skipped, Home shows each shortcut until it has been used once. Otherwise they are only in Settings |
| Home | Dictate / Prompt switch, search and history |
| Stats | Own page: words dictated (today, week, all time), words per minute, time saved compared with typing 40 words per minute (labelled as an estimate), and apps used. Worked out on the laptop. Only counts are kept, so they outlast deleted history |
| Changing shortcuts | In Settings: click the shortcut, press the new keys, see them appear, then Save or Cancel. There is also a reset button. Voxa blocks known Windows shortcuts and its own other shortcut, asks Windows whether another app has claimed the keys (not possible for modifier-only combinations). Save appears only when the keys pass. No app can detect every clash |
| History | Kept 7 days by default; 30 days or forever in Settings. Deleting is instant, with Undo for a few seconds |
| Closing the window | Voxa keeps running, with an icon and menu near the clock |
| Start with Windows | On by default, switched in Settings |
| Pill | Appears only while recording or working, or to show an error. Cancel with Esc or the X |
| Sounds | Off by default, switched in Settings |

### Layer N plan

One subsection per layer, added when that layer is planned in plan mode and approved by the human. The outline line above is not this plan. It holds the approach, the alternatives rejected and why, the acceptance tests that define done, and the work split if the layer is built in parallel.

## Your checklist

- [x] Run `/setup-project`.
- [x] Confirm or change the failure sentence in `REVIEW.md`.
- [x] Open the `setup` PR, check that CI passes, and merge it.
- [x] After that first CI run, add the `main` ruleset on GitHub.
- [x] Approve or change the app mockup.
- [x] Record the voice test clips with `tools/record_clips.py` (it reads `benchmarks/recording_script.txt`).
- [x] Compare the speech models and choose one.
- [x] Write the acceptance tests for all 7 layers.
- [x] The human approves `docs/contract.md` and the acceptance tests.
- [ ] Build the layers and join them on `integration`.

## What is left

- Detailed plans and the contract for all the layers.
- Layer 1's plan fills the remaining placeholders: the `verify` skill, `CODE_DIR` and the lint and test commands in `tools/checks.py`, `ruff.toml`, `pytest.ini`, `requirements.txt` and `tests/test_placeholder.py`.

## Log

<!-- Newest entry first. Each entry starts with a heading in this form, which the progress hook looks for:
## YYYY-MM-DD — Session N: short title
-->

## 2026-12-26 — Session 1: project setup

**Done**
- Cloned the repo from the template and added the real brief.
- Created `.venv` and installed `requirements-dev.txt`.
- Filled the placeholders that the brief or this machine could answer, and added `env.example` with the three optional cloud key names.

**Decisions**
- Python 3.13, because it is the default `python` on this machine. CI was set to 3.14, so it now uses 3.13 too: the same version in both places means a check cannot pass in one and fail in the other because of Python.
- `.gitignore` covers voice recordings, downloaded models, benchmark runs, logs and app builds, because the repo is public and models are large.
- The project is named Voxa (the human confirmed it), and the brief now says so.
- Voice audio never leaves the laptop. Text may go to a cloud model when the human picks one; with a local model, nothing is sent. `REVIEW.md` says this, so code review checks for it.

- Outlined the 7 layers and settled the decisions for all of them (see the tables above).
- Build all the layers with subagents after the decisions, instead of one at a time.

**Problems**
- The plan would have let Voxa press Ctrl + C in VS Code's built-in terminal, which could stop a running Claude Code, because Windows reports that terminal as plain VS Code. Fixed in the contract: Voxa checks where the focus is inside VS Code, and treats it as a terminal when it cannot tell.
- The lint wanted a different import order before and after the `voxa` folder exists, which would have forced a change to approved tests. Fixed by naming `voxa` as our own package in `ruff.toml`.
- Cohere crashed while loading in the test. Its library switched on an optional add-on that needs a package not available on Windows. Fixed by turning the add-on off (`use_kernels=False`).
- The code review found that the secret scan did not know Claude, Gemini or DeepSeek keys, so a real key could have been committed with every check passing. The scan only had patterns for AWS, Postgres and private keys. Fixed by adding patterns for the three providers and blocking any filled-in value for their key names.
- The review also found that voice recordings were ignored only in two folders at the repo root, so a clip saved elsewhere could have been committed. Fixed by ignoring audio files everywhere and making the scan block them. `tests/test_checks.py` covers both fixes.

**Open**
- Clip s01 is mostly silence and does not hold its sentence, so it is left out of the scores until it is recorded again (`tools/record_clips.py --redo s01`).
- How Voxa runs the speech model: the small library (onnx-asr) supports Cohere only in version 0.14, which is not on PyPI yet. Decided: build with the official library now, which makes the app several GB larger, and switch to the small one before the installer if it is out by then.
- The build has started from the approved contract and tests: one branch per builder (`layer-1`, `layer-2`, `layer-3-store`, `layer-3-ui`, `layer-4`, `layer-5`), joined on `integration`.
- Acceptance tests are written for all 7 layers and approved by the human. All of them pass against throwaway code (not in the repo) except 6: 2 read the installer script, which does not exist yet, and 4 use the real speech model and skip until layer 2 is built.
- Automatic tests cannot check these, so the human tries them in the real app: pasting in Claude Code, VS Code, a browser and Word, the Start menu staying closed, the pill not taking focus, and answering No when the uninstaller asks about history.
