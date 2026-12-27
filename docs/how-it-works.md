# How it works

You do not need any of this to use AgentVolley. It is for the curious, and for contributors.

```mermaid
sequenceDiagram
    participant A as Agent you talk to
    participant V as AgentVolley
    participant B as Other agent
    A->>V: task, allowed paths, checks
    V-->>A: job id, at once
    V->>B: runs in its own git worktree
    A->>V: status?
    V-->>A: current step
    B-->>V: finished, or a question
    V->>V: check scope, run the checks
    V-->>A: patch and check results
    A->>V: accept, or reply with fixes
```

There is no server to keep running. The app starts a small helper, and each job is its own background process that ends with the job.

## What gets checked

| Problem | What AgentVolley does |
|---|---|
| The worker says "done" but the tests fail | Runs the checks itself; the job becomes `checks_failed` |
| The check fails only because a file that Git ignores is missing | Reports a possible false alarm. The lead agent may accept with a reason, which is saved |
| A blocked action was skipped without an error | Adds a warning to the result |
| Files changed outside the allowed paths | The job becomes `out_of_scope`, and the checks are not run |
| A link that leads out of the project, or into `.git` | The same, and `accept` refuses it too, even with `--force` |
| The worker needs a decision | The job becomes `needs_input`, and your reply continues the same conversation |
| The agents disagree | The worker can dispute a fix with evidence. After three rounds the job becomes `needs_human`, and you hear both sides and decide |
| The other agent is slow | Its health is reported as `working`, `quiet` or `stuck`, judged by its actual output |
| The other agent's plan runs out | The job becomes `limit_reached`, with the reset time. The lead agent finishes the work and tells you |
| A job hangs | Stops it at the time limit |

Accepted work goes into your project folder, **never into a commit**. Nothing there changes before that.

## Working on the same project at once

The agent you talk to works in your project folder. The other one gets its own copy, including your uncommitted changes, but without files that Git ignores, such as `.env`. It is told their names, never their content. Accepting combines the two, without a commit, branch or pull request:

| Both changed | What happens |
|---|---|
| Different files, or different parts of a file | Combined automatically, then the checks should run again |
| The same lines | Nothing is applied. The lead agent gets both versions and combines them |
| The same thing, with different ideas | They discuss it, and after three rounds you decide |

## Second opinions

*"Ask Claude to review what you just did."* A review job shows the other agent your current changes, committed or not. It answers `approve` or `changes` with reasons, and it cannot change your files. The agents can then discuss it until they agree, or until you have to decide.

## Does the other one need help?

This is about work in progress, including work you started in a normal chat. Ask Antigravity *"Does Claude need help?"*, or ask Claude *"Does Antigravity need help?"*. The question goes to the other app's chat that is working on this project right now, and its answer comes back.

```mermaid
sequenceDiagram
    participant A as Agent you talk to
    participant V as AgentVolley
    participant H as Hook in other app
    participant B as Busy chat
    A->>V: volley_ask
    V->>V: save question file
    H->>V: between two steps, check for question
    H-->>B: pass on the question
    B->>V: volley_answer
    V-->>A: answer (within 3 minutes)
```

| Outcome | What happens |
|---|---|
| Help is needed | The busy chat picks a separate part and hands it over with `volley_start`. It stays in charge: it checks the result and accepts it |
| No help is needed | The answer comes back and nothing is handed over |
| Nothing is running | You are told so |
| No answer in time | You are told so, never after more than 3 minutes. The busy chat can only answer between two steps, so a long command can make it miss the question |
| Several chats on the project | You get a short list and choose which chat to ask |

A question never changes files and approves nothing, and its text is fixed. The same chat is not asked again within 5 minutes (the last answer is shown again), and there are at most 10 questions per project per hour. Delegated jobs can neither ask nor be asked.

`volley setup` asks first, then adds a small official hook to each app: Claude Code (also inside the Claude desktop app) in `~/.claude/settings.json` for events `UserPromptSubmit`, `PostToolUse`, `PostToolUseFailure`, `Stop` and `SessionEnd`, and Antigravity (app and CLI) in `~/.gemini/config/hooks.json` as entry `agentvolley` for events `PreInvocation` and `Stop`. A backup of the file is made first and everything else in it stays. `volley setup --questions` turns it on without asking, `volley setup --no-questions` takes it out, and `volley setup --remove` takes it out too.

