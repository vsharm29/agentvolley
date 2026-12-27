"""A history of all handovers, kept on this computer only: one line of JSON per event, one file per month.
It holds what happened, never prompts, code or the contents of files."""
import json
import os
import platform
import re
import subprocess
import sys
import time
import traceback
from pathlib import Path

from . import __version__

KEEP_MONTHS = 6
BAD = ("warning", "error")
LEVELS = {"failed": "error", "lost": "error", "checks_failed": "warning", "out_of_scope": "warning", "no_changes": "warning",
          "timed_out": "warning", "limit_reached": "warning", "needs_human": "warning", "conflict": "warning"}
NAMED = r"[\w-]*(?:password|passwd|pwd|secret|token|credential|(?:api|access|private|auth|secret)[_-]?key)s?"
VALUE = r"""(?:"[^"]*"|'[^']*'|[^\s"',;&}]+)"""
# Each rule: what to look for, and what to put there. The order matters.
RULES = [(re.compile(pattern, re.I), new) for pattern, new in (
    (r"(?<=[\w:])\\\\(?=[\w.])", r"\\"),  # JSON doubles the backslashes
    (r"(\b\w+://)[^\s/@]+@", r"\1<secret>@"),
    (r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", "<email>"),
    (r"(authorization[\"']?\s*[:=]\s*[\"']?(?:(?:bearer|basic|token)\s+)?)[^\s\"',]+", r"\1<secret>"),
    (r"\b(bearer|basic)\s+(?=\S*\d)[\w.~+/=-]{6,}", r"\1 <secret>"),
    (r"((?<![\w-])%s\s*=\s*)%s" % (NAMED, VALUE), r"\1<secret>"),
    (r"([\"']%s[\"']\s*:\s*)%s" % (NAMED, VALUE), r"\1<secret>"),
    (r"((?<![\w-])(?:[\w-]*api[_-]key|[\w-]*password)\s*:\s*)%s" % VALUE, r"\1<secret>"),
    (r"\b(?:sk-|[sr]k_(?:live|test)_|gh[pousr]_|github_pat_|glpat-|pypi-|npm_|hf_|gsk_|sbp_|xai-|xox[abprs]-|AIza|ya29\.|A[KS]IA|eyJ)"
     r"[\w.\-]{8,}", "<secret>"),
    (r"file:///?(?=[a-z]:)|file://(?=/)", ""),
    (r"\\\\\?\\", ""))]
# Only what looks like a key, because "token: it expires" is an ordinary sentence
AFTER_COLON = re.compile(r"""((?<![\w-])%s\s*:\s*)(?=["']?[^\s"',;]*\d)(?=["']?[^\s"',;]*[a-z])%s""" % (NAMED, VALUE), re.I)
KEY_BLOCK = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S)
START = r"(?:[A-Za-z]:[\\/]|\\\\[^\\/\s]+\\|/(?!/))"
PATHS = [re.compile(p) for p in (
    r'(?<=")%s(?:[^"\\/:*?<>|]+[\\/])*([^"\\/:*?<>|]*)(?=")' % START,  # in quotes there may be spaces
    r"(?<=')%s(?:[^'\\/:*?<>|]+[\\/])*([^'\\/:*?<>|]*)(?=')" % START,
    # On Windows, and in a home folder, a name may hold spaces if another folder or file follows.
    r"""(?:(?<!\w)[A-Za-z]:[\\/]|\\\\[^\\/\s]+\\|(?<![\w/\\.>])/(?:home|Users)/)(?:[^\\/:*?"'<>|;,\r\n]+[\\/])*([^\\/\s:*?"'<>|;,)]*)""",
    r"""(?<![\w/\\.>])/(?!/)(?:[^\\/\s:*?"'<>|;,]+/)+([^\\/\s:*?"'<>|;,)]*)""")]


# User names that are also ordinary words in error messages. Outside a path they give nobody away.
ORDINARY = frozenset("""account admin administrator agent app build builder ci claude client code container data default deploy
    desktop dev developer docker git github guest home host local localhost main master me node nobody owner play postgres project
    python root runner server service shell student system temp test tester ubuntu user username users vagrant vscode web windows
    work worker www""".split())


def folder():
    from .core import home  # core needs this module
    return home() / "logs"


def _short(match):
    """Keep the name of a file, which helps, but not of a folder, which may be the name of a project."""
    name = match.group(1)
    return "<path>/" + (name if "." in name.strip(".") else "")


