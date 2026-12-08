#!/usr/bin/env python3
"""Deterministic behavioral verification suite for zanish-factory-agy."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FACTORY_PY = ROOT / "scripts" / "factory.py"
HOOK_PY = ROOT / "scripts" / "hook.py"
GUARD_PY = ROOT / "scripts" / "commit-guard.py"
CHECK_COMMITS_SH = ROOT / "scripts" / "check-commits.sh"

passed = 0
failed = 0


def check(cond: bool, name: str, detail: str = "") -> None:
    global passed, failed
    if cond:
        passed += 1
        print(f"PASS: {name}")
    else:
        failed += 1
        print(f"FAIL: {name}" + (f" — {detail}" if detail else ""))


def run(cmd: list[str], cwd: Path | None = None, env: dict[str, str] | None = None, stdin_text: str | None = None) -> subprocess.CompletedProcess:
    merged_env = os.environ.copy()
    if env:
        merged_env.update(env)
    return subprocess.run(cmd, cwd=str(cwd) if cwd else None, env=merged_env, input=stdin_text, capture_output=True, text=True)


def init_repo(path: Path, with_identity: bool = True) -> None:
    run(["git", "init", "-b", "main"], cwd=path)
    if with_identity:
        run(["git", "config", "user.name", "Test Dev"], cwd=path)
        run(["git", "config", "user.email", "test@example.com"], cwd=path)


def test_structure() -> None:
    for rel in [
        "plugin.json",
        "hooks.json",
        "README.md",
        "skills/factory/SKILL.md",
        "skills/setup-factory/SKILL.md",
        "skills/create-verification/SKILL.md",
        "principles/building.md",
        "principles/reviewing.md",
        "principles/debugging.md",
        "principles/planning.md",
        "principles/commit-protocol.md",
        "roles/builder.md",
        "roles/debugger.md",
        "roles/reviewer.md",
        "roles/planner.md",
        "roles/docs-updater.md",
        "scripts/factory.py",
        "scripts/hook.py",
        "scripts/commit-guard.py",
        "scripts/check-commits.sh",
        "scripts/install-hooks.sh",
        "scripts/hooks/commit-msg",
    ]:
        check((ROOT / rel).is_file(), f"file exists: {rel}")

    check(os.access(ROOT / "scripts" / "hooks" / "commit-msg", os.X_OK), "commit-msg hook is executable")
    check(os.access(ROOT / "scripts" / "check-commits.sh", os.X_OK), "check-commits.sh is executable")
    check(os.access(ROOT / "scripts" / "install-hooks.sh", os.X_OK), "install-hooks.sh is executable")

    # Verify JSON validity
    plugin = json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))
    check(plugin.get("name") == "zanish-factory-agy", "plugin.json has expected name")
    hooks = json.loads((ROOT / "hooks.json").read_text(encoding="utf-8"))
    check("factory-lifecycle" in hooks, "hooks.json defines factory-lifecycle")

    # Role playbooks and principles must stay outside skills/ so they don't bloat global catalog
    skill_dirs = sorted(p.name for p in (ROOT / "skills").iterdir() if p.is_dir())
    check(skill_dirs == ["create-verification", "factory", "setup-factory"], f"skills catalog stays minimal ({skill_dirs})")
    building_txt = (ROOT / "principles" / "building.md").read_text(encoding="utf-8")
    reviewing_txt = (ROOT / "principles" / "reviewing.md").read_text(encoding="utf-8")
    check("No Comments" in building_txt and "Reuse-First" in building_txt, "building principles encode no-comments and reuse-first")
    check("Axis 1 — Standards" in reviewing_txt and "Axis 2 — Spec" in reviewing_txt and "Mysterious Name" in reviewing_txt, "reviewing principles encode two-axis review and smell baseline")


def test_setup_and_idempotency() -> None:
    with tempfile.TemporaryDirectory() as td:
        repo = Path(td) / "demo-app"
        repo.mkdir()
        init_repo(repo, with_identity=False)
        # Clear global identity via GIT_CONFIG_GLOBAL=/dev/null
        no_id_env = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null"}
        r = run([sys.executable, str(FACTORY_PY), "setup", str(repo)], env=no_id_env)
        check(r.returncode != 0 and "no git identity" in r.stderr.lower(), "setup refuses fresh git repo without identity")

        # Configure identity and add a prove script
        run(["git", "config", "user.name", "Test Dev"], cwd=repo)
        run(["git", "config", "user.email", "test@example.com"], cwd=repo)
        (repo / "scripts").mkdir()
        prove = repo / "scripts" / "prove.sh"
        prove.write_text("#!/usr/bin/env bash\necho ok\n", encoding="utf-8")
        prove.chmod(0o755)

        r1 = run([sys.executable, str(FACTORY_PY), "setup", str(repo)], env=no_id_env)
        check(r1.returncode == 0, "fresh setup succeeds with identity", r1.stderr)
        cfg_path = repo / ".agents" / "factory.json"
        check(cfg_path.is_file(), "setup wrote .agents/factory.json")
        cfg1_raw = cfg_path.read_text(encoding="utf-8")
        cfg1 = json.loads(cfg1_raw)
        check(cfg1["mode"] == "on", "fresh setup enables factory mode")
        check(cfg1["identity"] == {"name": "Test Dev", "email": "test@example.com"}, "setup records git identity")
        check("demo-app" in cfg1["commitScopes"], f"setup bootstraps repo scope ({cfg1['commitScopes']})")
        check("check-commits.sh" in cfg1["check"]["command"], "setup wires range check into scripts/prove.sh")

        # Re-run setup: must be idempotent and leave factory.json byte-identical
        r2 = run([sys.executable, str(FACTORY_PY), "setup", str(repo)], env=no_id_env)
        check(r2.returncode == 0 and "Changed: nothing." in r2.stdout, "update setup reports Changed: nothing.", r2.stdout)
        check(cfg_path.read_text(encoding="utf-8") == cfg1_raw, "idempotent update leaves factory.json byte-identical")

        # .agents/factory/ must be excluded via .git/info/exclude
        ig = run(["git", "check-ignore", ".agents/factory/state.sqlite"], cwd=repo)
        check(ig.returncode == 0, ".agents/factory/ is git-excluded")


def test_commit_guard_and_exact_sha_ledger() -> None:
    with tempfile.TemporaryDirectory() as td:
        repo = Path(td) / "app"
        repo.mkdir()
        init_repo(repo)
        (repo / "check.sh").write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
        (repo / "check.sh").chmod(0o755)

        env = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null"}
        r = run([sys.executable, str(FACTORY_PY), "setup", str(repo), "--check", "bash check.sh", "--scopes", "app,docs"], env=env)
        check(r.returncode == 0, "setup with explicit check & scopes succeeds", r.stderr)

        # Bad commit message must be rejected by commit-msg hook
        (repo / "README.md").write_text("# demo\n", encoding="utf-8")
        run(["git", "add", "README.md", "check.sh"], cwd=repo)
        bad = run(["git", "commit", "-m", "wip bad commit"], cwd=repo, env=env)
        check(bad.returncode != 0 and "FAIL:" in (bad.stdout + bad.stderr), "commit-msg hook rejects WIP commit")

        # Bad scope must be rejected
        bad_scope = run(["git", "commit", "-m", "feat(other): wrong scope"], cwd=repo, env=env)
        check(bad_scope.returncode != 0 and 'scope "other"' in (bad_scope.stdout + bad_scope.stderr), "commit-msg hook rejects undeclared scope")

        # Valid commit succeeds
        good = run(["git", "commit", "-m", "feat(app): initial commit"], cwd=repo, env=env)
        check(good.returncode == 0, "commit-msg hook accepts valid conventional commit", good.stderr)
        sha1 = run(["git", "rev-parse", "HEAD"], cwd=repo).stdout.strip()

        # Before running check, status --strict fails
        st0 = run([sys.executable, str(FACTORY_PY), "status", str(repo), "--strict"], env=env)
        check(st0.returncode != 0 and "NOT RUN" in st0.stdout, "status --strict fails before check runs", st0.stdout)

        # Dirty tracked tree fails fast without running check command or writing checks row
        (repo / "check.sh").write_text("#!/usr/bin/env bash\necho ran >> ran.log\nexit 0\n", encoding="utf-8")
        (repo / "check.sh").chmod(0o755)
        run(["git", "add", "check.sh"], cwd=repo)
        run(["git", "commit", "-m", "chore(app): log check invocations"], cwd=repo, env=env)
        sha1 = run(["git", "rev-parse", "HEAD"], cwd=repo).stdout.strip()

        (repo / "README.md").write_text("# dirty\n", encoding="utf-8")
        chk_dirty = run([sys.executable, str(FACTORY_PY), "check", str(repo)], env=env)
        check(chk_dirty.returncode != 0 and "tree dirty" in (chk_dirty.stdout + chk_dirty.stderr), "check fails fast on dirty tracked tree", chk_dirty.stdout + chk_dirty.stderr)
        check(not (repo / "ran.log").exists(), "dirty-tree check does not wastefully execute check command")

        # --dry-run runs check on dirty tree without stamping
        chk_dry = run([sys.executable, str(FACTORY_PY), "check", str(repo), "--dry-run"], env=env)
        check(chk_dry.returncode == 0 and "not stamped" in chk_dry.stdout and (repo / "ran.log").exists(), "check --dry-run runs without stamping SQLite", chk_dry.stdout + chk_dry.stderr)
        (repo / "ran.log").unlink()

        # review refuses dirty working tree on HEAD by default (does not record a review)
        rev_dirty = run(
            [
                sys.executable, str(FACTORY_PY), "review", str(repo),
                "--sha", sha1,
                "--standards-ok", "true", "--standards", "ok",
                "--spec-ok", "true", "--spec", "ok",
            ],
            env=env,
        )
        check(rev_dirty.returncode != 0 and "dirty" in rev_dirty.stderr.lower(), "review refuses dirty working tree by default", rev_dirty.stderr)

        # Untracked source file also marks tree dirty (while .agents/ stays ignored)
        run(["git", "checkout", "--", "README.md"], cwd=repo)
        (repo / "new_untracked.py").write_text("x = 1\n", encoding="utf-8")
        chk_untracked = run([sys.executable, str(FACTORY_PY), "check", str(repo)], env=env)
        check(chk_untracked.returncode != 0 and "tree dirty" in (chk_untracked.stdout + chk_untracked.stderr), "untracked source file marks tree dirty", chk_untracked.stdout + chk_untracked.stderr)
        (repo / "new_untracked.py").unlink()

        # Clean tree passes check (restore pure exit-0 check.sh so ran.log doesn't dirty tree)
        (repo / "check.sh").write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
        (repo / "check.sh").chmod(0o755)
        run(["git", "add", "check.sh"], cwd=repo)
        run(["git", "commit", "-m", "chore(app): restore clean check script"], cwd=repo, env=env)
        sha1 = run(["git", "rev-parse", "HEAD"], cwd=repo).stdout.strip()
        chk_ok = run([sys.executable, str(FACTORY_PY), "check", str(repo)], env=env)
        check(chk_ok.returncode == 0 and f"PASS at {sha1}" in chk_ok.stdout, "check passes on clean tree at exact SHA", chk_ok.stdout)

        # CRITICAL FLEXIBILITY RULE: status --strict PASSES with NO review recorded!
        st1 = run([sys.executable, str(FACTORY_PY), "status", str(repo), "--strict"], env=env)
        check(st1.returncode == 0 and "none recorded (optional)" in st1.stdout, "status --strict passes without requiring a reviewer", st1.stdout)

        # --allow-dirty records a non-passing draft verdict (never stamps PASS on dirty tree)
        (repo / "README.md").write_text("# draft dirty\n", encoding="utf-8")
        rev_draft = run(
            [
                sys.executable, str(FACTORY_PY), "review", str(repo),
                "--sha", sha1,
                "--standards-ok", "true", "--standards", "ok",
                "--spec-ok", "true", "--spec", "ok",
                "--allow-dirty",
            ],
            env=env,
        )
        check(rev_draft.returncode == 0 and "FAIL" in rev_draft.stdout and "tree=DIRTY" in rev_draft.stdout, "review --allow-dirty records non-passing draft verdict", rev_draft.stdout)
        run(["git", "checkout", "--", "README.md"], cwd=repo)

        # Record a passing two-axis review on sha1
        rev_missing = run(
            [sys.executable, str(FACTORY_PY), "review", str(repo), "--sha", sha1, "--standards-ok", "true", "--standards", "", "--spec-ok", "true", "--spec", "ok"],
            env=env,
        )
        check(rev_missing.returncode != 0, "review refuses empty axis findings")

        rev_ok = run(
            [
                sys.executable, str(FACTORY_PY), "review", str(repo),
                "--sha", sha1,
                "--standards-ok", "true", "--standards", "clean: README.md:1",
                "--spec-ok", "true", "--spec", "initial setup complete",
                "--verify-ok", "true", "--verify", "ran check.sh exit 0",
            ],
            env=env,
        )
        check(rev_ok.returncode == 0 and "PASS" in rev_ok.stdout, "two-axis review records PASS on exact SHA", rev_ok.stdout)
        st2 = run([sys.executable, str(FACTORY_PY), "status", str(repo), "--strict"], env=env)
        check(st2.returncode == 0 and f"PASS at {sha1[:7]}" in st2.stdout and "verify=PASS" in st2.stdout, "status --strict passes with matching check + verified review (verify=PASS)", st2.stdout)

        # New commit invalidates BOTH check and review (anti-staleness!)
        (repo / "README.md").write_text("# v2\n", encoding="utf-8")
        run(["git", "add", "README.md"], cwd=repo)
        run(["git", "commit", "-m", "docs(docs): update readme"], cwd=repo, env=env)
        sha2 = run(["git", "rev-parse", "HEAD"], cwd=repo).stdout.strip()

        st3 = run([sys.executable, str(FACTORY_PY), "status", str(repo), "--strict"], env=env)
        check(st3.returncode != 0 and "STALE" in st3.stdout and sha2[:7] in st3.stdout, "new commit marks earlier check and review STALE", st3.stdout)

        # Older PASS review does NOT lock out new commit once check passes on HEAD
        run([sys.executable, str(FACTORY_PY), "check", str(repo)], env=env)
        st_older_pass = run([sys.executable, str(FACTORY_PY), "status", str(repo), "--strict"], env=env)
        check(st_older_pass.returncode == 0 and "STALE (PASS" in st_older_pass.stdout, "older PASS review does not fail status --strict", st_older_pass.stdout)

        # Failing review axis fails status --strict when on HEAD (sha2)
        rev_fail = run(
            [
                sys.executable, str(FACTORY_PY), "review", str(repo),
                "--sha", sha2,
                "--standards-ok", "false", "--standards", "README.md:1 missing details",
                "--spec-ok", "true", "--spec", "matches request",
            ],
            env=env,
        )
        check(rev_fail.returncode == 0 and "FAIL" in rev_fail.stdout, "partial-axis failure stores FAIL verdict")
        st4 = run([sys.executable, str(FACTORY_PY), "status", str(repo), "--strict"], env=env)
        check(st4.returncode != 0 and "FAIL" in st4.stdout and "STANDARDS" in st4.stdout, "status --strict flags failing review axis", st4.stdout)

        # Older FAIL review still fails status --strict when failed SHA is an ancestor of HEAD
        (repo / "README.md").write_text("# v3\n", encoding="utf-8")
        run(["git", "add", "README.md"], cwd=repo)
        run(["git", "commit", "-m", "docs(docs): v3 on top of failed sha2"], cwd=repo, env=env)
        run([sys.executable, str(FACTORY_PY), "check", str(repo)], env=env)
        st_anc_fail = run([sys.executable, str(FACTORY_PY), "status", str(repo), "--strict"], env=env)
        check(st_anc_fail.returncode != 0 and "unresolved review FAIL at ancestor" in st_anc_fail.stdout, "older FAIL review on ancestor fails status --strict", st_anc_fail.stdout)

        # Older FAIL review on an abandoned branch (not ancestor of HEAD) does NOT fail status --strict
        run(["git", "checkout", "-b", "clean-branch", sha1], cwd=repo)
        (repo / "README.md").write_text("# v4 clean\n", encoding="utf-8")
        run(["git", "add", "README.md"], cwd=repo)
        run(["git", "commit", "-m", "docs(docs): clean branch from sha1"], cwd=repo, env=env)
        run([sys.executable, str(FACTORY_PY), "check", str(repo)], env=env)
        st_abandoned = run([sys.executable, str(FACTORY_PY), "status", str(repo), "--strict"], env=env)
        check(st_abandoned.returncode == 0 and "STALE (FAIL" in st_abandoned.stdout, "older FAIL review on abandoned branch does not fail status --strict", st_abandoned.stdout)


def test_hooks() -> None:
    with tempfile.TemporaryDirectory() as td:
        repo = Path(td) / "hooked"
        repo.mkdir()
        init_repo(repo)
        env = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null", "PLUGIN_ROOT": str(ROOT)}
        run([sys.executable, str(FACTORY_PY), "setup", str(repo)], env=env)

        # SessionStart is silent (returns {}) to avoid subagent startup race
        p0 = json.dumps({"hookEventName": "SessionStart", "cwd": str(repo), "conversationId": "conv-1"})
        h0 = run([sys.executable, str(HOOK_PY)], env=env, stdin_text=p0)
        check(json.loads(h0.stdout) == {}, "SessionStart is silent and does not inject")

        # First PreInvocation injects once
        p1 = json.dumps({"hookEventName": "PreInvocation", "cwd": str(repo), "conversationId": "conv-1", "lastUserInput": "build feature x"})
        h1 = run([sys.executable, str(HOOK_PY)], env=env, stdin_text=p1)
        out1 = json.loads(h1.stdout)
        check("injectSteps" in out1 and "Factory mode is ON" in out1["injectSteps"][0]["systemMessage"]["systemMessage"], "first PreInvocation injects factory context")

        # Subsequent PreInvocation in same conversation does NOT duplicate injection
        p2 = json.dumps({"hookEventName": "PreInvocation", "cwd": str(repo), "conversationId": "conv-1", "lastUserInput": "continue"})
        h2 = run([sys.executable, str(HOOK_PY)], env=env, stdin_text=p2)
        check(json.loads(h2.stdout) == {}, "second PreInvocation does not duplicate systemMessage in same conversation")

        # PostToolUse on invoke_subagent extracts spawned subagent_id from transcript and suppresses its SessionStart
        parent_tx = repo / ".agents" / "factory" / "parent-tx.jsonl"
        parent_tx.write_text(
            json.dumps({
                "step_index": 12,
                "type": "GENERIC",
                "content": 'Created the following subagent:\n{\n  "conversationId": "sub-auth-9999"\n}',
            }) + "\n",
            encoding="utf-8",
        )
        p3 = json.dumps({
            "hookEventName": "PostToolUse",
            "cwd": str(repo),
            "conversationId": "conv-1",
            "stepIdx": 12,
            "transcriptPath": str(parent_tx),
            "toolCall": {"name": "invoke_subagent", "args": {"TypeName": "builder", "Role": "Auth Builder", "Workspace": "share"}},
        })
        h3 = run([sys.executable, str(HOOK_PY)], env=env, stdin_text=p3)
        check(json.loads(h3.stdout) == {}, "PostToolUse returns empty JSON")
        st_txt = run([sys.executable, str(FACTORY_PY), "status", str(repo)], env=env).stdout
        st = json.loads(run([sys.executable, str(FACTORY_PY), "status", str(repo), "--json"], env=env).stdout)
        check(
            len(st["recentDispatches"]) == 1
            and st["recentDispatches"][0]["role"] == "Auth Builder"
            and st["recentDispatches"][0]["subagent_id"] == "sub-auth-9999",
            "PostToolUse recorded spawned subagent_id in SQLite",
            str(st["recentDispatches"]),
        )
        check("Auth Builder[sub-auth]" in st_txt, "status displays spawned subagent ID instead of parent ID", st_txt)

        # Spawned subagent's PreInvocation must NOT receive coordinator-only injection
        p_sub = json.dumps({"hookEventName": "PreInvocation", "cwd": str(repo), "conversationId": "sub-auth-9999", "lastUserInput": ""})
        h_sub = run([sys.executable, str(HOOK_PY)], env=env, stdin_text=p_sub)
        check(json.loads(h_sub.stdout) == {}, "spawned subagent PreInvocation suppresses coordinator injection", h_sub.stdout)

        # Defense-in-depth: even without prior PostToolUse, subagent transcript suppresses SessionStart/PreInvocation
        sub_tx = repo / ".agents" / "factory" / "sub-tx.jsonl"
        sub_tx.write_text(
            json.dumps({
                "step_index": 0,
                "type": "SYSTEM_MESSAGE",
                "content": "<SYSTEM_MESSAGE>\n[Message] timestamp=2026-12-07T00:00:00Z sender=conv-1 content=Do work\n</SYSTEM_MESSAGE>",
            }) + "\n",
            encoding="utf-8",
        )
        p_sub2 = json.dumps({
            "hookEventName": "PreInvocation",
            "cwd": str(repo),
            "conversationId": "sub-unseen-2222",
            "lastUserInput": "",
            "transcriptPath": str(sub_tx),
        })
        h_sub2 = run([sys.executable, str(HOOK_PY)], env=env, stdin_text=p_sub2)
        check(json.loads(h_sub2.stdout) == {}, "transcript fallback suppresses coordinator injection for subagents", h_sub2.stdout)

        # "stop factory" turns mode off cleanly, and "start factory" turns it back on
        p4 = json.dumps({"hookEventName": "PreInvocation", "cwd": str(repo), "conversationId": "conv-1", "lastUserInput": "stop factory"})
        h4 = run([sys.executable, str(HOOK_PY)], env=env, stdin_text=p4)
        out4 = json.loads(h4.stdout)
        check("OFF" in out4["injectSteps"][0]["systemMessage"]["systemMessage"], "stop factory injects OFF notice")
        cfg = json.loads((repo / ".agents" / "factory.json").read_text(encoding="utf-8"))
        check(cfg["mode"] == "off", "stop factory persists mode=off in .agents/factory.json")

        p5 = json.dumps({"hookEventName": "PreInvocation", "cwd": str(repo), "conversationId": "conv-1", "lastUserInput": "start factory"})
        h5 = run([sys.executable, str(HOOK_PY)], env=env, stdin_text=p5)
        out5 = json.loads(h5.stdout)
        check("Factory mode is ON" in out5["injectSteps"][0]["systemMessage"]["systemMessage"], "start factory re-enables and injects ON notice")
        cfg2 = json.loads((repo / ".agents" / "factory.json").read_text(encoding="utf-8"))
        check(cfg2["mode"] == "on", "start factory persists mode=on in .agents/factory.json")


def main() -> int:
    test_structure()
    test_setup_and_idempotency()
    test_commit_guard_and_exact_sha_ledger()
    test_hooks()
    print("---")
    print(f"{passed} passed, {failed} failed")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
