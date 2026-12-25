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
MAX_FIX_ROUNDS = 3  # then a person decides
MAX_ANSWERS = 5
LOST_AFTER = 60  # seconds without a heartbeat
QUIET_AFTER, STUCK_AFTER = 180, 600  # seconds without output from the agent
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


def git(cwd, *args, raw=False, env=None):
    proc = subprocess.run(["git", "-C", str(cwd)] + list(args), stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=NO_WINDOW,
                          env=dict(os.environ, **env) if env else None)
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
- If you think a requested fix is wrong, do not make it. Write why, with evidence, to
  `.volley/dispute.md`. Agreeing just to finish helps nobody.
- Otherwise finish by writing `.volley/result.md`: what you changed, what you
  could not do, and anything the reviewer should look at. Keep it under 300 words.
"""


REVIEW = """# Review request from {sender}

Another agent, or a person, changed this project. Review the work. Do not fix it.

## What to look at
{goal}

The change is in `.volley/changes.diff`. The files around you already contain it.

## Rules
- Do not change, create or delete project files.
- Do not hand this task to another agent.
{commands}- Report real problems only: bugs, missed requirements, security, data loss. Name the file
  and line, and say how it fails. Leave out matters of taste.
- If you are answered and still disagree, say why with evidence. If you were wrong, say so.
- If you are missing a decision only the sender can make, write the question to
  `.volley/question.md` and stop.
- Otherwise write `.volley/result.md`. Its first line must be exactly `VERDICT: approve` or
  `VERDICT: changes`. Then list the problems, most serious first. Keep it under 400 words.
"""


# `agy -p` ends the whole run, and calls it a success, when a command is not pre-approved.
NO_COMMANDS = """- Do not run shell commands, not even to list files. They are not approved here and
  can end your run. Use your file tools to find, read, create and edit files.
