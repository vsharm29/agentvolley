"""Jobs: create, inspect, answer, cancel, accept. Everything is plain files."""
import contextlib
import fnmatch
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import agents, log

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


def retry(action):
    """Windows refuses while another process has the file open."""
    for _ in range(20):
        try:
            return action()
        except PermissionError:
            time.sleep(0.05)
    return action()


@contextlib.contextmanager
def locked(path):
    """Keep other processes out. Gives False if one of them does not let go within a few seconds."""
    with open(path, "ab") as lock:
        mine = False
        for _ in range(500):
            try:
                if os.name == "nt":
                    import msvcrt
                    lock.seek(0)
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                mine = True
                break
            except OSError:
                time.sleep(0.01)
        yield mine  # closing the file releases the lock


def write_json(path, data):
    tmp = path.with_name(path.name + ".%s.tmp" % secrets.token_hex(3))
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    retry(lambda: os.replace(tmp, path))


def write_settings(path, data):
    """For the settings files of the apps. They can hold keys and can be links, so permissions and links stay as they are."""
    path = Path(os.path.realpath(path))
    path.parent.mkdir(parents=True, exist_ok=True)
    known = path.exists()
    tmp = path.with_name(path.name + ".%s.tmp" % secrets.token_hex(3))
    try:
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600 if known else 0o666), "w", encoding="utf-8") as out:
            out.write(json.dumps(data, indent=2))
        if known:
            shutil.copymode(path, tmp)
        retry(lambda: os.replace(tmp, path))
    finally:
        tmp.unlink(missing_ok=True)


def read_json(path):
    return json.loads(retry(lambda: path.read_text(encoding="utf-8")))


JOB_KEYS = ("id", "repo", "base", "tree", "to", "from", "goal", "created", "allowed_paths", "checks", "model", "timeout_minutes")
STATE_KEYS = ("status", "round", "fixes", "answers", "heartbeat")


def read_record(path, keys):
    """job.json or state.json. A ValueError says that it is damaged."""
    try:
        data = read_json(path)
    except (OSError, ValueError) as exc:
        raise ValueError("%s cannot be read (%s)" % (path.name, type(exc).__name__)) from exc
    lost = [key for key in keys if key not in data] if isinstance(data, dict) else keys
    if lost:
        raise ValueError("%s is damaged, it has no %s" % (path.name, ", ".join(lost)))
    return data


def _records(folder):
    try:
        return read_record(folder / "job.json", JOB_KEYS), read_record(folder / "state.json", STATE_KEYS)
    except ValueError as exc:
        raise VolleyError("The records of this job are damaged: %s. Do the work yourself or "
                          "start a new job. To clear up, the user can delete %s." % (exc, folder)) from exc


def plain_parts(path):
    """The names in a path as the file system sees them: Windows and macOS take `.GIT` and `.git.` for `.git`."""
    return [part.rstrip(" .").lower() for part in Path(path).parts]


IDENTITY = {"GIT_%s_%s" % (role, key): value for role in ("AUTHOR", "COMMITTER")
            for key, value in (("NAME", "AgentVolley"), ("EMAIL", "agentvolley@localhost"))}


def git(cwd, *args, raw=False, env=None, data=None, codes=None):
    proc = subprocess.run(["git", "-C", str(cwd)] + list(args), input=data or b"",
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=NO_WINDOW,
                          env=dict(os.environ, **env) if env else None)
    if proc.returncode not in (codes or (0,)):
        raise VolleyError("git %s failed: %s" % (args[0], proc.stderr.decode("utf-8", "replace").strip()[:500]))
    out = proc.stdout if raw else proc.stdout.decode("utf-8", "replace").strip()
    return (proc.returncode, out) if codes else out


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
{commands}{missing}- After you stop, these commands are run against your work: {checks}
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
  and line, and say how it fails. Take line numbers from the project file itself, never from
  `changes.diff`, where they are different. Leave out matters of taste.
- If you are answered and still disagree, say why with evidence. If you were wrong, say so.
- If you are missing a decision only the sender can make, write the question to
  `.volley/question.md` and stop.
- Otherwise write `.volley/result.md`. Its first line must be exactly `VERDICT: approve` or
  `VERDICT: changes`. Then list the problems, most serious first. Keep it under 400 words.
