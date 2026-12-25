"""Command line: `volley <command>`."""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import __version__, agents, core, mcp


def config_path(app):
    if app == "antigravity":
        return Path.home() / ".gemini" / "config" / "mcp_config.json"
    if sys.platform == "win32":
        return Path(os.environ["APPDATA"]) / "Claude" / "claude_desktop_config.json"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
    return Path.home() / ".config" / "Claude" / "claude_desktop_config.json"


def setup(app):
    me = "antigravity" if app == "antigravity" else "claude"
    entry = {"command": sys.executable, "args": ["-m", "agentvolley", "mcp", "--as", me]}
    if app == "claude-code":
        exe = shutil.which("claude")
        if not exe:
            raise core.VolleyError("'claude' was not found on PATH.")
        return subprocess.call([exe, "mcp", "add", "--scope", "user", "agentvolley", "--",
                                entry["command"]] + entry["args"])
    path = config_path(app)
    data = {}
    if path.exists() and path.read_text(encoding="utf-8-sig").strip():
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            servers = data.setdefault("mcpServers", {})
            if not isinstance(servers, dict):
                raise ValueError
        except (ValueError, AttributeError):
            print("Could not read %s, so it was left alone. Add this under mcpServers:" % path)
            print(json.dumps({"agentvolley": entry}, indent=2))
            return 1
        backup = path.with_name(path.name + time.strftime(".%Y%m%d-%H%M%S.bak"))
        shutil.copy2(path, backup)
        print("Backup: %s" % backup)
    data.setdefault("mcpServers", {})["agentvolley"] = entry
    path.parent.mkdir(parents=True, exist_ok=True)
    core.write_json(path, data)
    print("Added agentvolley to %s\nRestart the app to load it." % path)
    return 0


def doctor(live):
    healthy = bool(shutil.which("git"))
    print("%-12s %s" % ("git", shutil.which("git") or "MISSING"))
    for agent in agents.AGENTS:
        base = agents.base_command(agent)
        print("%-12s %s" % (agent, " ".join(base) if base else "MISSING"))
        healthy = healthy and bool(base)
        if base and live:
            try:
                proc = subprocess.run(base + ["--output-format", "json", "-p", "Reply with only OK"],
                                      stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                      timeout=180, cwd=str(Path.home()))
                text = (proc.stdout if proc.returncode == 0 else proc.stderr or proc.stdout).decode("utf-8", "replace")
                print("  live test: %s %s" % ("ok" if proc.returncode == 0 else "FAILED", text.strip()[:200]))
                healthy = healthy and proc.returncode == 0
            except (OSError, subprocess.TimeoutExpired) as exc:
                healthy = False
                print("  live test: FAILED %s" % exc)
    if not live:
        print("Run `volley doctor --live` to test sign-in. It sends one tiny prompt to each agent.")
    return 0 if healthy else 1


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(prog="volley", description="Hand coding tasks between Claude and Antigravity.")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("start", help="give a task to an agent")
    p.add_argument("to", choices=agents.AGENTS)
    p.add_argument("goal")
    p.add_argument("--repo", default=".")
    p.add_argument("--allow", action="append", default=[], metavar="PATH", help="folder or glob it may change")
    p.add_argument("--accept-when", action="append", default=[], metavar="TEXT")
    p.add_argument("--check", action="append", default=[], metavar="CMD", help="command that must pass")
    p.add_argument("--model")
    p.add_argument("--timeout", type=int, default=30, metavar="MIN")
    for name, text in (("status", "progress"), ("result", "outcome"), ("cancel", "stop and discard")):
        sub.add_parser(name, help=text).add_argument("job")
    p = sub.add_parser("wait", help="block until the job ends, then print the outcome")
    p.add_argument("job")
    p.add_argument("--seconds", type=int, default=5 * 3600)
    p = sub.add_parser("reply", help="answer a question or ask for fixes")
    p.add_argument("job")
    p.add_argument("message")
    p = sub.add_parser("accept", help="stage the verified patch in your checkout")
    p.add_argument("job")
    p.add_argument("--force", action="store_true", help="accept despite failed checks or scope")
    sub.add_parser("list", help="recent jobs")
    p = sub.add_parser("mcp", help="run the MCP server")
    p.add_argument("--as", dest="me", choices=agents.AGENTS)
    p = sub.add_parser("setup", help="connect an app")
    p.add_argument("app", choices=("claude-code", "claude-desktop", "antigravity"))
    p = sub.add_parser("doctor", help="check the installation")
    p.add_argument("--live", action="store_true")
    a = parser.parse_args(argv)
    try:
        if a.cmd == "mcp":
            return mcp.serve(a.me)
        if a.cmd == "setup":
            return setup(a.app)
        if a.cmd == "doctor":
            return doctor(a.live)
        if a.cmd == "start":
            out = core.start(str(Path(a.repo).resolve()), a.goal, a.to, allowed_paths=a.allow, acceptance=a.accept_when,
                             checks=a.check, model=a.model, timeout_minutes=a.timeout)
        elif a.cmd == "wait":
            core.wait(a.job, a.seconds)
            out = core.result(a.job)
        elif a.cmd == "reply":
            out = core.reply(a.job, a.message)
        elif a.cmd == "accept":
            out = core.accept(a.job, a.force)
        elif a.cmd == "list":
            out = core.list_jobs()
        else:
            out = getattr(core, a.cmd)(a.job)
    except core.VolleyError as exc:
        print("volley: %s" % exc, file=sys.stderr)
        return 1
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0
