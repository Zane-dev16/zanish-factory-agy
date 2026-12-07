---
name: create-verification
description: >-
  Generate and prove a project-local verification skill at .agents/skills/verify-<app>/SKILL.md
  that drives the real running application the way a user does.
---

# Create Verification Skill

Generate `.agents/skills/verify-<app>/SKILL.md` grounded in the real repository, then prove it once end to end before handing over.

## 1. Interview the Repo, Not the User

Answer from the codebase. Ask the user only what you cannot observe:

- **Surface:** What does a user touch? Web UI, CLI/TUI, API, library? Pick the primary one and note the rest.
- **Run command:** How does the app start locally? Prefer the repo’s own documented command. Note ports, env vars, seed data, and auth.
- **Drive harness:** How can an agent drive it? Existing harnesses first (Playwright, Cypress, pytest/CLI runner, PTY helper, curl). Do not add a new verification framework.
- **Evidence:** What proves it worked? Screenshots, transcripts, response bodies, logs, exit codes, DB state.
- **Isolation:** Can two instances run side by side (ports, data dirs)? Note any limits.

If the checkout does not build or start as-is, fix that first or report it precisely.

## 2. Write the Skill

Create `.agents/skills/verify-<app>/SKILL.md` with YAML frontmatter (`name: verify-<app>`, `description` naming app, surface, and when to use it) and these concrete sections (no placeholders):

- **Launch:** Exact start command, readiness signal (log line, port answering, prompt), and teardown.
- **Doctor:** One read-only check answering *"is this instance worth driving?"*
- **Drive:** Harness recipe with real selectors/commands from this repo, preferring stable handles (ARIA labels, routes, CLI flags) over brittle coordinates.
- **Evidence:** What to capture and where it goes; verify side effects alongside visible output.
- **Cleanup:** Tear down only what the run created (never kill by broad process name). Proof artifacts survive teardown.

## 3. Seed the Features Map

Create `.agents/skills/verify-<app>/features/` with one markdown file per top feature (top 3–5 from routes, commands, menus, or docs). Each file states: what it is, how a user reaches it, how to drive it, and what end state proves it works.

State explicitly in `SKILL.md` that skill-relative references (`features/*.md`) resolve against the skill directory (the parent of `SKILL.md`), never against an arbitrary working directory or isolated subagent workspace.

## 4. Prove It Before Handing Over

Execute your generated instructions once on one real feature: **launch → doctor → drive → evidence → cleanup**. Confirm the proof artifact still exists after cleanup. Fix anything that fails. Never-executed counts as draft, not done.