"""


# `agy -p` ends the whole run, and calls it a success, when a command is not pre-approved.
NO_COMMANDS = """- Do not run shell commands, not even to list files. They are not approved here and
  can end your run. Use your file tools to read, create and edit files.
- `.volley/files.txt` lists all files of the project. Do not guess file names.
"""
MOVES = """- To delete a file, write its path on a line of `.volley/moves.txt`. To rename a file, write
  `old/path -> new/path`. Both are done for you when you stop.
"""


def _commands(agent, moves=False):
    if agent != "antigravity" or os.environ.get("VOLLEY_AGY_COMMANDS"):
        return ""
    return NO_COMMANDS + MOVES * moves


NOISE = re.compile(r"(^|/)(node_modules|__pycache__|\.volley|\.venv|venv|\.[a-z]+_cache|[^/]+\.egg-info)/|\.py[co]$")


def _missing(root):
    """Names of the files that Git ignores. The worker's copy does not have them, and may need them."""
    names = git(root, "ls-files", "--others", "--ignored", "--exclude-standard", "--directory", "-z").split("\0")
    return [n for n in names if n and not NOISE.search(n)][:30]


def _missing_text(names):
    return "- Not in your copy, because Git ignores them: %s. Do not create them. If you need to know\n  what is in them, ask.\n" \
        % ", ".join("`%s`" % n for n in names) if names else ""


def _bullets(items, empty):
    return "\n".join("- %s" % i for i in items) if items else empty


def _check_limit(agent, ignore=False):
    from . import limits  # limits needs this module
    entry = None if ignore else limits.blocked_until(agent)
    if entry:
        when = limits.clock(entry["until"]) if entry["known"] else "an unknown time"
        raise VolleyError("%s has used up its plan until %s. Do this work yourself and tell the user. If they asked for a "
                          "second opinion or for this agent in particular, ask them what to do. Use ignore_limit only if the "
                          "user says the limit is gone." % (agent.capitalize(), when))


def _open_repo(repo, to, timeout_minutes, model, ignore_limit=False):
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
    _check_limit(to, ignore_limit)
    limit = int(os.environ.get("VOLLEY_MAX_JOBS", "4"))
    if sum(j["status"] in ACTIVE for j in list_jobs(limit=200)) >= limit:
        raise VolleyError("%d jobs are already running. Wait for one or cancel it." % limit)
    return root, base


def _sweep():
    """Clear the copies of settled jobs that Windows could not delete at the time, and old reviews."""
    for tree in (home() / "worktrees").glob("v-*"):
        folder = home() / "jobs" / tree.name
        if not folder.exists():  # the user deleted the job's records
            shutil.rmtree(tree, ignore_errors=True)
            continue
        try:
            state = read_record(folder / "state.json", ("status",))
            old = time.time() - state.get("finished", time.time()) > 7 * 86400
            if state["status"] in ("accepted", "canceled") or old and state["status"] in ("reviewed", "no_changes"):
                remove_tree(read_record(folder / "job.json", ("repo", "tree")))
        except (OSError, ValueError, TypeError):
            continue


def _create(root, base, task, job, notes=None):
    _sweep()
    job_id = "v-" + secrets.token_hex(4)
    folder = home() / "jobs" / job_id
    tree = home() / "worktrees" / job_id
    folder.mkdir(parents=True)
    tree.parent.mkdir(parents=True, exist_ok=True)
    git(root, "worktree", "add", "--detach", str(tree), base)
    write_json(folder / "job.json", dict(job, id=job_id, repo=str(root), base=base, tree=str(tree), created=time.time()))
    write_json(folder / "state.json", {"status": "queued", "round": 0, "fixes": 0, "answers": 0,
                                       "heartbeat": time.time()})
    log.job("handover", read_json(folder / "job.json"), command=job.get("command"))
    _launch(folder, tree, task, notes)
    return {"job_id": job_id, "status": "queued", "to": job["to"]}


def _minutes(value):
    return max(1, min(int(value), 240))


