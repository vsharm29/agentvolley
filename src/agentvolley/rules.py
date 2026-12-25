"""Short delegation rules in the files agents read. Only ever touches its own marked block."""
import os
import re
import shutil
import time
from pathlib import Path

from .core import VolleyError, git

BEGIN = "<!-- agentvolley:begin (managed by AgentVolley, change it with `volley setup`) -->"
PROJECT_BEGIN = "<!-- agentvolley:begin (delegation rules, saved at the user's request) -->"
END = "<!-- agentvolley:end -->"
BLOCK = re.compile(r"\n*<!-- agentvolley:begin.*?-->\n(.*?)<!-- agentvolley:end -->\n?", re.S)

PERSONAL = """## AgentVolley

The `agentvolley` tools can hand coding work to {other}, in the background.

- In a larger task, give {other} the self-contained parts (pages, tests, boilerplate, bulk edits) without being asked, and say that you did.
- Do small tasks yourself. Keep architecture, security and risky business logic yourself.
- When the user states a lasting rule about who does what in a project, offer to save it with `volley_remember`. Do not write it to CLAUDE.md or GEMINI.md yourself: the other agent would not see it.
- Rules in the project come before these. Without the `agentvolley` tools, or while carrying out a `.volley/task.md`, ignore this section.
"""


def personal_file(app):
    if app == "antigravity":
        return Path.home() / ".gemini" / "GEMINI.md"
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "CLAUDE.md"


def _read(path):
    try:
        return path.read_bytes().decode("utf-8") if path.exists() else ""
    except UnicodeDecodeError:
        raise VolleyError("%s is not UTF-8 text, so it was left alone." % path) from None


def _put(path, body, begin):
    """Replace, add or (with body None) remove our block. Everything else stays byte for byte."""
    old = _read(path)
    eol = "\r\n" if "\r\n" in old else "\n"
    text = old.replace("\r\n", "\n") if eol == "\r\n" else old
    if eol == "\r\n" and text.replace("\n", "\r\n") != old:
        raise VolleyError("%s mixes line endings, so it was left alone." % path)
    found = BLOCK.search(text)
    if "agentvolley:begin" in text and not found:
        raise VolleyError("The AgentVolley section in %s is damaged. Please fix or delete it by hand." % path)
    block = "" if body is None else "%s\n%s\n%s\n" % (begin, body.strip("\n"), END)
    before, after = (text[:found.start()], text[found.end():]) if found else (text, "")
    if block and before:
        before = before.rstrip("\n") + "\n\n"
    elif before and found:
        before += "\n"
    new = (before + block + after).replace("\n", eol)
    if new == old:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(new.encode("utf-8"))
    return True


def has_personal(app):
    return "agentvolley:begin" in _read(personal_file(app))


def set_personal(app, on):
    path = personal_file(app)
    if not on and not has_personal(app):
        return None
    backup = None
    if path.exists():
        backup = path.with_name(path.name + time.strftime(".%Y%m%d-%H%M%S.bak"))
        shutil.copy2(path, backup)
    body = PERSONAL.format(other="Claude" if app == "antigravity" else "Antigravity") if on else None
    if not _put(path, body, BEGIN) and backup:
        backup.unlink()
    return path


PROJECT_DEFAULTS = (
    "If the agentvolley tools are available, the other agent (Claude or Antigravity) may take self-contained parts of "
    "larger tasks: pages, tests, boilerplate, bulk edits. Say when you do this.",
    "Do small tasks yourself, and keep architecture, security and risky business logic with the agent the user talks to.",
)
LINK = re.compile(r"@(\./)?AGENTS\.md\b")


def project_root(folder):
    try:
        return Path(git(folder, "rev-parse", "--show-toplevel"))
    except VolleyError:
        raise VolleyError("%s is not inside a Git repository. Open your project folder first." % folder) from None


def project_files(root):
    """The files that saving rules in this project would change."""
    claude = root / "CLAUDE.md"
    return [root / "AGENTS.md"] + ([] if LINK.search(_read(claude)) or claude.is_symlink() else [claude])


def clear_project(root):
    return _put(root / "AGENTS.md", None, PROJECT_BEGIN)


def project_rule(repo, rule, forget=False):
    """Save or drop one rule in the project's AGENTS.md, and make sure Claude Code reads that file."""
    if os.environ.get("VOLLEY_WORKER"):
        raise VolleyError("A delegated task cannot change the project's rules.")
    rule = " ".join((rule or "").split()).lstrip("-* ").strip()
    if not rule or len(rule) > 300 or "<!--" in rule or "-->" in rule:
        raise VolleyError("The rule must be one plain sentence of at most 300 characters.")
    where = Path(repo).expanduser()
    if not where.is_absolute() or not where.is_dir():
        raise VolleyError("repo must be the absolute path of an existing folder")
    root = project_root(where)
    path = root / "AGENTS.md"
    found = BLOCK.search(_read(path).replace("\r\n", "\n"))
    rules = re.findall(r"^- (.+)$", found.group(1), re.M) if found else []
    if forget:
        if rule not in rules:
            raise VolleyError("No such rule. Saved rules: %s" % ("; ".join(rules) or "none"))
        rules.remove(rule)
    elif rule not in rules:
        rules.append(rule)
    body = "## Working with AgentVolley\n\n" + "\n".join("- " + r for r in rules) if rules else None
    changed = ["AGENTS.md"] if _put(path, body, PROJECT_BEGIN) else []
    claude = root / "CLAUDE.md"
    text = _read(claude)
    if rules and not LINK.search(text) and not claude.is_symlink():
        eol = "\r\n" if "\r\n" in text else "\n"
        claude.write_bytes((text + (eol if text and not text.endswith("\n") else "") + (eol if text else "")
                            + "@AGENTS.md" + eol).encode("utf-8"))
        changed.append("CLAUDE.md")
    return {"rules": rules, "changed_files": changed, "note": "Not committed. Tell the user which files changed."}
