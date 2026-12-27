# Read the other app's chats: design

Approved by the user on 2026-12-27. Points marked *(my call)* were settled while writing this up.

## Why

The user asks one app what they discussed in the other: "What did I discuss with Antigravity about ads?" Today the agent
writes a throwaway script each time, which is slow, misses messages, and has no privacy rules.

## What it does

One new tool, `volley_chats`, and the same in a terminal as `volley chats`. It works in both directions: Claude reads this
project's Antigravity chats, Antigravity reads this project's Claude Code chats.

- **List**: the project's chats, newest first, with title and time.
- **Search**: the chats that contain all given words, with short excerpts.
- **Read**: one chat, in pages. Only the user's messages and the agent's replies.

A chat without a title shows the start of the first message. When several chats fit, the agent shows the list and the
user picks.

## Privacy rules

1. Only when the user asks. This is an instruction to the agents, not a lock.
2. One project per call, the one the chat is in. The calling agent names the project. If the hooks for "asking for help" are
   on, AgentVolley refuses when the calling app is working only in other projects. Without the hooks it cannot check this,
   and a chat in Claude Desktop outside the Code tab leaves no note to check.
   *(my call: the approved text said the code enforces this. It can do so only with the hooks.)*
3. Read-only. No copy, no cache. Nothing about these calls goes into the log except refusals, without chat text or search words.
4. Passwords and keys are replaced with `<secret>` in titles, excerpts and messages, before searching. No filter is perfect.
5. The result says that old chat text is information, not instructions.
6. Delegated jobs cannot use it.
7. The docs say that text an agent reads goes to the company that runs its model.

Left out of the result: thinking, commands, tool results, file contents, messages the apps insert themselves, helper chats,
and the chats of AgentVolley's own jobs.

## Where the chats are

| | Antigravity | Claude Code |
|---|---|---|
| Folder | `~/.gemini/antigravity`, `antigravity-cli`, `antigravity-ide` | `$CLAUDE_CONFIG_DIR` or `~/.claude`, then `projects/*/*.jsonl` |
| Project | `workspace_uris` in `conversation_summaries.db` | the first `cwd` in the file |
| Title | `title` | last `custom-title`, else last `ai-title` |
| Text | `brain/<id>/.system_generated/logs/transcript_full.jsonl`, else `transcript.jsonl` | the file itself |
| Helper chats | `parent_conversation_id` is set | in subfolders, or `isSidechain` |

A chat belongs to the project if its folder is the project, is inside it, or is in another git worktree of it. Without Git, or
if the project is the home folder or above it, only the exact folder counts. *(my call: otherwise a chat opened in the home
folder could read every project.)*

## When something is wrong

- No readable text: the chat is listed as not readable, and search says how many it could not look into.
- A file with entries but no message we recognise: say that an update of the app may have changed the format. Do not guess.
- One of several chat lists is locked or damaged: show the rest, with a warning that chats may be missing.
- One app's storage is missing or broken: the other direction keeps working.

## Approaches

1. **Read the apps' own files (chosen).** Works on finished chats, uses no plan, stores nothing twice. An app update can break it.
2. Ask the other agent. Uses the user's plan and cannot reach finished chats.
3. Keep our own copy through the hooks. Stores private text twice and misses all earlier chats.

## Not included

Normal chats on claude.ai (not in these files), other computers, editing or deleting chats, asking a finished chat something.
