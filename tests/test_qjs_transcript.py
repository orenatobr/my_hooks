"""Checks for qjs_transcript: the goal evidence must stay fresh in long sessions."""
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import qjs_transcript as qt  # noqa: E402

GOAL_MSG = qt.GOAL_PREFIX + 'fix the glitch". Briefly acknowledge the goal.'


def user(text: str, pid: str) -> dict[str, Any]:
    return {"type": "user", "promptId": pid, "message": {"content": text}}


def say(text: str) -> dict[str, Any]:
    return {"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}}


def bash(cmd: str) -> dict[str, Any]:
    block = {"type": "tool_use", "name": "Bash", "input": {"command": cmd}}
    return {"type": "assistant", "message": {"content": [block]}}


def evidence(rows: list[dict[str, Any]], tmp: Path) -> str:
    path = tmp / "t.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in rows))
    entries = qt.load(str(path))
    goal = qt.find_goal(entries)
    assert goal is not None
    return qt.goal_evidence(entries, goal[1])


def test_current_turn_survives_a_huge_earlier_history(tmp_path: Path) -> None:
    rows = [user(GOAL_MSG, "p0")]
    rows += [say("old work %d " % i + "x" * 500) for i in range(200)]  # ~100k chars
    rows += [user("the #1301 discussion was read and recorded", "p1"), bash("gh issue view 1301"), say("recorded in notes")]
    out = evidence(rows, tmp_path)
    assert len(out) <= qt.CAP
    assert "the #1301 discussion was read and recorded" in out
    assert "[action: Bash: gh issue view 1301]" in out
    assert out.index("old work") < out.index("#1301 discussion")


def test_user_messages_between_goal_and_turn_are_kept(tmp_path: Path) -> None:
    rows = [user(GOAL_MSG, "p0"), say("a"), user("user correction mid-session", "p1"), say("b"), user("latest ask", "p2"), say("c")]
    out = evidence(rows, tmp_path)
    assert "user correction mid-session" in out
    assert "latest ask" in out


def test_hook_feedback_is_not_treated_as_a_user_message(tmp_path: Path) -> None:
    rows = [user(GOAL_MSG, "p0"), say("a"), user("Stop hook feedback: judge failed it score 2/10", "p0"), say("b")]
    out = evidence(rows, tmp_path)
    assert "score 2/10" not in out


def test_long_current_turn_keeps_the_user_message(tmp_path: Path) -> None:
    rows = [user(GOAL_MSG, "p0"), user("the #1301 discussion was read", "p1")]
    rows += [say("retry work %d " % i + "y" * 500) for i in range(100)]  # current turn >> CURRENT_CAP
    out = evidence(rows, tmp_path)
    assert "the #1301 discussion was read" in out
    assert "retry work 99" in out
    assert "retry work 0 " not in out


def test_non_human_origin_is_not_a_user_message(tmp_path: Path) -> None:
    summary = user("This session is being continued from a previous conversation", "p0")
    summary["origin"] = {"kind": "compaction"}
    human = user("real user words", "p1")
    human["origin"] = {"kind": "human"}
    out = evidence([user(GOAL_MSG, "p0"), summary, say("a"), human, say("b")], tmp_path)
    assert "being continued" not in out
    assert "real user words" in out
