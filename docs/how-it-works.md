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

## Who can send, who can receive

| | Sends tasks | Receives tasks |
|---|---|---|
| Claude Code | Yes | Yes |
| Claude Desktop | Yes | Through the `claude` command |
| Antigravity CLI | Yes | Yes |
| Antigravity app | Yes | Through the `agy` command |

## Commands

The agents do all of this for you. The commands are for looking under the hood.

| Command | Purpose |
|---|---|
| `volley logs` / `volley report` | See the history of handovers, or make a file for a bug report |
| `volley setup` / `volley doctor --live` | Connect the apps, or test both agents |
| `volley setup --project` | Add delegation rules to the project you are in, for the whole team |
| `volley setup --no-auto` / `--remove` | Stop delegating unasked, or undo everything setup did |
| `volley start <agent> "<goal>" --allow PATH --check CMD` | Give a task to `antigravity` or `claude` |
| `volley review <agent> "<focus>" --since COMMIT` | Get a second opinion on your current changes |
| `volley status [job]` / `volley list` | See progress |
| `volley wait [job]` | Block until the job ends, then print the outcome |
| `volley result [job]` | Files, check results, warnings and patch path |
| `volley reply <job> "<message>"` | Answer a question or ask for fixes. Add `--decide` to settle a disagreement |
| `volley accept <job>` / `volley cancel <job>` | Combine the work with your project folder, or discard it |

Agents get the same actions as MCP tools. Settings and file locations are in [configuration.md](configuration.md).
