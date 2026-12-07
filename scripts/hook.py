#!/usr/bin/env python3
"""Antigravity lifecycle hook handler for zanish-factory-agy.

Handles:
  - SessionStart / PreInvocation: injects factory mode context ONCE per conversation
    (no repeated trajectory bloat), and handles natural deactivation ("stop factory").
  - PostToolUse (invoke_subagent): logs spawned subagent runtime metadata into state.sqlite.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import factory as fac  # noqa: E402

DEACTIVATE_RE = re.compile(r"^(stop factory|factory off|exit factory|factory stop)$", re.IGNORECASE)


def emit(obj: dict) -> int:
    print(json.dumps(obj))
    return 0


def build_context_message(scope_dir: Path, config: dict) -> str:
    plugin_root = Path(os.environ.get("PLUGIN_ROOT") or fac.PLUGIN_ROOT).resolve()
    router_skill = plugin_root / "skills" / "factory" / "SKILL.md"
    factory_cli = plugin_root / "scripts" / "factory.py"
    vskill = fac.verification_skill_path(scope_dir)
    check_cmd = ((config.get("check") or {}).get("command") or "").strip() if isinstance(config.get("check"), dict) else ""

    lines = [
        f"Factory mode is ON for {scope_dir}.",
        f"Read the thin team router at {router_skill} to spawn typed, persistent, multiplayer AGY subagents (define_subagent / invoke_subagent / send_message). Do NOT pre-read role or principle files under {plugin_root / 'roles'} or {plugin_root / 'principles'} yourself—pass their paths to subagents.",
        "You have full flexibility on flow: answer directly, work solo, spawn 1 builder, or assemble a multiplayer team. Never force a reviewer or planner when the task does not need one.",
        f"Exact-commit honesty CLI: `python3 '{factory_cli}' check` (stamps clean HEAD SHA), `review` (optional, when you ran a reviewer), `status` (detects stale SHAs and commit-guard issues).",
    ]
    if check_cmd:
        lines.append(f"Configured repo check: {check_cmd}")
    if vskill:
        lines.append(f"Project verification skill: {vskill} (resolve skill-relative paths against {vskill.parent}).")
    else:
        lines.append(
            f"No project verification skill exists yet under {scope_dir / '.agents' / 'skills' / 'verify-*'}. "
            f"Run Task Zero with {plugin_root / 'skills' / 'create-verification' / 'SKILL.md'} when ready."
        )
    return "\n".join(lines)


def main() -> int:
    raw = sys.stdin.read().strip()
    if not raw:
        return emit({})
    try:
        payload = json.loads(raw)
    except Exception:
        return emit({})

    event = payload.get("hookEventName") or ""
    cwd_str = payload.get("cwd") or (payload.get("workspacePaths") or [""])[0]
    conv_id = (payload.get("conversationId") or "").strip()
    if not cwd_str:
        return emit({})

    scope_dir = fac.find_scope_dir(Path(cwd_str))
    if scope_dir is None:
        return emit({})

    config, err = fac.read_config(scope_dir)
    if err or not config:
        return emit({})

    if event == "PostToolUse":
        tool_call = payload.get("toolCall") or {}
        if tool_call.get("name") == "invoke_subagent" and conv_id:
            args = tool_call.get("args") or {}
            conn = fac.open_db(scope_dir)
            try:
                conn.execute(
                    "INSERT INTO dispatches (conversation_id, type_name, role, workspace, created_at) VALUES (?, ?, ?, ?, ?)",
                    (
                        conv_id,
                        str(args.get("TypeName") or ""),
                        str(args.get("Role") or ""),
                        str(args.get("Workspace") or "inherit"),
                        fac.now_iso(),
                    ),
                )
                conn.commit()
            finally:
                conn.close()
        return emit({})

    if event == "PreInvocation":
        last_input = (payload.get("lastUserInput") or "").strip()
        if config.get("mode") == "on" and DEACTIVATE_RE.match(last_input):
            config["mode"] = "off"
            fac.write_config_if_changed(scope_dir, config)
            if conv_id:
                conn = fac.open_db(scope_dir)
                try:
                    conn.execute(
                        "INSERT INTO hook_sessions (conversation_id, mode_injected, updated_at) VALUES (?, 0, ?) "
                        "ON CONFLICT(conversation_id) DO UPDATE SET mode_injected = 0, updated_at = excluded.updated_at",
                        (conv_id, fac.now_iso()),
                    )
                    conn.commit()
                finally:
                    conn.close()
            return emit(
                {
                    "injectSteps": [
                        {
                            "systemMessage": {
                                "systemMessage": f"Factory mode turned OFF for {scope_dir}. Proceed normally without factory coordination."
                            }
                        }
                    ]
                }
            )

    if event in {"SessionStart", "PreInvocation"} and config.get("mode") == "on":
        if conv_id:
            conn = fac.open_db(scope_dir)
            try:
                row = conn.execute(
                    "SELECT mode_injected FROM hook_sessions WHERE conversation_id = ?",
                    (conv_id,),
                ).fetchone()
                if row and row["mode_injected"] == 1:
                    return emit({})
                conn.execute(
                    "INSERT INTO hook_sessions (conversation_id, mode_injected, updated_at) VALUES (?, 1, ?) "
                    "ON CONFLICT(conversation_id) DO UPDATE SET mode_injected = 1, updated_at = excluded.updated_at",
                    (conv_id, fac.now_iso()),
                )
                conn.commit()
            finally:
                conn.close()

        return emit(
            {
                "injectSteps": [
                    {
                        "systemMessage": {
                            "systemMessage": build_context_message(scope_dir, config)
                        }
                    }
                ]
            }
        )

    return emit({})


if __name__ == "__main__":
    sys.exit(main())
