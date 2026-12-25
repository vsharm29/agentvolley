# Changelog

Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). Versions: [Semantic Versioning](https://semver.org).

## [Unreleased]

### Added

- Delegate tasks from Claude to Antigravity and from Antigravity to Claude.
- Background jobs in separate Git worktrees, with status, wait, reply and cancel.
- Verification: checks, allowed paths, blocked-action warnings and a limit on fix rounds.
- MCP server and `volley` command line, without runtime dependencies.
- `volley setup` for Claude Code, Claude Desktop and Antigravity, and `volley doctor`.
- `volley wait`, `status` and `result` use the newest job when none is named.

### Fixed

- Antigravity is told not to run commands that are not approved. Trying one ended the run without any work done.
- `volley doctor --live` shows the real error message, and waits long enough for a slow `agy` start.
