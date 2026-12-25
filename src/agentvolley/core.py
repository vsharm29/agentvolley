"""Jobs: create, inspect, answer, cancel, accept. Everything is plain files."""
import fnmatch
import json
import os
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import agents

ACTIVE = ("queued", "running", "checking")
MAX_FIX_ROUNDS = 2
MAX_ANSWERS = 5
LOST_AFTER = 60  # seconds without a heartbeat
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class VolleyError(Exception):
    """A problem to show to the caller as it is."""


def home():
    return Path(os.environ.get("VOLLEY_HOME") or Path.home() / ".agentvolley").resolve()


def job_dir(job_id):
    path = home() / "jobs" / job_id
    if not job_id.replace("-", "").isalnum() or not (path / "job.json").exists():
        raise VolleyError("No such job: %s" % job_id)
    return path


def write_json(path, data):
    tmp = path.with_name(path.name + ".%s.tmp" % secrets.token_hex(3))
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    for attempt in range(20):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:  # Windows: a reader has it open
            time.sleep(0.05)
    os.replace(tmp, path)


def read_json(path):
    for attempt in range(20):
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except PermissionError:
            time.sleep(0.05)
    return json.loads(path.read_text(encoding="utf-8"))


def git(cwd, *args, raw=False):
    proc = subprocess.run(["git", "-C", str(cwd)] + list(args), stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=NO_WINDOW)
    if proc.returncode:
        raise VolleyError("git %s failed: %s" % (args[0], proc.stderr.decode("utf-8", "replace").strip()[:500]))
    return proc.stdout if raw else proc.stdout.decode("utf-8", "replace").strip()


TASK = """# Task from {sender}

{goal}

## Files you may change
{paths}

## Done means
{acceptance}

## Rules
- Work only inside the current directory. It is a disposable git worktree.
- Do not commit, push, merge or switch branches.
- Do not hand this task to another agent.
{commands}- After you stop, these commands are run against your work: {checks}
- If you are missing a decision only the sender can make, write the question to
  `.volley/question.md` and stop. Do not guess.
- Otherwise finish by writing `.volley/result.md`: what you changed, what you
  could not do, and anything the reviewer should look at. Keep it under 300 words.
"""


# agy ends the whole run, and calls it a success, when a command is not pre-approved.
NO_COMMANDS = """- Do not run shell commands, not even to list files. They are not approved here, and
  trying one ends your run. Use your file tools to find, read, create and edit files.
"""


def _commands(agent):
    return NO_COMMANDS if agent == "antigravity" and not os.environ.get("VOLLEY_AGY_COMMANDS") else ""


def _bullets(items, empty):
    return "\n".join("- %s" % i for i in items) if items else empty


def start(repo, goal, to, sender="the user", allowed_paths=None, acceptance=None,
          checks=None, model=None, timeout_minutes=30):
    if to not in agents.AGENTS:
        raise VolleyError("'to' must be one of: %s" % ", ".join(agents.AGENTS))
    if not goal or not goal.strip():
        raise VolleyError("goal is empty")
    allowed_paths, acceptance, checks = allowed_paths or [], acceptance or [], checks or []
    timeout_minutes = max(1, min(int(timeout_minutes), 240))
    where = Path(repo).expanduser()
    if not where.is_absolute() or not where.is_dir():
        raise VolleyError("repo must be the absolute path of an existing folder")
    if os.environ.get("VOLLEY_WORKER") or home() in where.resolve().parents:
        raise VolleyError("This is already a delegated task, so it cannot be delegated again.")
    root = Path(git(where, "rev-parse", "--show-toplevel")).resolve()
    try:
        base = git(root, "rev-parse", "--verify", "HEAD")
    except VolleyError:
        raise VolleyError("The repo has no commits yet. Make a first commit, then try again.")
    try:
        agents.build_command(to, timeout_minutes, model=model)
    except (RuntimeError, ValueError) as exc:
        raise VolleyError(str(exc))
    limit = int(os.environ.get("VOLLEY_MAX_JOBS", "4"))
    if sum(j["status"] in ACTIVE for j in list_jobs(limit=200)) >= limit:
        raise VolleyError("%d jobs are already running. Wait for one or cancel it." % limit)

    job_id = "v-" + secrets.token_hex(4)
    folder = home() / "jobs" / job_id
    tree = home() / "worktrees" / job_id
    folder.mkdir(parents=True)
    tree.parent.mkdir(parents=True, exist_ok=True)
    git(root, "worktree", "add", "--detach", str(tree), base)
    task = TASK.format(sender=sender, goal=goal.strip(), commands=_commands(to),
                       paths=_bullets(allowed_paths, "Any file, but change only what the task needs."),
                       acceptance=_bullets(acceptance, "The goal above is met."),
                       checks=", ".join("`%s`" % c for c in checks) or "(none given)")
    job = {"id": job_id, "to": to, "from": sender, "repo": str(root), "base": base, "tree": str(tree),
           "goal": goal.strip(), "allowed_paths": allowed_paths, "checks": checks, "model": model,
           "timeout_minutes": timeout_minutes, "created": time.time()}
    write_json(folder / "job.json", job)
    write_json(folder / "state.json", {"status": "queued", "round": 0, "fixes": 0, "answers": 0,
                                       "heartbeat": time.time()})
    _launch(folder, tree, task)
    out = {"job_id": job_id, "status": "queued", "to": to}
    if git(root, "status", "--porcelain", "--untracked-files=normal"):
        out["warning"] = "The repo has uncommitted changes. The worker starts from the last commit and cannot see them."
    return out


