"""Adds our hook to the settings of Claude Code and Antigravity, and takes it out again. Everything else in them stays."""
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path

from .core import VolleyError, write_settings

SCRIPT = Path(__file__).with_name("hook.py")
EVENTS = {"claude-code": ("UserPromptSubmit", "PostToolUse", "PostToolUseFailure", "Stop", "SessionEnd"),
          "antigravity": ("PreInvocation", "Stop")}
SECONDS = 10  # then the app goes on without us
# `python hook.py` exits with 2 if the file is gone, and to Claude Code 2 means: block the user's message. So this one line
# starts it, and exits with 0 whatever happens. It stands in double quotes for sh and cmd.exe: no " $ ` % ! or backslash in it.
START = ("with __import__('contextlib').suppress(BaseException): import sys; del sys.argv[0]; "
         "exec(compile(open(sys.argv[0], 'rb').read(), sys.argv[0], 'exec'))")


def settings_file(app):
    if app == "antigravity":
        return Path.home() / ".gemini" / "config" / "hooks.json"
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "settings.json"


def _load(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig").strip() or "{}") if path.exists() else {}
        if isinstance(data, dict):
            return data
    except (OSError, ValueError):
        pass
    raise VolleyError("Could not read %s, so it was left alone." % path)


def _ours(handler):
    """Also finds what an older version wrote, or one that was installed elsewhere."""
    return isinstance(handler, dict) and "agentvolley/hook.py" in json.dumps(handler).replace("\\\\", "/")


def _without(data):
    """Claude's settings without our handlers, and without the empty lists they would leave behind."""
    hooks = data.get("hooks")
    if not isinstance(hooks, dict):
        return data
    kept = {}
    for event, groups in hooks.items():
        if not isinstance(groups, list) or not any(_ours(g) for g in groups):
            kept[event] = groups
            continue
        left = []
        for group in groups:
            if _ours(group):
                group = dict(group, hooks=[h for h in group.get("hooks") or [] if not _ours(h)])
                if not group["hooks"]:
                    continue
            left.append(group)
        if left:
            kept[event] = left
    data = dict(data, hooks=kept)
    if not kept:
        del data["hooks"]
    return data


def _with(app, data):
    if app == "antigravity":  # one command line, run by sh or cmd.exe. Both take double quotes
        run = '"%s" -S -E -c "%s" "%s" antigravity ' % (sys.executable, START, SCRIPT)
        return dict(data, agentvolley={e: [{"type": "command", "command": run + e, "timeout": SECONDS}] for e in EVENTS[app]})
    hooks = data.setdefault("hooks", {})
    if not isinstance(hooks, dict) or not all(isinstance(hooks.get(e, []), list) for e in EVENTS[app]):
        raise VolleyError("The hooks in %s have an unknown form, so they were left alone." % settings_file(app))
    for event in EVENTS[app]:  # with args there is no shell, so nothing needs quotes
        hooks.setdefault(event, []).append({"hooks": [{"type": "command", "command": sys.executable, "timeout": SECONDS,
                                                       "args": ["-S", "-E", "-c", START, str(SCRIPT), "claude", event]}]})
    return data


def _handlers(app, data):
    """Our handlers for each event."""
    if app == "antigravity":
        ours = data.get("agentvolley", {})
        return ours if isinstance(ours, dict) else {"unknown": [ours]}
    hooks = data.get("hooks")
    found = {event: [h for g in groups if _ours(g) for h in g.get("hooks") or [] if _ours(h)]
             for event, groups in (hooks if isinstance(hooks, dict) else {}).items() if isinstance(groups, list)}
    return {event: handlers for event, handlers in found.items() if handlers}


def _runs(app, handler):
    """Are its Python and its script still there?"""
    try:
        words = re.findall('"([^"]*)"', handler["command"]) if app == "antigravity" else [handler["command"]] + handler["args"]
        return bool(shutil.which(words[0])) and any(w.endswith("hook.py") and os.path.isfile(w) for w in words)
    except (TypeError, KeyError, IndexError, AttributeError):
        return False


def state(app):
    """"on", "off", "old" (another version wrote it), "broken" (its Python or script is gone) or "unreadable"."""
    try:
        ours = _handlers(app, _load(settings_file(app)))
    except VolleyError:
        return "unreadable"
    if not ours:
        return "off"
    if not all(isinstance(group, list) and all(_runs(app, h) for h in group) for group in ours.values()):
        return "broken"
    return "on" if ours == _handlers(app, _with(app, {})) else "old"


def active(app):
    return state(app) in ("on", "old", "broken")


def _taken_out(app, data):
    data = json.loads(json.dumps(data))
    if app == "antigravity":
        data.pop("agentvolley", None)
        return data
    return _without(data)


def change(app, on):
    """Returns the changed file, or None if it was right already."""
    path = settings_file(app)
    old = _load(path)
    new = _taken_out(app, old)
    if on:
        new = _with(app, new)
    if new == old:
        return None
    if path.exists():
        shutil.copy2(path, path.with_name(path.name + time.strftime(".%Y%m%d-%H%M%S.bak")))
    write_settings(path, new)
    return path
