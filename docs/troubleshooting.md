# Troubleshooting

Start with `volley doctor --live`. It sends one tiny prompt to each agent.

## Antigravity shows no progress for several minutes

`agy` can wait up to 5 minutes at startup for an MCP server that does not answer, before it does any work. This is a [known `agy` problem](https://github.com/google-antigravity/antigravity-cli/issues/2614), and it affects servers marked as disabled too. The job continues afterwards.

To avoid the wait:

1. Run `agy mcp list` and look for servers you no longer use or that do not connect.
2. Back up `~/.gemini/config/mcp_config.json`.
3. Remove each of those servers with `agy mcp remove <name>`.

## "Blocked actions: command"

Antigravity tried to run a shell command that is not approved in its settings. This ends its run, even though it reports success. AgentVolley tells it not to do that and runs your checks itself.

If a task really needs commands, approve specific ones under `permissions.allow` in `~/.gemini/antigravity-cli/settings.json`, then set `VOLLEY_AGY_COMMANDS=1`. Avoid approving everything.

## "Not logged in"

Run `claude` or `agy` once in a terminal and sign in. The desktop apps have their own sign-in, so being signed in there is not enough.

## A job is `lost`

The computer restarted or slept for a long time. Start the task again.
