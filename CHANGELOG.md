# Changelog

Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). Versions: [Semantic Versioning](https://semver.org).

## [Unreleased]

### Added

- Ask one app what you discussed with the other: "What did I discuss with Antigravity about ads?" It finds your earlier chats about the project and reads the one you choose, in both directions. `volley chats` does the same in a terminal.

### Fixed

- Taking keys out of error messages is no longer slow when a message holds a very long word.

## [0.2.2] - 2026-12-26

Fixes only.

### Security

- Finished work with a link that leads out of the project, or into `.git`, is no longer offered or accepted. Links that stay inside the project keep working.
- The tools refuse input of the wrong type with a clear message, and start no job. Before, a check given as plain text such as `pytest` was run as the commands `p`, `y`, `t` and so on.

### Fixed

- Two jobs that finish at the same time no longer overwrite each other's usage limits.
- On Windows, a line in the history is left out if the file stays locked, instead of being mixed with the lines of another job.
- A job whose own records are damaged ends as `failed` and says why. It no longer stops other jobs from starting.
- An invalid path from Antigravity is refused and no longer ends its session.
- Renaming a file for the worker no longer overwrites a link that points to nothing.
- `volley doctor`, `volley setup` and `volley report` no longer flash up black windows on Windows.
- A user name that is an ordinary word, such as `dev` or `user`, is no longer cut out of error messages in the history. Paths stay hidden.
- The widget no longer checks the mouse while it is hidden.
- The skill text explains that AgentVolley works in both directions, and how to ask whether the other agent needs help.

## [0.2.1] - 2026-12-26

Ask whether the other one needs help.

### Added

- Ask one app whether the other needs help with work in progress, even work you started in a normal chat (*"Does Claude need help?"* or *"Does Antigravity need help?"*). If it does, it hands over a separate part with `volley_start` and stays in charge. `volley setup` asks before adding the official hooks to Claude Code and Antigravity (`--questions` turns them on without asking, `--no-questions` and `--remove` take them out).

### Fixed

- `volley setup --remove` reports what it could not remove, and no longer suggests uninstalling after a problem.
- `volley setup` keeps the permissions of the apps' settings files, and a settings file that is a link stays one.
- `volley doctor` no longer crashes on a settings file it cannot read.

## [0.2.0] - 2026-12-26

A desktop widget for Windows.

### Added

- A small desktop widget for Windows. A dog (Claude) and a balloon (Antigravity) stand on the taskbar and show when a job is running, back, accepted, waiting for your decision or out of plan. It comes with `pip install`, and `volley setup` asks once whether to show it. It says hello when it starts. `volley widget` turns it on, `volley widget --off` turns it off.

## [0.1.2] - 2026-12-25

Fixes from testing with the real apps, in both directions.

### Added

- Antigravity can delete and rename files in a task.
- Workers are told which files Git ignores and are therefore missing from their copy. Antigravity also gets a list of all project files.
- `volley_accept` takes a reason when a check failed only because an ignored file was missing. The reason is saved, and real failures are still refused.
- A history of all handovers in `~/.agentvolley/logs`, one file per month, kept for six months and only on your computer. It never holds prompts, code or file contents. Jobs you already have are included.
- `volley logs` shows it, `volley logs --errors` only the problems, and `volley report` makes one file to share when something is wrong.
- `volley_reply` can set a new time limit.
- `volley setup` and `volley doctor` show a short overview in colour. `--verbose` shows files and paths.
- Running `volley setup` again no longer writes settings that are already right, or a new backup each time.

### Fixed

- A check that failed for want of an ignored file, such as `data.json`, was reported like a real mistake.
- Continuing after a timeout ran into the same time limit again. It now gets twice the time.
- When Claude works for Claude and they cannot agree, both sides are shown.
- Agents save project rules where both agents read them. Run `volley setup` once to update your personal rules.
- Files in `.git` are protected on macOS too when the name is written differently, such as `.GIT`.
- Canceling reports back only once the job's folder is gone, and copies of jobs whose records you deleted are cleared too.
- Empty folders in `~/.agentvolley/worktrees` are cleared on Windows, and finished reviews after a week.
- `volley_list` is much shorter, which saves tokens.

## [0.1.1] - 2026-12-25

The first version on PyPI. The program is the same as 0.1.0.

### Changed

- The README has separate prerequisites and install steps for each system, and a link to the live demo.
- Pull requests are tested on Linux, and releases on Linux and Windows.

## [0.1.0] - 2026-12-25

First release.

### Added

- `volley setup` checks that both agents are installed and signed in, and offers to open the sign-in.
- Delegate tasks from Claude to Antigravity and from Antigravity to Claude.
- Background jobs in separate Git worktrees, with status, wait, reply and cancel.
- Verification: checks, allowed paths, blocked-action warnings and a limit on fix rounds.
- MCP server and `volley` command line, without runtime dependencies.
- `volley setup` for Claude Code, Claude Desktop and Antigravity, and `volley doctor`.
- `volley setup` can let the agents delegate on their own, and `--remove` undoes everything.
- `volley setup --project` adds rules to one project. Setup warns when it runs in a virtual environment.
- Agents can save delegation rules for a project when you agree.
- Usage limits are recognised, with the reset time. Unfinished work can be taken over with `accept --partial`.
- Run a task with Antigravity's `/goal`, `/boost` or `/teamwork`.
- `volley review`: ask the other agent for a second opinion, in both directions.
- Accepting combines the work with changes made in the meantime, even in the same file. Workers also see uncommitted work.
- Health of a running job: working, quiet or stuck.
- Workers can dispute a fix. After three rounds without agreement the user decides.
- `volley setup` without a name connects every app it finds, including the packaged Claude Desktop on Windows.
- `volley wait`, `status` and `result` use the newest job when none is named.

### Fixed

- Finished work was reported as failed when the project's `.gitignore` lists `.volley`.
- `volley doctor` and `volley setup` crashed on Windows during the sign-in check.
- A refused command no longer ends an Antigravity job. It is told to continue with its file tools.
- Setup covers every settings file Claude Desktop may read, and `volley doctor` shows which apps are connected.
- Reviews quote line numbers of the real file, not of the diff.
- A Claude worker no longer loads all your connectors.
- Antigravity starts at once instead of waiting minutes for MCP servers. AgentVolley now uses `agy acp`.
- Antigravity is told not to run commands that are not approved. Trying one ended the run without any work done.
- `volley doctor --live` shows the real error message.

[Unreleased]: https://github.com/vsharm29/agentvolley/compare/v0.2.2...main
[0.2.2]: https://github.com/vsharm29/agentvolley/compare/v0.2.1...v0.2.2
[0.2.1]: https://github.com/vsharm29/agentvolley/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/vsharm29/agentvolley/compare/v0.1.2...v0.2.0
[0.1.2]: https://github.com/vsharm29/agentvolley/compare/v0.1.1...v0.1.2
[0.1.1]: https://github.com/vsharm29/agentvolley/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/vsharm29/agentvolley/releases/tag/v0.1.0
