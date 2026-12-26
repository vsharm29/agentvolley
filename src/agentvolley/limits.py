"""Recognise that an agent's plan is used up, and remember until when."""
import json
import re
import time
from datetime import datetime

from . import core

UNKNOWN_RESET = 3600  # look again after an hour if the agent does not say when
_AGY = re.compile(r"^\W*(?:[\w-]+ )?quota (?:reached|exhausted)\b", re.I)
_AGY_ERROR = re.compile(r"RESOURCE_EXHAUSTED|\bquota (?:reached|exhausted)\b", re.I)
_CLAUDE = re.compile(r"\bhit your\b[^\n]{0,40}\blimit\b|\busage limit reached\b|\bout of (?:extra )?usage\b", re.I)
_RESET_IN = re.compile(r"resets? in ((?:\d+[dhms])+)", re.I)


def reset_in(text):
    """Seconds from a phrase such as `Resets in 3h32m38s`, else None."""
    found = _RESET_IN.search(text or "")
    if not found:
        return None
    return sum(int(n) * {"d": 86400, "h": 3600, "m": 60, "s": 1}[u.lower()]
               for n, u in re.findall(r"(\d+)([dhms])", found.group(1), re.I))


def from_reply(text):
    """agy can end a turn normally with the limit as its last words. Prose about quotas must not match."""
    last = [p for p in re.split(r"\n\s*\n|\n(?=\W*[\w-]+ quota )", (text or "").strip()) if p.strip()][-1:]
    if last and _AGY.search(last[0]) and re.search(r"resets? in \d|upgrade your", last[0], re.I):
        return {"text": last[0].strip()[:300], "resets_in": reset_in(last[0])}
    return None


def from_error(agent, text):
    pattern = _CLAUDE if agent == "claude" else _AGY_ERROR
    if text and pattern.search(text):
        return {"text": text.strip()[:300], "resets_in": reset_in(text)}
    return None


def _file():
    return core.home() / "limits.json"


def _lock():
    return core.home() / "limits.lock"


def _load():
    try:
        return json.loads(_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def remember(agent, limit):
    """Returns the time of the reset, as seconds since 1970, or None if it is not known."""
    known = limit.get("resets_at") or (time.time() + limit["resets_in"] if limit.get("resets_in") is not None else None)
    with core.locked(_lock()) as mine:  # another job may be saving the limit of the other agent
        if mine:
            core.write_json(_file(), dict(_load(), **{agent: {"until": known or time.time() + UNKNOWN_RESET, "known": bool(known)}}))
    return known


def forget(agent):
    if agent not in _load():
        return
    with core.locked(_lock()) as mine:
        data = _load()
        if mine and data.pop(agent, None):
            core.write_json(_file(), data)


def blocked_until(agent):
    entry = _load().get(agent) or {}
    return entry if entry.get("until", 0) > time.time() else None


def clock(seconds):
    return datetime.fromtimestamp(seconds).astimezone().strftime("%a %d %b %H:%M")
