"""Command line: `volley <command>`."""
import argparse
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import __version__, acp, agents, ask, chats, core, hooks, log, mcp, rules, runner, widget

APPS = ("claude-code", "claude-desktop", "antigravity")
NAMES = {"claude-code": "Claude Code", "claude-desktop": "Claude Desktop", "antigravity": "Antigravity", "claude": "Claude"}
verbose = False


def paint(text, code):
    """Colour on a real terminal only, and never when the user has turned it off (no-color.org)."""
    if not sys.stdout.isatty() or os.environ.get("NO_COLOR") or os.environ.get("TERM") == "dumb":
        return text
    return "\033[%sm%s\033[0m" % (code, text)


def row(ok, name, text, width=16):
    """One line of the overview. ok: True, False, or None for neither good nor bad."""
    mark = {True: paint("\u2713", "32"), False: paint("\u2717", "31"), None: paint("-", "2")}[ok]
    print("  %s %-*s %s" % (mark, width, name, text if ok else paint(text, "31" if ok is False else "2")))


def title(text):
    print("\n" + paint(text, "1"))


def hint(text):
    print(paint(text, "2"))


def detail(text):
    if verbose:
        hint("    " + text)


DESKTOP_FILE = "claude_desktop_config.json"


def desktop_folders():
    """Where Claude Desktop keeps its settings on Windows, newest place first. It has moved them more than once."""
    local = Path(os.environ["LOCALAPPDATA"])
    found = [f for pattern in ("Claude-Data/claude_*", "Packages/Claude_*/LocalCache/Roaming/Claude")
             for f in sorted(local.glob(pattern)) if f.is_dir()]
    return found + [Path(os.environ["APPDATA"]) / "Claude"]


def config_paths(app):
    """Every settings file this app may read."""
    others = desktop_folders() if app == "claude-desktop" and sys.platform == "win32" else []
    return list(dict.fromkeys([config_path(app)] + [f / DESKTOP_FILE for f in others if (f / DESKTOP_FILE).is_file()]))


def connection(path):
    """What one settings file says about us, without showing anything private from it."""
    try:
        if not path.exists():
            return "no settings file"
        servers = json.loads(path.read_text(encoding="utf-8-sig") or "{}").get("mcpServers") or {}
        ours, others = servers.get("agentvolley"), sorted(n for n in servers if n != "agentvolley")
        command = ours.get("command") or "" if ours else None
        there = ours and Path(command).exists()
    except OSError:
        return "cannot be read"
    except (ValueError, AttributeError, TypeError):
        return "cannot be read (not plain JSON)"
    names = "; other servers: %s" % (", ".join(others) or "none")
    if not ours:
        return "NOT CONNECTED" + names
    return ("connected" if there else "BROKEN, its Python is gone: %s" % command) + names


def show_connections():
    title("Apps")
    good = True
    for app in APPS:
        if not installed(app):
            row(None, NAMES[app], "Not installed")
            continue
        if app == "claude-code":
            proc = subprocess.run(agents.base_command("claude") + ["mcp", "get", "agentvolley"], stdin=subprocess.DEVNULL,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=core.NO_WINDOW)
            says = "connected" if proc.returncode == 0 else "NOT CONNECTED"
        else:
            says = connection(config_path(app))
        fine = says.startswith("connected")
        good = good and fine
        row(fine, NAMES[app], "Connected" if fine else "Not connected" if says.startswith(("NOT", "no settings"))
            else says.partition("; other servers")[0].capitalize())
        for path in config_paths(app) if app != "claude-code" else []:
            changed = time.strftime(" (changed %d %b %H:%M)", time.localtime(path.stat().st_mtime)) if path.exists() else ""
            detail("%s%s: %s" % (path, changed, connection(path)))
    return good


def config_path(app):
    if app == "antigravity":
        return Path.home() / ".gemini" / "config" / "mcp_config.json"
    if sys.platform == "win32":
        return desktop_folders()[0] / DESKTOP_FILE
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Claude" / DESKTOP_FILE
    return Path.home() / ".config" / "Claude" / DESKTOP_FILE


def installed(app):
    if app == "claude-code":
        return bool(agents.base_command("claude"))
    if app == "antigravity":
        return (Path.home() / ".gemini").is_dir()
    return config_path(app).parent.is_dir()


