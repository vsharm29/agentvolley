---
name: agentvolley
description: Delegate a self-contained coding task to Antigravity in the background and verify the result. Use when the user says to ask, delegate to or hand over to Antigravity, or when UI, boilerplate, tests or bulk edits can run in parallel with your own work.
---

# Delegate with AgentVolley

1. **Decide.** Delegate self-contained work. Keep architecture, security and risky business logic. Do very small edits yourself.
2. **Start.** Call `volley_start`. The worker cannot see this chat, so put everything it needs in `goal`. Always set `allowed_paths` and `checks`. Install dependencies in the check if needed (`npm ci && npm test`).
3. **Get notified.** Run `volley wait JOB_ID` as a background shell command. It exits when the job ends. Then continue your own work, and do not poll.
4. **Review.** Call `volley_result` and read the patch. Do not read the event log unless something is unclear. The worker's summary is a claim, not proof.
5. **Decide again.**
   - Good: `volley_accept`. This stages the changes and does not commit.
   - Needs work: `volley_reply` with specific fixes.
   - `needs_input`: answer with `volley_reply`, or ask the user if you do not know.
   - After two fix rounds: stop and ask the user.
6. **Report** what changed, which checks passed and any warnings.