def clean(text, *private):
    """Error messages can hold keys, folder names and the user's name. Take those out. When in doubt, take out more."""
    text = str(text)[:4000]
    for name in private:
        for form in {str(name), str(name).replace("\\", "/"), str(name).replace("\\", "\\\\")}:
            text = re.sub(re.escape(form), "<project>", text, flags=re.I)
    for pattern, new in RULES:
        text = pattern.sub(new, text)
    for pattern in PATHS:
        text = pattern.sub(_short, text)
    user = Path.home().name
    if len(user) > 2:
        # Also in what is left of a path, such as ~dev/x or the C--Users-dev-shop that Claude Code makes of one
        before = r"(?:(?<=\busers[\\/-])|(?<=\bhome[\\/-])|(?<=~))" if user.lower() in ORDINARY else r"(?<![A-Za-z0-9])"
        text = re.sub(before + r"%s(?![A-Za-z0-9])" % re.escape(user), "<user>", text, flags=re.I)
    return " ".join(text.split())[:400]


def hide_secrets(text):
    """Take passwords and keys out of a text that the user wants to read, and leave everything else as it is."""
    text = AFTER_COLON.sub(r"\1<secret>", KEY_BLOCK.sub("<secret>", text))
    for pattern, new in RULES:
        if "<secret>" in new:
            text = pattern.sub(new, text)
    return text


def _name(repo):
    return re.split(r"[\\/]", repo.rstrip("\\/"))[-1]


def _line(event, when=None, level=None, **fields):
    when = time.time() if when is None else when
    zone = time.strftime("%z", time.localtime(when))
    entry = {"time": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(when)) + zone[:3] + ":" + zone[3:],
             "level": level or LEVELS.get(fields.get("status"), "info"), "event": event}
    entry.update((k, v) for k, v in fields.items() if v is not None)
    return time.strftime("%Y-%m", time.localtime(when)), json.dumps(entry, ensure_ascii=False) + "\n"


def _append(path, line):
    """One short write, so that lines of parallel jobs do not mix. Windows needs a lock for that."""
    data = line.encode("utf-8")
    if os.name != "nt":
        with open(path, "ab") as out:
            out.write(data)
        return
    from .core import locked  # core needs this module
    with locked(path.with_name("lock")) as mine:
        if not mine:
            return  # better to lose this line than to damage those of another job
        with open(path, "ab") as out:
            out.write(data)


def write(event, **fields):
    """Never lets a problem with the log disturb the work."""
    if os.environ.get("VOLLEY_LOG") == "0":
        return
    try:
        place = folder()
        try:
            place.mkdir(parents=True)
        except FileExistsError:
            pass
        else:
            _import_old_jobs(place, (event, fields.get("job")))
        month, line = _line(event, version=__version__, **fields)
        path = place / (month + ".jsonl")
        if not path.exists():
            for old in sorted(place.glob("????-??.jsonl"))[:-(KEEP_MONTHS - 1)]:
                old.unlink()
        _append(path, line)
    except Exception:
        pass


def job(event, info, **fields):
    """An event of one job."""
    write(event, job=info["id"], project=_name(info["repo"]), **{"from": info["from"]}, to=info["to"],
          kind=info.get("kind"), **fields)


def outcome(state):
    """What a finished round tells about itself, without anything the agents wrote."""
    checks = state.get("checks") or []
    out = {"status": state["status"], "round": state.get("round", 0) + 1, "files": len(state.get("files") or []),
           "seconds": round(state["heartbeat"] - state["began"]) if state.get("began") else None}
    if checks:
        out.update(checks=len(checks), checks_failed=sum(not c["passed"] for c in checks))
    if state.get("verdict"):
        out["verdict"] = state["verdict"]
    if state.get("dispute"):
        out["dispute"] = True
    if state.get("absent"):
        out["false_alarm"] = True
    return out


def _import_old_jobs(place, current):
    """The first time: start the history with the jobs that are already there, except for the event being written now."""
    from .core import read_json
    lines = []
    for path in (place.parent / "jobs").glob("v-*/job.json"):
        try:
            info, state = read_json(path), read_json(path.parent / "state.json")
            about = {"job": info["id"], "project": _name(info["repo"]), "from": info["from"], "to": info["to"],
                     "kind": info.get("kind"), "imported": True}
            if current != ("handover", info["id"]):
                lines.append((info["created"], _line("handover", info["created"], **about)))
            if state.get("finished") and current != ("result", info["id"]):
                lines.append((state["finished"], _line("result", state["finished"], **about, **outcome(state))))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    for _, (month, line) in sorted(lines, key=lambda entry: entry[0]):
        _append(place / (month + ".jsonl"), line)