def confirm(question, yes, default=False):
    if yes:
        return True
    if not sys.stdin.isatty():
        print("Nothing was changed. Add --yes to go ahead without being asked.")
        return False
    answer = input("%s [%s] " % (question, "Y/n" if default else "y/N")).strip().lower()
    return answer in ("y", "yes") or (default and not answer)


def in_project_venv():
    """True in a virtual environment that may be deleted, false for pipx and `uv tool`, which own theirs."""
    prefix = Path(sys.prefix)
    return sys.prefix != sys.base_prefix and not any(
        (prefix / name).exists() for name in ("pipx_metadata.json", "uv-receipt.toml"))


VENV = """AgentVolley is installed in a virtual environment:
  %s
Your apps would use that copy in every project, and stop working with it once this folder is deleted.
Better: leave this environment, install it once for your computer, and run setup again:
  pipx install agentvolley      (or pip install, outside the environment)
  volley setup
"""


def setup_project(folder, remove, yes):
    root = rules.project_root(folder)
    if remove:
        print("Removed our section from %s" % (root / "AGENTS.md") if rules.clear_project(root) else "Nothing to remove.")
        return 0
    print("This adds delegation rules to this project only:\n" + "\n".join("  %s" % f for f in rules.project_files(root)))
    print("If these files are in Git, your team gets the rules once you commit them.")
    if not confirm("Go ahead?", yes):
        return 1
    changed = [name for rule in rules.PROJECT_DEFAULTS for name in rules.project_rule(str(root), rule)["changed_files"]]
    print("Changed: %s" % ", ".join(sorted(set(changed))) if changed else "Already set up.")
    print("Not committed. Each person also runs `volley setup` once on their own computer.")
    return 0


QUESTION = """
Let Claude and Antigravity share work on their own when it helps?
This adds a few lines to your personal instruction files. Undo it with `volley setup --no-auto`.
[Y/n] """


def set_auto(apps, auto):
    """auto: True, False, or None to ask. Returns False if something could not be changed."""
    apps = [a for a in apps if a in ("claude-code", "antigravity")]
    if not apps:
        return True
    if auto is None:
        if any(rules.has_personal(a) for a in apps):
            auto = True  # they said yes before, so just bring the text up to date
        elif not sys.stdin.isatty():
            print("\nTo let the agents delegate on their own, run: volley setup --auto")
            return True
        else:
            answer = input(QUESTION).strip().lower()
            if answer not in ("", "y", "yes"):
                print("Fine. They will delegate mainly when you ask.")
                return True
            auto = True
    good = True
    for app in apps:
        try:
            path = rules.set_personal(app, auto)
        except (core.VolleyError, OSError) as exc:
            good = False
            print(exc)
            continue
        if path:
            detail("%s %s" % ("Updated" if auto else "Removed our section from", path))
    row(good and (True if auto else None), "Sharing work",
        "Not finished, see above" if not good else "On, without being asked" if auto else "Only when you ask")
    return good


HELP_QUESTION = """
Let you ask one app whether the other needs help with what it is doing right now?
This adds a small step to the settings of Claude Code and Antigravity: they note which chat is working in which folder,
only on this computer, and pass your question on. A backup is made first. Undo it with `volley setup --no-questions`.
[Y/n] """


def set_questions(apps, on):
    """on: True, False, or None to ask. Someone who said yes before is not asked again."""
    apps = [a for a in apps if a in hooks.EVENTS]
    if not apps:
        if on is not None:
            row(None, "Asking for help", "Changes nothing in Claude Desktop: its own chats cannot be asked, and they can always ask")
        return True
    if on is None:
        on = any(hooks.active(a) for a in apps)
        if not on:
            for app in apps:
                if hooks.state(app) == "unreadable":
                    print("Could not read %s" % hooks.settings_file(app))
            if not sys.stdin.isatty():
                print("\nTo be able to ask one app whether the other needs help, run: volley setup --questions")
                return True
            on = input(HELP_QUESTION).strip().lower() in ("", "y", "yes")
            if not on:
                return True
    good = True
    for app in apps:
        try:
            path = hooks.change(app, on)
        except (core.VolleyError, OSError) as exc:
            good = False
            print(exc)
            continue
        if path:
            detail("%s %s" % ("Updated" if on else "Removed our part from", path))
    if not on and not ask.forget([a.partition("-")[0] for a in apps]):
        good = False
        print("Some files in %s are in use. Please delete the folders chats and questions there by hand." % core.home())
    row(good and (True if on else None), "Asking for help", "Not finished, see above" if not good else "On" if on else "Off")
    return good


