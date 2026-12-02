#!/usr/bin/env bash
# Sends the "session finished" push through ntfy.sh. quality-judge-stop.sh calls it
# once /quality-gate and /llm-as-judge both passed. It never fails the hook.
# Usage: ntfy-notify.sh --session NAME [--message TEXT]
#   --message TEXT  push TEXT (bell tag, never a voice call) instead of the "finished" text;
#                   ask_notify.py uses it to warn that a tool call is waiting for approval.
# Config (never versioned, written by install.sh): ${CLAUDE_DIR:-$HOME/.claude}/my_hooks.env
#   NTFY_TOPIC   required; random and unguessable, it is the only secret of a public ntfy topic
#   NTFY_SERVER  optional, default https://ntfy.sh
#   NTFY_PHONE   optional, E.164 number; with NTFY_TOKEN the push also becomes a voice call
#   NTFY_TOKEN   optional, ntfy access token (voice calls need an authenticated account
#                with the number verified, ntfy.sh Pro)
# No config file or no topic: exit 0 without doing anything.
set -u
PATH="$PATH:/opt/homebrew/bin"

session=""; message=""
while [ $# -gt 0 ]; do
  case "$1" in
    --session) session="${2:-}"; shift 2 ;;
    --message) message="${2:-}"; shift 2 ;;
    *) shift ;;
  esac
done

cfg="${MY_HOOKS_ENV:-${CLAUDE_DIR:-$HOME/.claude}/my_hooks.env}"
[ -f "$cfg" ] || exit 0
# Plain KEY=value parsing: the file is never sourced, so its content cannot run.
get() { sed -n "s/^$1=//p" "$cfg" | tail -1 | sed -e 's/^"//' -e 's/"$//'; }

topic="$(get NTFY_TOPIC)"
[ -n "$topic" ] || exit 0
server="$(get NTFY_SERVER)"; server="${server:-https://ntfy.sh}"
case "$server" in http://*|https://*) ;; *) exit 0 ;; esac
phone="$(get NTFY_PHONE)"; token="$(get NTFY_TOKEN)"

call=""
{ [ -z "$message" ] && [ -n "$phone" ] && [ -n "$token" ]; } && call="$phone"
tag="white_check_mark"; [ -z "$message" ] || tag="bell"
body="$(jq -n --arg topic "$topic" --arg title "${session:-Claude Code}" --arg call "$call" --arg tag "$tag" \
  --arg msg "${message:-Claude Code finished: quality gate and llm-as-judge passed.}" \
  '{topic: $topic, title: $title, message: $msg, tags: [$tag]}
   + (if $call != "" then {call: $call} else {} end)')" || exit 0

# The body (it may carry the phone number) and the token go through 0600 files, not argv.
umask 077
tmp="$(mktemp -d)" || exit 0
trap 'rm -rf "$tmp"' EXIT
printf '%s' "$body" > "$tmp/body.json"
args=(-fsS --connect-timeout 3 --max-time 6 -H 'Content-Type: application/json' --data-binary "@$tmp/body.json")
if [ -n "$token" ]; then
  printf 'Authorization: Bearer %s\n' "$token" > "$tmp/auth"
  args+=(-H "@$tmp/auth")
fi
curl "${args[@]}" "$server" >/dev/null 2>&1 || true
exit 0
