#!/bin/bash
# guard-bash: a PreToolUse hook on Bash. A hard guardrail: prompts are only soft rules.
#
# For everyone:
#   - blocks a recursive rm (-r, -R, -rf, --recursive) unless every target is a build folder
#     (node_modules, dist, build, .next, coverage, __pycache__, .pytest_cache) or a folder under /tmp
#   - blocks rm on a bare wildcard (*, ./*, .*)
# For the read-only agents, critic and context (recognised by their name as the argument, or by agent_type in the input):
#   - blocks every rm
#   - blocks every git command that changes something (commit, checkout, switch, reset, merge, push...)
#
# Called as:  bash guard-bash.sh           from .claude/settings.json, for everyone
#             bash guard-bash.sh critic    from the critic's frontmatter (same for context)
# Input:   the hook's JSON on stdin (we read tool_input.command and agent_type).
# Answer:  exit 2 + a reason on stderr = blocked, and Claude sees the reason.
#          exit 0 with no output       = no decision: the normal permission flow goes on.
# A seatbelt, not a wall: it reads the command's words, so a script, a redirect or `find -delete` gets past it.
# Written for the bash 3.2 that ships with macOS.

set -f   # never expand * or ? while we look at the command's words

block() {
  echo "guard-bash blocked this command: $1" >&2
  exit 2
}

if ! command -v jq >/dev/null 2>&1; then
  echo "guard-bash: jq is not installed, so this command was not checked" >&2
  exit 1   # a non-blocking error: shown in the transcript, the command still runs
fi

input=$(cat)
cmd=$(printf '%s' "$input" | jq -r '.tool_input.command // empty')
agent=$(printf '%s' "$input" | jq -r '.agent_type // empty')
[ -z "$cmd" ] && exit 0

who=${1:-everyone}
case "$agent" in
  critic|context) who=$agent ;;
esac
case "$who" in
  critic|context) mode=readonly ;;
  *)              mode=everyone ;;
esac

build_dirs=" node_modules dist build .next coverage __pycache__ .pytest_cache "

unquote() {   # "node_modules" or 'node_modules' -> node_modules
  u=${1#\"}; u=${u%\"}; u=${u#\'}; u=${u%\'}
  printf '%s' "$u"
}

check_rm() {   # $@ = the words after rm
  [ "$mode" = readonly ] && block "the $who is read-only: no rm. Report what should be deleted instead."

  recursive=no
  targets=""
  for w in "$@"; do
    case "$w" in
      --recursive) recursive=yes ;;
      --*)         ;;                  # other long options (--force, --verbose...)
      -*[rR]*)     recursive=yes ;;    # -r, -R, -rf, -fr, -Rf...
      -*)          ;;                  # other short options (-f, -i, -v...)
      *)           targets="$targets $(unquote "$w")" ;;
    esac
  done

  for t in $targets; do
    case "$t" in
      '*'|'./*'|'.*'|'./.*') block "rm $t deletes everything in the folder. Name the files, or ask the person to run it." ;;
    esac
  done

  [ "$recursive" = yes ] || return 0
  [ -z "$targets" ] && block "recursive rm with no folder named (fed by xargs or find?). Ask the person to run it."

  for t in $targets; do
    case "$t" in *..*) block "recursive rm of '$t' goes up with '..'. Ask the person to run it." ;; esac
    case "$t" in /tmp/?*|/private/tmp/?*) continue ;; esac
    name=${t#./}; name=${name%/}
    case "$build_dirs" in *" $name "*) continue ;; esac
    block "recursive rm of '$t'. Only build folders ($build_dirs) or folders under /tmp can be deleted that way. Delete named files, or ask the person to run it."
  done
}

check_git() {   # $@ = the words after git
  [ "$mode" = readonly ] || return 0
  skip_next=no
  for w in "$@"; do
    if [ "$skip_next" = yes ]; then skip_next=no; continue; fi
    case "$w" in
      -C|-c|--git-dir|--work-tree|--namespace) skip_next=yes ;;   # options followed by a value
      -*) ;;
      commit|checkout|switch|reset|merge|push|pull|rebase|cherry-pick|revert|restore|stash|clean|add|rm|mv|am|apply)
        block "the $who is read-only: git $w is not allowed. Report what should change instead." ;;
      *) return 0 ;;   # any other first word is a read-only subcommand (status, diff, log, show...)
    esac
  done
}

# Cut the command into simple commands, one per line: split on ; & | ( ) and backticks.
segments=$(printf '%s\n' "$cmd" | tr ';&|()`' '\n\n\n\n\n\n')

while IFS= read -r segment; do
  read -r -a words <<< "$segment"
  i=0
  while [ "$i" -lt "${#words[@]}" ]; do
    word=${words[$i]#\\}   # \rm is still rm
    case "$word" in
      rm|*/rm)   check_rm  "${words[@]:$((i + 1))}" ;;
      git|*/git) check_git "${words[@]:$((i + 1))}" ;;
    esac
    i=$((i + 1))
  done
done <<< "$segments"

exit 0
