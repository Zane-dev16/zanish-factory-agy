---
name: create-verification
description: >-
  Generates and proves a project-local verification skill at .agents/skills/verify-<app>/SKILL.md
  that drives the real running application end to end. Use during /setup-factory Task Zero or when
  a repository needs a runnable verification playbook and feature map. Do not use to execute an
  existing verification skill or to configure factory hooks (use setup-factory).
---

# Create Verification Skill

Generate `.agents/skills/verify-<app>/SKILL.md` grounded in the real repository, then prove it once end to end before handing over.

## 1. Interview the Repo, Not the User

Answer from the codebase. Ask the user only what you cannot observe:

- **Surface:** What does a user touch (Web UI, CLI/TUI, API, library)? Pick the primary surface and note the rest.
- **Run command:** How does the app start locally? Prefer the repo’s documented command; note ports, env vars, seed data, and auth.
- **Drive harness:** How can an agent drive it? Reuse existing harnesses first (Playwright, Cypress, pytest/CLI runner, PTY helper, curl). Do not add a new verification framework.
- **Evidence:** What proves it worked (screenshots, transcripts, response bodies, logs, exit codes, DB state)?
- **Isolation:** Can two instances run side by side (ports, data dirs)? Note any limits.

If the checkout does not build or start as-is, fix that first or report it precisely.

## 2. Write the Skill

Create `.agents/skills/verify-<app>/SKILL.md` keeping it concise (**< 200 lines**) with YAML frontmatter:
- `name: verify-<app>`
- Third-person `description` stating **what** it verifies (app + surface), **when** to use it, and its **boundary** (what it does not replace).

Include these 5 concrete, placeholder-free sections:

- **Launch:** Exact start command, readiness signal (log line, port answering, prompt), and teardown.
- **Doctor:** One read-only check answering *"is this instance worth driving?"*
- **Drive:** Harness recipe with real selectors/commands from this repo, preferring stable handles (ARIA labels, routes, CLI flags) over brittle coordinates.
- **Evidence:** What to capture and where it goes; verify persisted side effects alongside visible output.
- **Cleanup:** Tear down only what the run created (never kill by broad process name). Proof artifacts must survive teardown.

## 3. Seed the Features Map

Create `.agents/skills/verify-<app>/features/` with one markdown file per top feature (top 3–5 from routes, commands, menus, or docs). Keep references strictly **1 level deep** (`features/<slug>.md` with forward-slash paths—no nested reference chains). Each file states: what it is, how a user reaches it, how to drive it, and what end state proves it works.

State explicitly in `SKILL.md` that skill-relative references (`features/*.md`) resolve against the skill directory (the parent of `SKILL.md`), never against an arbitrary working directory or isolated subagent workspace.

## 4. Prove It Before Handing Over (Done-When)

Execute the generated instructions once on one real feature: **launch → doctor → drive → evidence → cleanup**. Confirm the proof artifact still exists after cleanup, and fix anything that fails. **Never-executed counts as draft, not done.**
