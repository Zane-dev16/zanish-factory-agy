#!/usr/bin/env python3
"""AGY Factory CLI: zero-dependency setup, exact-SHA check/review ledger, and status gate.

Commands:
  setup   [dir]   Create or idempotently update .agents/factory.json, git hooks, and exclude rules
  mode    on|off|status [dir]
  check   [dir]   Run configured check on clean HEAD and record exact SHA in SQLite
  review  [dir]   Optionally record a two-axis (standards + spec) cold review on an exact SHA
  status  [dir]   Report honest exact-SHA check/review/commit-range status (--strict for gating)
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import shlex
import sqlite3
import subprocess
import sys
from pathlib import Path
from typing import Any

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = PLUGIN_ROOT / "scripts"
HOOKS_DIR = SCRIPTS_DIR / "hooks"
INSTALL_HOOKS_SH = SCRIPTS_DIR / "install-hooks.sh"
CHECK_COMMITS_SH = SCRIPTS_DIR / "check-commits.sh"
COMMIT_GUARD_PY = SCRIPTS_DIR / "commit-guard.py"

CONFIG_REL = Path(".agents") / "factory.json"
STATE_REL = Path(".agents") / "factory" / "state.sqlite"
VERIFY_SKILLS_REL = Path(".agents") / "skills"

SCOPE_RE = re.compile(r"^[a-z-]+$")
SUBJECT_SCOPE_RE = re.compile(r"^[a-z]+(?:\(([a-z-]+)\))?(?:!)?: ")
COMMIT_RE = re.compile(r"^[0-9a-f]{7,40}$", re.IGNORECASE)
CODE_EXTS = {
    ".ts", ".tsx", ".js", ".jsx", ".py", ".swift", ".go", ".rs",
    ".rb", ".java", ".kt", ".c", ".cpp", ".cs", ".vue", ".svelte",
}
SCAN_SKIP = {".git", ".agents", ".pi", "node_modules", "dist", "build", "vendor", "Pods", "__pycache__", ".venv"}


def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def run_git(repo: Path, args: list[str]) -> tuple[int, str, str]:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
    )
    return proc.returncode, proc.stdout.strip(), proc.stderr.strip()


def is_git_repo(cwd: Path) -> bool:
    rc, out, _ = run_git(cwd, ["rev-parse", "--is-inside-work-tree"])
    return rc == 0 and out == "true"


def git_toplevel(cwd: Path) -> Path | None:
    rc, out, _ = run_git(cwd, ["rev-parse", "--show-toplevel"])
    return Path(out) if rc == 0 and out else None


def git_config(cwd: Path, key: str, local_only: bool = False) -> str:
    if not is_git_repo(cwd):
        return ""
    args = ["config", "--local", key] if local_only else ["config", key]
    rc, out, _ = run_git(cwd, args)
    return out if rc == 0 else ""


def resolve_commit(cwd: Path, ref: str) -> str | None:
    raw = (ref or "").strip()
    if not raw or any(c in raw for c in ("\n", "\r", "\0")):
        return None
    rc, out, _ = run_git(cwd, ["rev-parse", "--verify", "--quiet", f"{raw}^{{commit}}"])
    return out if rc == 0 and out else None


def is_tree_clean(cwd: Path) -> tuple[bool, str]:
    rc, out, _ = run_git(
        cwd,
        ["status", "--porcelain", "--untracked-files=normal", "--", ".", ":(exclude).agents"],
    )
    return (rc == 0 and out == ""), out


def find_scope_dir(start: Path, max_depth: int = 6) -> Path | None:
    cur = start.resolve()
    for _ in range(max_depth + 1):
        if (cur / CONFIG_REL).is_file():
            return cur
        if cur.parent == cur:
            break
        cur = cur.parent
    return None


def read_config(scope_dir: Path) -> tuple[dict[str, Any] | None, str | None]:
    cfg_path = scope_dir / CONFIG_REL
    if not cfg_path.exists():
        return None, None
    try:
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return None, f"unreadable factory config at {cfg_path}: {exc}"
    if not isinstance(data, dict):
        return None, f"unreadable factory config at {cfg_path}: expected a JSON object"
    return data, None


def write_config_if_changed(scope_dir: Path, config: dict[str, Any]) -> bool:
    cfg_path = scope_dir / CONFIG_REL
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    rendered = json.dumps(config, indent=2) + "\n"
    if cfg_path.exists():
        try:
            if cfg_path.read_text(encoding="utf-8") == rendered:
                return False
        except OSError:
            pass
    cfg_path.write_text(rendered, encoding="utf-8")
    return True


def open_db(scope_dir: Path) -> sqlite3.Connection:
    db_path = scope_dir / STATE_REL
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS checks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sha TEXT NOT NULL,
            command TEXT NOT NULL,
            cwd TEXT NOT NULL,
            exit_code INTEGER NOT NULL,
            ok INTEGER NOT NULL,
            clean INTEGER NOT NULL,
            summary TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS reviews (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sha TEXT NOT NULL,
            ok INTEGER NOT NULL,
            standards_ok INTEGER NOT NULL,
            standards_findings TEXT NOT NULL,
            spec_ok INTEGER NOT NULL,
            spec_findings TEXT NOT NULL,
            verify_ok INTEGER,
            verify_findings TEXT,
            reviewer_id TEXT,
            summary TEXT,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS dispatches (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            conversation_id TEXT NOT NULL,
            subagent_id TEXT,
            type_name TEXT,
            role TEXT,
            workspace TEXT,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS hook_sessions (
            conversation_id TEXT PRIMARY KEY,
            mode_injected INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL
        );
        """
    )
    cols = {row["name"] for row in conn.execute("PRAGMA table_info(dispatches)").fetchall()}
    if "subagent_id" not in cols:
        conn.execute("ALTER TABLE dispatches ADD COLUMN subagent_id TEXT")
    conn.commit()
    return conn


