#!/usr/bin/env python3
"""PreToolUse hook: push to the phone before a tool call that needs approval.

A call "needs approval" when it matches a rule of ``permissions.ask`` in the user
settings, the project settings or the local project settings. The push goes through
``ntfy-notify.sh`` (same topic as the end-of-session push) and is titled with the
session name. Only the matched rule goes out, never the command: it may hold secrets
and the public ntfy topic is not a private channel.

The hook prints nothing and always exits 0, so it never changes the permission flow.
"""
from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

logger = logging.getLogger(__name__)

SCRIPT_DIR = Path(__file__).resolve().parent
SEPARATORS = ";&|\n()`"
# Leading `VAR=value` words and a few wrappers do not change which program asks for approval.
PREFIX = re.compile(r"""^(?:(?:sudo|time|nohup|command|exec|env)\s+|[A-Za-z_]\w*=(?:"[^"]*"|'[^']*'|\S*)\s+)+""")
FILE_TOOLS = ("Read", "Edit", "Write", "MultiEdit", "NotebookEdit")
RULE = re.compile(r"(?P<tool>[^()]+?)(?:\((?P<spec>.*)\))?", re.S)


def split_commands(command: str) -> list[str]:
    """Split a shell line into its simple commands, leaving quoted text alone.

    Args:
        command: The raw ``Bash`` command.

    Returns:
        One whitespace-normalized string per simple command, without env prefixes.
        An unterminated quote is read to the end of the line, so it still matches.
    """
    segments: list[str] = []
    buf: list[str] = []
    quote = ""
    escaped = False
    for ch in command:
        if escaped:
            escaped = False
        elif ch == "\\" and quote != "'":
            escaped = True
        elif quote:
            quote = "" if ch == quote else quote
        elif ch in "'\"":
            quote = ch
        elif ch in SEPARATORS:
            segments.append("".join(buf))
            buf = []
            continue
        buf.append(ch)
    segments.append("".join(buf))
    return [s for s in (PREFIX.sub("", " ".join(x.split())) for x in segments) if s]


def _glob(spec: str) -> str:
    """Turn a permission pattern into a regex source where ``*`` matches anything."""
    return ".*".join(re.escape(part) for part in spec.split("*"))


def _bash_matches(spec: str, segment: str) -> bool:
    """Match one simple command against a ``Bash(...)`` specifier (glob or legacy ``prefix:*``)."""
    pattern = _glob(spec[:-2]) + r"(?:\s.*)?" if spec.endswith(":*") else _glob(spec)
    return re.fullmatch(pattern, segment, re.S) is not None


def _path_pattern(spec: str, cwd: str) -> str:
    """Regex source for a path rule: ``//x`` absolute, ``~/x`` home, ``/x`` and ``./x`` under the cwd."""
    if spec.startswith("//"):
        spec = spec[1:]
    elif spec.startswith("~/"):
        spec = str(Path.home()) + spec[1:]
    else:
        spec = os.path.join(cwd, spec.lstrip("/") if spec.startswith("/") else spec)
    spec = os.path.normpath(spec)
    return "".join({"**": ".*", "*": "[^/]*"}.get(tok, re.escape(tok)) for tok in re.split(r"(\*\*|\*)", spec))


def _arg_matches(tool: str, spec: str, tool_input: dict[str, Any], cwd: str) -> bool:
    """Match the specifier of a non-Bash rule: a path glob for file tools, ``domain:`` for WebFetch."""
    if tool in FILE_TOOLS:
        raw = tool_input.get("file_path") or tool_input.get("notebook_path") or tool_input.get("path")
        return isinstance(raw, str) and re.fullmatch(_path_pattern(spec, cwd), os.path.normpath(os.path.join(cwd, raw))) is not None
    if tool == "WebFetch" and spec.startswith("domain:"):
        url = tool_input.get("url")
        host = (urlparse(url).hostname or "") if isinstance(url, str) else ""
        return re.fullmatch(_glob(spec[len("domain:"):].lower()), host.lower()) is not None
    return False


