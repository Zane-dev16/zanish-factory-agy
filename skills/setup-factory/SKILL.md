---
name: setup-factory
description: >-
  Initializes or idempotently repairs AGY Factory in a repository by configuring git identity,
  commit-msg hooks, .agents/factory.json, git excludes, and Task Zero verification. Use when
  bootstrapping a repository for factory mode or repairing factory config and hooks. Do not use
  for ongoing subagent coordination (use factory) or standalone verification authoring after setup
  (use create-verification).
---

# Setup AGY Factory

Initialize or idempotently repair AGY Factory in the current repository.

## 1. Run & Handle Outcomes

Resolve `<plugin>` as the directory two levels above this `SKILL.md` (`../..`), then run:

```bash
python3 "<plugin>/scripts/factory.py" setup .
```

The command is deterministic and safe to re-run (preserves existing user settings and leaves `.agents/factory.json` byte-identical when nothing changes). Handle its outcome:

- **Missing git identity (fail-closed):** If setup exits non-zero because `git config user.name` or `user.email` is unset, ask the user to configure git identity and re-run. Pass `--allow-missing-identity` only if the user explicitly requests it.
- **Custom check command or scopes:** If no check command was auto-detected or the user wants custom `commitScopes`, ask one concise question via `ask_question` and re-run with `--check "<cmd>"` and/or `--scopes "a,b,c"`.
- **Exit 0:** Review the printed summary (fresh creation reports hooks, excludes, scopes, check, and verification skill; idempotent updates report `Changed:` / `Unchanged:`) and proceed to Step 2.

## 2. Task Zero — Generate & Prove Verification Skill (First Setup Only)

Check whether `.agents/skills/verify-<app>/SKILL.md` exists in the repository:

- **Exists:** Done. Summarize what changed and hand over.
- **Missing:** Resolve `../create-verification/SKILL.md` relative to **this skill directory** (the parent of this `SKILL.md`, never the current working directory). Read it (or spawn a builder subagent with that resolved path) to interview the repo, generate `.agents/skills/verify-<app>/SKILL.md` + `features/*.md`, and **prove one feature end to end** before finishing. Never-executed counts as draft, not done.
