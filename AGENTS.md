# AGENTS.md

**At milestones only** (a brief marked `Milestone: yes`: an important piece, anything shown in the demo; or when the person asks for a review), the tester and the critic check the work before anyone says it is done: open `.claude/agents/critic.md` and follow "The loop". The main session runs the loop and writes every builder brief in the format of `.claude/agents/builder.md`; subagents never start other agents. Not after every small task.

## Project rules
- Never write to `.env` (the person keeps the keys there). A new variable goes into `.env.example` with an empty value, and you tell the person.
