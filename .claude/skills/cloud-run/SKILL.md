---
name: cloud-run
description: Prepare an approved layer to be built in a Claude Code cloud session (for example overnight), and give the human the command that starts it.
disable-model-invocation: true
---

The human wants the current layer built in the cloud while they are away. A cloud session starts from the branch on GitHub, with only what is committed, and nobody is there to answer questions. Make sure it can finish on its own, then hand over the command.

Check, and fix or report:
1. The layer's detailed plan is approved and written in its `### Layer N plan` section of `progress.md`. The one-line outline entry is not enough.
2. The acceptance tests in `tests/acceptance/` are approved (`tools/checks.py` says "approved and unchanged") and committed, including `.approved`.
3. You are on the layer's branch, not `main`. Everything is committed and the branch is pushed. If it is not, the session starts from a different branch, without the hooks and rules.
4. The branch can run anything the layer needs from the cloud: packages are in `requirements.txt`, and any API key is a network secret in the cloud environment. Ask the human if you are unsure.

Write `.claude/cloud-prompt.txt` (git ignores it) with:

```
Build layer <N> (<name>) as planned in its "Layer <N> plan" section of progress.md.
You're done when tools/checks.py passes, including the approved acceptance tests in tests/acceptance/, and the walkthrough is written. The acceptance tests define done: solve the real problem, not just the cases they cover, and never edit them.
I won't be around, so make the small decisions yourself, explain them in the walkthrough, and commit as you go. If you can't reach something you need or an approved test looks wrong, commit and push what you have and write what is blocking you in progress.md.
Out of scope: <what this layer must not touch>.
When done, push the branch. Do not open or merge a PR; I'll /ship it in the morning.
```

Fill in the angle brackets from the plan. Show the prompt to the human, then give them the command to run:

- PowerShell: `claude --cloud (Get-Content .claude/cloud-prompt.txt -Raw)`
- bash or zsh: `claude --cloud "$(cat .claude/cloud-prompt.txt)"`

Tell them to check that the mode says Auto, that they can follow along at claude.ai/code or in the mobile app, and that in the morning they should pull the branch, build the walkthrough PDF (`tools/make_pdf.py docs/walkthroughs/<file>.md`; a cloud session cannot hand over an ignored file), read it, and type `/ship`.