WIDGET_QUESTION = """
Show a small widget above the taskbar while they work? It tells you when work is back or needs you.
It starts with Windows. Turn it off with `volley widget --off`.
[Y/n] """


def set_widget(on=None):
    """on: True, False, or None to ask, once. A widget problem never stops the rest of setup."""
    if on is None:
        if not widget.packaged():
            return
        on = widget.wanted()  # they answered before, so just bring the widget up to date
        if on is None:
            if not sys.stdin.isatty():
                return
            on = input(WIDGET_QUESTION).strip().lower() in ("", "y", "yes")
    try:
        (widget.turn_on if on else widget.turn_off)()
    except (core.VolleyError, OSError) as exc:
        row(False, "Widget", str(exc))
        return False
    row(True if on else None, "Widget", "On" if on else "Off. To see it, run: volley widget")
    return True


def remove(app):
    """Goes on after a problem, so that as much as possible is gone. The hooks count most: they run at every step."""
    try:
        good = not setup(app, remove=True)
    except (core.VolleyError, OSError) as exc:
        good = False
        print(exc)
    if app in hooks.EVENTS:
        good = set_questions([app], False) and good
    return finish_removal(good, "volley setup %s --remove" % app)


def finish_removal(good, command):
    if not good:
        print("\nNot finished. Fix the points marked with \u2717, then run `%s` again. Keep the program until then." % command)
    return 0 if good else 1


def remove_all():
    title("Removing AgentVolley from your apps")
    good = [not setup(app, remove=True) for app in APPS if installed(app)]
    good += [set_auto(APPS, False), set_questions(APPS, False)]
    try:
        widget.forget()
    except (core.VolleyError, OSError) as exc:
        good.append(False)
        row(False, "Widget", str(exc))
    if not all(good):
        return finish_removal(False, "volley setup --remove")
    print("\nDone. Quit and reopen the apps. To remove the program too: pip uninstall agentvolley")
    return 0


def setup_all(auto=None, questions=None):
    found = [app for app in APPS if installed(app)]
    if not found:
        raise core.VolleyError("Found neither Claude nor Antigravity on this computer.")
    title("Connecting your apps")
    failed = sum([bool(setup(app)) for app in found])
    failed += not set_auto(found, auto)
    failed += not set_questions(APPS if questions is False else found, questions)
    set_widget()
    ready = check_agents()
    if failed or not ready:
        print("\nAlmost there. Fix the points marked with \u2717, then run `volley setup` again.")
        return 1
    print("\n" + paint("Ready. One last step: quit Claude and Antigravity completely, and open them again.", "1;32"))
    print("Then open a project and ask, for example:\n\n  " + paint("Have Antigravity build a pricing page, and check it.", "36") + "\n")
    return 0


def setup(app, remove=False):
    code = _setup(app, remove)
    row(not code, NAMES[app], ("Removed" if remove else "Connected") if not code else "Not finished, see above")
    return code


def _setup(app, remove):
    me = "antigravity" if app == "antigravity" else "claude"
    entry = {"command": sys.executable, "args": ["-m", "agentvolley", "mcp", "--as", me]}
    if app == "claude-code":
        exe = (agents.base_command("claude") or [None])[0]
        if not exe:
            raise core.VolleyError("'claude' was not found on PATH.")
        gone = subprocess.run([exe, "mcp", "remove", "--scope", "user", "agentvolley"], stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=core.NO_WINDOW)
        if remove:
            said = gone.stdout.decode("utf-8", "replace").strip()
            if not gone.returncode or "No MCP server" in said:  # it also fails if there was nothing to remove
                return 0
            print(said)
            return 1
        proc = subprocess.run([exe, "mcp", "add", "--scope", "user", "agentvolley", "--", entry["command"]] + entry["args"],
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              creationflags=core.NO_WINDOW)
        said = proc.stdout.decode("utf-8", "replace").strip()
        (print if proc.returncode else detail)(said)
        return proc.returncode
    codes = []
    for path in config_paths(app):
        try:
            codes.append(setup_file(app, path, entry, remove))
        except OSError as exc:
            codes.append(1)
            print(exc)
    return max(codes)


