# Changelog

All notable changes to this project are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
This project does not publish versioned releases yet, so entries live under
`Unreleased` until the first tag.

## [Unreleased]

### Added

- `ask_notify.py` now also matches specifiers on non-Bash tools: path globs for `Read`,
  `Edit`, `Write`, `MultiEdit` and `NotebookEdit` (`Read(./.env)`, `Edit(./src/**)`) and
  `WebFetch(domain:example.com)`.
- Push to the phone before any tool call that needs approval: the new `ask_notify.py`
  PreToolUse hook matches each call against `permissions.ask` (user, project and local
  settings; `Bash(prefix:*)` and glob rules, compound commands, bare tool names and MCP
  tool names) and calls `ntfy-notify.sh --message`, titled with the session name. Only the
  matched rule is sent, never the command. `ntfy-notify.sh` gained `--message TEXT`, which
  uses the bell tag and never starts a voice call.
- Phone notification through ntfy.sh when a session finishes: `quality-judge-stop.sh`
  calls the new `ntfy-notify.sh` each time it releases a stop after `/quality-gate` and
  `/llm-as-judge` both passed (the last push is the real end if another Stop hook
  overrides a release), with the session name as the title. Config lives in
  `~/.claude/my_hooks.env` (mode 600, git-ignored): a random `NTFY_TOPIC`, plus an
  optional `NTFY_PHONE` and `NTFY_TOKEN` that turn the push into an ntfy voice call.
  `./install.sh` asks for the phone number on a first interactive setup (or takes
  `--phone` / `MY_HOOKS_PHONE`); `--no-notify` skips it. The number is never versioned.
- `./install.sh` now skips non-file entries in `scripts/` (a local `__pycache__` made
  the copy step abort).
- `/goal` now also loads `/debug-guidelines`: `goal-start-trigger.sh` adds the
  "Debugging with /debug-guidelines" line and lists the skill in its REQUIRED
  instruction, and `goal_skills_gate.py` requires it (seven skills instead of six).
  The skill itself is not shipped here; `./install.sh --check` notes it when missing.
- `./install.sh --with-ide` installs the `terminal-on-start` extension into the
  `code` and `antigravity-ide` CLIs it finds (missing ones are skipped). On every
  window start it moves the panel to the bottom and shows the terminal, which a
  workspace saved with the panel hidden would otherwise reopen without. The
  extension is packaged as a `.vsix` by `ide/build-vsix.py` (no `vsce` or npm).
  Checked in an isolated Antigravity IDE 1.107 profile; VS Code itself is not
  installed on the dev machine, so that path is covered by the stubbed smoke test only.
- `./install.sh` now pins the models in `settings/core.json`: `model` Sonnet 5.5,
  `advisorModel` Opus 5.5, `effortLevel` high (also under `modelSettings` for
  Sonnet 5.5, where `/effort` stores it) and `CLAUDE_CODE_SUBAGENT_MODEL` Haiku 5.5.
  Existing keys are kept; these four are overwritten. Top-level keys in a settings
  fragment are deep-merged.
- `goal_skills_gate.py`, a PreToolUse and Stop hook that makes a `/goal` turn load
  its six skills through the Skill tool before anything else, checked against
  the transcript instead of trusting the model (4 blocks per turn, then it
  lets go).
- en-US Claude Code hooks (Stop, goal start trigger, quality gate, LLM judge,
  PR lint) in `scripts/`.
- Skills written for these hooks in `skills/`.
- `install.sh` with `--check`, `--dry-run`, `--with-iterm` and `--with-mod`.
- Hook registrations in `settings/core.json`, `iterm.json` and `mod.json`.
- Optional `git-diff-on-start` Claude Code mod in `mods/`.
- `tests/smoke.sh`, which checks the installer and the en-US rule in a
  temporary HOME.
- `AGENTS.md`, `CLAUDE.md` and `docs/my_hooks.md` with install steps and
  design notes.
- `CHANGELOG.md`.

### Fixed

- `llm-judge.sh` no longer repeats an old verdict in long `/goal` sessions. The
  goal evidence now has an earlier part and a current-turn part trimmed
  separately, includes the user's own messages and tool details (command, file,
  skill), and the prompt tells the judge to list only gaps that still hold.
- CI unit-test step no longer writes `__pycache__` into `scripts/`, which broke the
  installer in the smoke step.
