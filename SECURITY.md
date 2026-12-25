# Security

## Reporting a vulnerability

Please do not open a public issue. Use **Security > Report a vulnerability** on the GitHub repository. Include the version, your operating system and steps to reproduce. Only the latest release is supported.

## What to know before using it

AgentVolley reduces mistakes. It is **not a sandbox**.

| Risk | Detail |
|---|---|
| Checks run on your computer | They are shell commands chosen by the calling agent, run with your permissions. They execute code the worker just wrote. Look at them before approving `volley_start`. |
| A worktree is not isolation | It keeps changes apart. It does not stop a process from reading or writing elsewhere. Limits on the worker come from the agent's own permission settings. |
| A worker can weaken tests | Use allowed paths that leave the tests out, and review the patch. |
| Untrusted repositories | Their files can contain instructions aimed at AI agents. Do not delegate work in a repository you do not trust. |
| Logs | Tasks, agent output and patches are stored unencrypted in `~/.agentvolley/jobs`. They can contain anything the agent read. The history in `~/.agentvolley/logs` holds no prompts or code, and nothing is ever sent. |

When Antigravity asks for permission, AgentVolley allows only file work inside the job's worktree and refuses the rest. A Claude worker starts without your connectors and MCP servers. It uses `acceptEdits` / `accept-edits` mode and never passes the flags that skip all permission checks. For stronger isolation, run everything inside a container or virtual machine.
