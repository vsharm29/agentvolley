"""How to launch each agent, and how to read what it prints."""
import json
import os
import re
import shutil
from pathlib import Path

AGENTS = ("antigravity", "claude")
# One fixed line with no shell metacharacters. The real task is in a file, so
# length limits and quoting rules (Windows .cmd shims especially) never matter.
PROMPT = "Read the file .volley/task.md in the current directory and carry out the task it describes."
# Antigravity's own commands that make sense for a job nobody is watching.
# Left out on purpose: /plan and /grill-me need a person, /schedule outlives the job.
COMMANDS = ("goal", "boost", "teamwork")
_BINARY = {"antigravity": "agy", "claude": "claude"}
_OVERRIDE = {"antigravity": "VOLLEY_AGY_CMD", "claude": "VOLLEY_CLAUDE_CMD"}


def base_command(agent):
    """Argv prefix for an agent, or None if it is not installed."""
    override = os.environ.get(_OVERRIDE[agent])
    if override:
        return json.loads(override) if override.lstrip().startswith("[") else [override]
    found = shutil.which(_BINARY[agent])
    if not found:  # desktop apps may start us with a shorter PATH than your terminal has
        name = _BINARY[agent] + (".exe" if os.name == "nt" else "")
        folders = [Path.home() / ".local" / "bin", Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "agy" / "bin"]
        found = next((str(f / name) for f in folders if (f / name).is_file()), None)
    return [found] if found else None


# Said in the first message, because agy may ask for a command while it is still opening the task.
FILES_ONLY = " Use only your file tools. Do not run any shell command, not even to list files, because it will be refused."
CONTINUE = "That was refused, as expected: commands and other tools that need approval are not available here." + FILES_ONLY \
    + " Continue the task from .volley/task.md now and finish it, then write .volley/result.md."


INSTALL = {
    "antigravity": ("irm https://antigravity.google/cli/install.ps1 | iex" if os.name == "nt"
                    else "curl -fsSL https://antigravity.google/cli/install.sh | bash"),
    "claude": ("irm https://claude.ai/install.ps1 | iex" if os.name == "nt"
               else "curl -fsSL https://claude.ai/install.sh | bash"),
}
LOGIN = {"antigravity": ["acp", "--login"], "claude": ["auth", "login"]}
_SIGNED_OUT = re.compile(r"not logged in|please run /login|authentication required|not signed in|oauth token has expired", re.I)


def login_command(agent):
    return " ".join([_BINARY[agent]] + LOGIN[agent])


def signed_out(text):
    return bool(text and _SIGNED_OUT.search(text))


def prompt(agent, command=None):
    text = PROMPT + (FILES_ONLY if agent == "antigravity" and not os.environ.get("VOLLEY_AGY_COMMANDS") else "")
    return "/%s %s" % (command, text) if command else text


def uses_acp(agent):
    return agent == "antigravity" and os.environ.get("VOLLEY_AGY_PRINT") != "1"


def build_command(agent, timeout_minutes, session=None, model=None, command=None):
    base = base_command(agent)
    if not base:
        raise RuntimeError("'%s' was not found on PATH. Install it and sign in once." % _BINARY[agent])
    if model and not re.fullmatch(r"[A-Za-z0-9._:\[\]-]+", model):
        raise ValueError("invalid model name")
    if session and not re.fullmatch(r"[A-Za-z0-9._:-]+", session):
        raise ValueError("invalid session id")
    if uses_acp(agent):
        return base + ["acp"]
    if agent == "antigravity":
        cmd = base + ["--output-format", "stream-json", "--mode", "accept-edits",
                      "--print-timeout", "%dm" % timeout_minutes]
        if session:
            cmd += ["--conversation", session]
    else:
        cmd = base + ["--output-format", "stream-json", "--verbose", "--permission-mode", "acceptEdits"]
        if os.environ.get("VOLLEY_CLAUDE_MCP") != "1":
            cmd.append("--strict-mcp-config")  # a job needs no mail or other connectors, and they cost tokens
        if session:
            cmd += ["--resume", session]
    if model:
        cmd += ["--model", model]
    return cmd + ["-p", prompt(agent, command)]


def _dig(obj, *names):
    """First non-empty value stored under any of `names`, at any depth."""
    stack = [obj]
    while stack:
        cur = stack.pop(0)
        if isinstance(cur, dict):
            for name in names:
                if cur.get(name) not in (None, "", [], {}):
                    return cur[name]
            stack.extend(cur.values())
        elif isinstance(cur, list):
            stack.extend(cur)
    return None


def answer(text):
    """The readable part of a one-shot JSON reply, or the text itself."""
    try:
        found = _dig(json.loads(text), "result", "response", "error")
    except ValueError:
        found = None
    return str(found or text).strip()


def _claude_tools(event):
    message = event.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    return [b for b in content if isinstance(b, dict) and b.get("type") == "tool_use"] if isinstance(content, list) else []


class Reader:
    """Folds an event stream into the few facts a caller needs."""

    def __init__(self, agent):
        self.agent = agent
        self.session = None
        self.step = "starting"
        self.steps = 0
        self.final = None
        self.ok = None
        self.error = None
        self.blocked = []
        self.limit = None  # set when the agent's plan is used up
        self.commands = None  # slash commands the agent says it has

    def feed(self, line):
        try:
            event = json.loads(line)
        except ValueError:
            return
        if not isinstance(event, dict):
            return
        kind = event.get("type") or event.get("event")
        session = _dig(event, "session_id" if self.agent == "claude" else "conversation_id")
        if isinstance(session, str):
            self.session = session
        if kind == "rate_limit_event":
            info = event.get("rate_limit_info") or {}
            if info.get("status") == "rejected":
                self.limit = {"text": "usage limit reached", "resets_at": info.get("resetsAt")}
            elif info.get("status") in ("allowed", "allowed_warning"):
                self.limit = None
        if kind == "result":
            self._result(event)
        elif self.agent == "claude":
            for block in _claude_tools(event):
                self.saw_tool(block.get("name"), block.get("input"))
        else:
            tool = _dig(event, "tool_info")
            if isinstance(tool, dict):
                state = _dig(event, "state")
                if state not in ("DONE", "ERROR"):
                    self.saw_tool(tool.get("name"), tool.get("parameters"))
                error = tool.get("error")
                if error and re.search(r"denied|permission|approv", json.dumps(error), re.I):
                    self.blocked.append(str(tool.get("name")))

    def saw_tool(self, name, args):
        target = _dig(args, "file_path", "path", "Path", "command", "pattern", "TargetFile", "AbsolutePath", "CommandLine")
        self.steps += 1
        self.step = ("%s %s" % (name, target if isinstance(target, str) else "")).strip()[:160]

    def _result(self, event):
        if self.agent == "claude":
            self.ok = not event.get("is_error") and event.get("subtype", "success") == "success"
            self.final = event.get("result")
            for denial in event.get("permission_denials") or []:
                self.blocked.append(str(_dig(denial, "tool_name") or "tool"))
        else:
            self.ok = _dig(event, "status") == "SUCCESS"
            self.final = _dig(event, "response")
            for denial in _dig(event, "denied_actions") or []:
                self.blocked.append(str(_dig(denial, "action") or "tool"))
        if not self.ok:
            self.error = str(_dig(event, "error", "errors", "result", "subtype", "status"))[:500]
