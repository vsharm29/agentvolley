# Example: rules for delegation

You do not need to copy this. Tell Claude or Antigravity what you want, and say yes when it asks to remember it.
This shows the kind of rules that work well in the `AGENTS.md` of a project.

## Working with AgentVolley

- Small tasks: do them yourself.
- Give to Antigravity: pages and components, tests, boilerplate, bulk edits.
- Keep with Claude: architecture, security, and everything in `src/orders/`.
- Never delegate: database migrations and anything that touches real money.
- Before finishing a change to `src/orders/`, ask the other agent for a review.
- Checks to use: `pytest -q`
