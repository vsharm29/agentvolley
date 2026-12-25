# AgentVolley

**Claude and Antigravity work on your project together. You just ask.**

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE) ![Status: alpha](https://img.shields.io/badge/status-alpha-orange.svg)

Do you pay for both Claude and Antigravity, and copy prompts from one to the other? AgentVolley lets them hand work to each other, check it, and bring it back to you.

> **You:** Build a small sales dashboard with sample data and tests.
>
> **Claude** writes the data script and the tests. Meanwhile **Antigravity** builds the page. Claude checks it, puts everything together and tells you it is done.

![A sales dashboard that Claude and Antigravity built together](docs/images/dashboard.png)

*Made from that one request, in about three minutes.*

## Why use it

- **Use both plans.** Let Antigravity do the pages and tests, and save your Claude usage for the hard parts.
- **Faster.** Both work at the same time.
- **A second opinion.** One agent can review what the other one built.
- **You stay in charge.** Nothing is committed for you. If the two cannot agree, they ask you.

## Install

**1. Have these ready**

| You need | Where to get it |
|---|---|
| Python 3.10 or newer | [python.org](https://www.python.org/downloads/). On Windows, tick *Add python.exe to PATH* |
| Git | [git-scm.com](https://git-scm.com/downloads) |
| Claude and Antigravity | An account for each. Setup tells you if a command line tool is missing, and how to get it |

**2. Install AgentVolley**, once for your computer. It works with projects in any language.

Windows:

```
pip install git+https://github.com/vsharm29/agentvolley
```

Mac and Linux:

```
pipx install git+https://github.com/vsharm29/agentvolley
```

**3. Run the setup**

```
volley setup
```

It connects your apps, checks that you are signed in to both, and offers to open the sign-in if you are not.

**4. Quit Claude and Antigravity completely, and open them again.** Closing the window is not enough.

That's all. You will not need the terminal again.

## Use it

Open a project (a folder with Git) and talk to Claude or Antigravity as usual.

| What you want | Say something like |
|---|---|
| Give a task to the other agent | *Have Antigravity build the settings page.* |
| Let them share a big task | *Build a booking page with tests.* They split it when it helps |
| Get a second opinion | *Ask Claude to review what you just did.* |
| See how it is going | *How far is Antigravity?* |
| Set a rule for this project | *Never give the payment code to Antigravity.* |
| Use an Antigravity command | *Have Antigravity fix the slow search. Use goal.* |

It works in both directions, in Claude Code, Claude Desktop and Antigravity.

**Good to know**

- Your changes are never committed. Look at them, then commit when you are happy.
- For long tasks, Claude Code is better than a normal Claude chat, because it can continue by itself when the other agent is done.
- If one plan runs out, the other agent finishes the work and tells you.

## Something is not working?

Run this. It shows what is connected and whether you are signed in:

```
volley doctor
```

| Problem | Try this |
|---|---|
| `volley` is not found | Open a new terminal. If that does not help: `python -m agentvolley setup` |
| The agent does not know AgentVolley | Quit the app completely, run `volley setup`, and open it again |
| "Not signed in" | Run `volley setup` and let it open the sign-in. The desktop app has its own sign-in, so being signed in there is not enough |

There is more in [troubleshooting](docs/troubleshooting.md). Still stuck? [Open an issue](https://github.com/vsharm29/agentvolley/issues).

**To remove it:** run `volley setup --remove`, then `pip uninstall agentvolley` (or `pipx uninstall agentvolley`).

## Is it safe?

AgentVolley uses the official Claude and Antigravity tools with your own accounts. It never sees your passwords, and never buys anything.

It does let AI agents write code and run tests on your computer. Use it only in projects you trust, look at the result before you commit, and keep it away from anything that moves real money. See [security](SECURITY.md).

This is an early version, so expect a few rough edges.

## More

- [How it works](docs/how-it-works.md)
- [Settings](docs/configuration.md)
- [Contributing](CONTRIBUTING.md) and [changes](CHANGELOG.md)

[MIT license](LICENSE). An independent project, not affiliated with or endorsed by Anthropic or Google. Claude and Antigravity are trademarks of their owners.