def start(repo, goal, to, sender="the user", allowed_paths=None, acceptance=None,
          checks=None, model=None, timeout_minutes=30, command=None, ignore_limit=False):
    if not goal or not goal.strip():
        raise VolleyError("goal is empty")
    if command:
        command = command.strip().lstrip("/").lower()
        if to != "antigravity" or command not in agents.COMMANDS:
            raise VolleyError("command must be one of %s, and only works with antigravity." % ", ".join(agents.COMMANDS))
    allowed_paths, acceptance, checks = allowed_paths or [], acceptance or [], checks or []
    timeout_minutes = _minutes(timeout_minutes)
    root, base = _open_repo(repo, to, timeout_minutes, model, ignore_limit)
    if git(root, "status", "--porcelain", "--untracked-files=normal"):
        base = _snapshot(root)  # let the worker see work that is not committed yet
    missing = _missing(root)
    task = TASK.format(sender=sender, goal=goal.strip(), commands=_commands(to, moves=True),
                       missing=_missing_text(missing),
                       paths=_bullets(allowed_paths, "Any file, but change only what the task needs."),
                       acceptance=_bullets(acceptance, "The goal above is met."),
                       checks=", ".join("`%s`" % c for c in checks) or "(none given)")
    return _create(root, base, task, {
        "kind": "edit", "to": to, "from": sender, "goal": goal.strip(), "allowed_paths": allowed_paths,
        "checks": checks, "model": model, "timeout_minutes": timeout_minutes, "command": command,
        "missing": missing})


def stage_all(root, env=None):
    """Stage everything except our own notes. Git refuses an exclude pattern for a folder that is
    already in .gitignore, so the notes are taken out again afterwards."""
    git(root, "add", "-A", "--", ".", env=env)
    git(root, "reset", "-q", "HEAD", "--", ".volley", env=env)


def _snapshot(root):
    """A commit of the checkout as it is now, new files included. Touches neither files nor index."""
    index = _temp_index()
    env = dict(IDENTITY, GIT_INDEX_FILE=str(index))
    try:
        git(root, "read-tree", "HEAD", env=env)
        stage_all(root, env)
        return git(root, "commit-tree", git(root, "write-tree", env=env), "-p", "HEAD", "-m", "volley", env=env)
    finally:
        _drop(index)


def _review_diff(root, since, snapshot):
    diff = git(root, "diff", "--no-color", "--no-ext-diff", "--no-textconv", since, snapshot, raw=True)
    if not diff.strip():
        raise VolleyError("There is nothing to review. If the work is committed already, pass 'since', "
                          "for example HEAD~1 or main.")
    return {"changes.diff": diff}


def review(repo, to, focus="", sender="the user", since="HEAD", model=None, timeout_minutes=20,
           ignore_limit=False):
    """Ask an agent for an opinion on the current state of the checkout. Changes nothing."""
    timeout_minutes = _minutes(timeout_minutes)
    root, _ = _open_repo(repo, to, timeout_minutes, model, ignore_limit)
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
    (note / "files.txt").write_text(git(tree, "ls-files", "-z").replace("\0", "\n"), encoding="utf-8")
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
    try:
        job, state = _records(folder)
    except VolleyError as exc:
        return {"job_id": job_id, "to": "unknown", "status": "failed", "goal": "(damaged records)", "minutes": 0,
                "fix_rounds_used": 0, "problems": [str(exc)]}
    if state["status"] in ACTIVE and time.time() - state["heartbeat"] > LOST_AFTER:
        state["status"] = "lost"
        state["problems"] = ["The background runner stopped (computer restarted or slept?). See runner.log."]
        if not (folder / "lost").exists():
            (folder / "lost").touch()
            log.job("lost", job, status="lost")
    out = {"job_id": job_id, "to": job["to"], "status": state["status"], "goal": job["goal"][:120],
           "minutes": round((state.get("finished", time.time()) - job["created"]) / 60, 1),
           "fix_rounds_used": state["fixes"]}
    if state["status"] in ACTIVE:
        out.update(current_step=state.get("step"), steps=state.get("steps", 0),
                   seconds_since_output=round(time.time() - state.get("last_output", state.get("began", time.time()))))
        out["health"], hint = _health(state, out)
        if hint:
            out["hint"] = hint
    if state.get("resets"):
        out["resets"] = state["resets"]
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
    "limit_reached": "The other agent's plan is used up. Do not retry before the reset and never agree to paid usage. Read the "
                     "unfinished work in the patch, take what is good with accept and partial=true, finish the rest yourself, "
                     "and tell the user. Ask the user first if this was a review or if they wanted this agent in particular.",
    "reviewed": "This is an opinion, so check each point against the code. Fix what is right. If you disagree, reply with evidence.",
    "needs_human": "Stop. Show the user both positions, fairly and briefly, and ask them to decide. Then reply with "
                   "user_decision set to their answer.",
    "ready": "Review the patch yourself, then accept, or reply with fixes.",
    "checks_failed": "Reply with what to fix.",
    "out_of_scope": "The worker changed files it was not allowed to. Reply, or cancel.",
    "no_changes": "Nothing was changed. Read the warnings and summary, then reply or cancel.",
    "needs_input": "Answer the question with reply. Ask the user if you do not know.",
    "failed": "Read the problems. Reply to retry, or cancel.",
    "timed_out": "Reply to continue with twice the time, or set timeout_minutes. To take what is there, accept with partial=true. "
                 "Or cancel and split the task.",
}


