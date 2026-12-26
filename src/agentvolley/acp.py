"""Drives `agy acp`, Antigravity's Agent Client Protocol server (JSON-RPC over stdio).

`agy -p` waits for every configured MCP server before it does any work. `agy acp`
loads them in the background, and it lets us refuse one action without ending the run.
"""
import json
import os
import re
from pathlib import Path

from . import __version__
from .core import plain_parts

FILE_ACTIONS = ("read", "search", "edit", "delete", "move")


class AcpError(Exception):
    pass


def inside(path, folder):
    if "\0" in path:  # on Windows, Python 3.13 and newer do not complain about it
        return False
    try:
        return _inside(path, folder)
    except (OSError, ValueError, RuntimeError):  # a path that cannot exist, or links that go in circles
        return False


def _inside(path, folder):
    path = Path(re.sub(r"^/(?=[A-Za-z]:)", "", path) if os.name == "nt" else path)  # agy also writes /C:/folder
    if not path.is_absolute():
        path = Path(folder) / path
    path, folder = path.resolve(), Path(folder).resolve()
    return path != folder and path.is_relative_to(folder) and ".git" not in plain_parts(path.relative_to(folder))


class Client:
    def __init__(self, proc, reader, log):
        self.proc, self.reader, self.log = proc, reader, log
        self.next_id = 0
        self.cwd = None
        self.live = False  # false while an old conversation is replayed
        self.text = []
        self.said = set()
        self.refused = 0  # in the current turn

    def _send(self, message):
        self.proc.stdin.write(json.dumps(dict(message, jsonrpc="2.0")).encode("utf-8") + b"\n")
        self.proc.stdin.flush()

    def call(self, method, **params):
        self.next_id += 1
        self._send({"id": self.next_id, "method": method, "params": params})
        while True:
            line = self.proc.stdout.readline()
            if not line:
                raise AcpError("agy closed the connection during %s" % method)
            self.log(line)
            try:
                message = json.loads(line.decode("utf-8", "replace"))
            except ValueError:
                continue
            if not isinstance(message, dict):
                continue
            if "method" in message:
                self._incoming(message)
            elif message.get("id") == self.next_id:
                if message.get("error"):
                    error = message["error"]
                    raise AcpError("%s: %s" % (method, error.get("message") if isinstance(error, dict) else error))
                return message.get("result") or {}

    def _incoming(self, message):
        params = message.get("params") or {}
        if message["method"] == "session/update":
            update = params.get("update") or {}
            if update.get("sessionUpdate") == "available_commands_update":
                self.reader.commands = [c.get("name") for c in update.get("availableCommands") or [] if isinstance(c, dict)]
            if self.live:
                self._update(update)
        elif message["method"] == "session/request_permission":
            self._send({"id": message["id"], "result": {"outcome": self._decide(params)}})
        elif "id" in message:
            self._send({"id": message["id"], "error": {"code": -32601, "message": "Not supported"}})

    def _update(self, update):
        kind = update.get("sessionUpdate")
        if kind == "agent_message_chunk":
            content = update.get("content")
            if isinstance(content, dict) and isinstance(content.get("text"), str):
                self.text.append(content["text"])
        elif kind == "tool_call" and update.get("toolCallId") not in self.said:
            self.said.add(update.get("toolCallId"))
            places = [p.get("path") for p in update.get("locations") or [] if isinstance(p, dict)]
            self.reader.saw_tool(update.get("title") or update.get("kind"), {"path": places[0]} if places else None)

    def _decide(self, params):
        """Allow file work inside the worktree. Refuse everything else that needs asking."""
        tool = params.get("toolCall") or {}
        places = tool.get("locations")
        places = [p.get("path") if isinstance(p, dict) else None for p in places] if isinstance(places, list) else []
        allowed = tool.get("kind") in FILE_ACTIONS and bool(places) and all(
            isinstance(p, str) and inside(p, self.cwd) for p in places)
        wanted = ("allow_once",) if allowed else ("reject_once", "reject_always")
        if not allowed:
            self.refused += 1
            self.reader.blocked.append(str(tool.get("title") or tool.get("kind") or "tool")[:120])
        for option in params.get("options") or []:
            if option.get("kind") in wanted:
                return {"outcome": "selected", "optionId": option["optionId"]}
        return {"outcome": "cancelled"}

    def open(self, cwd, session=None, model=None):
        self.cwd = str(cwd)
        started = self.call("initialize", protocolVersion=1,
                            clientInfo={"name": "agentvolley", "version": __version__},
                            clientCapabilities={"fs": {"readTextFile": False, "writeTextFile": False}, "terminal": False})
        if session:
            able = started.get("agentCapabilities") or {}
            resume = "resume" in (able.get("sessionCapabilities") or {})
            opened = self.call("session/resume" if resume else "session/load",
                               sessionId=session, cwd=self.cwd, mcpServers=[])
        else:
            opened = self.call("session/new", cwd=self.cwd, mcpServers=[])
            session = opened.get("sessionId")
        self.reader.session = session
        modes = opened.get("modes") or {}
        if "accept-edits" in [m.get("id") for m in modes.get("availableModes") or []] \
                and modes.get("currentModeId") != "accept-edits":
            self.call("session/set_mode", sessionId=session, modeId="accept-edits")
        if model:
            self._choose_model(opened, session, model)
        return session

    def _choose_model(self, opened, session, model):
        for option in opened.get("configOptions") or []:
            if option.get("category") == "model" or option.get("id") == "model":
                self.call("session/set_config_option", sessionId=session, configId=option["id"], value=model)
                return
        self.call("session/set_model", sessionId=session, modelId=model)

    def prompt(self, session, text):
        self.live = True
        self.refused = 0
        self.text = []
        done = self.call("session/prompt", sessionId=session, prompt=[{"type": "text", "text": text}])
        self.reader.final = "".join(self.text).strip()
        self.reader.ok = done.get("stopReason") == "end_turn"
        if not self.reader.ok:
            self.reader.error = "Antigravity stopped early: %s" % done.get("stopReason")