def verification_skill_path(scope_dir: Path) -> Path | None:
    skills_dir = scope_dir / VERIFY_SKILLS_REL
    if not skills_dir.is_dir():
        return None
    for entry in sorted(skills_dir.iterdir(), key=lambda p: p.name):
        if entry.is_dir() and entry.name.startswith("verify-"):
            candidate = entry / "SKILL.md"
            if candidate.is_file():
                return candidate
    return None


def inspect_repo(cwd: Path) -> dict[str, Any]:
    counts: dict[str, int] = {}
    files = 0
    docs = False
    tests = False
    ui = False

    def walk(directory: Path, depth: int) -> None:
        nonlocal files, docs, tests, ui
        try:
            entries = list(directory.iterdir())
        except OSError:
            return
        for entry in entries:
            name = entry.name
            if entry.is_dir():
                if name == "docs":
                    docs = True
                if re.match(r"^(tests?|__tests__)$", name, re.IGNORECASE):
                    tests = True
                if name.endswith(".xcodeproj"):
                    ui = True
                if depth < 1 and name not in SCAN_SKIP and not name.startswith("."):
                    walk(entry, depth + 1)
            elif entry.is_file():
                files += 1
                ext = entry.suffix.lower()
                if ext:
                    counts[ext] = counts.get(ext, 0) + 1
                if re.match(r"^readme(\.[a-z]+)?$", name, re.IGNORECASE):
                    docs = True
                if (
                    re.search(r"[a-z]Tests?\.swift$", name, re.IGNORECASE)
                    or re.search(r"\.(test|spec)\.[a-z]+$", name, re.IGNORECASE)
                    or re.match(r"^(playwright|cypress|jest)\.config\.[a-z]+$", name, re.IGNORECASE)
                ):
                    tests = True
                if re.search(r"\.(tsx|jsx|vue|svelte|html|css)$", name, re.IGNORECASE):
                    ui = True

    walk(cwd, 0)

    pkg_test = False
    pkg_json = cwd / "package.json"
    if pkg_json.is_file():
        try:
            raw = pkg_json.read_text(encoding="utf-8")
            if re.search(r'"react-native"\s*:', raw):
                ui = True
            parsed = json.loads(raw)
            script = (parsed.get("scripts") or {}).get("test")
            pkg_test = isinstance(script, str) and script.strip() != ""
        except Exception:
            pass

    check = None
    if (cwd / "scripts" / "prove.sh").is_file():
        check = "bash scripts/prove.sh"
    elif pkg_test:
        check = "npm test"

    languages = [
        {"ext": ext, "files": n}
        for ext, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
        if ext in CODE_EXTS
    ][:3]
    return {"files": files, "languages": languages, "docs": docs, "tests": tests, "ui": ui, "check": check}


