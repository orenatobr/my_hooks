#!/usr/bin/env bash
# Smoke test: installs into a throwaway HOME, checks idempotence and that hook output is en-US.
set -euo pipefail
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
export HOME="$T/home"; mkdir -p "$HOME/.claude" "$HOME/proj"
echo '{"theme":"dark","hooks":{"Stop":[{"hooks":[{"type":"command","command":"/usr/bin/true"}]}]}}' > "$HOME/.claude/settings.json"
fail() { echo "FAIL: $*" >&2; exit 1; }

"$REPO/install.sh" --with-iterm --with-mod >/dev/null
s="$HOME/.claude/settings.json"
jq empty "$s" || fail "settings.json invalid"
[ "$(jq -r .theme "$s")" = dark ] || fail "existing keys were not preserved"
[ "$(jq '.hooks.Stop | length' "$s")" = 4 ] || fail "Stop should hold the original plus 3 new groups"
[ "$(jq '[.hooks.PreToolUse[].hooks[].command | select(endswith("goal_skills_gate.py pretool"))] | length' "$s")" = 1 ] || fail "goal_skills_gate pretool hook not registered once"
sha1="$(shasum "$s" | cut -d' ' -f1)"
"$REPO/install.sh" --with-iterm --with-mod >/dev/null
[ "$(shasum "$s" | cut -d' ' -f1)" = "$sha1" ] || fail "second install changed settings.json (not idempotent)"
[ "$(jq -r .advisorModel "$s")" = claude-opus-5-5 ] || fail "advisorModel not set"
[ "$(jq -r .model "$s")" = claude-sonnet-5-5 ] || fail "model not set"
[ "$(jq -r .effortLevel "$s")" = high ] || fail "effortLevel not set"
[ "$(jq -r '.modelSettings["claude-sonnet-5-5"].effortLevel' "$s")" = high ] || fail "per-model effort not set"
[ "$(jq -r .env.CLAUDE_CODE_SUBAGENT_MODEL "$s")" = claude-haiku-5-5 ] || fail "subagent model not set"
[ "$(jq -r .theme "$s")" = dark ] || fail "models install dropped existing keys"

# --with-ide installs the terminal-on-start extension into every editor CLI on PATH.
# Both CLIs are stubbed (first on PATH) so a real editor on this machine is never touched.
mkdir -p "$T/bin"
for cli in code antigravity-ide; do
  # shellcheck disable=SC2016  # the stub must expand $* and $1 when it runs, not now
  printf '#!/usr/bin/env bash\necho "$*" >> "%s/ide-calls.log"\n[ "$1" = --install-extension ] && cp "$2" "%s/%s.vsix"\nexit 0\n' "$T" "$T" "$cli" > "$T/bin/$cli"
  chmod +x "$T/bin/$cli"
done
PATH="$T/bin:$PATH" "$REPO/install.sh" --with-ide --dry-run >/dev/null
[ ! -e "$T/ide-calls.log" ] || fail "--dry-run called an editor CLI"
PATH="$T/bin:$PATH" "$REPO/install.sh" --with-ide >/dev/null
for cli in code antigravity-ide; do
  [ -f "$T/$cli.vsix" ] || fail "$cli was not asked to install the extension"
  python3 -I -c 'import sys, zipfile; n = zipfile.ZipFile(sys.argv[1]).namelist(); sys.exit(0 if {"extension/extension.js", "extension/package.json", "extension.vsixmanifest"} <= set(n) else 1)' "$T/$cli.vsix" \
    || fail "$cli received an invalid vsix"
done
grep -q -- '--install-extension .*--force' "$T/ide-calls.log" || fail "extension install call has no --force"
if command -v node >/dev/null 2>&1; then
  node --check "$REPO/ide/terminal-on-start/extension.js" || fail "syntax error in extension.js"
  node --test "$REPO/ide/terminal-on-start/extension.test.js" >/dev/null 2>&1 || fail "extension unit tests failed"
fi

for f in "$HOME"/.claude/scripts/*.sh; do bash -n "$f" || fail "syntax error in $f"; done
for f in "$HOME"/.claude/scripts/*.py; do python3 -I -m py_compile "$f" || fail "syntax error in $f"; done
for sk in git-guidelines attack-protection programming-best-practices tests-guidelines quality-gate llm-as-judge; do
  [ -f "$HOME/.claude/skills/$sk/SKILL.md" ] || fail "skill $sk missing"
done

out="$(printf '{"prompt":"/goal x","cwd":"%s"}' "$HOME/proj" | "$HOME/.claude/scripts/goal-start-trigger.sh")"
msg="$(printf '%s' "$out" | jq -r .systemMessage)"
printf '%s' "$msg" | grep -q 'Writing text with /humanizer' || fail "UserPromptSubmit message is not the en-US text"
printf '%s' "$msg" | grep -q 'Debugging with /debug-guidelines' || fail "UserPromptSubmit message misses the debug-guidelines line"
printf '%s\n%s' "$msg" "$(printf '%s' "$out" | jq -r .hookSpecificOutput.additionalContext)" | python3 -I -c '
import re, sys
t = sys.stdin.read()
sys.exit(1 if re.search(r"[\u00c0-\u00ff]|OBRIGATORIO", t) else 0)' || fail "Portuguese text found in goal hook output"
python3 -I - "$REPO" <<'PY' || fail "accented characters or em dashes in shipped files"
import pathlib, re, sys
root = pathlib.Path(sys.argv[1])
bad = []
for p in list(root.glob("scripts/*")) + list(root.glob("skills/**/*.md")) + list(root.glob("settings/*")) + list(root.glob("ide/**/*")) + [root / "install.sh", root / "README.md", root / "AGENTS.md"]:
    if p.is_file() and re.search(r"[\u00c0-\u00ff\u2014]", p.read_text(encoding="utf-8")):
        bad.append(str(p))
print("\n".join(bad))
sys.exit(1 if bad else 0)
PY
echo "smoke: OK"