def result(job_id):
    folder = job_dir(job_id)
    out = status(job_id)
    if out["status"] in ACTIVE or out.get("problems"):  # running, or damaged records
        return out
    _, state = _records(folder)
    for key in ("verdict", "summary", "dispute", "positions", "files", "checks", "problems", "warnings", "accepted_because"):
        if state.get(key):
            out[key] = state[key]
    if out["status"] != "reviewed" and (folder / "changes.patch").exists():
        out["patch"] = str(folder / "changes.patch")
    if NEXT.get(out["status"]):
        out["next"] = NEXT[out["status"]]
    if out["status"] == "checks_failed" and state.get("absent"):
        out["next"] = ("This may be a false alarm. The failed check mentions %s, which Git ignores, so the worker's copy does not "
                       "have it. Read the patch. If the work is right, accept with a reason, then run the check in the project. "
                       "If it is wrong, reply with what to fix." % ", ".join(state["absent"]))
    if state.get("dispute") and out["status"] in ("ready", "checks_failed"):
        out["next"] = "Weigh the evidence in 'dispute' first. " + out["next"]
    if state.get("signed_out"):
        out["next"] = ("Ask the user to sign in once by running `%s` in a terminal. Signing in to the desktop app is not "
                       "enough. Never ask for a password or code yourself. Then reply to continue, or do the work yourself."
                       % agents.login_command(out["to"]))
    return out