def observed_scopes(cwd: Path, limit: int = 200) -> list[tuple[str, int]]:
    rc, out, _ = run_git(cwd, ["log", "-n", str(limit), "--format=%s"])
    if rc != 0 or not out:
        return []
    counts: dict[str, int] = {}
    for line in out.splitlines():
        m = SUBJECT_SCOPE_RE.match(line.strip())
        if m and m.group(1):
            scope = m.group(1)
            counts[scope] = counts.get(scope, 0) + 1
    return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))


def derive_repo_scope(cwd: Path) -> str:
    raw = ""
    pkg_json = cwd / "package.json"
    if pkg_json.is_file():
        try:
            name = json.loads(pkg_json.read_text(encoding="utf-8")).get("name")
            if isinstance(name, str) and name.strip():
                raw = re.sub(r"^@[^/]+/", "", name.strip())
        except Exception:
            pass
    if not raw:
        raw = cwd.resolve().name
    slug = re.sub(r"^-|-$", "", re.sub(r"-+", "-", re.sub(r"[^a-z-]+", "-", raw.lower())))
    return slug if slug and SCOPE_RE.match(slug) else "app"


def valid_scopes(raw: Any) -> list[str] | None:
    if not isinstance(raw, list) or not raw:
        return None
    if all(isinstance(s, str) and SCOPE_RE.match(s) for s in raw):
        return list(raw)
    return None


def wire_hooks(cwd: Path) -> tuple[str, str]:
    if not is_git_repo(cwd):
        return "skipped", "not a git repo"
    target = str(HOOKS_DIR)
    if git_config(cwd, "core.hooksPath", local_only=True) == target:
        return "unchanged", target
    proc = subprocess.run(["bash", str(INSTALL_HOOKS_SH), str(cwd)], capture_output=True, text=True)
    if proc.returncode != 0:
        return "skipped", f"hook install failed: {proc.stderr.strip() or proc.stdout.strip()}"
    return "installed", target


def ensure_state_excluded(cwd: Path) -> tuple[str, str]:
    top = git_toplevel(cwd)
    if top is None:
        return "skipped", "not a git repo"
    rc, out, _ = run_git(top, ["check-ignore", "-v", "--", ".agents/factory/"])
    if rc == 0 and out:
        return "present", out.splitlines()[0].split("\t")[0]
    rc, rel_exc, _ = run_git(cwd, ["rev-parse", "--git-path", "info/exclude"])
    if rc != 0 or not rel_exc:
        return "skipped", "cannot resolve .git/info/exclude"
    exc_path = Path(rel_exc) if Path(rel_exc).is_absolute() else (cwd / rel_exc)
    existing = exc_path.read_text(encoding="utf-8") if exc_path.exists() else ""
    lines = [l.strip() for l in existing.splitlines()]
    if any(l in {".agents/factory", ".agents/factory/", "/.agents/factory", "/.agents/factory/", ".agents/", ".agents"} for l in lines):
        return "present", str(exc_path)
    exc_path.parent.mkdir(parents=True, exist_ok=True)
    sep = "\n" if existing and not existing.endswith("\n") else ""
    exc_path.write_text(f"{existing}{sep}.agents/factory/\n", encoding="utf-8")
    return "added", str(exc_path)


def range_wiring_line() -> str:
    quoted = str(CHECK_COMMITS_SH).replace("'", "'\\''")
    return f"bash '{quoted}' \"$(git rev-parse --show-toplevel)\""


def wire_range_check(cwd: Path, command: str) -> tuple[str, str]:
    line = range_wiring_line()
    lines = command.splitlines()
    for idx, entry in enumerate(lines):
        if "check-commits.sh" in entry:
            if entry == line:
                return command, "unchanged"
            lines[idx] = line
            return "\n".join(lines), "replaced"
    m = re.match(r"^(?:bash|sh)\s+(?:'([^']+)'|\"([^\"]+)\"|(\S+))$", lines[0]) if lines else None
    if not m:
        return command, "left"
    script = m.group(1) or m.group(2) or m.group(3)
    resolved = (cwd / script).resolve()
    top = git_toplevel(cwd)
    if top is None or not resolved.is_file():
        return command, "left"
    try:
        resolved.relative_to(top.resolve())
    except ValueError:
        return command, "left"
    lines.append(line)
    return "\n".join(lines), "appended"


