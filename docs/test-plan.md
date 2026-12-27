# Test plan

Part 1 is run by Claude, with commands. Part 2 needs a person's hands and voice.

## Part 1: run by command

Last run: 2026-12-27, all good. Commands start with `.venv/Scripts/python.exe`.

| What | Command | Result |
|---|---|---|
| Rules of every layer | `tools/checks.py` | All approved tests and our own tests pass |
| Accuracy and speed with real recordings | part of the approved tests | Pass |
| From the shortcut to the paste, with the real speech model | `-m benchmarks.whole_app recordings/s02.wav recordings/s07.wav recordings/s12.wav recordings/l03.wav` | Short: 0.28 to 0.38 s. 43 s long: 0.69 s. Target: 1 s |
| Real browser, VS Code, Word and terminal | `-m benchmarks.real_apps` | 13 of 13 |
| The writing model edits a line of code | tried by hand with three wordings | 12 of 12 right |
| The pill on two screens (100% and 125%) | tried by hand | Right size and place each time |
| Installer: install, update, uninstall, install again | tried by hand on the first build | Works, and the data stays |

`benchmarks.real_apps` opens test windows for about a minute. Do not type meanwhile.

## Part 2: needs a person

Before you start, close games and copy a picture. After test 3, paste it somewhere: it must still be there.
Tick what works. For the rest, write down the number, the app and what you saw.

**Must work: your words are safe**
- [ ] 1. **Dictate** (Left Ctrl + Windows) into Claude Code, a browser, Word and VS Code. The words land there, and the Start menu stays closed.
- [ ] 2. **Speak for a full minute.** Everything arrives, also the end.
- [ ] 3. **Switch windows** right after you stop. The words still go to the window where you started.
- [ ] 4. **Close the window** right after you stop. The pill says "Copied", and Ctrl + V gives the words.
- [ ] 5. **Cancel** with Esc, then with the X. Nothing is pasted.
- [ ] 6. **While Claude Code works**, press both shortcuts in its terminal. Claude is never interrupted.
- [ ] 7. **Unplug or switch off the microphone** while you talk. The words so far are pasted, and the pill says why.

**Prompt, write and edit**
- [ ] 8. **Prompt mode:** ramble, and correct yourself once ("two, no, five"). The prompt has the right number and adds nothing.
- [ ] 9. **Write** (Left Ctrl + Shift + Alt, nothing highlighted): "a short email to Sam that I'm running late". No blanks such as [Name].
- [ ] 10. **Edit** highlighted text in VS Code, a browser and Word. The pill says "Edit".
- [ ] 11. **Edit as the first thing** after you open the browser or VS Code.

**Settings and daily use**
- [ ] 12. **A word** you added to the Dictionary, **a snippet**, and **a file name** from your project folder come out right.
- [ ] 13. **Change a shortcut**, use it, and reset it.
- [ ] 14. **Dark mode:** read every page, and type in each text box.
- [ ] 15. **The pill** on both screens, right the first time on each.
- [ ] 16. **Lock the laptop** (Windows + L), unlock it, and dictate.
- [ ] 17. **Restart the laptop.** Voxa is near the clock, and the first dictation works.
- [ ] 18. **Use it for a whole day.** Note every wrong word and every moment it felt slow.

**Before a public release**
- [ ] 19. Install it on another computer with an NVIDIA card, with the full model download.
- [ ] 20. Uninstall and answer Yes to deleting the data. Do this last, because the history is gone afterwards.
