# Project brief: Voxa, a Windows voice dictation app

## What and why
A Windows app that types what I say into whatever text box I'm in, turns rambling into clear prompts and writes things for me. I'm building it for my own daily use, mostly in the Claude Code terminal, with a public release later, and as an AI engineering portfolio project.

## What done looks like
- It installs like a normal Windows app and opens from its icon.
- Left Ctrl + Windows starts recording and, pressed again, stops. Only a recording indicator shows.
- Text pastes into the box I was in when I started, including the Claude Code terminal, VS Code, a browser and Word.
- Dictation removes ums by default, with an exact-words option. It pastes within 1 s (proposed target).
- With prompt mode on in settings, the same shortcut pastes a clear, contextualized prompt that keeps my meaning.
- Left Ctrl + Shift + Alt writes what I ask for and pastes it with no approval step.
- Pressing Enter automatically is a setting, off by default.
- File names from a project folder I pick come out in full.
- The app has history, learned words, spoken snippets and voice editing of highlighted text.
- Both cloud and local models work for prompt and write modes.
- A dictation of up to a minute works reliably.

## Decisions and why
| Decision | Why | Rejected |
|---|---|---|
| Build my own | No monthly fee, fast, pastes where I want | Paid Wispr Flow; Claude dictation, which didn't always paste into the terminal |
| Speech is processed on my laptop | Voice stays private | Sending audio to the cloud |
| Text may go to Claude, Gemini or DeepSeek | When that's faster or better | Local models only |
| Recording indicator only | It's all I need | Live words on screen |
| Prompt mode is a setting in the app | The app window is where I change things | A switch on the recording popup |
| Project file names for context | I mention files by name | Reading my screen |

## Limits
- No subscription. Cloud API keys are optional and cost per use; I haven't set a budget.
- Hardware: HP OMEN 16 Slim, RTX 5060 with 8 GB of VRAM.
- Speed matters most for dictation, without losing accuracy.
- English first. Roman Urdu comes later.
- Models, libraries and design: decided in `progress.md`, except the speech model, which the recordings will settle.

## What I learned and still want to learn
**Covered:** digital audio, speech recognition, GPU inference, voice activity detection, instant-feeling transcription, threads and queues, Windows input, word error rate and latency percentiles, and language models.

**Still open:** which decoding method and models to use, which I want to work out while building.

## Ideas, not instructions
- Use voice activity detection to trim silence, skip empty recordings and transcribe phrases while I'm still talking.
- Keep models loaded and warmed up.
- If a model request fails, paste the plain transcript.
- Store API keys in Windows Credential Manager.
- Compare speech models on my own recordings. Cohere Transcribe 2.0 Nano is one candidate, and it doesn't support Urdu.