def cmd_setup(args: argparse.Namespace) -> int:
    scope_dir = Path(args.dir).resolve()
    existing, err = read_config(scope_dir)
    if err:
        print(f"FAIL: {err}", file=sys.stderr)
        return 1

    git_name = git_config(scope_dir, "user.name")
    git_email = git_config(scope_dir, "user.email")
    git_identity = {"name": git_name, "email": git_email} if (git_name and git_email) else None

    if existing is None:
        if not git_identity and is_git_repo(scope_dir) and not args.allow_missing_identity:
            print(
                'Setup refused: no git identity is configured (user.name / user.email). '
                'Run git config user.name "..." and git config user.email "...", then re-run setup '
                '(or pass --allow-missing-identity).',
                file=sys.stderr,
            )
            return 1

        facts = inspect_repo(scope_dir)
        hooks_status, hooks_detail = wire_hooks(scope_dir)
        excl_status, excl_detail = ensure_state_excluded(scope_dir)

        if args.scopes:
            parsed = [s.strip().lower() for s in re.split(r"[,\s]+", args.scopes) if s.strip()]
            scopes = valid_scopes(list(dict.fromkeys(parsed)))
            if not scopes:
                print(f"FAIL: invalid --scopes value: {args.scopes}", file=sys.stderr)
                return 1
            scope_note = f"explicit ({', '.join(scopes)})"
        else:
            obs = observed_scopes(scope_dir)
            if obs:
                scopes = [s for s, _ in obs]
                scope_note = "observed (" + ", ".join(f"{s} {n}" for s, n in obs) + ")"
            else:
                primary = derive_repo_scope(scope_dir)
                scopes = list(dict.fromkeys([primary, "docs", "chore"]))
                scope_note = f"bootstrapped ({', '.join(scopes)})"

        check_cmd = args.check.strip() if args.check else facts["check"]
        range_action = "none"
        if check_cmd:
            check_cmd, range_action = wire_range_check(scope_dir, check_cmd)

        config: dict[str, Any] = {
            "scopeDir": str(scope_dir),
            "mode": "on",
            "createdAt": now_iso(),
            "commitScopes": scopes,
        }
        if check_cmd:
            config["check"] = {"command": check_cmd}
        if git_identity:
            config["identity"] = git_identity

        write_config_if_changed(scope_dir, config)
        conn = open_db(scope_dir)
        conn.close()

        langs = ", ".join(f"{l['ext']} {l['files']}" for l in facts["languages"]) or "none detected"
        print(f"Factory created at {scope_dir}.")
        print(f"Repo facts: {facts['files']} files | Languages: {langs} | Docs: {facts['docs']} | Tests: {facts['tests']} | UI: {facts['ui']}")
        print(f"Identity: {git_identity['name']} <{git_identity['email']}>" if git_identity else "Identity: none recorded")
        print(f"Hooks: {hooks_status} ({hooks_detail})")
        print(f"Exclude: {excl_status} ({excl_detail})")
        print(f"Commit scopes: {scope_note}")
        print(f"Check: {check_cmd} (range wiring: {range_action})" if check_cmd else f"Check: none detected (range line when ready: {range_wiring_line()})")
        vskill = verification_skill_path(scope_dir)
        if vskill:
            print(f"Verification skill: {vskill}")
        else:
            print(f"Task zero needed: generate and prove {scope_dir / VERIFY_SKILLS_REL / 'verify-<app>' / 'SKILL.md'}")
        return 0

    # Update mode: idempotent repair, never overwrites user settings
    config = dict(existing)
    changed: list[str] = []
    unchanged: list[str] = []

    rec_id = config.get("identity") if isinstance(config.get("identity"), dict) else {}
    rec_complete = bool((rec_id.get("name") or "").strip() and (rec_id.get("email") or "").strip())
    if rec_complete:
        unchanged.append("identity")
    elif git_identity:
        config["identity"] = git_identity
        changed.append("identity")
    else:
        if is_git_repo(scope_dir) and git_config(scope_dir, "core.hooksPath", local_only=True) != str(HOOKS_DIR) and not args.allow_missing_identity:
            print(
                'Setup refused: no identity is recorded and git config has none. '
                'Set git config user.name/user.email and re-run (or pass --allow-missing-identity).',
                file=sys.stderr,
            )
            return 1
        unchanged.append("identity")

    hooks_status, hooks_detail = wire_hooks(scope_dir)
    (changed if hooks_status == "installed" else unchanged).append("hooks")

    excl_status, excl_detail = ensure_state_excluded(scope_dir)
    (changed if excl_status == "added" else unchanged).append("exclude")

    if valid_scopes(config.get("commitScopes")):
        unchanged.append("commitScopes")
    else:
        obs = observed_scopes(scope_dir)
        if obs:
            config["commitScopes"] = [s for s, _ in obs]
            changed.append("commitScopes")
        else:
            unchanged.append("commitScopes")

    cur_cmd = ((config.get("check") or {}).get("command") or "").strip() if isinstance(config.get("check"), dict) else ""
    if not cur_cmd:
        detected = args.check.strip() if args.check else inspect_repo(scope_dir)["check"]
        if detected:
            wired, _ = wire_range_check(scope_dir, detected)
            config["check"] = {**(config.get("check") or {}), "command": wired}
            changed.append("check")
        else:
            unchanged.append("check")
    else:
        wired, action = wire_range_check(scope_dir, cur_cmd)
        if action in {"appended", "replaced"}:
            config["check"] = {**(config.get("check") or {}), "command": wired}
            changed.append("check")
        else:
            unchanged.append("check")

    write_config_if_changed(scope_dir, config)
    conn = open_db(scope_dir)
    conn.close()

    print(f"Factory updated at {scope_dir}.")
    print(f"Changed: {', '.join(changed) if changed else 'nothing'}.")
    print(f"Unchanged: {', '.join(unchanged) if unchanged else 'nothing'}.")
    return 0


