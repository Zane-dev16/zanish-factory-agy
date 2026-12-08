# zanish-factory-agy

Surprisingly simple Antigravity-native software factory plugin. Zero npm dependencies, zero MCP daemons, zero fixed pipelines.

The mechanics stay featherweight; **the real craft lives in the structured `principles/` library**—routed to typed, persistent, async, multiplayer Antigravity subagents by path without bloating the coordinator's context.

## How It Works

1. **Native AGY subagents, async & multiplayer:** Uses `define_subagent`, `invoke_subagent`, `send_message`, and `Workspace: "share"` directly. Subagents run asynchronously in parallel while the head stays free to talk to you.
2. **Structured craft library (`principles/` + `roles/`):**
   - `principles/building.md` — **no comments**, reuse-first ladder, deep modules & named shapes, deletion test, behavior tests, run & observe notes.
   - `principles/reviewing.md` — strict two-axis **Standards vs Spec** cold review, Fowler code-smell baseline, no-comments enforcement, live artifact verify.
   - `principles/debugging.md` — tight red feedback loop first, minimize, 3–5 falsifiable hypotheses, shared root cause + regression test, clean instrumentation.
   - `principles/planning.md` — explore facts first, grill only real decisions one at a time, deep-module seams, tracer-bullet slices.
   - `principles/commit-protocol.md` — conventional commits, declared `commitScopes`, recorded git identity.
   - Both `roles/` and `principles/` sit **outside `skills/`**, so they never pollute the global skill catalog—the coordinator passes exact file paths to each subagent.
3. **100% flow flexibility:** No mandatory planner, no mandatory reviewer. Edit `principles/*.md` to evolve your engineering taste across every agent in one place.
4. **Exact-commit honesty & git hygiene:** `scripts/factory.py` (Python 3 stdlib `sqlite3`) stamps clean-tree checks and optional reviews to exact `HEAD` SHAs (flagging stale SHAs immediately), and `scripts/commit-guard.py` enforces git identity and commit format via `commit-msg`.

## Install

Install directly from GitHub with Antigravity CLI:

```bash
agy plugin install https://github.com/Zane-dev16/zanish-factory-agy
```

Verify installation:

```bash
agy plugin list
agy plugin validate https://github.com/Zane-dev16/zanish-factory-agy --strict
```

Or install from a local clone (for editing `principles/` or developing the plugin):

```bash
git clone https://github.com/Zane-dev16/zanish-factory-agy.git
agy plugin install ./zanish-factory-agy
```

*(Using Pi instead of Antigravity? See the sister Pi package: [Zane-dev16/zanish-factory](https://github.com/Zane-dev16/zanish-factory).)*

## Setup a Project

Ensure git identity is configured (`git config user.name && git config user.email`), open `agy` inside your repo, and run `/setup-factory` (or run the CLI directly):

```bash
python3 ~/.gemini/config/plugins/zanish-factory-agy/scripts/factory.py setup .
```

Setup writes `.agents/factory.json`, excludes `.agents/factory/` via `.git/info/exclude`, wires `core.hooksPath` to `scripts/hooks/commit-msg`, and prompts Task Zero to generate and prove `.agents/skills/verify-<app>/SKILL.md`.

Toggle factory mode anytime by saying `start factory` / `stop factory` in chat, or via `factory.py mode on|off|status`.

## CLI Reference

```bash
python3 scripts/factory.py setup [dir]             # Create or idempotently update
python3 scripts/factory.py check [dir] [--dry-run] # Run check on clean HEAD & stamp SHA
python3 scripts/factory.py review [dir] ...        # Optional cold review on clean exact SHA
python3 scripts/factory.py status [dir] --strict   # Honest SHA/range status (review optional)
python3 scripts/factory.py mode on|off|status      # Toggle factory mode
python3 scripts/verify.py                          # Run plugin test suite
```

## Layout

```text
zanish-factory-agy/
├── plugin.json                    # AGY plugin manifest
├── hooks.json                     # Mode injection (once/session) + subagent dispatch logging
├── skills/                        # Only 3 global catalog entries
│   ├── factory/SKILL.md           # Thin coordinator & role -> principle router
│   ├── setup-factory/SKILL.md     # Repo bootstrap + Task Zero
│   └── create-verification/       # Generates & proves .agents/skills/verify-<app>/SKILL.md
├── principles/                    # Structured, editable craft library (outside skills/)
│   ├── building.md
│   ├── reviewing.md
│   ├── debugging.md
│   ├── planning.md
│   └── commit-protocol.md
├── roles/                         # Thin role identities composing principles/ (outside skills/)
│   ├── builder.md
│   ├── debugger.md
│   ├── reviewer.md
│   ├── planner.md
│   └── docs-updater.md
└── scripts/
    ├── factory.py                 # Zero-dep Python 3 CLI + sqlite3 exact-SHA ledger
    ├── hook.py                    # hooks.json handler
    ├── commit-guard.py            # Commit message, identity, scope & range validator
    ├── check-commits.sh           # One-line pre-merge range check
    ├── install-hooks.sh + hooks/  # Wires core.hooksPath -> commit-msg
    └── verify.py                  # Behavioral test suite
```

## License

MIT. See [LICENSE](LICENSE).
