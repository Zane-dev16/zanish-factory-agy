---
name: setup-factory
description: >-
  Create or idempotently update AGY Factory in the current repository: detects check command and
  commit scopes, wires the commit-msg git hook, writes .agents/factory.json, excludes runtime state
  in .git/info/exclude, and runs Task Zero to generate and prove a project verification skill.
---

# Setup AGY Factory

Initialize or repair AGY Factory in the current project repository.

## 1. Run Deterministic Setup

Resolve `../../scripts/factory.py` relative to this `SKILL.md` directory and run:

```bash
python3 "<plugin>/scripts/factory.py" setup .
```

What this does deterministically (safe and idempotent to re-run):
- Verifies git identity (`git config user.name` and `user.email`) — fails closed if unset in a git repo (ask the user to configure git identity, or pass `--allow-missing-identity` only if explicitly requested).
- Inspects the repo for languages, docs, tests, UI, and an existing check command (`scripts/prove.sh` or `package.json` `scripts.test`).
- Observes conventional commit scopes from recent git history, or bootstraps `[<repo-slug>, "docs", "chore"]` on fresh repos.
- Wires `core.hooksPath` to the plugin’s tracked `commit-msg` hook (`scripts/hooks/commit-msg`).
- Adds `.agents/factory/` to `.git/info/exclude` without touching `.gitignore`.
- Writes or idempotently updates `.agents/factory.json` (preserving user edits and leaving the file byte-identical when nothing changed).

If the repo has a custom test/check command that wasn’t auto-detected, or the user wants custom `commitScopes`, ask one concise question via `ask_question` and re-run with `--check "<cmd>"` and/or `--scopes "a,b,c"`.

## 2. Task Zero — Generate & Prove Verification Skill (First Setup Only)

Check if `.agents/skills/verify-<app>/SKILL.md` already exists in the project:
- **If it exists:** Setup is complete. Summarize what changed and hand over.
- **If it does not exist:** Read `../create-verification/SKILL.md` (or spawn a builder subagent to execute it) to interview the repo, generate `.agents/skills/verify-<app>/SKILL.md` + `features/*.md`, and **prove one feature end to end** before finishing. Never-executed counts as draft.
