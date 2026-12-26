---
name: parallel-build
description: Build a layer with several agents at once (layer-builder agents plus one test-writer), with Claude as the lead. Use when an approved layer has two or more pieces that live in separate files and meet only through a contract that can be written down first.
---

A layer splits well when it has two or more pieces that can live in separate files and meet only through a contract you can write down first. Build with one agent instead when the layer is small, when its functions depend on each other, or when it is built around one paid call. Parallel builds use roughly two to three times the usage of a single build. In return you get speed, and tests written independently of the code.

## 1. Plan (in plan mode)

The layer's `### Layer N plan` section in `progress.md` gets a "Work split" part:
- **The contract:** the shared data shapes, plus function names and signatures.
- **Each agent's job** and its done test (a command).
- **File ownership:** no file belongs to two agents.

The acceptance tests in `tests/acceptance/` are written and approved before this, as for every layer. The test writer adds unit tests around the contract and does not touch the acceptance tests.

## 2. Build

After the human approves the plan, start the agents together: one `layer-builder` per code piece and one `test-writer`. An agent starts with no memory of this conversation. Each prompt must therefore carry, in full, the contract, the job, the owned files, the done test, and the layer's entry from `progress.md`.

## 3. Integrate

1. Read every agent's report, and then the code.
2. Join the pieces, and make the changes agents may not make (shared settings files).
3. Run `tools/checks.py` and fix what doesn't fit. When a test fails, fix the code, unless the test contradicts the contract.
4. If an agent found the contract wrong: you change the contract, and tell the human that you did.

## 4. Review and hand over

The normal end of a layer: write the walkthrough and update `progress.md`. Tell the human the layer is ready for `/ship` (which reviews it), and list the changed files.