def reply(job_id, message=None, user_decision=None, ignore_limit=False, timeout_minutes=None):
    folder = job_dir(job_id)
    job, state = _records(folder)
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
    _check_limit(job["to"], ignore_limit)
    answering = current == "needs_input"
    if decided:
        state.update(fixes=0, answers=0)
    counter, limit = ("answers", MAX_ANSWERS) if answering else ("fixes", MAX_FIX_ROUNDS)
    if state[counter] >= limit and current != "limit_reached":
        same = job["from"] == job["to"]
        state.update(status="needs_human", positions={
            job["from"] + " (lead)" * same: message.strip()[:2000],
            job["to"] + " (worker)" * same: state.get("dispute") or state.get("question") or state.get("summary")
            or "; ".join(state.get("problems") or []) or "(no answer)"})
        write_json(folder / "state.json", state)
        log.job("needs_human", job, status="needs_human")
        return result(job_id)
    if timeout_minutes or current == "timed_out":
        job["timeout_minutes"] = _minutes(timeout_minutes or job["timeout_minutes"] * 2)
        write_json(folder / "job.json", job)
    state = {"status": "queued", "round": state["round"] + 1, "fixes": state["fixes"], "answers": state["answers"],
             "session": state.get("session"), "heartbeat": time.time()}
    state[counter] += current != "limit_reached"  # running out is nobody's mistake
    log.job("reply", job, status="running", after=current, user_decided=decided or None)
    review_job = job.get("kind") == "review"
    title = "The user has decided. Follow this:" if decided else "Answer to your question:" if answering else \
        "You were cut off by a usage limit. Your files are as you left them. Continue:" if current == "limit_reached" else \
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
    task = TASK.format(sender=job["from"], commands=_commands(job["to"], moves=True),
                       missing=_missing_text(job.get("missing")), paths=_bullets(job["allowed_paths"], "Any file, but change only what the task needs."),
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
    job, state = _records(folder)
    state.update(status="canceled", finished=time.time())
    write_json(folder / "state.json", state)
    log.job("closed", job, status="canceled", after=current)
    remove_tree(job)
    return status(job_id)


def remove_tree(job):
    try:
        git(job["repo"], "worktree", "remove", "--force", job["tree"])
    except VolleyError:
        pass  # A file may still be open on Windows. The next job tries again.
    if Path(job["tree"]).parent == home() / "worktrees":
        shutil.rmtree(job["tree"], ignore_errors=True)  # Windows can leave the empty folder behind


def _temp_index():
    home().mkdir(parents=True, exist_ok=True)
    return home() / ("index-" + secrets.token_hex(4))


def _drop(index):
    for left in (index, index.with_name(index.name + ".lock")):
        left.unlink(missing_ok=True)


def _write_files(root, tree, names):
    """Write files of a git tree to disk, with the line endings the user's git is set to."""
    index = _temp_index()
    try:
        git(root, "read-tree", tree, env={"GIT_INDEX_FILE": str(index)})
        git(root, "checkout-index", "-f", "-z", "--stdin", env={"GIT_INDEX_FILE": str(index)},
            data="".join(n + "\0" for n in names).encode("utf-8"))
    finally:
        _drop(index)


def _names(root, *args):
    return [n for n in git(root, "diff", "--name-only", "--no-renames", "-z", *args).split("\0") if n]


def _links(root, tree):
    """The links in a git tree: name to target."""
    found = []
    for entry in git(root, "ls-tree", "-r", "-z", "--full-tree", tree, raw=True).split(b"\0"):
        about, _, name = entry.partition(b"\t")
        if about.startswith(b"120000 "):
            found.append((name.decode("utf-8", "surrogateescape"), about.split()[2]))
    if not found:
        return {}
    data, links = git(root, "cat-file", "--batch", raw=True, data=b"".join(blob + b"\n" for _, blob in found)), {}
    for name, _ in found:
        head, _, data = data.partition(b"\n")
        size = int(head.split()[2])
        links[name], data = data[:size].decode("utf-8", "surrogateescape"), data[size + 1:]
    return links


def _leaves(name, links):
    """Does this link lead out of the project, or into .git? Follows the other links in the tree on the way. Goes by the
    names alone, because the target need not exist, and it can be somewhere else once the work is accepted."""
    todo, place = [*name.split("/")], []
    known = {tuple(plain_parts(link)): target for link, target in links.items()}
    for _ in range(1000):
        if not todo:
            return False
        part = todo.pop(0)
        if part in ("", "."):
            continue
        if part == "..":
            if not place:
                return True
            place.pop()
            continue
        place += plain_parts(part)
        if place[-1:] in ([".git"], ["git~1"]):  # Windows also knows .git by its short name
            return True
        target = known.get(tuple(place))
        if target is not None:
            target = target.replace("\\", "/")
            if target.startswith("/") or re.match(r"[A-Za-z]:", target):
                return True
            place.pop()
            todo = target.split("/") + todo
    return True  # links that go in circles


def bad_links(root, before, after):
    """Links in the tree `after` that lead out of the project and did not do so in `before`."""
    old, new = _links(root, before), _links(root, after)
    return [name for name in new if _leaves(name, new) and not (old.get(name) == new[name] and _leaves(name, old))]


def bad_links_text(names):
    return "Links that lead out of the project are not allowed: " + ", ".join(names[:20])


def _merge(root, job_id, commits, drafts):
    """Merge in a throwaway worktree. Returns the merged tree, or the files that clash."""
    place = home() / "worktrees" / (job_id + "-merge-" + secrets.token_hex(2))
    git(root, "worktree", "add", "--detach", str(place), commits[0])
    try:
        code, out = git(place, "merge", "--no-commit", "--no-ff", commits[1], codes=(0, 1), env=IDENTITY)
        clashes = _names(place, "--diff-filter=U")
        for name in clashes:
            if (place / name).is_file():
                (drafts / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(place / name, drafts / name)
        if code and not clashes:
            raise VolleyError("The work could not be combined, so nothing was changed. %s" % out[-300:])
        return (None if clashes else git(place, "write-tree")), clashes
    finally:
        remove_tree({"repo": root, "tree": str(place)})


def accept(job_id, force=False, partial=False, reason=None):
    """Combine the verified work with the user's checkout as it is now. Never commits.
    A reason lets an agent take work whose check only failed for want of an ignored file."""
    folder = job_dir(job_id)
    job, state = _records(folder)
    current = status(job_id)["status"]
    excused = current == "checks_failed" and bool(state.get("absent")) and len((reason or "").strip()) >= 10
    unfinished = partial and current in ("limit_reached", "timed_out", "failed", "lost") and job.get("kind") != "review"
    if unfinished:
        outside = [f for f in state.get("files") or [] if not in_scope(f, job["allowed_paths"])]
        if not state.get("files") or outside:
            raise VolleyError("There is no unfinished work to take." if not outside else
                              "The unfinished work touches files outside the allowed paths: %s" % ", ".join(outside[:20]))
    elif current != "ready" and not excused and not (force and current in ("checks_failed", "out_of_scope")):
        raise VolleyError("Cannot accept a job that is '%s'.%s" % (current, " Pass a reason of at least ten characters: why is the "
                          "work right although the check failed?" if current == "checks_failed" and state.get("absent") else ""))
    root, index = job["repo"], _temp_index()
    try:
        env = {"GIT_INDEX_FILE": str(index)}
        git(root, "read-tree", job["base"], env=env)
        git(root, "apply", "--cached", str(folder / "changes.patch"), env=env)
        theirs = git(root, "write-tree", env=env)
    finally:
        _drop(index)
    links = bad_links(root, job["base"], theirs)
    if links:  # not even with force
        raise VolleyError(bad_links_text(links) + ". Nothing was changed.")
    now = _snapshot(root)
    commits = [git(root, "commit-tree", tree, "-p", job["base"], "-m", "volley", env=IDENTITY)
               for tree in (now + "^{tree}", theirs)]
    drafts = folder / "conflicts"
    merged, clashes = _merge(root, job_id, commits, drafts)
    if clashes:
        log.job("conflict", job, status="conflict", files=len(clashes))
        return {"job_id": job_id, "status": "conflict", "files": clashes, "drafts": str(drafts),
                "note": "You both changed the same lines, so nothing was applied.",
                "next": "Combine both versions in the project yourself. The drafts mark each clash with <<<<<<< and >>>>>>>, "
                        "yours first. The other changed files are in the patch. If the two versions express different "
                        "decisions, settle that with reply first. Run the checks, then cancel this job.",
                "patch": str(folder / "changes.patch")}
    links = bad_links(root, now, merged)  # two harmless links can lead out together
    if links:
        raise VolleyError(bad_links_text(links) + ". Nothing was changed.")
    gone = _names(root, "--diff-filter=D", now, merged)
    _write_files(root, merged, _names(root, "--diff-filter=d", now, merged))
    for name in gone:
        (Path(root) / name).unlink()
    state.update(status="accepted", **({"accepted_because": reason.strip()[:500]} if excused else {}))
    write_json(folder / "state.json", state)
    log.job("accepted", job, status="accepted", after=current)
    remove_tree(job)
    mixed = git(root, "rev-parse", now + "^{tree}") != git(root, "rev-parse", job["base"] + "^{tree}")
    out = {"job_id": job_id, "status": "accepted", "files": state.get("files", []),
           "note": "The changes are in %s, not committed." % root}
    if unfinished:
        out["next"] = "This work is unfinished and was never checked. Complete it, then run the checks."
    elif mixed:
        out["next"] = "The project changed while the job ran, and both sets of changes were combined. Run the checks again."
    if excused:
        out["next"] = "Run this in the project now: %s. If it fails here too, fix it. Tell the user that it failed in the " \
                      "worker's copy, and why you accepted the work." % ", ".join(
                          "`%s`" % c["command"] for c in state["checks"] if not c["passed"])
    return out


def list_jobs(limit=20):
    folder = home() / "jobs"
    found = []
    for path in folder.glob("v-*/state.json") if folder.exists() else []:
        try:
            found.append((read_record(path.parent / "job.json", ("created",))["created"], path.parent.name))
        except ValueError:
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
