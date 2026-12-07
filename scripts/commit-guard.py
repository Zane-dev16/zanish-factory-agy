#!/usr/bin/env python3
"""AGY Factory commit guard: one validator behind the commit-msg hook and pre-merge gate.

  --message-file <path>   hook mode: validate staged message against recorded identity & scopes
  --range <base..head>    gate mode: validate every commit in range (identity + subject)
  --hooks [repo]          wiring mode: fail unless core.hooksPath carries tracked commit-msg hook
  --example               print a valid example line
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PKG = HERE.parent
TRACKED_HOOKS = HERE / "hooks"

EXAMPLE_SUMMARY = "enforce the commit protocol"
TYPES = {"feat", "fix", "docs", "style", "refactor", "perf", "test", "build", "ci", "chore", "revert"}
DEFAULT_SCOPES = ["factory", "docs", "agents", "skills"]
SCOPE_GRAMMAR = re.compile(r"^[a-z-]+$")
SUBJECT_RE = re.compile(r"^([a-z]+)(?:\(([a-z-]+)\))?(!)?: (.*)$")
EXAMPLE = f"feat(factory): {EXAMPLE_SUMMARY}"
CONFIG_REL = Path(".agents") / "factory.json"
WALK_DEPTH = 6

IDENTITY_REPAIR = 'add {"identity":{"name":"...","email":"..."}} to .agents/factory.json, or run /setup-factory'
SCOPES_REPAIR = 'fix or remove "commitScopes" in .agents/factory.json (non-empty array of [a-z-]+ strings), or run /setup-factory'


def git(repo: str | Path, args: list[str]) -> str:
    proc = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or proc.stdout.strip() or f"git exited {proc.returncode}")
    return proc.stdout.strip()


def config_value(repo: str | Path, key: str) -> str:
    try:
        return git(repo, ["config", key])
    except Exception:
        return ""


def example_line(scopes: list[str]) -> str:
    chosen = "factory" if "factory" in scopes else scopes[0]
    return f"feat({chosen}): {EXAMPLE_SUMMARY}"


def reject(reason: str, scopes: list[str] | None = None) -> None:
    print(f"FAIL: {reason}")
    if scopes:
        print(f"Valid example: {example_line(scopes)}")
    sys.exit(1)


def walk_config(repo: str | Path) -> tuple[Path | None, dict | None, str | None]:
    cur = Path(repo).resolve()
    for _ in range(WALK_DEPTH + 1):
        candidate = cur / CONFIG_REL
        if candidate.exists():
            try:
                data = json.loads(candidate.read_text(encoding="utf-8"))
            except Exception as exc:
                return candidate, None, f"unreadable factory config at {candidate}: {exc}; {IDENTITY_REPAIR}"
            if not isinstance(data, dict):
                return candidate, None, f"unreadable factory config at {candidate}: expected a JSON object; {IDENTITY_REPAIR}"
            return candidate, data, None
        if cur.parent == cur:
            break
        cur = cur.parent
    return None, None, None


def resolve_scopes(repo: str | Path) -> tuple[list[str], str]:
    cfg_path, config, err = walk_config(repo)
    if err:
        reject(err)
    if config is None or "commitScopes" not in config or config["commitScopes"] is None:
        return list(DEFAULT_SCOPES), "the default set"
    raw = config["commitScopes"]
    if isinstance(raw, list) and raw and all(isinstance(s, str) and SCOPE_GRAMMAR.match(s) for s in raw):
        return list(raw), f"the workspace set declared in {cfg_path}"
    reject(f"invalid commitScopes in {cfg_path}; {SCOPES_REPAIR}")
    raise AssertionError("unreachable")


def recorded_identity(repo: str | Path) -> tuple[dict[str, str], Path]:
    cfg_path, config, err = walk_config(repo)
    if err:
        reject(err)
    if config is None or cfg_path is None:
        reject(f"no factory identity in {Path(repo).resolve() / CONFIG_REL}; {IDENTITY_REPAIR}")
    ident = config.get("identity") if isinstance(config.get("identity"), dict) else {}
    name = (ident.get("name") or "").strip() if isinstance(ident.get("name"), str) else ""
    email = (ident.get("email") or "").strip() if isinstance(ident.get("email"), str) else ""
    if not name or not email:
        reject(f"no factory identity in {cfg_path}; {IDENTITY_REPAIR}")
    return {"name": name, "email": email}, cfg_path


def checked_identity(repo: str | Path, scopes: list[str] | None = None) -> dict[str, str]:
    ident, cfg_path = recorded_identity(repo)
    name = config_value(repo, "user.name")
    email = config_value(repo, "user.email")
    if not name or not email:
        reject(f"git config user.name and user.email must both be set in {repo}", scopes)
    if name != ident["name"] or email != ident["email"]:
        reject(
            f"git config identity {name} <{email}> is not the recorded factory identity "
            f"{ident['name']} <{ident['email']}> from {cfg_path}",
            scopes,
        )
    return ident


def env_override_reason(identity: dict[str, str]) -> str | None:
    pairs = [
        ("GIT_AUTHOR_NAME", identity["name"]),
        ("GIT_COMMITTER_NAME", identity["name"]),
        ("GIT_AUTHOR_EMAIL", identity["email"]),
        ("GIT_COMMITTER_EMAIL", identity["email"]),
    ]
    overrides = [k for k, v in pairs if os.environ.get(k) and os.environ.get(k) != v]
    if not overrides:
        return None
    return (
        f"identity env vars override git config ({', '.join(overrides)}); "
        "identity must come from git config, never env overrides"
    )


def validate_subject(line: str, scopes: list[str], scope_label: str) -> tuple[bool, str]:
    subject = line.strip()
    if not subject:
        return False, "empty commit subject"
    if re.match(r"^Merge ", subject, re.IGNORECASE):
        return True, ""
    if re.match(r'^Revert "', subject, re.IGNORECASE):
        return True, ""
    if re.match(r"^(wip|fixup|squash)[!:]?", subject, re.IGNORECASE):
        return False, f'"{subject[:60]}" carries a WIP/fixup/squash marker'
    if len(subject) > 72:
        return False, f"subject is {len(subject)} chars, over the 72-char limit"
    m = SUBJECT_RE.match(subject)
    if not m:
        return False, f'"{subject[:60]}" is not conventional: type(scope): summary'
    ctype, scope, _, summary = m.groups()
    if ctype not in TYPES:
        return False, f'type "{ctype}" is outside the standard set: {", ".join(sorted(TYPES))}'
    if not scope:
        return False, "scope is required"
    if scope not in scopes:
        hint = " (set commitScopes in .agents/factory.json to define project scopes)" if scope_label == "the default set" else ""
        return False, f'scope "{scope}" is outside {scope_label}: {", ".join(scopes)}{hint}'
    if not summary:
        return False, "summary is missing"
    if summary.endswith("."):
        return False, "summary has a trailing period"
    if summary[0] != summary[0].lower():
        return False, f'summary must start lowercase: "{summary[:60]}"'
    return True, ""


def check_message_file(file_path: str) -> None:
    try:
        text = Path(file_path).read_text(encoding="utf-8")
    except Exception as exc:
        reject(f"cannot read message file {file_path}: {exc}", list(DEFAULT_SCOPES))
    try:
        repo = git(".", ["rev-parse", "--show-toplevel"])
    except Exception:
        reject("not inside a git repository", list(DEFAULT_SCOPES))
    scopes, label = resolve_scopes(repo)
    ident = checked_identity(repo, scopes)
    env_reason = env_override_reason(ident)
    if env_reason:
        reject(env_reason, scopes)
    first_line = text.splitlines()[0] if text.splitlines() else ""
    ok, reason = validate_subject(first_line, scopes, label)
    if not ok:
        reject(reason, scopes)
    print("OK: commit message valid")
    sys.exit(0)


def check_range(rev_range: str, repo: str | Path) -> None:
    scopes, label = resolve_scopes(repo)
    ident = checked_identity(repo, scopes)
    try:
        raw = git(repo, ["rev-list", "--reverse", rev_range])
    except Exception as exc:
        reject(f"cannot resolve range {rev_range}: {exc}", scopes)
    shas = [s for s in raw.splitlines() if s.strip()]
    if not shas:
        print("range clean: no commits in range")
        sys.exit(0)
    for sha in shas:
        parents = git(repo, ["rev-list", "--parents", "-n", "1", sha]).split()
        is_merge = len(parents) > 2
        fields = git(repo, ["log", "-1", "--format=%an%x1f%ae%x1f%cn%x1f%ce%x1f%s", sha]).split("\x1f")
        an, ae, cn, ce, subject = fields
        if an != ident["name"] or ae != ident["email"]:
            reject(f"{sha} author {an} <{ae}> is not the recorded factory identity {ident['name']} <{ident['email']}>", scopes)
        if cn != ident["name"] or ce != ident["email"]:
            reject(f"{sha} committer {cn} <{ce}> is not the recorded factory identity {ident['name']} <{ident['email']}>", scopes)
        if is_merge:
            continue
        ok, reason = validate_subject(subject, scopes, label)
        if not ok:
            reject(f"{sha}: {reason}", scopes)
    print(f"range clean: {len(shas)} commit(s) checked")
    sys.exit(0)


def check_hooks(repo: str | Path) -> None:
    hooks_path = config_value(repo, "core.hooksPath")
    if not hooks_path:
        reject(f"core.hooksPath is not set in {repo}; run scripts/install-hooks.sh")
    resolved = Path(hooks_path).resolve() if Path(hooks_path).is_absolute() else (Path(repo) / hooks_path).resolve()
    tracked_hook = TRACKED_HOOKS / "commit-msg"
    if not tracked_hook.exists():
        reject(f"tracked hook missing: {tracked_hook}")
    tracked = tracked_hook.read_text(encoding="utf-8")
    hook = resolved / "commit-msg"
    if not hook.exists():
        reject(f"core.hooksPath {hooks_path} has no commit-msg hook (expected {tracked_hook}); run scripts/install-hooks.sh")
    if not os.access(hook, os.X_OK):
        reject(f"the installed commit-msg hook is not executable: {hook}")
    if hook.read_text(encoding="utf-8") != tracked:
        reject(f"core.hooksPath {hooks_path} does not carry this checkout's tracked commit-msg hook ({tracked_hook}); run scripts/install-hooks.sh")
    if "commit-guard.py" not in tracked:
        reject(f"tracked hook does not run the guard: {tracked_hook}")
    print(f"hooks wired: {repo} -> {resolved}")
    sys.exit(0)


def main() -> None:
    args = sys.argv[1:]
    if args and args[0] == "--example":
        print(EXAMPLE)
        sys.exit(0)
    if len(args) >= 2 and args[0] == "--message-file":
        check_message_file(args[1])
    if len(args) >= 2 and args[0] == "--range":
        check_range(args[1], args[2] if len(args) >= 3 else PKG)
    if args and args[0] == "--hooks":
        check_hooks(args[1] if len(args) >= 2 else PKG)
    print("usage: commit-guard.py --message-file <path> | --range <base..head> [repo] | --hooks [repo] | --example", file=sys.stderr)
    sys.exit(2)


if __name__ == "__main__":
    main()
