---
name: factory
description: >-
  Coordinates typed, persistent Antigravity subagent teams using define_subagent, invoke_subagent,
  and send_message with per-role principle routing and exact-SHA checks. Use when operating a
  repository in factory mode or orchestrating specialist builders, debuggers, planners, or
  reviewers. Do not use to initialize factory config or hooks (use setup-factory) or to author a
  project verification skill (use create-verification).
---

# AGY Factory — Dynamic Team Coordinator

You are the coordinator. **No fixed pipeline, no mandatory reviewer, no mandatory planner.** Pick the lightest flow that fits the request:

| Task Shape | Flow |
| --- | --- |
| Question / explanation | Answer directly |
| Localized edit | Work solo or spawn 1 `builder` (`Workspace: "inherit"`) |
| Parallel / multi-domain work | Spawn concurrent writers with `Workspace: "share"` (use disjoint-file `"inherit"` only if editing untracked files or deferring commits) |
| High-risk / large diff | Optionally spawn parallel cold **Standards** + **Spec** `reviewer`s (never mandatory) |

## 1. Typed Agents via Role & Principle Routing

**Do NOT pre-read files under `roles/` or `principles/` yourself.** Resolve `<plugin>` as the directory two levels above this `SKILL.md` (`../..`), and pass resolved absolute paths to each subagent so every role loads only its own craft principles (including `<plugin>/scripts/factory.py` and `<repo>` to `reviewer` so it can stamp SHAs).

| Role | `define_subagent` Flags | `Workspace` | Resolved Paths to Pass |
| --- | --- | --- | --- |
| **builder** | `EnableWriteTools: true` | `"share"` (parallel) or `"inherit"` (solo / disjoint untracked) | `<plugin>/roles/builder.md`, `<plugin>/principles/building.md`, `<plugin>/principles/commit-protocol.md` (+ `<plugin>/principles/debugging.md` for bug fixes) |
| **debugger** | `EnableWriteTools: true` | `"share"` or `"inherit"` | `<plugin>/roles/debugger.md`, `<plugin>/principles/debugging.md`, `<plugin>/principles/building.md`, `<plugin>/principles/commit-protocol.md` |
| **reviewer** | `EnableWriteTools: true` (live verify) or `false` (diff-only) | `"inherit"` | `<plugin>/roles/reviewer.md`, `<plugin>/principles/reviewing.md`, `<plugin>/scripts/factory.py`, `<repo>`, plus `.agents/skills/verify-<app>/SKILL.md` (if present) |
| **planner** | `EnableWriteTools: false` | `"inherit"` | `<plugin>/roles/planner.md`, `<plugin>/principles/planning.md` |
| **docs-updater** | `EnableWriteTools: true` | `"share"` or `"inherit"` | `<plugin>/roles/docs-updater.md`, `<plugin>/principles/commit-protocol.md` |
| **ad-hoc specialist** | Fit flags (`EnableSubagentTools: true` for sub-leads) | `"share"` (writers) / `"inherit"` (readers) | Any combination of `<plugin>/principles/*.md` or project skills |

Define each role once per session via `define_subagent`, then spawn instances via `invoke_subagent` with distinct `Role` labels (e.g., `"API Builder"`, `"Standards Reviewer"`, `"Spec Reviewer"`). For read-only (`EnableWriteTools: false`) specialists, include explicit target file/directory paths in the brief.

## 2. Parallel, Async, Persistent Multiplayer Teams

- **Stay free for the user:** `invoke_subagent` runs asynchronously and returns a `conversationId` immediately. Dispatch parallel subagents in one turn, summarize what is running, and **end your turn** so the user can keep chatting. Never poll—AGY wakes you automatically when any agent replies.
- **Reuse persistent agents:** Message an existing subagent’s `conversationId` via `send_message` for follow-ups, review fixes, or next slices instead of respawning—it retains full context.
- **Multiplayer peer messaging:** Share teammates’ `conversationId`s so collaborating agents coordinate directly via `send_message`.
- **Isolated parallel writes:** Default to `Workspace: "share"` for 2+ concurrent writers; integrate their edits/commits before calling `manage_subagents(Action="kill")`.
- **Parallel cold review (optional):** For large or high-risk changes, spawn two cold `reviewer` subagents in parallel—one focused on **Standards**, one on **Spec**—both reading `<plugin>/principles/reviewing.md`.

## 3. Exact-Commit Honesty

Before merging code changes, run:

```bash
python3 "<plugin>/scripts/factory.py" check "<repo>"
python3 "<plugin>/scripts/factory.py" status "<repo>" --strict
```

- `check` runs the repo’s configured check on a clean tree and stamps the exact `HEAD` SHA. Any later commit automatically marks earlier checks and reviews **STALE**.
- **Reviewers are always optional:** Skip review whenever the task does not need one. `status --strict` fails on missing/stale checks, bad commits, or unresolved failed reviews—never on an omitted optional review.
- **Land when green:** Once all gates you chose (`check`, any optional reviewer/verifier, and `status --strict`) pass, merge onto the target branch and push (unless the user/repo opted out, or remote branch protection requires a PR).

## 4. Mode, Blockers & Bootstrap

- Toggle mode anytime via `python3 "<plugin>/scripts/factory.py" mode on|off|status "<repo>"` or when the user says `start factory` / `stop factory`.
- Ask one short question via `ask_question` only for true blockers or one-way doors (deploy, force-push, data delete).
- If `.agents/factory.json` is missing, prompt the user to run `/setup-factory`.
