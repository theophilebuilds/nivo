#!/bin/bash
# guard-brief: a PreToolUse hook on Agent, the tool that starts subagents. A hard guardrail: prompts are only soft rules.
#
# - builder: blocks the start unless the brief has, each at the start of a line, "Objective:", "Files:", "Forbidden:",
#   "Done when:", "Return:" and "Milestone: yes" or "Milestone: no" (markdown like **Objective:** or - Objective: is fine)
# - the kit's agents (builder, tester, critic, demo, design, context): blocks a `model` override, so each one runs on the
#   model set in its own file
#
# Called as:  bash guard-brief.sh    from .claude/settings.json
# Input:   the hook's JSON on stdin (we read tool_input.subagent_type, tool_input.prompt and tool_input.model).
# Answer:  exit 2 + a reason on stderr = blocked, and Claude sees the reason.
#          exit 0 with no output       = no decision: the normal permission flow goes on.
# It checks that the fields are there, not that they are good.
# Written for the bash 3.2 that ships with macOS.

set -f

block() {
  echo "guard-brief blocked starting this agent: $1" >&2
  exit 2
}

if ! command -v jq >/dev/null 2>&1; then
  echo "guard-brief: jq is not installed, so this agent start was not checked" >&2
  exit 1   # a non-blocking error: shown in the transcript, the agent still starts
fi

input=$(cat)
type=$(printf '%s' "$input" | jq -r '.tool_input.subagent_type // empty')
model=$(printf '%s' "$input" | jq -r '.tool_input.model // empty')
prompt=$(printf '%s' "$input" | jq -r '.tool_input.prompt // empty')

case "$type" in
  builder|tester|critic|demo|design|context)
    [ -n "$model" ] && block "don't pass a model to $type: it runs on the model set in .claude/agents/$type.md. Start it again without one."
    ;;
esac

[ "$type" = "builder" ] || exit 0

# A field counts when its name starts a line, after optional markdown (#, -, *, >, _), and is followed by a colon.
has_field() {
  printf '%s\n' "$prompt" | grep -qiE "^[[:space:]#>*_-]*$1[*_]*[[:space:]]*:$2"
}

missing=""
for field in "Objective" "Files" "Forbidden" "Done when" "Return"; do
  has_field "$field" "" || missing="$missing, $field"
done
has_field "Milestone" "[[:space:]*_]*(yes|no)" || missing="$missing, Milestone (yes or no)"

[ -n "$missing" ] && block "the builder's brief is missing:${missing#,}. Put each field at the start of its own line (Objective:, Files:, Forbidden:, Done when:, Return:, Milestone: yes|no), see .claude/agents/builder.md, and start it again."

exit 0
