<p align="center">
  <img src="docs/images/hero.svg" alt="AgentVolley. Claude and Antigravity build your project together." width="100%">
</p>

<p align="center">
  <a href="https://pypi.org/project/agentvolley/"><img src="https://img.shields.io/pypi/v/agentvolley?color=1d4ed8&label=pypi" alt="PyPI version"></a>
  <a href="https://github.com/vsharm29/agentvolley/actions/workflows/test.yml"><img src="https://github.com/vsharm29/agentvolley/actions/workflows/test.yml/badge.svg?branch=main" alt="Tests"></a>
  <img src="https://img.shields.io/badge/python-3.10+-1d4ed8" alt="Python 3.10 or newer">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-1d4ed8" alt="MIT license"></a>
</p>

<p align="center">
  <b>Stop copying prompts between two AI apps.</b><br>
  Ask one. It gives part of the work to the other, checks it, and hands you the result.
</p>

## Prerequisites

- [Python](https://www.python.org/downloads/) 3.10 or newer
- [Git](https://git-scm.com/downloads)
- A Claude account and a Google Antigravity account

## Installation

### 1. Install AgentVolley

**Windows**

```
pip install agentvolley
```

**macOS and Linux** (with [pipx](https://pipx.pypa.io/stable/installation/))

```
pipx install agentvolley
```

### 2. Connect your apps

```
volley setup
```

This connects Claude and Antigravity, and helps you sign in to both. It also asks before letting one app ask the other if it needs help. On Windows, it also offers the desktop widget.

### 3. Restart Claude and Antigravity

Quit both apps completely, then open them again. Closing the window is not enough.

## Example

Open a project that uses Git, and send this prompt to Claude:

```
Build an interactive 3D solar system that shows where the planets really are on any date. Add tests.
```

<a href="https://vsharm29.github.io/agentvolley/examples/solar-system/"><img src="docs/images/demo.gif" alt="A request is typed in Claude. Claude and Antigravity split it, Claude sends back six faults, and the finished solar system runs." width="100%"></a>

**[Open the live demo](https://vsharm29.github.io/agentvolley/examples/solar-system/)**

| Claude | Antigravity |
|---|---|
| Worked out the planet positions, from NASA data | Built the whole page: 3D, planets, timeline |
| Wrote 10 tests, checked against real sky events | Fixed the six faults Claude found |
| Tested the page and sent it back once | |

See the [source code and full prompts](examples/solar-system).

## Usage

Ask Claude or Antigravity in plain language. There are no commands to learn.

| Task | Example prompt |
|---|---|
| Share a large task | *Build a booking page with tests.* |
| Choose who does the work | *Have Antigravity build the settings page.* |
| Get a second opinion | *Ask Claude to review what you just did.* |
| Help with work in progress | *Does Claude need help?* |
| Check progress | *What is the status of the Antigravity task?* |
| Set a project rule | *Never give the payment code to Antigravity.* |

It works in both directions, in **Claude Code**, **Claude Desktop** and **Antigravity**.

## Features

- **Uses both plans.** Antigravity handles pages and long tasks, and Claude keeps its usage for the difficult parts.
- **Works in parallel.** The second agent has its own copy of the project, so the two never overwrite each other.
- **Checks the work.** Results are tested before they reach your project, and sent back if something is wrong.
- **Offers help.** Ask one app whether the other needs help with work in progress, even work you started yourself.
- **Keeps you in control.** Nothing is committed for you. If the agents still disagree after three rounds, they ask you.
- **Handles usage limits.** If one plan runs out, the other agent finishes the task and tells you.

## Desktop widget

<img src="docs/images/widget.png" alt="A dog holding a tennis ball and a pink balloon. The dog says: Got it, got it! Work is back." width="372">

On Windows, a dog (Claude) and a balloon (Antigravity) stand on your taskbar. They show when a task is running, when work is back, and when you need to decide something. `volley widget` turns them on, and `volley widget --off` turns them off.

## FAQ

<details>
<summary><b>Is it free?</b></summary>

Yes. AgentVolley uses the Claude and Antigravity plans you already have, and never buys anything.
</details>

<details>
<summary><b>Is it safe?</b></summary>

It uses the official tools with your own sign-in, and never sees your passwords. It does let AI agents write code and run tests on your computer, so use it in projects you trust and look at the result before you commit. More in [security](SECURITY.md).
</details>

<details>
<summary><b>What if it does not work?</b></summary>

Run `volley doctor`. It shows what is connected and whether you are signed in. The usual causes:

- The app was only closed, not quit. Quit it completely and open it again.
- `volley` is not found: open a new terminal, or run `python -m agentvolley setup`.
- Not signed in: run `volley setup` again. The desktop apps have their own sign-in, so being signed in there is not enough.

Still stuck? See [troubleshooting](docs/troubleshooting.md) or [open an issue](https://github.com/vsharm29/agentvolley/issues). `volley report` makes a file you can add to it, or give to your own agent to find the problem.
</details>

<details>
<summary><b>Can I see what was handed over?</b></summary>

Yes. `volley logs` shows the history, and `volley logs --errors` only the problems. It stays on your computer, and never holds your prompts or your code.
</details>

<details>
<summary><b>Can one app see what I discussed with the other?</b></summary>

Yes, if you ask for it. Say "What did I discuss with Antigravity about the login page?" in Claude, or the same about Claude in Antigravity. It finds the chats about this project that fit. If there are several, you choose which one to read. Nothing is changed or copied. The app you ask sends what it reads to its AI model, like everything else in that chat. Passwords and keys are hidden, but no filter is perfect.
</details>

<details>
<summary><b>How do I update it?</b></summary>

Quit Claude and Antigravity. Run `pip install --upgrade agentvolley` on Windows or `pipx upgrade agentvolley` on macOS and Linux, then `volley setup`.
</details>

<details>
<summary><b>How do I remove it?</b></summary>

Run `volley setup --remove`, then `pip uninstall agentvolley` on Windows or `pipx uninstall agentvolley` on macOS and Linux.
</details>

<details>
<summary><b>How does it work inside?</b></summary>

Read [how it works](docs/how-it-works.md) and [all settings](docs/configuration.md).
</details>

## Contributing

This is an early version, so bug reports are very welcome. See the [contributing guide](CONTRIBUTING.md). If AgentVolley saves you some copying and pasting, a star helps others find it.

<sub>[MIT license](LICENSE). An independent project, not affiliated with or endorsed by Anthropic or Google. Claude and Antigravity are trademarks of their owners.</sub>