def cmd_mode(args: argparse.Namespace) -> int:
    start = Path(args.dir).resolve()
    scope_dir = find_scope_dir(start) or start
    config, err = read_config(scope_dir)
    if err:
        print(f"FAIL: {err}", file=sys.stderr)
        return 1
    if config is None:
        print("No factory found in this directory.\nRun /setup-factory to create one.")
        return 0 if args.action == "status" else 1

    conn = open_db(scope_dir)
    conn.close()

    if args.action == "status":
        mode = "on" if config.get("mode") == "on" else "off"
        print(f"Factory mode {mode} for {scope_dir}. State: {scope_dir / STATE_REL}.")
        return 0

    config["mode"] = "on" if args.action == "on" else "off"
    write_config_if_changed(scope_dir, config)
    print(f"Factory mode {config['mode']} for {scope_dir}.")
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    start = Path(args.dir).resolve()
    scope_dir = find_scope_dir(start) or start
    config, err = read_config(scope_dir)
    if err:
        print(f"Refused: {err}", file=sys.stderr)
        return 1
    if config is None:
        print(f"Refused: no .agents/factory.json found for {start}. Run setup first.", file=sys.stderr)
        return 1
    cmd = ((config.get("check") or {}).get("command") or "").strip() if isinstance(config.get("check"), dict) else ""
    if not cmd:
        print(f"No check command configured in {scope_dir / CONFIG_REL}.")
        return 0

    run_cwd = Path(args.cwd).resolve() if args.cwd else scope_dir
    if not run_cwd.is_dir():
        print(f"Refused: cwd {run_cwd} is not a directory.", file=sys.stderr)
        return 1

    sha = resolve_commit(run_cwd, "HEAD") or "no-commit"
    clean, dirty_out = is_tree_clean(run_cwd)
    dry_run = bool(getattr(args, "dry_run", False))

    if not clean and not dry_run:
        dirty_preview = ", ".join(l.strip() for l in dirty_out.splitlines()[:5])
        print(
            f"Refused: working tree is dirty in {run_cwd} (tree dirty; commit changes first or pass --dry-run to run without stamping).",
            file=sys.stderr,
        )
        if dirty_preview:
            print(f"Dirty paths: {dirty_preview}", file=sys.stderr)
        return 1

    try:
        proc = subprocess.run(
            ["bash", "-c", cmd],
            cwd=str(run_cwd),
            capture_output=True,
            text=True,
            timeout=args.timeout,
        )
        exit_code = proc.returncode
        combined = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
    except subprocess.TimeoutExpired:
        exit_code = 124
        combined = f"timed out after {args.timeout}s"

    tail_lines = [l for l in combined.splitlines() if l.strip()][-6:]
    summary = "\n".join(tail_lines)[:400]
    ok = (exit_code == 0) and clean and (sha != "no-commit")

    if dry_run:
        tree_label = "clean" if clean else "dirty"
        print(f"Dry-run check {'PASS' if exit_code == 0 else 'FAIL'} at {sha} (exit {exit_code}, tree {tree_label}, not stamped) in {run_cwd}")
        if summary:
            print(summary)
        return 0 if exit_code == 0 else 1

    conn = open_db(scope_dir)
    try:
        conn.execute(
            "INSERT INTO checks (sha, command, cwd, exit_code, ok, clean, summary, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (sha, cmd, str(run_cwd), exit_code, 1 if ok else 0, 1 if clean else 0, summary, now_iso()),
        )
        conn.commit()
    finally:
        conn.close()

    tree_label = "clean" if clean else "dirty"
    print(f"Check {'PASS' if ok else 'FAIL'} at {sha} (exit {exit_code}, tree {tree_label}) in {run_cwd}")
    if summary:
        print(summary)
    return 0 if ok else 1


