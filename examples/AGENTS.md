# Example: rules for delegation

Copy the section below into the `AGENTS.md` of your project and adapt it. Antigravity reads `AGENTS.md`.
For Claude Code, add a line with `@AGENTS.md` to `CLAUDE.md`, so both follow the same rules.

## Working with AgentVolley

- Small tasks: do them yourself.
- Give to Antigravity: pages and components, tests, boilerplate, bulk edits.
- Keep with Claude: architecture, security, and everything in `src/orders/`.
- Never delegate: database migrations and anything that touches real money.
- Before finishing a change to `src/orders/`, ask the other agent for a review.
- Checks to use: `pytest -q`