def setup_file(app, path, entry, remove):
    data = {}
    if remove and not path.exists():
        return 0
    if app == "claude-desktop" and not path.exists():
        detail("No settings file existed yet, so a new one is created.")
    if path.exists() and path.read_text(encoding="utf-8-sig").strip():
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            servers = data.setdefault("mcpServers", {})
            if not isinstance(servers, dict):
                raise ValueError
        except (ValueError, AttributeError):
            if remove:
                print("Could not read %s. Please delete the agentvolley entry by hand." % path)
                return 1
            print("Could not read %s, so it was left alone. Add this under mcpServers:" % path)
            print(json.dumps({"agentvolley": entry}, indent=2))
            return 1
        if remove and "agentvolley" not in servers:
            return 0
        if not remove and servers.get("agentvolley") == entry:
            detail("Already in %s" % path)
            return 0
        backup = path.with_name(path.name + time.strftime(".%Y%m%d-%H%M%S.bak"))
        shutil.copy2(path, backup)
        detail("Backup: %s" % backup)
    if remove:
        data.get("mcpServers", {}).pop("agentvolley", None)
        core.write_settings(path, data)
        detail("Removed from %s" % path)
        return 0
    data.setdefault("mcpServers", {})["agentvolley"] = entry
    core.write_settings(path, data)
    detail("Added to %s" % path)
    return 0


