"""Checks for ask_notify: push to ntfy before any tool call that matches a permissions.ask rule."""
from __future__ import annotations

import http.server
import json
import os
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))
import ask_notify as an  # noqa: E402

ASK = [
    "Bash(git merge:*)",
    "Bash(gh pr merge:*)",
    "Bash(gh pr create --repo *)",
    "Bash(terraform apply:*)",
    "mcp__plugin_github_github__merge_pull_request",
]


@pytest.mark.parametrize(
    "command, expected",
    [
        ("git merge main", "Bash(git merge:*)"),
        ("git merge", "Bash(git merge:*)"),  # ":*" also matches the bare prefix
        ("git mergetool", None),  # but only on a word boundary
        ("git status && gh pr merge 12 --admin", "Bash(gh pr merge:*)"),
        ("echo ok; terraform apply -auto-approve", "Bash(terraform apply:*)"),
        ("ls | xargs echo\ngit merge x", "Bash(git merge:*)"),
        ("FOO=1 BAR=2 git merge x", "Bash(git merge:*)"),
        ("sudo terraform apply", "Bash(terraform apply:*)"),
        ("gh pr create --repo a/b --title t", "Bash(gh pr create --repo *)"),
        ("gh   pr   create   --repo   a/b", "Bash(gh pr create --repo *)"),
        ("gh pr create --title t", None),
        ('git commit -m "git merge later; gh pr merge 1"', None),  # quoted text is data
        ("echo 'terraform apply'", None),
        ("git status", None),
        ("git merge 'unterminated", "Bash(git merge:*)"),  # unparseable: still caught
    ],
)
def test_bash_rules(command: str, expected: str | None) -> None:
    assert an.matching_rule(ASK, "Bash", {"command": command}) == expected


def test_bare_and_mcp_rules() -> None:
    assert an.matching_rule(["Bash"], "Bash", {"command": "ls"}) == "Bash"
    assert an.matching_rule(["WebFetch"], "WebFetch", {"url": "https://x"}) == "WebFetch"
    merge = "mcp__plugin_github_github__merge_pull_request"
    assert an.matching_rule(ASK, merge, {}) == merge
    assert an.matching_rule(ASK, "mcp__plugin_github_github__get_me", {}) is None
    assert an.matching_rule(["mcp__plugin_github_github"], "mcp__plugin_github_github__get_me", {}) is not None
    assert an.matching_rule(["mcp__fly__*"], "mcp__fly__fly-apps-destroy", {}) == "mcp__fly__*"
    assert an.matching_rule([], "Bash", {"command": "git merge"}) is None
    assert an.matching_rule(ASK, "Bash", {}) is None


def test_load_ask_rules(tmp_path: Path) -> None:
    a, b, c = tmp_path / "a.json", tmp_path / "b.json", tmp_path / "bad.json"
    a.write_text(json.dumps({"permissions": {"ask": ["Bash(git merge:*)", "Bash"]}}))
    b.write_text(json.dumps({"permissions": {"ask": ["Bash(git merge:*)", "WebFetch"], "allow": ["x"]}}))
    c.write_text("{not json")
    rules = an.load_ask_rules([a, b, c, tmp_path / "missing.json"])
    assert rules == ["Bash(git merge:*)", "Bash", "WebFetch"]


def test_session_name(tmp_path: Path) -> None:
    proj = tmp_path / "my-proj"
    proj.mkdir()
    t = tmp_path / "t.jsonl"
    rows = [{"type": "user", "cwd": str(proj)}, {"customTitle": "first"}, {"type": "x"}, {"customTitle": "renamed"}]
    t.write_text("\n".join(json.dumps(r) for r in rows) + "\nnot json\n")
    assert an.session_name(str(t), str(tmp_path)) == "renamed"
    t.write_text(json.dumps({"type": "user", "cwd": str(proj)}))
    assert an.session_name(str(t), str(tmp_path)) == "my-proj"
    assert an.session_name(str(tmp_path / "none.jsonl"), str(proj)) == "my-proj"
    assert an.session_name("", "") == "Claude Code"


class Ntfy(http.server.BaseHTTPRequestHandler):
    """Records the JSON bodies posted to the fake ntfy server."""

    bodies: list[dict[str, Any]] = []
    got = threading.Event()

    def do_POST(self) -> None:  # noqa: N802 (stdlib hook name)
        raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        Ntfy.bodies.append(json.loads(raw))
        Ntfy.got.set()
        self.send_response(200)
        self.end_headers()

    def log_message(self, *args: Any) -> None:
        """Keep the test output quiet."""


