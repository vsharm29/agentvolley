# Troubleshooting

Start with `volley doctor --live`. It sends one tiny prompt to each agent.

## Antigravity shows no progress for several minutes

AgentVolley talks to Antigravity through `agy acp`, which starts working while your MCP servers are still loading. If you set `VOLLEY_AGY_PRINT=1`, it uses `agy -p` instead. That waits for every MCP server first, up to 5 minutes for one that does not answer ([known `agy` problem](https://github.com/google-antigravity/antigravity-cli/issues/2614)).

If a job is still slow without that setting, please open an issue and include your `agy --version`.

## "Blocked actions"

Antigravity asked to do something that is not approved, and AgentVolley refused. It only allows file work inside the job's own worktree. Shell commands are refused, and your checks are run by AgentVolley itself.

If a task really needs commands, approve specific ones under `permissions.allow` in `~/.gemini/antigravity-cli/settings.json`, then set `VOLLEY_AGY_COMMANDS=1`. Avoid approving everything.

## AgentVolley disappeared from the apps

It was probably installed in a virtual environment that has been deleted or moved. Install it with `pipx` or `uv tool`, then run `volley setup` again.

## "Not logged in"

Run `claude` or `agy` once in a terminal and sign in. The desktop apps have their own sign-in, so being signed in there is not enough.

## A job is `lost`

The computer restarted or slept for a long time. Start the task again.
