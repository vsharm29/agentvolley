# Troubleshooting

Start with `volley doctor`. It shows what is installed, signed in and connected. `volley doctor --live` also sends one tiny message to each agent.

## Antigravity shows no progress for several minutes

AgentVolley talks to Antigravity through `agy acp`, which starts working while your MCP servers are still loading. If you set `VOLLEY_AGY_PRINT=1`, it uses `agy -p` instead. That waits for every MCP server first, up to 5 minutes for one that does not answer ([known `agy` problem](https://github.com/google-antigravity/antigravity-cli/issues/2614)).

If a job is still slow without that setting, please open an issue and include your `agy --version`.

## "Blocked actions"

Antigravity asked to do something that is not approved, and AgentVolley refused. It only allows file work inside the job's own worktree. Shell commands are refused, and your checks are run by AgentVolley itself.

If a task really needs commands, approve specific ones under `permissions.allow` in `~/.gemini/antigravity-cli/settings.json`, then set `VOLLEY_AGY_COMMANDS=1`. Avoid approving everything.

## The app does not know AgentVolley

Run `volley doctor` and look at *Connections*. If it says `NOT CONNECTED`, quit the app completely, run `volley setup`, and then open it again. Claude Desktop can overwrite its settings file while it is running.

If an agent starts to control the mouse or another app instead of using the `volley_` tools, stop it: the tools are not connected in that chat.

## AgentVolley disappeared from the apps

It was probably installed in a virtual environment that has been deleted or moved. Install it with `pipx` or `uv tool`, then run `volley setup` again.

## "Not logged in"

Run `volley setup`. It checks both sign-ins and offers to open the missing one. By hand: `claude auth login` or `agy acp --login`. The desktop apps have their own sign-in, so being signed in there is not enough.

## A job is `lost`

The computer restarted or slept for a long time. Start the task again.