def live_chat(base, ask="Reply with only OK", seconds=180):
    """Talk to agy once. With ask=None it only opens a session, which costs nothing."""
    reader = agents.Reader("antigravity")
    # A folder that stays. On Windows a temporary one cannot be deleted while agy or one of its MCP servers
    # is still closing, and Python 3.12 then retries without end.
    folder = core.home() / "check"
    folder.mkdir(parents=True, exist_ok=True)
    proc = runner.spawn(base + ["acp"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                        stderr=subprocess.DEVNULL, cwd=str(folder))
    timer = threading.Timer(seconds, runner.kill_tree, [proc])
    timer.start()
    try:
        client = acp.Client(proc, reader, lambda line: None)
        session = client.open(folder)
        if ask:
            client.prompt(session, ask)
        else:
            reader.ok = True
    except (acp.AcpError, OSError) as exc:
        reader.ok, reader.error = False, str(exc)
    finally:
        timer.cancel()
        if not ask:
            runner.kill_tree(proc)  # nothing to save, so do not leave MCP servers behind
        runner.hang_up(proc)
        proc.stdout.close()
    return bool(reader.ok), (reader.final if reader.ok else reader.error) or ""


def live_test(agent, base):
    if agents.uses_acp(agent):
        return live_chat(base)
    try:
        proc = subprocess.run(base + ["--output-format", "json", "-p", "Reply with only OK"], stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=420, cwd=str(Path.home()),
                              creationflags=core.NO_WINDOW)
    except subprocess.TimeoutExpired:
        return False, "no answer after 7 minutes. " + (core.SLOW_START if agent == "antigravity" else "")
    except OSError as exc:
        return False, str(exc)
    texts = [t.decode("utf-8", "replace").strip() for t in (proc.stdout, proc.stderr)]
    return proc.returncode == 0, agents.answer(texts[0] or texts[1])[:300]


def signed_in(agent):
    """True, False, or None if it cannot be told. Uses no tokens and opens no browser."""
    base = agents.base_command(agent)
    try:
        if agent == "claude":
            proc = subprocess.run(base + ["auth", "status"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, timeout=60, creationflags=core.NO_WINDOW)
            state = json.loads(proc.stdout.decode("utf-8", "replace")).get("loggedIn")
            return state if isinstance(state, bool) else None
        if not agents.uses_acp(agent):
            return None
        passed, error = live_chat(base, None, 90)
        return True if passed else False if agents.signed_out(error) else None
    except (OSError, ValueError, AttributeError, subprocess.TimeoutExpired):
        return None


def check_agents(paths=False):
    """Is everything there that a first job needs? Offers to open the sign-in, which happens in the user's browser."""
    title("Checking what you need")
    ready = True
    git = shutil.which("git")
    if not git or paths:
        row(bool(git), "Git", "Found" if git else "Missing. Get it from https://git-scm.com/downloads")
        ready = bool(git)
        detail(git or "")
    for agent in agents.AGENTS:
        name, base = NAMES[agent], agents.base_command(agent)
        if not base:
            ready = False
            row(False, name, "The command line tool is missing. The desktop app alone is not enough.")
            print("      To install it, run:  %s" % agents.INSTALL[agent])
            continue
        state = signed_in(agent)
        if state is False and not paths and sys.stdin.isatty():
            row(False, name, "Not signed in")
            if confirm("    Open the %s sign-in now?" % name, False, default=True):
                subprocess.call(base + agents.LOGIN[agent])
                state = signed_in(agent)
        row(state, name, {True: "Signed in", False: "Not signed in. Run:  " + agents.login_command(agent),
                          None: "Found, but the sign-in could not be checked"}[state])
        detail(" ".join(base))
        ready = ready and state is not False
    return ready


def doctor(live):
    print(paint("AgentVolley %s" % __version__, "1"))
    healthy = check_agents(paths=True)
    connected = show_connections()
    asking = [app for app in hooks.EVENTS if installed(app)]
    if asking:
        states = {app: hooks.state(app) for app in asking}
        def those(*which):
            return " and ".join(NAMES[a] for a, s in states.items() if s in which)
        if those("broken", "unreadable"):
            healthy = False
            row(False, "Asking for help", ". ".join(filter(None, [
                those("broken") and "Broken in %s, its Python or script is gone. Run `volley setup`" % those("broken"),
                those("unreadable") and "The settings of %s cannot be read" % those("unreadable")])))
        elif those("old"):
            row(None, "Asking for help", "From another version in %s. Run `volley setup`" % those("old"))
        else:
            row(True if not those("off") else None, "Asking for help", "On" if not those("off") else "Off" if not those("on") else
                "Only in %s. Run `volley setup`" % those("on"))
    if widget.packaged() and widget.wanted():
        fresh = widget.current()
        row(True if fresh else None, "Widget", "On" if fresh else "From an older version. Run `volley setup`")
    if live:
        title("Live test")
        for agent in agents.AGENTS:
            base = agents.base_command(agent)
            if base:
                began = time.time()
                passed, text = live_test(agent, base)
                row(passed, NAMES[agent], "Answered in %d s" % (time.time() - began) if passed else "No answer: %s" % text)
                healthy = healthy and passed
    if not connected:
        print("\nQuit the app that is not connected, run `volley setup`, and open it again.")
    elif not healthy:
        print("\nFix the points marked with \u2717, then run `volley doctor` again.")
    else:
        print("\n" + paint("Everything is ready.", "1;32"))
    hint("More: `volley doctor --verbose` shows files and paths" + ("." if live else ", `--live` sends a tiny test message to each agent."))
    return 0 if healthy and connected else 1


RESULTS = {"accepted": True, "ready": True, "reviewed": True, "canceled": None, "running": None, "needs_input": None}


def show_logs(days, errors):
    events = log.read(days)
    if errors:
        bad = [e for e in events if e.get("level") in log.BAD]
        title("Problems in the last %d days" % days)
        for e in bad[-30:]:
            row(False if e["level"] == "error" else None, e["time"][5:16].replace("T", " "), "%s%s" % (
                "%s, %s: " % (e.get("project"), NAMES.get(e.get("to"), e.get("to"))) if e.get("job") else "", log.explain(e)))
        if not bad:
            print("  None.")
    else:
        jobs = log.handovers(events)
        title("Handovers in the last %d days" % days)
        if jobs:
            hint("    %-12s %-23s %-20s %-14s %6s %6s" % ("When", "Who", "Project", "Result", "Time", "Rounds"))
        for j in jobs[-30:]:
            who = "%s to %s" % (NAMES.get(j["from"], "You"), NAMES.get(j["to"], j["to"]))
            row(RESULTS.get(j["status"], False), j["time"][5:16].replace("T", " "), "%-23s %-20s %-14s %5.1fm %6d" % (
                who, j["project"][:20], j["status"].replace("_", " "), j["seconds"] / 60, j["rounds"]), 12)
        if jobs:
            print("\n  %d handovers, %d accepted" % (len(jobs), sum(j["status"] == "accepted" for j in jobs)))
        else:
            print("  None yet.")
    print()
    hint("Kept only on this computer: %s" % log.folder())
    return 0


def show_chats(found):
    if "messages" in found:
        title("%s (page %d of %d)" % (found["title"], found["page"], found["pages"]))
        for m in found["messages"]:
            print("\n%s\n%s" % (paint("You" if m["who"] == "user" else NAMES[found["app"]], "1"), m["text"]))
            if m.get("shortened"):
                hint("(%s kept only a part of this message.)" % NAMES[found["app"]])
        return 0
    title("Chats with %s about this project" % NAMES[found["app"]])
    for c in found["chats"]:
        row(True if c["readable"] else None, c["when"] or "", "%s  %s" % (c["chat"][:8], c["title"]))
        for text in c.get("excerpts") or []:
            hint("      " + text)
    if not found["chats"]:
        print("  None found.")
    if found["more"]:
        hint("  And %d more." % found["more"])
    if found["not_readable"]:
        hint("  %d without readable text." % found["not_readable"])
    print()
    hint("Read one with `volley chats %s ID`. AgentVolley keeps no copy." % found["app"])
    if found.get("warning"):
        row(False, "Incomplete", found["warning"])
    return 0


def main(argv=None):
    global verbose
    if sys.platform == "win32" and sys.stdout.isatty():
        os.system("")  # switches older Windows consoles to understand colours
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
    p.add_argument("--command", choices=agents.COMMANDS, help="use one of Antigravity's own commands, e.g. goal")
    p.add_argument("--ignore-limit", action="store_true", help="try although a usage limit was reported")
    p = sub.add_parser("review", help="ask an agent to review your current changes")
    p.add_argument("to", choices=agents.AGENTS)
    p.add_argument("focus", nargs="?", default="")
    p.add_argument("--repo", default=".")
    p.add_argument("--since", default="HEAD", metavar="COMMIT", help="default: uncommitted work")
    p.add_argument("--model")
    p.add_argument("--timeout", type=int, default=20, metavar="MIN")
    for name, text in (("status", "progress"), ("result", "outcome")):
        sub.add_parser(name, help=text).add_argument("job", nargs="?", help="default: the newest job")
    sub.add_parser("cancel", help="stop and discard").add_argument("job")
    p = sub.add_parser("wait", help="block until the job ends, then print the outcome")
    p.add_argument("job", nargs="?", help="default: the newest job")
    p.add_argument("--seconds", type=int, default=5 * 3600)
    p = sub.add_parser("reply", help="answer a question or ask for fixes")
    p.add_argument("job")
    p.add_argument("message")
    p.add_argument("--decide", action="store_true", help="settle a job that is waiting for you")
    p = sub.add_parser("accept", help="combine the verified work with your project folder")
    p.add_argument("job")
    p.add_argument("--force", action="store_true", help="accept despite failed checks or scope")
    p.add_argument("--partial", action="store_true", help="take unfinished work")
    sub.add_parser("list", help="recent jobs")
    p = sub.add_parser("answer", help="for agents: answer the question whether they need help")
    p.add_argument("question")
    p.add_argument("needs_help", choices=("yes", "no"))
    p.add_argument("text")
    p = sub.add_parser("chats", help="find and read your earlier chats about this project")
    p.add_argument("app", choices=agents.AGENTS)
    p.add_argument("chat", nargs="?", help="read this chat, an id from the list")
    p.add_argument("--search", metavar="WORDS", help="only chats that contain all of these words")
    p.add_argument("--page", type=int, default=1)
    p.add_argument("--repo", default=".")
    p = sub.add_parser("logs", help="show what was handed over, and how it went")
    p.add_argument("--errors", action="store_true", help="only the problems")
    p.add_argument("--days", type=int, default=30)
    p = sub.add_parser("report", help="make one file to share when something is wrong")
    p.add_argument("--days", type=int, default=30)
    p = sub.add_parser("mcp", help="run the MCP server")
    p.add_argument("--as", dest="me", choices=agents.AGENTS)
    p = sub.add_parser("setup", help="connect Claude and Antigravity to AgentVolley")
    p.add_argument("app", nargs="?", choices=APPS, help="default: every app found on this computer")
    group = p.add_mutually_exclusive_group()
    group.add_argument("--auto", action="store_true", default=None, help="let the agents delegate on their own, without asking you now")
    group.add_argument("--no-auto", dest="auto", action="store_false", help="take that permission back")
    group = p.add_mutually_exclusive_group()
    group.add_argument("--questions", action="store_true", default=None,
                       help="let you ask one app whether the other needs help, without asking you now")
    group.add_argument("--no-questions", dest="questions", action="store_false", help="take that out of the apps again")
    p.add_argument("--remove", action="store_true", help="undo what setup did")
    p.add_argument("--project", action="store_true", help="only add rules to the project you are in")
    p.add_argument("--yes", action="store_true", help="do not ask for confirmation")
    p.add_argument("--verbose", action="store_true", help="show files and paths")
    p = sub.add_parser("widget", help="show the small desktop widget (Windows)")
    p.add_argument("--off", action="store_true", help="stop it, and do not start it with Windows")
    p = sub.add_parser("doctor", help="check the installation")
    p.add_argument("--live", action="store_true", help="send one tiny test message to each agent")
    p.add_argument("--verbose", action="store_true", help="show files and paths")
    a = parser.parse_args(argv)
    verbose = getattr(a, "verbose", False)
    try:
        if a.cmd in ("status", "wait", "result") and not a.job:
            a.job = core.latest_job()
        if a.cmd == "mcp":
            return mcp.serve(a.me)
        if a.cmd == "setup":
            if a.project:
                if a.app or a.auto is not None or a.questions is not None:
                    parser.error("--project cannot be combined with an app or another choice")
                return setup_project(Path.cwd(), a.remove, a.yes)
            if a.remove:
                return remove(a.app) if a.app else remove_all()
            if False in (a.auto, a.questions) and True not in (a.auto, a.questions):  # only take something back
                chosen = [a.app] if a.app else APPS
                good = [set_auto(chosen, False)] if a.auto is False else []
                good += [set_questions(chosen, False)] if a.questions is False else []
                return 0 if all(good) else 1
            if in_project_venv():
                print(VENV % sys.prefix)
                if not confirm("Use this copy anyway?", a.yes):
                    return 1
            if not a.app:
                return setup_all(a.auto, a.questions)
            code = setup(a.app)
            good = [set_auto([a.app], a.auto)] if a.auto is not None else []
            good += [set_questions([a.app], a.questions)] if a.questions is not None else []
            return code if all(good) else 1
        if a.cmd == "widget":
            return 0 if set_widget(not a.off) else 1
        if a.cmd == "doctor":
            return doctor(a.live)
        if a.cmd == "chats":
            return show_chats(chats.look(str(Path(a.repo).resolve()), a.app, search=a.search, chat=a.chat, page=a.page))
        if a.cmd == "logs":
            return show_logs(a.days, a.errors)
        if a.cmd == "report":
            text, path = log.report(a.days)
            print(text)
            print("\n" + paint("Saved. Nothing was sent.", "1;32") + " Read the file before you share it:\n  %s" % path)
            return 0
        if a.cmd == "start":
            out = core.start(str(Path(a.repo).resolve()), a.goal, a.to, allowed_paths=a.allow, acceptance=a.accept_when,
                             checks=a.check, model=a.model, timeout_minutes=a.timeout, command=a.command, ignore_limit=a.ignore_limit)
            out["next"] = "volley wait %s" % out["job_id"]
        elif a.cmd == "review":
            out = core.review(str(Path(a.repo).resolve()), a.to, a.focus, since=a.since, model=a.model,
                              timeout_minutes=a.timeout)
            out["next"] = "volley wait %s" % out["job_id"]
        elif a.cmd == "wait":
            core.wait(a.job, a.seconds)
            out = core.result(a.job)
        elif a.cmd == "reply":
            out = core.reply(a.job, None, a.message) if a.decide else core.reply(a.job, a.message)
        elif a.cmd == "accept":
            out = core.accept(a.job, a.force, a.partial)
        elif a.cmd == "answer":
            out = ask.answer(a.question, a.needs_help == "yes", a.text)
        elif a.cmd == "list":
            out = core.list_jobs()
        else:
            out = getattr(core, a.cmd)(a.job)
    except core.VolleyError as exc:
        print("volley: %s" % exc, file=sys.stderr)
        return 1
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0