def parse_bool(val: str) -> bool:
    low = val.strip().lower()
    if low in {"true", "1", "yes", "pass"}:
        return True
    if low in {"false", "0", "no", "fail"}:
        return False
    raise argparse.ArgumentTypeError(f"expected true|false, got {val!r}")


def cmd_review(args: argparse.Namespace) -> int:
    start = Path(args.dir).resolve()
    scope_dir = find_scope_dir(start) or start
    run_cwd = Path(args.cwd).resolve() if args.cwd else scope_dir

    if not COMMIT_RE.match(args.sha.strip()):
        print(f"Refused: {args.sha!r} is not a git commit hash.", file=sys.stderr)
        return 1
    canonical = resolve_commit(run_cwd, args.sha)
    if not canonical:
        print(f"Refused: commit {args.sha!r} does not exist in {run_cwd}.", file=sys.stderr)
        return 1

    std_findings = (args.standards or "").strip()
    spec_findings = (args.spec or "").strip()
    if not std_findings or not spec_findings:
        print("Refused: both --standards and --spec require non-empty findings/evidence.", file=sys.stderr)
        return 1

    head = resolve_commit(run_cwd, "HEAD")
    clean, _ = is_tree_clean(run_cwd)
    allow_dirty = bool(getattr(args, "allow_dirty", False))
    dirty_block = (not clean) and (canonical == head or args.verify_ok is True)
    if dirty_block and not allow_dirty:
        print(
            f"Refused: working tree is dirty in {run_cwd}; commit changes before recording an exact-SHA review "
            "(or pass --allow-dirty to record a non-passing draft review).",
            file=sys.stderr,
        )
        return 1

    verify_ok: int | None = None
    if args.verify_ok is not None:
        verify_ok = 1 if args.verify_ok else 0

    approved = bool(args.standards_ok and args.spec_ok and (args.verify_ok is not False) and not dirty_block)

    conn = open_db(scope_dir)
    try:
        conn.execute(
            """
            INSERT INTO reviews (
                sha, ok, standards_ok, standards_findings, spec_ok, spec_findings,
                verify_ok, verify_findings, reviewer_id, summary, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                canonical,
                1 if approved else 0,
                1 if args.standards_ok else 0,
                std_findings[:800],
                1 if args.spec_ok else 0,
                spec_findings[:800],
                verify_ok,
                (args.verify or "").strip()[:800] or None,
                (args.reviewer or "").strip() or None,
                (args.summary or "").strip()[:400] or None,
                now_iso(),
            ),
        )
        conn.commit()
    finally:
        conn.close()

    axes = f"standards={'PASS' if args.standards_ok else 'FAIL'} spec={'PASS' if args.spec_ok else 'FAIL'}"
    if args.verify_ok is not None:
        axes += f" verify={'PASS' if args.verify_ok else 'FAIL'}"
    if dirty_block:
        axes += " tree=DIRTY"
    print(f"Recorded review at {canonical}: {'PASS' if approved else 'FAIL'} ({axes})")
    return 0


def resolve_base_ref(repo: Path) -> str:
    rc, ref, _ = run_git(repo, ["symbolic-ref", "refs/remotes/origin/HEAD"])
    if rc == 0 and ref and resolve_commit(repo, ref):
        return ref
    for candidate in ("origin/main", "origin/master", "main", "master"):
        if resolve_commit(repo, candidate):
            return candidate
    return ""


def cmd_status(args: argparse.Namespace) -> int:
    start = Path(args.dir).resolve()
    scope_dir = find_scope_dir(start) or start
    run_cwd = Path(args.cwd).resolve() if args.cwd else scope_dir
    config, err = read_config(scope_dir)
    if err:
        print(f"FAIL: {err}", file=sys.stderr)
        return 1
    if config is None:
        print(f"No factory configured for {start}. Run /setup-factory.")
        return 1 if args.strict else 0

    head = resolve_commit(run_cwd, "HEAD")
    check_cmd = ((config.get("check") or {}).get("command") or "").strip() if isinstance(config.get("check"), dict) else ""

    conn = open_db(scope_dir)
    try:
        last_check = conn.execute("SELECT * FROM checks ORDER BY id DESC LIMIT 1").fetchone()
        last_review = conn.execute("SELECT * FROM reviews ORDER BY id DESC LIMIT 1").fetchone()
        dispatches = conn.execute("SELECT * FROM dispatches ORDER BY id DESC LIMIT 10").fetchall()
    finally:
        conn.close()

    strict_failures: list[str] = []

    # Check status
    if not check_cmd:
        check_state = "not-configured"
        check_detail = "no check configured"
    elif last_check is None:
        check_state = "missing"
        check_detail = f"NOT RUN for HEAD {head[:7] if head else 'none'}"
        strict_failures.append(f"configured check has not run on HEAD {head[:7] if head else 'none'}")
    elif head and last_check["sha"] != head:
        check_state = "stale"
        check_detail = f"STALE ({'PASS' if last_check['ok'] else 'FAIL'} at {last_check['sha'][:7]}, HEAD is now {head[:7]})"
        strict_failures.append(f"check is stale ({last_check['sha'][:7]} != HEAD {head[:7]})")
    elif last_check["ok"]:
        check_state = "pass"
        check_detail = f"PASS at {last_check['sha'][:7]} (clean tree)"
    else:
        check_state = "fail"
        check_detail = f"FAIL at {last_check['sha'][:7]} (exit {last_check['exit_code']}, clean={bool(last_check['clean'])})"
        strict_failures.append(f"check failed at HEAD {head[:7] if head else 'none'}")

    # Review status (optional! Never fails --strict when absent)
    if last_review is None:
        review_state = "none"
        review_detail = "none recorded (optional)"
    elif head and last_review["sha"] != head:
        review_state = "stale"
        review_detail = f"STALE ({'PASS' if last_review['ok'] else 'FAIL'} at {last_review['sha'][:7]}, HEAD is now {head[:7]})"
        if not last_review["ok"]:
            rc, _, _ = run_git(run_cwd, ["merge-base", "--is-ancestor", last_review["sha"], "HEAD"])
            if rc == 0:
                strict_failures.append(f"unresolved review FAIL at ancestor {last_review['sha'][:7]} (HEAD is {head[:7]})")
    elif last_review["ok"]:
        review_state = "pass"
        axes = "standards=PASS, spec=PASS"
        if last_review["verify_ok"] == 1:
            axes += ", verify=PASS"
        review_detail = f"PASS at {last_review['sha'][:7]} ({axes})"
    else:
        failed_axes = []
        if not last_review["standards_ok"]:
            failed_axes.append("STANDARDS")
        if not last_review["spec_ok"]:
            failed_axes.append("SPEC")
        if last_review["verify_ok"] == 0:
            failed_axes.append("VERIFY")
        review_state = "fail"
        review_detail = f"FAIL at {last_review['sha'][:7]} on {', '.join(failed_axes) or 'verdict'}"
        strict_failures.append(f"review failed on {', '.join(failed_axes) or 'verdict'}")

    # Commit-guard check
    commits_state = "skip"
    commits_detail = "not a git repo"
    if is_git_repo(run_cwd):
        hooks_proc = subprocess.run([sys.executable, str(COMMIT_GUARD_PY), "--hooks", str(run_cwd)], capture_output=True, text=True)
        if hooks_proc.returncode != 0:
            commits_state = "fail"
            commits_detail = hooks_proc.stdout.strip() or hooks_proc.stderr.strip()
            strict_failures.append(commits_detail)
        elif head:
            base = resolve_base_ref(run_cwd)
            if not base:
                commits_state = "skip"
                commits_detail = "hooks ok; no base branch resolved for range check"
            else:
                rng = subprocess.run(
                    [sys.executable, str(COMMIT_GUARD_PY), "--range", f"{base}..HEAD", str(run_cwd)],
                    capture_output=True,
                    text=True,
                )
                if rng.returncode == 0:
                    commits_state = "pass"
                    commits_detail = f"hooks ok; {rng.stdout.strip()}"
                else:
                    commits_state = "fail"
                    commits_detail = rng.stdout.strip() or rng.stderr.strip()
                    strict_failures.append(commits_detail)
        else:
            commits_state = "skip"
            commits_detail = "hooks ok; unborn HEAD"

    vskill = verification_skill_path(scope_dir)
    payload = {
        "scopeDir": str(scope_dir),
        "mode": config.get("mode", "off"),
        "head": head,
        "check": {"state": check_state, "detail": check_detail},
        "review": {"state": review_state, "detail": review_detail},
        "commits": {"state": commits_state, "detail": commits_detail},
        "verifySkill": str(vskill) if vskill else None,
        "recentDispatches": [dict(row) for row in dispatches],
        "strictOk": len(strict_failures) == 0,
        "strictFailures": strict_failures,
    }

    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        print(f"Scope:   {scope_dir} (mode={payload['mode']})")
        print(f"HEAD:    {head or 'unborn'}")
        print(f"Check:   {check_detail}")
        print(f"Review:  {review_detail}")
        print(f"Commits: {commits_detail}")
        print(f"Verify:  {vskill or 'none yet (run /setup-factory Task Zero)'}")
        if dispatches:
            print(
                f"Subagents logged ({len(dispatches)} recent): "
                + ", ".join(
                    f"{d['role'] or d['type_name'] or 'agent'}[{(d['subagent_id'] or d['conversation_id'])[:8]}]"
                    for d in dispatches[:5]
                )
            )
        if args.strict and strict_failures:
            print("STRICT FAIL: " + "; ".join(strict_failures))

    return 1 if (args.strict and strict_failures) else 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="factory.py", description="AGY Factory CLI")
    sub = p.add_subparsers(dest="cmd", required=True)

    s_setup = sub.add_parser("setup", help="Create or idempotently update factory config & hooks")
    s_setup.add_argument("dir", nargs="?", default=".")
    s_setup.add_argument("--allow-missing-identity", action="store_true")
    s_setup.add_argument("--check", default=None)
    s_setup.add_argument("--scopes", default=None)
    s_setup.set_defaults(func=cmd_setup)

    s_mode = sub.add_parser("mode", help="Toggle or inspect factory mode")
    s_mode.add_argument("action", choices=["on", "off", "status"])
    s_mode.add_argument("dir", nargs="?", default=".")
    s_mode.set_defaults(func=cmd_mode)

    s_check = sub.add_parser("check", help="Run configured check on clean HEAD and stamp SHA")
    s_check.add_argument("dir", nargs="?", default=".")
    s_check.add_argument("--cwd", default=None)
    s_check.add_argument("--timeout", type=int, default=900)
    s_check.add_argument("--dry-run", action="store_true", help="Run check without stamping SQLite or requiring a clean tree")
    s_check.set_defaults(func=cmd_check)

    s_rev = sub.add_parser("review", help="Record an optional two-axis review on an exact commit SHA")
    s_rev.add_argument("dir", nargs="?", default=".")
    s_rev.add_argument("--cwd", default=None)
    s_rev.add_argument("--sha", required=True)
    s_rev.add_argument("--standards-ok", type=parse_bool, required=True)
    s_rev.add_argument("--standards", required=True)
    s_rev.add_argument("--spec-ok", type=parse_bool, required=True)
    s_rev.add_argument("--spec", required=True)
    s_rev.add_argument("--verify-ok", type=parse_bool, default=None)
    s_rev.add_argument("--verify", default=None)
    s_rev.add_argument("--reviewer", default=None)
    s_rev.add_argument("--summary", default=None)
    s_rev.add_argument("--allow-dirty", action="store_true", help="Record a non-passing draft review on a dirty tree")
    s_rev.set_defaults(func=cmd_review)

    s_st = sub.add_parser("status", help="Inspect exact-SHA check, optional review, and commit range")
    s_st.add_argument("dir", nargs="?", default=".")
    s_st.add_argument("--cwd", default=None)
    s_st.add_argument("--strict", action="store_true")
    s_st.add_argument("--json", action="store_true")
    s_st.set_defaults(func=cmd_status)

    return p


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