The hook is `src/agentvolley/hook.py`. At each step it notes which chat is working in which folder in `~/.agentvolley/chats` (with the first 80 characters of your message so several chats can be told apart; deleted when the chat finishes its turn, or after about a day if it never reports that), and hands over a waiting question. For Claude Code, the list of several chats shows their titles instead, which `claude agents --json` provides. It adds about 0.2 seconds per step, uses no tokens, and never reads the chat history. A subagent counts as a sign of life of its main chat, but does not change its folder or task. If the hook fails, or its file is gone, the chat simply goes on: the command in the settings always exits with 0, because Claude Code takes the exit code 2 as an order to block your message.

Questions and answers are small files in `~/.agentvolley/questions`. They are deleted at the first new message in any chat after a day, and at once with `--no-questions` or `--remove`. The history of handovers gets the events `asked` and `answered` without any text. The tools `volley_ask` (asks and waits) and `volley_answer` (used by the busy chat) work like the other volley tools and may need to be allowed once in the app.

## Looking up earlier chats

When you ask "What did I discuss with Antigravity about ads?", Claude calls `volley_chats`. It lists the chats about this project, searches them, or reads one in pages. Antigravity does the same with your Claude Code chats. `volley chats antigravity --search ads` does it in a terminal.

`src/agentvolley/chats.py` reads the files in which the apps keep their chats, and only reads them:

| App | Which project | Text |
|---|---|---|
| Antigravity | `conversation_summaries.db` in `~/.gemini/antigravity`, `antigravity-cli` and `antigravity-ide` | `transcript_full.jsonl` of the chat, or `transcript.jsonl` if there is no other |
| Claude Code | The folder in which the chat began | `~/.claude/projects` |

You get your messages and the agent's replies. Left out are what the agent thought, ran and read, messages the apps insert, helper chats, and AgentVolley's own jobs. A chat belongs to the project if it began in its folder, in a folder inside it, or in another git worktree of it. So does a separate project inside its folder. Without Git, or if the project is your home folder, only that exact folder counts.

Limits:

- Normal chats on claude.ai and in Claude Desktop outside Claude Code are not in these files.
- Antigravity keeps no text of some chats, and shortens some long messages. Both are marked.
- The format belongs to the apps. If an update changes it, you are told that the chat cannot be read.

## Who can send, who can receive

| | Sends tasks | Receives tasks | Can ask | Can be asked |
|---|---|---|---|---|
| Claude Code | Yes | Yes | Yes | Yes |
| Claude Desktop | Yes | Through the `claude` command | Yes | No (its normal chat has no hooks; Claude Code inside it can) |
| Antigravity CLI | Yes | Yes | Yes | Yes |
| Antigravity app | Yes | Through the `agy` command | Yes | Yes |

## Commands

The agents do all of this for you. The commands are for looking under the hood.

| Command | Purpose |
|---|---|
| `volley logs` / `volley report` | See the history of handovers, or make a file for a bug report |
| `volley setup` / `volley doctor --live` | Connect the apps, or test both agents |
| `volley setup --project` | Add delegation rules to the project you are in, for the whole team |
| `volley setup --no-auto` / `--remove` | Stop delegating unasked, or undo everything setup did |
| `volley setup --questions` / `--no-questions` | Turn on questions about work in progress without asking, or remove the hooks |
| `volley chats <agent> [id] --search WORDS --page N` | Find and read your earlier chats with `antigravity` or `claude` about this project |
| `volley start <agent> "<goal>" --allow PATH --check CMD` | Give a task to `antigravity` or `claude` |
| `volley review <agent> "<focus>" --since COMMIT` | Get a second opinion on your current changes |
| `volley status [job]` / `volley list` | See progress |
| `volley answer <question> yes "<text>"` | Used by a busy agent whose app does not have the new tool yet, because it was not restarted since an update |
| `volley wait [job]` | Block until the job ends, then print the outcome |
| `volley result [job]` | Files, check results, warnings and patch path |
| `volley reply <job> "<message>"` | Answer a question or ask for fixes. Add `--decide` to settle a disagreement |
| `volley accept <job>` / `volley cancel <job>` | Combine the work with your project folder, or discard it |

Agents get the same actions as MCP tools. Settings and file locations are in [configuration.md](configuration.md).
