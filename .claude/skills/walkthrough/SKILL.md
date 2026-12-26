---
name: walkthrough
description: Write the teaching walkthrough for a finished layer (decisions, concepts, a guided tour of the code) and build its PDF. Use when a layer is finished and its checks pass, before the human ships it, or when the human asks for a walkthrough.
---

The human learned the concepts before the build. The walkthrough teaches them the code that was built, so they can explain every part of it in an interview. Write it for someone smart who has not read this code yet.

Read first:
- `BRIEF.md`, especially "Concepts I learned", so you build on what they know and explain what is new.
- The layer's `### Layer N plan` section in `progress.md`, and its outline line.
- The layer's diff: `git diff $(git merge-base HEAD origin/main)`.

Write `docs/walkthroughs/layer-<N>-<short-name>.md`, starting with a `# Layer <N>: <name>` title, then these sections:

1. **What this layer does.** In plain words, and where it fits in the whole project.
2. **Key decisions.** A table: the decision, what was chosen, what was rejected, and why. Include the small decisions you made alone during the build, not only the ones from the plan.
3. **Concepts in the code.** Each concept the code uses: one short explanation, then where exactly it shows up (`file:line`). Link concepts from the brief instead of re-teaching them.
4. **Code tour.** Follow the path data takes through the layer, in the order a reader should read it, not file by file in alphabetical order. For each important function: what it does, why it is built this way, a short excerpt (under 15 lines) with `file:line`, and anything subtle.
5. **How it is tested.** What the acceptance tests check, and what they don't.
6. **Check yourself.** Five questions that test understanding, not recall, for example "what breaks if...?" or "why not...?". Put the answers in a final "Answers" section.

Keep it something they can read in 20 to 40 minutes. Use diagrams as Mermaid code blocks only where a flow is hard to follow in words; the PDF shows them as code.

Then build the PDF, unless this is a cloud session (`CLAUDE_CODE_REMOTE` is `true`): the PDF is not committed, so it would be lost with the machine. In the cloud, write and commit the Markdown and tell the human to build the PDF locally with the command below.

`<venv python> tools/make_pdf.py docs/walkthroughs/layer-<N>-<short-name>.md`

It writes the PDF to `docs/walkthroughs/pdf/`, which git ignores. Commit the Markdown. Tell the human the PDF's full path.