"""


def _commands(agent):
    return NO_COMMANDS if agent == "antigravity" and not os.environ.get("VOLLEY_AGY_COMMANDS") else ""


def _bullets(items, empty):
    return "\n".join("- %s" % i for i in items) if items else empty


def _open_repo(repo, to, timeout_minutes, model):
    """Everything that must be true before a job may exist."""
    if to not in agents.AGENTS:
        raise VolleyError("'to' must be one of: %s" % ", ".join(agents.AGENTS))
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
    return root, base


def _create(root, base, task, job, notes=None):
    job_id = "v-" + secrets.token_hex(4)
    folder = home() / "jobs" / job_id
    tree = home() / "worktrees" / job_id
    folder.mkdir(parents=True)
    tree.parent.mkdir(parents=True, exist_ok=True)
    git(root, "worktree", "add", "--detach", str(tree), base)
    write_json(folder / "job.json", dict(job, id=job_id, repo=str(root), base=base, tree=str(tree), created=time.time()))
    write_json(folder / "state.json", {"status": "queued", "round": 0, "fixes": 0, "answers": 0,
                                       "heartbeat": time.time()})
    _launch(folder, tree, task, notes)
    return {"job_id": job_id, "status": "queued", "to": job["to"]}


def _minutes(value):
    return max(1, min(int(value), 240))


def start(repo, goal, to, sender="the user", allowed_paths=None, acceptance=None,
          checks=None, model=None, timeout_minutes=30):
    if not goal or not goal.strip():
        raise VolleyError("goal is empty")
    allowed_paths, acceptance, checks = allowed_paths or [], acceptance or [], checks or []
    timeout_minutes = _minutes(timeout_minutes)
    root, base = _open_repo(repo, to, timeout_minutes, model)
    task = TASK.format(sender=sender, goal=goal.strip(), commands=_commands(to),
                       paths=_bullets(allowed_paths, "Any file, but change only what the task needs."),
                       acceptance=_bullets(acceptance, "The goal above is met."),
                       checks=", ".join("`%s`" % c for c in checks) or "(none given)")
    out = _create(root, base, task, {
        "kind": "edit", "to": to, "from": sender, "goal": goal.strip(), "allowed_paths": allowed_paths,
        "checks": checks, "model": model, "timeout_minutes": timeout_minutes})
    if git(root, "status", "--porcelain", "--untracked-files=normal"):
        out["warning"] = "The repo has uncommitted changes. The worker starts from the last commit and cannot see them."
    return out


def _snapshot(root):
    """A commit of the checkout as it is now, new files included. Touches neither files nor index."""
    index = home() / ("index-" + secrets.token_hex(4))
    home().mkdir(parents=True, exist_ok=True)
    who = {"GIT_%s_%s" % (role, key): value for role in ("AUTHOR", "COMMITTER")
           for key, value in (("NAME", "AgentVolley"), ("EMAIL", "agentvolley@localhost"))}
    env = dict(who, GIT_INDEX_FILE=str(index))
    try:
        git(root, "read-tree", "HEAD", env=env)
        git(root, "add", "-A", "--", ".", ":(exclude).volley", env=env)
        return git(root, "commit-tree", git(root, "write-tree", env=env), "-p", "HEAD", "-m", "review", env=env)
    finally:
        for left in (index, index.with_name(index.name + ".lock")):
            if left.exists():
                left.unlink()


def _review_diff(root, since, snapshot):
    diff = git(root, "diff", "--no-color", "--no-ext-diff", "--no-textconv", since, snapshot, raw=True)
    if not diff.strip():
        raise VolleyError("There is nothing to review. If the work is committed already, pass 'since', "
                          "for example HEAD~1 or main.")
    return {"changes.diff": diff}


def review(repo, to, focus="", sender="the user", since="HEAD", model=None, timeout_minutes=20):
    """Ask an agent for an opinion on the current state of the checkout. Changes nothing."""
    timeout_minutes = _minutes(timeout_minutes)
    root, _ = _open_repo(repo, to, timeout_minutes, model)
    if since.startswith("-"):
        raise VolleyError("invalid 'since'")
    since = git(root, "rev-parse", "--verify", since + "^{commit}")
    snapshot = _snapshot(root)
    notes = _review_diff(root, since, snapshot)
    goal = focus.strip() or "Does the change do what it should, without breaking anything?"
    return _create(root, snapshot, REVIEW.format(sender=sender, goal=goal, commands=_commands(to)), {
        "kind": "review", "to": to, "from": sender, "goal": goal, "since": since, "allowed_paths": [],
        "checks": [], "model": model, "timeout_minutes": timeout_minutes}, notes)


def _launch(folder, tree, task, notes=None):
    note = Path(tree) / ".volley"
    if note.is_symlink():
        raise VolleyError(".volley is a symlink in this repo; refusing to write through it")
    if note.exists():
        shutil.rmtree(note)
    note.mkdir()
    (note / "task.md").write_text(task, encoding="utf-8")
    for name, data in (notes or {}).items():
        (note / name).write_bytes(data)
    kwargs = {"creationflags": NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" \
        else {"start_new_session": True}
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(
        [str(Path(__file__).resolve().parent.parent)] + [p for p in [env.get("PYTHONPATH")] if p])
    with open(folder / "runner.log", "ab") as log:
        subprocess.Popen([sys.executable, "-m", "agentvolley.runner", folder.name], stdin=subprocess.DEVNULL,
                         stdout=log, stderr=log, cwd=str(folder), env=env, close_fds=True, **kwargs)


SLOW_START = "Nothing has come back yet. See docs/troubleshooting.md if this lasts longer than two minutes."


def _health(state, out):
    """Is the other agent getting anywhere? Judged by its output, not by what it claims."""
    quiet = out["seconds_since_output"]
    if state["status"] == "checking":
        return "checking", None
    if quiet >= STUCK_AFTER:
        return "stuck", "No output for %d minutes. Cancel it, then try again or do the work yourself." % (quiet // 60)
    if quiet >= QUIET_AFTER:
        return "quiet", "No output for %d minutes. It may be thinking. Look again in a few minutes." % (quiet // 60)
    if not out["steps"] and out["minutes"] > 1:
        return "starting", SLOW_START
    return "working", None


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
                   seconds_since_output=round(time.time() - state.get("last_output", state.get("began", time.time()))))
        out["health"], hint = _health(state, out)
        if hint:
            out["hint"] = hint
    if state.get("question"):
        out["question"] = state["question"]
    return out


def wait(job_id, seconds):
    end = time.time() + seconds
    while True:
        now = status(job_id)
        if now["status"] not in ACTIVE or now.get("health") == "stuck" or time.time() >= end:
            return now
        time.sleep(min(1, max(0.05, end - time.time())))


NEXT = {
    "reviewed": "This is an opinion, so check each point against the code. Fix what is right. If you disagree, reply with evidence.",
    "needs_human": "Stop. Show the user both positions, fairly and briefly, and ask them to decide. Then reply with "
                   "user_decision set to their answer.",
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
    for key in ("verdict", "summary", "dispute", "positions", "files", "checks", "problems", "warnings"):
        if state.get(key):
            out[key] = state[key]
    if out["status"] != "reviewed" and (folder / "changes.patch").exists():
        out["patch"] = str(folder / "changes.patch")
    if NEXT.get(out["status"]):
        out["next"] = NEXT[out["status"]]
    return out


def reply(job_id, message=None, user_decision=None):
    folder = job_dir(job_id)
    job, state = read_json(folder / "job.json"), read_json(folder / "state.json")
    current = status(job_id)["status"]
    if current in ACTIVE:
        raise VolleyError("The job is still running. Wait for it, or cancel it.")
    if current in ("accepted", "canceled"):
        raise VolleyError("The job is closed (%s). Start a new one." % current)
    decided = bool(user_decision and user_decision.strip())
    if decided and current != "needs_human":
        raise VolleyError("user_decision is only for a job that is waiting for the user (needs_human).")
    if current == "needs_human" and not decided:
        raise VolleyError("This job waits for the user. Ask them, then pass their answer as user_decision.")
    message = user_decision if decided else message
    if not message or not message.strip():
        raise VolleyError("message is empty")
    answering = current == "needs_input"
    if decided:
        state.update(fixes=0, answers=0)
    counter, limit = ("answers", MAX_ANSWERS) if answering else ("fixes", MAX_FIX_ROUNDS)
    if state[counter] >= limit:
        state.update(status="needs_human", positions={
            job["from"]: message.strip()[:2000],
            job["to"]: state.get("dispute") or state.get("question") or state.get("summary")
            or "; ".join(state.get("problems") or []) or "(no answer)"})
        write_json(folder / "state.json", state)
        return result(job_id)
    state = {"status": "queued", "round": state["round"] + 1, "fixes": state["fixes"], "answers": state["answers"],
             "session": state.get("session"), "heartbeat": time.time()}
    state[counter] += 1
    review_job = job.get("kind") == "review"
    title = "The user has decided. Follow this:" if decided else "Answer to your question:" if answering else \
        "The author answers your review. The files and the diff are up to date:" if review_job else \
        "Your work was reviewed. Fix this:"
    goal = "%s\n\n%s\n\n## Original request\n%s" % (title, message.strip(), job["goal"])
    if review_job:
        snapshot = _snapshot(job["repo"])
        notes = _review_diff(job["repo"], job["since"], snapshot)
        git(job["tree"], "reset", "-q", "--hard", snapshot)
        git(job["tree"], "clean", "-fdq")
        write_json(folder / "job.json", dict(job, base=snapshot))
        write_json(folder / "state.json", state)
        _launch(folder, job["tree"], REVIEW.format(sender=job["from"], goal=goal, commands=_commands(job["to"])), notes)
        return {"job_id": job_id, "status": "queued", "round": state["round"]}
    task = TASK.format(sender=job["from"], commands=_commands(job["to"]), paths=_bullets(job["allowed_paths"], "Any file, but change only what the task needs."),
                       acceptance="The original task is met and the message above is dealt with.",
                       checks=", ".join("`%s`" % c for c in job["checks"]) or "(none given)",
                       goal=goal)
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
