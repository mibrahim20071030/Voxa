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
- [x] Build the layers and join them on `integration`.
- [x] Build the installer and try it.
- [ ] The human tries the app.

## What is left

- The human tries the app by hand.
- Walkthroughs, then `/ship`.

## Log

<!-- Newest entry first. Each entry starts with a heading in this form, which the progress hook looks for:
## YYYY-MM-DD — Session N: short title
-->

## 2026-12-27 — Session 3: code review and fixes

**Done**
- The human tried the installed app: dictation and prompt mode work well. They found that text typed in dark mode cannot be read.
- Reviewed the code. 19 findings, each checked against the code. The human asked for all of them to be fixed.

**Problems found, all fixed**
1. `paste.py`: a dictation is lost when another app holds the clipboard for half a second. **Fix:** The words are pasted anyway, or else saved in the history with a message.
2. `paste.py`: switching windows, or into VS Code's terminal, just before the paste puts the text there. **Fix:** The window, and the terminal inside VS Code, are checked again right before the keys are pressed. Another window means "Copied".
3. `paste.py`: the old clipboard comes back after 0.4 s, so a frozen app could paste that instead. **Fix:** Voxa waits up to 3 s for the app to react. If it stays frozen, the new text stays on the clipboard.
4. `selection.py`: an app that is slow to report the highlight makes Voxa write new text over it instead of editing. **Fix:** No answer in time is now a message ("let go of the keys and try again").
5. `writer.py`: taking out blanks such as `[Date]` can cut real words from the sentence. **Fix:** Only the blank and the small words before it go.
6. `app.py`: opening setup while recording cuts the dictation off. **Fix:** The dictation is finished and pasted first.
7. `controller.py`: a locked data file leaves Voxa on "Working" with the microphone on. **Fix:** Showing the state can no longer stop the work. Settings that cannot be read are used as last known.
8. `audio.py`: a microphone that disconnects while the user talks is not noticed. **Fix:** No sound for 2.5 s ends the recording: the words so far are pasted and the pill says why.
9. `controller.py`: prompt mode rewrites a saved snippet instead of pasting it exactly. **Fix:** The snippet is pasted as saved, without the model.
10. `desktop.py`: a big copy, such as an Excel range, can come back incomplete. **Fix:** Text, files and HTML are always saved first, and one refused format no longer loses the others.
11. `paste.py`: a blocked automatic Enter makes a good paste look failed, and it is not saved. **Fix:** It counts as pasted, and is saved.
12. `shortcuts.py`: a shortcut with an ordinary key also reaches the app in front. **Fix:** The app in front no longer sees that key.
13. `shortcut_editor.py`: leaving while changing a shortcut keeps the shortcuts paused everywhere. **Fix:** The shortcuts work again as soon as the user is in another app.
14. `setup_window.py`: minimizing setup on the microphone step does the same, and leaves the microphone on. **Fix:** Same fix, and the microphone goes off too.
15. `controller.py`: a slow project folder holds up every paste. **Fix:** The names are looked up while the user talks, and the paste waits at most 0.2 s.
16. `app.py`: when Windows refuses "Start with Windows", the installed app closes at every launch. **Fix:** It is logged, and Voxa opens.
17. `speech.py`: a blocked PyTorch file gives no clear message. **Fix:** It says to install Voxa again, and the writing model still loads.
18. `audio.py`: setup can crash when the Windows sound system does not run. **Fix:** It gives a plain message.
19. `claude.py`: a key made for a whole organization fails with the wrong advice. **Fix:** It says that the key must be made for one workspace.
20. Dark mode: typed text is black on black (found by the human). **Fix:** The text boxes had their color in a style sheet, which kept the old theme's color after a switch from light to dark. Now they take it from the window.

**Pull request**
- PR 2 holds all layers. GitHub's checks passed on their first run on Windows, and the human merged it.

**Decisions**
- The human approved the two fixes that change how Voxa behaves (9 and 12).
- One PR for all layers, not one per layer: the checks run the approved tests of all layers together, so a PR with one layer would fail. The commits of each layer stay on the branch.