def crash(exc, where):
    """An error in AgentVolley itself. Keeps the places in our own code, which is what a fix needs."""
    own = [f for f in traceback.extract_tb(exc.__traceback__) if Path(f.filename).parent == Path(__file__).parent]
    write("error", level="error", where=where, error=clean("%s: %s" % (type(exc).__name__, exc)),
          at=" > ".join("%s:%d %s" % (Path(f.filename).name, f.lineno, f.name) for f in own) or None)


def read(days):
    """All events of the last days, oldest first."""
    since, found = time.time() - days * 86400, []
    first = time.strftime("%Y-%m", time.localtime(since))
    for path in sorted(folder().glob("????-??.jsonl")):
        if path.stem < first:
            continue
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                entry = json.loads(line)
                if entry["time"][:19] >= time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(since)):
                    found.append(entry)
            except (ValueError, KeyError, TypeError):
                continue  # a line that was cut off
    return found


def handovers(events):
    """One entry per job: how it went in the end, and how much work it took."""
    jobs = {}
    for e in events:
        if not e.get("job"):
            continue
        entry = jobs.setdefault(e["job"], dict(e, status="running", seconds=0, rounds=0))
        entry["status"] = e.get("status", entry["status"])
        if e["event"] == "result":
            entry["seconds"] += e.get("seconds") or 0
            entry["rounds"] = max(entry["rounds"], e.get("round", 1))
    return list(jobs.values())


def explain(e):
    """One event with a problem, in a few words."""
    text = e.get("error") or e.get("status", e["event"]).replace("_", " ")
    if e.get("checks_failed"):
        text += " (%d of %d)" % (e["checks_failed"], e["checks"]) + (", maybe a false alarm" if e.get("false_alarm") else "")
    return text + (" [%s]" % e["at"] if e.get("at") else "")


def _version(agent):
    from . import agents
    from .core import NO_WINDOW
    try:
        proc = subprocess.run((agents.base_command(agent) or []) + ["--version"], stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=20, creationflags=NO_WINDOW)
        text = proc.stdout.decode("utf-8", "replace").strip()
        return clean(text.splitlines()[0])[:60] if proc.returncode == 0 and text else "unknown"
    except (OSError, subprocess.TimeoutExpired):
        return "not found"


def report(days):
    """One file for a bug report. Project names are replaced, because the file is meant to be shared."""
    events, names = read(days), {}
    for e in events:
        if e.get("project"):
            e["project"] = names.setdefault(e["project"], "project-%d" % (len(names) + 1))
    jobs = handovers(events)
    lines = ["# AgentVolley report", "", "Last %d days, made on %s." % (days, time.strftime("%Y-%m-%d")), "",
             "| | |", "|---|---|", "| AgentVolley | %s |" % __version__,
             "| System | %s %s |" % (platform.system(), platform.release()), "| Python | %s |" % sys.version.split()[0],
             "| Antigravity | %s |" % _version("antigravity"), "| Claude | %s |" % _version("claude"), "",
             "## Handovers", "", "| Direction | Handovers | Accepted | Needed more rounds | Average minutes |",
             "|---|---|---|---|---|"]
    for way in sorted({(j["from"], j["to"]) for j in jobs}):
        mine = [j for j in jobs if (j["from"], j["to"]) == way]
        lines.append("| %s to %s | %d | %d | %d | %.1f |" % (
            way + (len(mine), sum(j["status"] == "accepted" for j in mine), sum(j["rounds"] > 1 for j in mine),
                   sum(j["seconds"] for j in mine) / 60 / len(mine))))
    bad = [e for e in events if e.get("level") in BAD]
    lines += ["", "## Problems", ""] + (["- %s %s: %s" % (e["time"][:16].replace("T", " "), e.get("job", ""), explain(e))
                                         for e in bad] or ["None."])
    summary = "\n".join(lines)
    place = folder().parent / "reports"
    place.mkdir(parents=True, exist_ok=True)
    path = place / time.strftime("agentvolley-report-%Y-%m-%d.md")
    path.write_text(summary + "\n\n## All events\n\n```\n" + "\n".join(json.dumps(e, ensure_ascii=False) for e in events)
                    + "\n```\n", encoding="utf-8")
    return summary, path