@pytest.fixture
def ntfy(tmp_path: Path) -> Any:
    Ntfy.bodies, Ntfy.got = [], threading.Event()
    server = http.server.HTTPServer(("127.0.0.1", 0), Ntfy)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    env = tmp_path / "my_hooks.env"
    env.write_text(f"NTFY_TOPIC=t-topic\nNTFY_SERVER=http://127.0.0.1:{server.server_port}\n"
                   "NTFY_PHONE=+15550001234\nNTFY_TOKEN=tk_secret\n")
    yield env
    server.shutdown()


def run_hook(tmp_path: Path, env_file: Path, ask: list[str], tool: str, tool_input: dict[str, Any]) -> subprocess.CompletedProcess[str]:
    """Run ask_notify.py as the harness does: payload on stdin, config under a throwaway CLAUDE_DIR."""
    claude = tmp_path / "claude"
    claude.mkdir(exist_ok=True)
    (claude / "settings.json").write_text(json.dumps({"permissions": {"ask": ask}}))
    proj = tmp_path / "proj"
    proj.mkdir(exist_ok=True)
    t = tmp_path / "t.jsonl"
    t.write_text(json.dumps({"customTitle": "my-session", "cwd": str(proj)}))
    payload = {"tool_name": tool, "tool_input": tool_input, "cwd": str(proj), "transcript_path": str(t), "session_id": "s1"}
    env = {**os.environ, "CLAUDE_DIR": str(claude), "CLAUDE_PROJECT_DIR": str(proj), "MY_HOOKS_ENV": str(env_file)}
    return subprocess.run([sys.executable, "-I", str(SCRIPTS / "ask_notify.py")], input=json.dumps(payload),
                          text=True, capture_output=True, env=env, timeout=20, check=False)


def test_pushes_before_an_ask_command(tmp_path: Path, ntfy: Path) -> None:
    done = run_hook(tmp_path, ntfy, ASK, "Bash", {"command": "gh pr merge 9 --admin"})
    assert done.returncode == 0 and done.stdout == ""  # never changes the permission flow
    assert Ntfy.got.wait(10), "no push arrived"
    body = Ntfy.bodies[0]
    assert body["topic"] == "t-topic" and body["title"] == "my-session"
    assert "approval" in body["message"] and "Bash(gh pr merge:*)" in body["message"]
    assert "gh pr merge 9" not in json.dumps(body)  # the command itself may hold secrets: only the rule goes out
    assert "call" not in body  # a voice call is for the end of a session, not for every prompt


def test_silent_when_nothing_asks(tmp_path: Path, ntfy: Path) -> None:
    done = run_hook(tmp_path, ntfy, ASK, "Bash", {"command": "git status"})
    assert done.returncode == 0
    assert not Ntfy.got.wait(1.5), "pushed for a command that needs no approval"


def test_never_fails_the_hook(tmp_path: Path) -> None:
    done = run_hook(tmp_path, tmp_path / "missing.env", ASK, "Bash", {"command": "git merge x"})
    assert done.returncode == 0
    bad = subprocess.run([sys.executable, "-I", str(SCRIPTS / "ask_notify.py")], input="{broken", text=True,
                         capture_output=True, timeout=20, check=False)
    assert bad.returncode == 0


@pytest.mark.parametrize(
    "rule, tool, tool_input, expected",
    [
        ("Read(./.env)", "Read", {"file_path": "/proj/.env"}, True),
        ("Read(./.env)", "Read", {"file_path": "/proj/src/.env"}, False),
        ("Read(./.env)", "Write", {"file_path": "/proj/.env"}, False),  # the rule names another tool
        ("Edit(./src/**)", "Edit", {"file_path": "/proj/src/a/b.py"}, True),
        ("Edit(./src/*)", "Edit", {"file_path": "/proj/src/a/b.py"}, False),  # * stays inside one folder
        ("Write(//etc/*)", "Write", {"file_path": "/etc/hosts"}, True),
        ("Read(/secrets/**)", "Read", {"file_path": "/proj/secrets/k.txt"}, True),  # leading / is project-relative
        ("Read(~/.ssh/**)", "Read", {"file_path": str(Path.home() / ".ssh" / "id_rsa")}, True),
        ("Read(./.env)", "Read", {"file_path": "./.env"}, True),  # relative input resolves against the cwd
        ("Read(./.env)", "Read", {}, False),
        ("WebFetch(domain:example.com)", "WebFetch", {"url": "https://example.com/a?b=1"}, True),
        ("WebFetch(domain:example.com)", "WebFetch", {"url": "https://evil-example.com/"}, False),
        ("WebFetch(domain:*.example.com)", "WebFetch", {"url": "https://api.example.com/"}, True),
        ("WebFetch(domain:example.com)", "WebFetch", {}, False),
        ("Grep(foo)", "Grep", {"pattern": "foo"}, False),  # no argument matcher for this tool
    ],
)
def test_tool_specifiers(rule: str, tool: str, tool_input: dict[str, Any], expected: bool) -> None:
    assert (an.matching_rule([rule], tool, tool_input, cwd="/proj") == rule) is expected