**Still open**
- In VS Code, a copy that comes later than 0.8 s while VS Code is not frozen still counts as nothing highlighted.
- Not tried by hand: a microphone that is unplugged, an app that freezes during a paste, and ordinary-key shortcuts in real apps. The tests use stand-ins for these.
- The installed app has the same date and size as the new build, so it seems to be updated already.
- The first try at the new installer stopped. What: the build was ended while packing. Why: the laptop ran out of memory (0.1 of 15.4 GB free); with both models loaded, Voxa reserves about 8.2 GB. Fix: Voxa was closed first, and then it worked. The rebuilt app was started with test data: both models load, it closes cleanly and logs no errors.
- Look at how much memory Voxa keeps while nobody uses it.

**Found by the human in the new version, both fixed on the branch `fix-vscode-edit-and-pill`**
- Editing highlighted code in VS Code wrote new text instead. Why: VS Code's editor always answers "nothing highlighted" to Windows' question about it, and Voxa believed that. Fix: a blank answer from that editor counts as no answer, so Voxa checks with a copy and puts the clipboard back. Password boxes and the terminal are still never copied from. Checked in the real VS Code 1.151.1, in a window of its own.
- The pill lost its shape and place the first time it appeared on the other screen. Why: the screens have different scaling (100% and 125%), and Windows resizes a window that arrives from another scaling after Voxa had set its size. Fix: the hidden pill moves to the right screen first, and gets its size there. Checked by switching between both real screens.
- The writing model then made that edit right in 12 of 12 tries (three wordings, two kinds of `print` line). The speed and accuracy tests with the real recordings pass too.

**Testing with real apps**
- Added `docs/test-plan.md` (part 1 by command, part 2 for the human) and `benchmarks/real_apps.py`, which pastes into real test windows of Edge, VS Code, Word and a terminal.
- It found one more problem. What: the first edit in a browser or VS Code that was just opened could write new text over the highlight. Why: such an app first shows Windows only an empty frame, and Voxa took that for "nothing highlighted". Fix: Voxa asks again for 0.2 s, and then says to try again. All 13 checks pass now.

**Next session**
1. Teach the human the whole project, starting with the architecture (the parts, the threads, and the way from a key press to the paste), then one layer at a time with its files, why they are built that way, and a few questions at the end. Write each layer with the walkthrough skill in `docs/walkthroughs/` and make its PDF. None exist yet.
2. Go through what the human found with part 2 of the test plan.
3. Look at how much memory Voxa keeps while nobody uses it (it reserves about 8 GB with both models).

**Where things are**
- All layers and the fixes up to PR 3 are on `main`. The first-edit fix, the test plan and this entry come with PR 4.
- The installer from 11:11 on 2026-12-27 has every fix, also the first-edit one. The app in it was started and loads both models; the installer itself was not run by Claude.
- The installer is `dist/Voxa-Setup-0.1.0.exe` (not in git). The old build folders, test setups and layer branches were deleted with the human's approval. `dist/Voxa/` must be built again before the next installer.

## 2026-12-27 — Session 2: all 7 layers joined into one app

**Done**
- Built all 7 layers on their own branches, reviewed each one, and joined them on `integration`.
- Wrote `voxa/app.py`, which joins the parts into one app, and its tests. `python -m voxa` starts it.
- Ran the joined app with real recordings, the real speech model and the real windows drawn off screen (only the keyboard, microphone, clipboard and target app were stand-ins). From stop to paste: under 0.3 s for three short clips, 0.60 s for a 43-second one.
- Speed check on all the recordings: slowest short clip 0.26 s, slowest long clip 0.83 s, limit 0.95 s. Words wrong: 6.3% short, 1.1% long.
- Tried the local writing model (Qwen3.5-4B) with 17 requests, using `benchmarks/compare_writing.py`: ready in 2.6 to 4.4 s, answers in 0.2 to 1.3 s, 3.1 GB of graphics memory.
- All checks pass, including every approved acceptance test.
- Filled the `verify` skill, and added `benchmarks/whole_app.py`, which runs recordings through the whole app.
- Built `Voxa.exe` (4.3 GB) and the installer (1.92 GB, 3.5 minutes to pack). Tried on this laptop: install (103 s), update while Voxa runs, uninstall (history, settings and models stayed), and install again. The installed app loads both models (10 to 21 s, 4.3 GB of graphics memory), a second start opens the first one's window, and it closes when the installer asks.
- CI now runs on Windows, because the app is Windows only.

