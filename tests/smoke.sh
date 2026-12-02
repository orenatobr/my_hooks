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
[ "$(jq '[.hooks.PreToolUse[].hooks[].command | select(endswith("ask_notify.py"))] | length' "$s")" = 1 ] || fail "ask_notify pretool hook not registered once"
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

# ntfy.sh push: topic created once and kept, phone number only in the 0600 env file, payload checked with a stubbed curl.
envf="$HOME/.claude/my_hooks.env"
mode() { stat -c %a "$1" 2>/dev/null || stat -f %Lp "$1"; }  # GNU first: BSD rejects -c, GNU accepts -f with another meaning
[ -f "$envf" ] || fail "install did not create my_hooks.env"
[ "$(mode "$envf")" = 600 ] || fail "my_hooks.env is not mode 600"
topic="$(sed -n 's/^NTFY_TOPIC=//p' "$envf")"
[[ "$topic" =~ ^myhooks-[0-9a-f]{24}$ ]] || fail "ntfy topic is not random: $topic"
"$REPO/install.sh" --phone +15550001234 >/dev/null
[ "$(sed -n 's/^NTFY_TOPIC=//p' "$envf")" = "$topic" ] || fail "reinstall changed the ntfy topic"
[ "$(sed -n 's/^NTFY_PHONE=//p' "$envf")" = +15550001234 ] || fail "--phone was not stored"
[ "$(mode "$envf")" = 600 ] || fail "my_hooks.env lost mode 600"
cat > "$T/bin/curl" <<'STUB'
#!/usr/bin/env bash
echo "$*" >> "$STUB_LOG"
while [ $# -gt 0 ]; do
  case "$1" in
    --data-binary) cat "${2#@}" > "$STUB_BODY"; shift ;;
    -H) case "$2" in @*) cat "${2#@}" > "$STUB_AUTH" ;; esac; shift ;;
  esac
  shift
done
STUB
chmod +x "$T/bin/curl"
export STUB_LOG="$T/curl.log" STUB_BODY="$T/body.json" STUB_AUTH="$T/auth.txt"
notify() { PATH="$T/bin:$PATH" "$HOME/.claude/scripts/ntfy-notify.sh" --session my-session; }
notify
[ "$(jq -r .topic "$STUB_BODY")" = "$topic" ] || fail "ntfy payload has the wrong topic"
[ "$(jq -r .title "$STUB_BODY")" = my-session ] || fail "ntfy title is not the session name"
jq -e '.message | test("finished")' "$STUB_BODY" >/dev/null || fail "ntfy message does not say it finished"
[ "$(jq 'has("call")' "$STUB_BODY")" = false ] || fail "voice call requested without a token"
rm -f "$STUB_BODY"
printf 'NTFY_TOKEN=tk_secret\n' >> "$envf"
notify
[ "$(jq -r .call "$STUB_BODY")" = +15550001234 ] || fail "voice call missing with phone and token"
[ "$(cat "$STUB_AUTH")" = "Authorization: Bearer tk_secret" ] || fail "token not sent as bearer header"
if grep -q -e tk_secret -e 15550001234 "$STUB_LOG"; then fail "token or phone leaked into curl argv"; fi
rm -f "$STUB_LOG"
MY_HOOKS_ENV="$T/missing.env" notify
[ ! -e "$STUB_LOG" ] || fail "notifier called curl without a config"

# --message pushes the given text (bell tag) and never turns it into a voice call, even with phone and token.
rm -f "$STUB_BODY"
PATH="$T/bin:$PATH" "$HOME/.claude/scripts/ntfy-notify.sh" --session my-session --message "custom text"
[ "$(jq -r .message "$STUB_BODY")" = "custom text" ] || fail "--message text was not sent"
[ "$(jq -r '.tags[0]' "$STUB_BODY")" = bell ] || fail "--message push has no bell tag"
[ "$(jq 'has("call")' "$STUB_BODY")" = false ] || fail "--message push requested a voice call"

# PreToolUse push: only calls that match permissions.ask notify, with the session name and no command text.
jq '.permissions.ask = ["Bash(gh pr merge:*)"]' "$s" > "$T/settings.tmp" && mv "$T/settings.tmp" "$s"
ask_hook() { printf '{"tool_name":"Bash","tool_input":{"command":"%s"},"cwd":"%s","transcript_path":"%s"}' "$1" "$HOME/proj" "$T/t.jsonl" | PATH="$T/bin:$PATH" "$HOME/.claude/scripts/ask_notify.py"; }
waited() { for _ in $(seq 1 50); do [ -e "$1" ] && return 0; sleep 0.1; done; return 1; }
printf '{"type":"user","promptId":"p1","uuid":"u1","cwd":"%s","message":{"content":"hi"}}\n' "$HOME/proj" > "$T/t.jsonl"
rm -f "$STUB_BODY" "$STUB_LOG"; ask_hook "ls -la"; sleep 1
[ ! -e "$STUB_LOG" ] || fail "ask_notify pushed for a command that needs no approval"
ask_hook "gh pr merge 9 --admin"; waited "$STUB_BODY" || fail "ask_notify did not push for an ask rule"
[ "$(jq -r .title "$STUB_BODY")" = proj ] || fail "ask_notify push is not titled with the session name"
jq -e '.message | test("gh pr merge:\\*")' "$STUB_BODY" >/dev/null || fail "ask_notify push does not name the matched rule"
if grep -q "pr merge 9" "$STUB_BODY"; then fail "ask_notify leaked the command text into the push"; fi
rm -f "$STUB_BODY" "$STUB_LOG"

# The Stop hook pushes once both skills passed, and not before.
sid="smoke-$$"; st="/tmp/qjs-$sid"; trap 'rm -rf "$T" "$st"' EXIT; mkdir -p "$st"
printf '{"type":"user","promptId":"p1","uuid":"u1","cwd":"%s","message":{"content":"hi"}}\n' "$HOME/proj" > "$T/t.jsonl"
stop_hook() { printf '{"cwd":"%s","session_id":"%s","transcript_path":"%s"}' "$HOME/proj" "$sid" "$T/t.jsonl" | PATH="$T/bin:$PATH" "$HOME/.claude/scripts/quality-judge-stop.sh"; }
rm -f "$STUB_LOG"; stop_hook >/dev/null
[ ! -e "$STUB_LOG" ] || fail "pushed before the gate and judge passed"
echo '{"turn":"p1","pass":true,"checks":[{"name":"x","status":"na"}]}' > "$st/gate.json"
echo '{"turn":"p1","pass":true,"judge":"j","score":10,"mode":"response"}' > "$st/judge.json"
touch "$st/persisted_session"
stop_hook >/dev/null
[ "$(jq -r .title "$STUB_BODY")" = proj ] || fail "Stop hook did not push the session name"
[ "$(wc -l < "$STUB_LOG" | tr -d " ")" = 1 ] || fail "Stop hook did not push exactly once per release"
stop_hook >/dev/null
[ "$(wc -l < "$STUB_LOG" | tr -d " ")" = 2 ] || fail "a released stop did not push (another hook may have overridden the first release, the last push is the real end)"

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
