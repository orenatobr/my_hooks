#!/usr/bin/env python3
"""Transcript queries shared by quality-judge-stop.sh and llm-judge.sh.

Usage: qjs_transcript.py <turn|request|response|edits|goal> <transcript.jsonl>

turn      promptId of the current turn (uuid of its first entry on old transcripts)
request   text of that prompt
response  assistant text and [action: Tool] markers since that prompt
edits     number of Edit/Write/NotebookEdit tool calls since that prompt
goal      JSON {goal, evidence} when a /goal Stop condition is active, else {}
          (evidence = earlier work, then the current turn, both with the user's
          own messages and tool details, so a long session cannot bury it)

Hook feedback, skill bodies, "already loaded" reminders and tool results are
also stored as "user" entries; they share the turn's promptId, so none of
them can start a new turn and a Stop block never resets the state.
"""
import json
import sys
from typing import Any

CAP = 20000
# Goal evidence budget: the current turn always gets the larger share so a
# long session cannot push the latest work out and make the judge repeat itself.
CURRENT_CAP = 12000
EARLIER_CAP = CAP - CURRENT_CAP
DETAIL_CAP = 120
GOAL_PREFIX = 'A session-scoped Stop hook is now active with condition: "'
# Fallback when a transcript has no origin field at all (older versions).
INJECTED = ("Base directory for this skill", "Stop hook feedback", "<system-reminder", "<local-command", "<command-")
EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}


def load(path: str) -> list[dict[str, Any]]:
    """Read a JSONL transcript, skipping unparsable lines."""
    entries: list[dict[str, Any]] = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                entries.append(json.loads(line))
            except ValueError:
                continue
    return entries


def text_of(content: Any) -> str:
    """Join the text blocks of a message content (str or list of blocks)."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    return ""


def last_human(entries: list[dict[str, Any]]) -> int:
    """Index of the first entry of the current turn, or -1.

    Claude Code stamps every entry of a turn (prompt, tool results, injected
    skill reminders, hook feedback) with the same promptId, so the turn starts
    at the first user entry carrying the last promptId. Without promptId
    (older transcripts) fall back to the last non-injected human prompt.
    """
    user = [(i, d) for i, d in enumerate(entries) if d.get("type") == "user" and not d.get("isSidechain")]
    for _, d in reversed(user):
        pid = d.get("promptId")
        if pid:
            return next(i for i, e in user if e.get("promptId") == pid)
    has_origin = any("origin" in d for _, d in user)
    for i, d in reversed(user):
        if d.get("isMeta") or d.get("turnCompanion"):
            continue
        text = text_of((d.get("message") or {}).get("content")).strip()
        if has_origin:
            if (d.get("origin") or {}).get("kind") == "human" and text:
                return i
        elif text and not text.startswith(INJECTED):
            return i
    return -1


def marker(block: dict[str, Any]) -> str:
    """Tool marker with a short detail (command, file or skill) so the judge sees what ran."""
    args = block.get("input") or {}
    detail = args.get("command") or args.get("file_path") or args.get("skill") or ""
    detail = " ".join(str(detail).split())[:DETAIL_CAP]
    return "[action: %s%s]" % (block.get("name", "tool"), ": " + detail if detail else "")


def human_message(d: dict[str, Any]) -> str:
    """Text of a genuine human message, or "" for tool results, hooks and injected reminders."""
    if d.get("type") != "user" or d.get("isSidechain") or d.get("isMeta"):
        return ""
    origin = (d.get("origin") or {}).get("kind")
    if origin and origin != "human":
        return ""
    text = text_of((d.get("message") or {}).get("content")).strip()
    return "" if text.startswith(INJECTED) or text.startswith(GOAL_PREFIX) else text


def assistant_pieces(entries: list[dict[str, Any]], start: int, end: int | None = None,
                     with_user: bool = False) -> list[str]:
    """Assistant text blocks and tool markers in entries[start+1:end], in order.

    with_user also emits the human's own messages as "[user] ...".
    """
    pieces: list[str] = []
    for d in entries[start + 1:end]:
        if with_user and human_message(d):
            pieces.append("[user] " + human_message(d))
        if d.get("type") != "assistant":
            continue
        content = (d.get("message") or {}).get("content")
        if isinstance(content, str):
            pieces.append(content)
        elif isinstance(content, list):
            for b in content:
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "text" and b.get("text"):
                    pieces.append(b["text"])
                elif b.get("type") == "tool_use":
                    pieces.append(marker(b))
    return pieces


def find_goal(entries: list[dict[str, Any]]) -> tuple[str, int] | None:
    """Last /goal condition set in the session, with the index of its message."""
    found: tuple[str, int] | None = None
    for i, d in enumerate(entries):
        if d.get("type") != "user":
            continue
        text = text_of((d.get("message") or {}).get("content"))
        if not text.startswith(GOAL_PREFIX):
            continue
        rest = text[len(GOAL_PREFIX):]
        end = rest.find('". ')
        found = (rest[:end] if end != -1 else rest, i)
    return found


def goal_evidence(entries: list[dict[str, Any]], goal_idx: int) -> str:
    """Work since the goal was set, split into earlier work and the current turn.

    Each part is tail-trimmed on its own. In the current turn the user's
    opening message is always kept and only the work after it is trimmed, so
    retries inside one turn cannot push the user's statement out.
    """
    cur = last_human(entries)
    split = max(cur, goal_idx + 1)
    earlier = "\n\n".join(assistant_pieces(entries, goal_idx, split, with_user=True))[-EARLIER_CAP:]
    pieces = assistant_pieces(entries, split - 1, None, with_user=True)
    n = 0
    while n < len(pieces) and pieces[n].startswith("[user] "):
        n += 1
    head = "\n\n".join(pieces[:n])[:CURRENT_CAP // 2]
    body = "\n\n".join(pieces[n:])[-(CURRENT_CAP - len(head)):]
    current = "\n\n".join(x for x in (head, body) if x)
    parts = []
    if earlier:
        parts.append("[EARLIER WORK, oldest trimmed]\n" + earlier)
    parts.append("[CURRENT TURN, most recent]\n" + (current or "(nothing yet)"))
    return "\n\n".join(parts)


def main(argv: list[str]) -> int:
    """Dispatch one query; prints the answer on stdout."""
    if len(argv) != 3 or argv[1] not in {"turn", "request", "response", "edits", "goal"}:
        print(__doc__, file=sys.stderr)
        return 2
    cmd, path = argv[1], argv[2]
    try:
        entries = load(path)
    except OSError:
        entries = []
    idx = last_human(entries)

    if cmd == "turn":
        print((entries[idx].get("promptId") or entries[idx].get("uuid", "")) if idx >= 0 else "")
    elif cmd == "request":
        print(text_of((entries[idx].get("message") or {}).get("content")).strip() if idx >= 0 else "")
    elif cmd == "response":
        print("\n\n".join(assistant_pieces(entries, idx))[-CAP:])
    elif cmd == "edits":
        count = 0
        for d in entries[idx + 1:]:
            content = (d.get("message") or {}).get("content")
            if d.get("type") == "assistant" and isinstance(content, list):
                count += sum(1 for b in content if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") in EDIT_TOOLS)
        print(count)
    else:  # goal
        goal = find_goal(entries)
        if goal is None:
            print(json.dumps({}))
        else:
            print(json.dumps({"goal": goal[0], "evidence": goal_evidence(entries, goal[1])}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