**Decisions**
- Choosing a shorter time for "Keep history for" deletes nothing at once. Old entries go at the next start or within the hour, so a wrong click can be put right.
- Voxa's own shortcuts pause while new keys are picked in Settings and while setup listens to the microphone.
- The local writing model loads after the speech model, so speech gets its place on the graphics card first. Choosing a cloud model stops it and frees that memory.
- "Start with Windows" is only registered by the installed app, because there is no `Voxa.exe` when it runs from the source code.
- Stay with Qwen3.5-4B and skip Gemma 4 E4B. The Gemma file alone is 5.2 GB, and next to the speech model (1.6 GB) and the screen (1.4 GB) it does not fit in 8 GB, so part of it would run on the slower processor.
- First launch: the speech model (0.9 GB) downloads in its own window, then setup opens while the writing model (3.4 GB) goes on in the background. Dictation works without the writing model.
- Uninstalling asks before it deletes history, settings, saved keys and models. The default is to keep them.
- A Dictionary word always gets the saved spelling, also when the ordinary word was meant ("react" becomes "React"). That follows the contract, because Voxa cannot tell which one was meant.

**Problems**
- The first speed check missed the limit (up to 1.45 s short, 3.99 s long). A game was using the same graphics card, and a graphics card shares its time between programs. With the game closed the same check passed. Voxa will miss the 1 s target while a game runs.
- An edit would have removed quotes around the highlighted text, because Voxa strips the quotes that models like to put around answers. Fixed: when the highlight already has them, they stay.
- In the first tries, prompt mode changed the meaning: "2 seconds, no, 5 seconds" became 2 seconds, and a question whether the seconds are needed became an order to remove them. Small models follow examples better than rules, so the instructions now hold a few short examples. After that, both were right in three runs out of three.
- Emails came back with blanks such as `[Your Name]`, also when told not to. Voxa pastes without asking, so the code now takes them out.
- On a new Windows computer, Python can miss security certificates that Windows itself would fetch, so downloads and cloud models could fail. Fixed by letting Windows check them (`truststore`).
- Deleted history could still be read in the database file, because SQLite only marks the space as free. Fixed by rewriting the file after a delete.
- Layer 1 could not be committed at first, because it needs layer 4's `text.py` and only had a stand-in. It was joined after layer 4 instead of skipping the check.

**Open**
- VS Code may answer "nothing highlighted" although text is highlighted, and Voxa would then write new text instead of editing. It has to be tried in VS Code. If it happens, the fix is to not trust a blank answer from VS Code's editor.
- 24 seconds of speech without a pause (clip l02) took 0.83 s, close to the limit, because Voxa only splits at pauses.
- The local writing model is small and will still get some requests wrong. The prompt and write tests are read by a person, and only 17 requests were tried.
- Google says it may use text sent on Gemini's free plan to improve its products. Decide whether the Models page should say so.
- The installer is 1.92 GB, mostly PyTorch. As far as we know, GitHub releases allow just under 2.15 GB (2 GiB) per file, so it fits with little room. The smaller speech library (onnx-asr 0.14) would shrink it a lot once it is on PyPI.
- Answering Yes to the uninstaller's question (delete everything) and the first download on a new computer have not been tried for real.
- The app is not signed, so Windows shows "Windows protected your PC" when someone else installs it.
- If the speech model's file has the right size but is damaged, Voxa cannot download it again by itself.
- There is no way yet to remove a saved API key or clear the project folder in the app.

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
