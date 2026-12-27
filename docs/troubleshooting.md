# Troubleshooting

Start with `volley doctor`. It shows what is installed, signed in and connected. `volley doctor --live` also sends one tiny message to each agent, and `--verbose` shows files and paths.

## Antigravity shows no progress for several minutes

AgentVolley talks to Antigravity through `agy acp`, which starts working while your MCP servers are still loading. If you set `VOLLEY_AGY_PRINT=1`, it uses `agy -p` instead. That waits for every MCP server first, up to 5 minutes for one that does not answer ([known `agy` problem](https://github.com/google-antigravity/antigravity-cli/issues/2614)).

If a job is still slow without that setting, please open an issue and include your `agy --version`.

## "Blocked actions"

Antigravity asked to do something that is not approved, and AgentVolley refused. It only allows file work inside the job's own worktree. Shell commands are refused, and your checks are run by AgentVolley itself.

If a task really needs commands, approve specific ones under `permissions.allow` in `~/.gemini/antigravity-cli/settings.json`, then set `VOLLEY_AGY_COMMANDS=1`. Avoid approving everything.

## Antigravity does not answer while the other agent works

It puts your message in a queue until the background task ends. Press the arrow next to the queued message to get an answer at once.

## A check fails although the code is right

The worker's copy does not have files that Git ignores (data, settings, installed packages). If a check needs one, the result says that it may be a false alarm. Let the check create or install what it needs (`npm ci && npm test`), or ask the agent to run it in your project.

## The app does not know AgentVolley

Run `volley doctor` and look at *Apps*. If it says *Not connected*, quit the app completely, run `volley setup`, and then open it again. Claude Desktop can overwrite its settings file while it is running.

If an agent starts to control the mouse or another app instead of using the `volley_` tools, stop it: the tools are not connected in that chat.

## AgentVolley disappeared from the apps

It was probably installed in a virtual environment that has been deleted or moved. Install it with `pipx` or `uv tool`, then run `volley setup` again.

## "Not logged in"

Run `volley setup`. It checks both sign-ins and offers to open the missing one. By hand: `claude auth login` or `agy acp --login`. The desktop apps have their own sign-in, so being signed in there is not enough.

## A job is `lost`

The computer restarted or slept for a long time. Start the task again.

## `volley doctor` says that asking for help is broken

The hook in the app's settings points to a Python or a script that is gone, for example because AgentVolley was moved or uninstalled without `volley setup --remove`. Your chats go on normally. Run `volley setup` to repair it. If it says that the settings cannot be read, fix that file first.

## It says that nothing is running, but the other one is working

Possible reasons:

- You did not agree to the hook during setup. Run `volley setup` (or `volley setup --questions`) to add it.
- The app was not restarted after setup. Quit it completely and open it again.
- The chat is open in another folder.
- The other chat is waiting for you, not working on a turn.
- Its last sign of life was more than 30 minutes ago.

## An earlier chat is missing or cannot be read

- It began in another folder. Only chats about the project you are in are shown.
- It is a normal chat on claude.ai or in Claude Desktop. Only Claude Code chats can be read.
- "An update of the app may have changed it": the app keeps its chats in a new way. Update AgentVolley, or [open an issue](https://github.com/vsharm29/agentvolley/issues).
- "This chat is about another project": the app is working in a different folder. Ask in a chat that is open in this project.

## The other one did not answer in time

A busy chat can only answer between two steps. It was probably inside a long step, or waiting for a permission click. Ask again once it moves on.

If you pressed Stop in an Antigravity chat, it still counts as working for up to 30 minutes, because Antigravity does not report the stop. Send that chat a new message, or wait. When you get a list of several chats, it says how long ago each one did its last step.
