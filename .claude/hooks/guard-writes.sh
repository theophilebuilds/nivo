#!/bin/bash
# guard-writes: a PreToolUse hook on Write|Edit|NotebookEdit. A hard guardrail: prompts are only soft rules.
#
# Blocks a file write unless the file's path, relative to the project, matches one of the patterns given as arguments.
# Patterns are shell patterns in which * also matches "/": 'demo/*' = anything under demo/, '*.test.*' = a test file anywhere.
#
# Called as:  bash guard-writes.sh 'tests/*' '*.test.*'    from an agent's frontmatter (each agent passes its own patterns)
# Input:   the hook's JSON on stdin (we read tool_input.file_path or tool_input.notebook_path, and cwd).
# Answer:  exit 2 + a reason on stderr = blocked, and Claude sees the reason.
#          exit 0 with no output       = no decision: the normal permission flow goes on.
# A seatbelt, not a wall: it only sees the Write and Edit tools, so a Bash redirect or `sed -i` gets past it.
# Written for the bash 3.2 that ships with macOS.

set -f   # keep the patterns as patterns, never expand them against real files

block() {
  echo "guard-writes blocked this write: $1" >&2
  exit 2
}

if ! command -v jq >/dev/null 2>&1; then
  echo "guard-writes: jq is not installed, so this write was not checked" >&2
  exit 1   # a non-blocking error: shown in the transcript, the write still happens
fi

[ "$#" -eq 0 ] && block "no allowed paths were given to guard-writes. Check this agent's hooks in its .claude/agents file."

input=$(cat)
path=$(printf '%s' "$input" | jq -r '.tool_input.file_path // .tool_input.notebook_path // empty')
cwd=$(printf '%s' "$input" | jq -r '.cwd // empty')
[ -z "$path" ] && exit 0

case "$path" in
  /*) ;;
  *) path="$cwd/$path" ;;   # a relative path is relative to the working folder
esac

# Path relative to the working folder first (the worktree root inside a worktree), then to the project root.
rel=""
for root in "$cwd" "$CLAUDE_PROJECT_DIR"; do
  [ -n "$root" ] || continue
  case "$path" in
    "$root"/*) rel=${path#"$root"/}; break ;;
  esac
done
[ -z "$rel" ] && block "$path is outside the project."

case "$rel" in
  *..*) block "$rel goes up with '..'." ;;
esac

for pattern in "$@"; do
  case "$rel" in
    $pattern) exit 0 ;;
  esac
done

block "$rel is not a file this agent may write. Allowed: $*. Report what should change instead."