def _launch(folder, tree, task):
    note = Path(tree) / ".volley"
    if note.is_symlink():
        raise VolleyError(".volley is a symlink in this repo; refusing to write through it")
    if note.exists():
        shutil.rmtree(note)
    note.mkdir()
    (note / "task.md").write_text(task, encoding="utf-8")
    kwargs = {"creationflags": NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" \
        else {"start_new_session": True}
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(
        [str(Path(__file__).resolve().parent.parent)] + [p for p in [env.get("PYTHONPATH")] if p])
    with open(folder / "runner.log", "ab") as log:
        subprocess.Popen([sys.executable, "-m", "agentvolley.runner", folder.name], stdin=subprocess.DEVNULL,
                         stdout=log, stderr=log, cwd=str(folder), env=env, close_fds=True, **kwargs)


SLOW_START = ("agy is slow to start, often because it waits up to 5 minutes for an MCP server that does not answer. "
              "The job continues after that. See docs/troubleshooting.md.")


def latest_job():
    jobs = list_jobs(limit=1)
    if not jobs:
        raise VolleyError("There are no jobs yet.")
    return jobs[0]["job_id"]


def status(job_id):
    folder = job_dir(job_id)
    job, state = read_json(folder / "job.json"), read_json(folder / "state.json")
    if state["status"] in ACTIVE and time.time() - state["heartbeat"] > LOST_AFTER:
        state["status"] = "lost"
        state["problems"] = ["The background runner stopped (computer restarted or slept?). See runner.log."]
    out = {"job_id": job_id, "to": job["to"], "status": state["status"], "goal": job["goal"][:120],
           "minutes": round((state.get("finished", time.time()) - job["created"]) / 60, 1),
           "fix_rounds_used": state["fixes"]}
    if state["status"] in ACTIVE:
        out.update(current_step=state.get("step"), steps=state.get("steps", 0),
                   seconds_since_output=round(time.time() - state.get("last_output", time.time())))
        if job["to"] == "antigravity" and not out["steps"] and out["seconds_since_output"] > 60:
            out["hint"] = SLOW_START
    if state.get("question"):
        out["question"] = state["question"]
    return out


def wait(job_id, seconds):
    end = time.time() + seconds
    while True:
        now = status(job_id)
        if now["status"] not in ACTIVE or time.time() >= end:
            return now
        time.sleep(min(1, max(0.05, end - time.time())))


NEXT = {
    "ready": "Review the patch yourself, then accept, or reply with fixes.",
    "checks_failed": "Reply with what to fix.",
    "out_of_scope": "The worker changed files it was not allowed to. Reply, or cancel.",
    "no_changes": "Nothing was changed. Read the warnings and summary, then reply or cancel.",
    "needs_input": "Answer the question with reply. Ask the user if you do not know.",
    "failed": "Read the problems. Reply to retry, or cancel.",
    "timed_out": "Reply to continue, or cancel and split the task.",
}


def result(job_id):
    folder = job_dir(job_id)
    state, out = read_json(folder / "state.json"), status(job_id)
    if out["status"] in ACTIVE:
        return out
    for key in ("summary", "files", "checks", "problems", "warnings"):
        if state.get(key):
            out[key] = state[key]
    if (folder / "changes.patch").exists():
        out["patch"] = str(folder / "changes.patch")
    if NEXT.get(out["status"]):
        out["next"] = NEXT[out["status"]]
    return out


def reply(job_id, message):
    folder = job_dir(job_id)
    job, state = read_json(folder / "job.json"), read_json(folder / "state.json")
    current = status(job_id)["status"]
    if current in ACTIVE:
        raise VolleyError("The job is still running. Wait for it, or cancel it.")
    if current in ("accepted", "canceled"):
        raise VolleyError("The job is closed (%s). Start a new one." % current)
    if not message or not message.strip():
        raise VolleyError("message is empty")
    answering = current == "needs_input"
    counter, limit = ("answers", MAX_ANSWERS) if answering else ("fixes", MAX_FIX_ROUNDS)
    if state[counter] >= limit:
        raise VolleyError("Limit of %d %s reached. Stop and ask the user how to continue." % (limit, counter))
    state = {"status": "queued", "round": state["round"] + 1, "fixes": state["fixes"], "answers": state["answers"],
             "session": state.get("session"), "heartbeat": time.time()}
    state[counter] += 1
    task = TASK.format(sender=job["from"], commands=_commands(job["to"]), paths=_bullets(job["allowed_paths"], "Any file, but change only what the task needs."),
                       acceptance="The original task is met and the message above is dealt with.",
                       checks=", ".join("`%s`" % c for c in job["checks"]) or "(none given)",
                       goal="%s\n\n%s\n\n## Original task\n%s" % (
                           "Answer to your question:" if answering else "Your work was reviewed. Fix this:",
                           message.strip(), job["goal"]))
    write_json(folder / "state.json", state)
    _launch(folder, job["tree"], task)
    return {"job_id": job_id, "status": "queued", "round": state["round"]}


def cancel(job_id):
    folder = job_dir(job_id)
    current = status(job_id)["status"]
    if current in ("accepted", "canceled"):
        return status(job_id)
    if current in ACTIVE:
        (folder / "cancel").touch()
        return wait(job_id, 15)
    state = read_json(folder / "state.json")
    state.update(status="canceled", finished=time.time())
    write_json(folder / "state.json", state)
    remove_tree(read_json(folder / "job.json"))
    return status(job_id)


def remove_tree(job):
    try:
        git(job["repo"], "worktree", "remove", "--force", job["tree"])
    except VolleyError:
        pass  # A file may still be open on Windows. `git worktree prune` clears it later.


def accept(job_id, force=False):
    """Apply the verified patch to the user's checkout, staged and uncommitted."""
    folder = job_dir(job_id)
    job, state = read_json(folder / "job.json"), read_json(folder / "state.json")
    current = status(job_id)["status"]
    if current != "ready" and not (force and current in ("checks_failed", "out_of_scope")):
        raise VolleyError("Cannot accept a job that is '%s'." % current)
    patch = str(folder / "changes.patch")
    try:
        git(job["repo"], "apply", "--index", "--check", patch)
    except VolleyError as exc:
        raise VolleyError("The patch does not apply cleanly, so nothing was changed. %s" % exc)
    git(job["repo"], "apply", "--index", patch)
    state.update(status="accepted")
    write_json(folder / "state.json", state)
    remove_tree(job)
    return {"job_id": job_id, "status": "accepted", "files": state.get("files", []),
            "note": "Changes are staged in %s and not committed." % job["repo"]}


def list_jobs(limit=20):
    folder = home() / "jobs"
    found = []
    for path in folder.glob("v-*/state.json") if folder.exists() else []:
        try:
            found.append((read_json(path.parent / "job.json")["created"], path.parent.name))
        except (OSError, ValueError, KeyError):
            continue
    return [status(name) for _, name in sorted(found, reverse=True)[:limit]]


def in_scope(name, patterns):
    if not patterns:
        return True
    for pattern in patterns:
        pattern = pattern.replace("\\", "/")
        if pattern.startswith("./"):
            pattern = pattern[2:]
        if fnmatch.fnmatchcase(name, pattern) or name.startswith(pattern.rstrip("/") + "/"):
            return True
    return False
