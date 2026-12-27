# AgentVolley

## What this is

AgentVolley lets Claude and Antigravity hand coding tasks and reviews to each other. Each job runs in the background in its own git worktree, and nothing enters the user's project until accepted.

## Commands

- Install for development: `pip install -e . ruff`
- Run all tests: `python -m unittest discover -s tests`
- Run one test: `python -m unittest tests.test_volley.Case.NAME`
- Lint: `ruff check .`
- Test the widget: `node --test tests/moods.test.mjs` in `widget/`, `cargo test --locked` in `widget/src-tauri/`
- Build the widget: `cargo build --release --features tauri/custom-protocol` in `widget/src-tauri/`

## Where things are

- `src/agentvolley/__init__.py`: holds `__version__`, the only place the version lives.
- `src/agentvolley/__main__.py`: entry point for `python -m agentvolley`.
- `src/agentvolley/acp.py`: drives `agy acp` (JSON-RPC over stdio) and limits file actions to the worktree.
- `src/agentvolley/agents.py`: builds agent commands, recognises sign-out text, and reads agent output.
- `src/agentvolley/ask.py`: questions to the chat that is working in the other app.
- `src/agentvolley/chats.py`: finds and reads the earlier chats of both apps, for `volley_chats`. Only reads, and never logs their text.
- `src/agentvolley/cli.py`: `volley` CLI, including `setup` and `doctor`.
- `src/agentvolley/core.py`: manages jobs (`start`, `review`, `status`, `wait`, `result`, `reply`, `cancel`, `accept`) using plain files and git worktrees.
- `src/agentvolley/hook.py`: script the apps run at each step; stands alone and must stay fast.
- `src/agentvolley/hooks.py`: adds and removes our hooks in the apps' settings.
- `src/agentvolley/limits.py`: detects usage limits and stores reset times in `limits.json`.
- `src/agentvolley/log.py`: history of handovers in monthly files, `volley logs` and `volley report`. Never log prompts, code or file contents.
- `src/agentvolley/mcp.py`: minimal stdio MCP server exposing the `volley_*` tools.
- `src/agentvolley/rules.py`: manages marked delegation-rule blocks in personal and project instruction files.
- `src/agentvolley/runner.py`: detached process that runs one job round, snapshots changes, and runs checks.
- `src/agentvolley/widget.py`: installs, starts and stops the desktop widget (`volley widget`).
- `.github/windows-wheel.sh`: builds the Windows package with the widget inside. Used by pull requests and releases.
- `widget/`: source of the desktop widget for Windows (Tauri). Only the finished program goes into the Windows package. It only reads `~/.agentvolley`. `ui/moods.mjs` decides what to show.
- `tests/fake_agent.py`: stand-in for `agy` and `claude` used by the tests.
- `tests/test_ask.py`: tests for `ask.py`.
- `tests/test_chats.py`: tests for `chats.py`, with made-up chats.
- `tests/test_hook.py`: tests for `hook.py`.

## Rules

- No runtime dependencies in the Python package (`dependencies = []` in `pyproject.toml`).
- Python 3.10 or newer.
- Must work on Windows, macOS and Linux (handle paths, case/trailing dots, open files and line endings).
- Tests use `tests/fake_agent.py` and never real accounts.
- Add a test for each change in behaviour.
- Add user-visible changes to `CHANGELOG.md` under *Unreleased*.
- Keep `README.md` free of technical details; put internals in `docs/`.
- Never write to a user's project files except through `accept` (`rules.py` writes only marked delegation blocks when asked).
- Never commit for the user.
- Keep the version only in `src/agentvolley/__init__.py`.

## Git

- Work on a branch (`feat/`, `fix/`, `docs/` or `chore/`); `main` only takes pull requests.
- Pull requests are squash-merged, so write the PR title like `fix: stop child processes on Windows`.