def matching_rule(rules: list[str], tool: str, tool_input: dict[str, Any], cwd: str = "") -> str | None:
    """Return the first ask rule that this tool call matches, or ``None``.

    Args:
        rules: Entries of ``permissions.ask``.
        tool: The ``tool_name`` of the call.
        tool_input: The ``tool_input`` of the call (free-form JSON from the harness).
        cwd: Working directory that relative path rules and inputs resolve against.

    Returns:
        The matching rule text, or ``None`` when the call needs no approval.
    """
    command = tool_input.get("command")
    for rule in rules:
        m = RULE.fullmatch(rule)
        if not m:
            continue
        name, spec = m.group("tool"), m.group("spec")
        if tool == "Bash" and name == "Bash":
            if spec is None or (isinstance(command, str) and any(_bash_matches(spec, s) for s in split_commands(command))):
                return rule
        elif spec is None and (re.fullmatch(_glob(name), tool) or (name.startswith("mcp__") and tool.startswith(name + "__"))):
            return rule
        # ponytail: only file tools (path globs) and WebFetch(domain:) take a specifier; Grep, Glob and others never match one.
        elif spec is not None and name == tool and _arg_matches(tool, spec, tool_input, cwd):
            return rule
    return None


def load_ask_rules(paths: list[Path]) -> list[str]:
    """Collect ``permissions.ask`` from every readable settings file, without duplicates."""
    rules: list[str] = []
    for path in paths:
        try:
            ask = json.loads(path.read_text(encoding="utf-8")).get("permissions", {}).get("ask", [])
        except (OSError, ValueError, AttributeError):
            continue
        rules += [r for r in ask if isinstance(r, str) and r not in rules] if isinstance(ask, list) else []
    return rules


def session_name(transcript_path: str, cwd: str) -> str:
    """Name the session like quality-judge-stop.sh: the ``/rename`` title, else the project folder."""
    title, origin = "", ""
    try:
        with open(transcript_path, encoding="utf-8") as f:
            for i, line in enumerate(f):
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict):
                    title = row.get("customTitle") or title
                    origin = origin or ((row.get("cwd") or "") if i < 50 else "")
    except OSError:
        pass
    if title:
        return str(title)
    base = origin if origin and Path(origin).is_dir() else cwd
    return (Path(base).name if base else "") or "Claude Code"


def settings_paths(cwd: str) -> list[Path]:
    """User, project and local project settings, in the order Claude Code reads them."""
    claude = Path(os.environ.get("CLAUDE_DIR") or Path.home() / ".claude")
    project = Path(os.environ.get("CLAUDE_PROJECT_DIR") or cwd or ".")
    return [claude / "settings.json", project / ".claude" / "settings.json", project / ".claude" / "settings.local.json"]


def notify(session: str, rule: str) -> None:
    """Fire the push without waiting: the approval prompt must not sit behind a slow network."""
    subprocess.Popen(
        ["bash", str(SCRIPT_DIR / "ntfy-notify.sh"), "--session", session,
         "--message", f"Waiting for your approval. Matched ask rule: {rule}"],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
    )


def main() -> int:
    """Read the PreToolUse payload from stdin and push when the call matches an ask rule."""
    payload = json.load(sys.stdin)
    cwd = payload.get("cwd") or ""
    tool_input = payload.get("tool_input")
    rule = matching_rule(load_ask_rules(settings_paths(cwd)), payload.get("tool_name") or "",
                         tool_input if isinstance(tool_input, dict) else {}, cwd)
    if rule:
        notify(session_name(payload.get("transcript_path") or "", cwd), rule)
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING, format="ask_notify: %(message)s")
    try:
        sys.exit(main())
    except Exception:  # a notifier must never block or fail a tool call
        logger.exception("failed, tool call left untouched")
        sys.exit(0)
