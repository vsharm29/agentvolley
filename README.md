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

<p align="center">
  <img src="docs/images/demo.gif" alt="A request is typed in Claude. Claude and Antigravity split it, Claude sends back six faults, and the finished solar system runs." width="100%">
</p>

## Install

```
pip install agentvolley
volley setup
```

Setup connects your apps and helps you sign in. Then **quit Claude and Antigravity completely, and open them again.**

You need [Python 3.10+](https://www.python.org/downloads/), [Git](https://git-scm.com/downloads), and an account for both Claude and Antigravity. On Mac and Linux, use `pipx install agentvolley`.

## Try it

In a project folder with Git, paste this into Claude:

```
Build an interactive 3D solar system that shows where the planets really are on any date. Add tests.
```

**This is what came back:**

<a href="examples/solar-system"><img src="docs/images/solar-system.jpg" alt="A 3D solar system with all eight planets, their orbits, a timeline, and a card with facts about Saturn" width="100%"></a>

| Claude | Antigravity |
|---|---|
| Worked out the planet positions, from NASA data | Built the whole page: 3D, planets, timeline |
| Wrote 10 tests, checked against real sky events | Fixed the six faults Claude found |
| Tested the page and sent it back once | |

No libraries, no build step. See [the code and the exact prompts](examples/solar-system).

## What to say

There are no commands to learn. Talk to Claude or Antigravity as you always do.

| You want | Say |
|---|---|
| A big task shared | *Build a booking page with tests.* |
| To choose who does what | *Have Antigravity build the settings page.* |
| A second opinion | *Ask Claude to review what you just did.* |
| An update | *How far is Antigravity?* |
| A rule for this project | *Never give the payment code to Antigravity.* |

It works in both directions, in **Claude Code**, **Claude Desktop** and **Antigravity**.

## Why use both

- **Get more from both plans.** Antigravity takes the pages and the long jobs. Claude keeps its usage for the hard parts.
- **Two at once.** The second agent works in its own copy, so nobody overwrites anybody.
- **"Done" means tested.** The work is checked before it reaches your folder, and goes back if it is wrong.
- **You decide.** Nothing is ever committed for you. If they still disagree after three rounds, they ask you.
- **One plan runs out?** The other one finishes, and tells you.

## Questions

<details>
<summary><b>Does it cost anything?</b></summary>

AgentVolley is free. It uses the Claude and Antigravity plans you already have, and never buys anything.
</details>

<details>
<summary><b>Is it safe?</b></summary>

It uses the official tools with your own sign-in, and never sees your passwords. It does let AI agents write code and run tests on your computer, so use it in projects you trust and look at the result before you commit. More in [security](SECURITY.md).
</details>

<details>
<summary><b>It is not working. What now?</b></summary>

Run `volley doctor`. It shows what is connected and whether you are signed in. The usual causes:

- The app was only closed, not quit. Quit it completely and open it again.
- `volley` is not found: open a new terminal, or run `python -m agentvolley setup`.
- Not signed in: run `volley setup` again. The desktop apps have their own sign-in, so being signed in there is not enough.

Still stuck? See [troubleshooting](docs/troubleshooting.md) or [open an issue](https://github.com/vsharm29/agentvolley/issues).
</details>

<details>
<summary><b>How do I remove it?</b></summary>

`volley setup --remove`, then `pip uninstall agentvolley`.
</details>

<details>
<summary><b>How does it work inside?</b></summary>

Read [how it works](docs/how-it-works.md) and [all settings](docs/configuration.md).
</details>

## Help out

This is an early version, so bug reports are very welcome. Start with [contributing](CONTRIBUTING.md). If AgentVolley saves you some copying and pasting, a star helps others find it.

<sub>[MIT license](LICENSE). An independent project, not affiliated with or endorsed by Anthropic or Google. Claude and Antigravity are trademarks of their owners.</sub>
