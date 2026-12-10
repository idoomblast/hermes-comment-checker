from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

TIMEOUT_SECONDS = 5
BLOCK_EXIT_CODE = 2
SEPARATOR = "\n\n---\n\n"

NOTE_HEADER = (
    "[comment-checker] Comments detected in this edit. For each one, decide:\n"
    "1. Pre-existing (only carried along in the edit context): leave it.\n"
    "2. BDD given/when/then: leave it.\n"
    "3. Necessary WHY (workaround, security, performance, regex, formula, public API doc): "
    "keep it and tell the user why in one line.\n"
    "4. WHAT that restates the code: remove it and make the code clearer instead."
)

_NATIVE_PACKAGE_GLOBS = (
    Path.home() / ".bun/install/global/node_modules/@code-yeongyu",
    Path.home() / ".npm-global/lib/node_modules/@code-yeongyu",
    Path("/usr/local/lib/node_modules/@code-yeongyu"),
    Path("/usr/lib/node_modules/@code-yeongyu"),
)
_COMMENT_LINE = re.compile(r"^\s*<comment line-number=")


def resolve_binary() -> str | None:
    for root in _NATIVE_PACKAGE_GLOBS:
        for candidate in sorted(root.glob("comment-checker-*/bin/comment-checker")):
            if os.access(candidate, os.X_OK):
                return str(candidate)
    return shutil.which("comment-checker")


def to_claude_payload(tool_name: str, args: dict[str, Any]) -> dict[str, Any] | None:
    path = args.get("path")
    if not isinstance(path, str) or not path:
        return None
    if tool_name == "write_file":
        content = args.get("content")
        if not isinstance(content, str):
            return None
        return {"tool_name": "Write", "tool_input": {"file_path": path, "content": content}}
    if tool_name == "patch":
        new_string = args.get("new_string")
        if not isinstance(new_string, str):
            return None
        return {
            "tool_name": "Edit",
            "tool_input": {"file_path": path, "old_string": args.get("old_string") or "", "new_string": new_string},
        }
    return None


def tool_succeeded(tool_name: str, result: Any) -> bool:
    if not isinstance(result, str):
        return False
    try:
        data, _ = json.JSONDecoder().raw_decode(result.lstrip())
    except ValueError:
        return False
    if not isinstance(data, dict) or data.get("error"):
        return False
    if tool_name == "patch":
        return data.get("success") is True and not data.get("no_change")
    return True


def dedupe_comments(xml: str) -> str:
    seen: set[str] = set()
    kept = []
    for line in xml.strip().splitlines():
        if _COMMENT_LINE.match(line):
            if line in seen:
                continue
            seen.add(line)
        kept.append(line)
    return "\n".join(kept)


def run_checker(binary: str, payload: dict[str, Any]) -> str | None:
    try:
        proc = subprocess.run(
            [binary, "--prompt", "{{comments}}"], input=json.dumps(payload), capture_output=True,
            text=True, timeout=TIMEOUT_SECONDS, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != BLOCK_EXIT_CODE:
        return None
    comments = dedupe_comments(proc.stderr or proc.stdout)
    return comments or None


def build_note(tool_name: str, args: Any, result: Any, binary: str | None) -> str | None:
    if binary is None or not isinstance(args, dict) or not tool_succeeded(tool_name, result):
        return None
    payload = to_claude_payload(tool_name, args)
    if payload is None:
        return None
    comments = run_checker(binary, payload)
    if comments is None:
        return None
    return f"{NOTE_HEADER}\n{comments}"
