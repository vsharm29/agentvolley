"""Detached process that owns one round of one job: run, snapshot, verify."""
import os
import re
import signal
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

from . import acp, agents, core, limits, log


MAX_NUDGES = 3


def kill_tree(proc):
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, creationflags=core.NO_WINDOW)
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def spawn(cmd, **kwargs):
    if os.name == "nt":
        kwargs["creationflags"] = core.NO_WINDOW
    else:
        kwargs["start_new_session"] = True
    kwargs.setdefault("stdin", subprocess.DEVNULL)
    return subprocess.Popen(cmd, **kwargs)


def hang_up(proc):
    """End an agent that would otherwise wait for another message."""
    try:
        proc.stdin.close()
    except OSError:
        pass
    try:
        proc.wait(5)
    except subprocess.TimeoutExpired:
        kill_tree(proc)


def read_note(tree, name, limit):
    path = Path(tree) / ".volley" / name
    if path.is_symlink() or not path.is_file():
        return None
    return path.read_text(encoding="utf-8", errors="replace").strip()[:limit] or None


class Round:
    def __init__(self, folder):
        self.folder = folder
        self.job = core.read_record(folder / "job.json", core.JOB_KEYS)
        self.state = core.read_record(folder / "state.json", core.STATE_KEYS)
        self.stop = None

    def save(self, **changes):
        self.state.update(changes, heartbeat=time.time())
        core.write_json(self.folder / "state.json", self.state)

    def supervise(self, proc, deadline, tick=lambda: None):
        """Wait for proc. Kill it on cancel or timeout."""
        last_beat = 0
        while proc.poll() is None:
            if (self.folder / "cancel").exists():
                self.stop = "canceled"
            elif time.time() > deadline:
                self.stop = "timed_out"
            if self.stop:
                kill_tree(proc)
                proc.wait()
                return
            if time.time() - last_beat > 2:
                tick()
                self.save()
                last_beat = time.time()
            time.sleep(0.1)

    def run_agent(self, deadline):
        job, number = self.job, self.state["round"]
        cmd = agents.build_command(job["to"], job["timeout_minutes"], self.state.get("session"), job["model"],
                                   job.get("command"))
        env = dict(os.environ, VOLLEY_WORKER="1")
        env.pop("CLAUDECODE", None)  # lets the claude CLI start from inside a Claude Code session
        reader = agents.Reader(job["to"])
        seen = [time.time()]
        errors = self.folder / ("errors-%d.log" % number)
        chat = agents.uses_acp(job["to"])
        with open(errors, "wb") as err:
            proc = spawn(cmd, stdout=subprocess.PIPE, stderr=err, cwd=job["tree"], env=env,
                         stdin=subprocess.PIPE if chat else subprocess.DEVNULL)

            def pump():
                with open(self.folder / ("events-%d.jsonl" % number), "wb") as log:
                    def record(line):
                        log.write(line)
                        log.flush()
                        seen[0] = time.time()

                    if chat:
                        try:
                            client = acp.Client(proc, reader, record)
                            session = client.open(job["tree"], self.state.get("session"), job["model"])
                            client.prompt(session, agents.prompt(job["to"], job.get("command")))
                            notes = [Path(job["tree"]) / ".volley" / n for n in ("result.md", "question.md", "dispute.md")]
                            for _ in range(MAX_NUDGES):  # agy ends its turn when one action is refused
                                if not client.refused or not reader.ok or any(n.exists() for n in notes) \
                                        or limits.from_reply(reader.final):
                                    break
                                client.prompt(session, agents.CONTINUE)
                        except (acp.AcpError, OSError, ValueError) as exc:
                            reader.ok, reader.error = False, str(exc)
                        hang_up(proc)
                        return
                    for line in proc.stdout:
                        record(line)
                        reader.feed(line.decode("utf-8", "replace"))

            thread = threading.Thread(target=pump, daemon=True)
            thread.start()
            self.supervise(proc, deadline, lambda: self.state.update(
                step=reader.step, steps=reader.steps, last_output=seen[0],
                session=reader.session or self.state.get("session")))
            thread.join(10)
        self.state.update(step=reader.step, steps=reader.steps, last_output=seen[0],
                          session=reader.session or self.state.get("session"))
        # After a finished turn we close agy ourselves, so its exit code says nothing.
        code = 0 if chat and reader.ok else proc.returncode
        return code, reader, errors.read_text(encoding="utf-8", errors="replace").strip()

    def move_files(self):
        """Delete and rename what the worker listed. Antigravity has no tool for that. Returns the lines left undone."""
        tree, undone = Path(self.job["tree"]).resolve(), []

        def inside(name):
            name = name.strip().strip("`").replace("\\", "/")
            path = tree / name
            if not name or Path(name).is_absolute() or ".." in Path(name).parts or {".git", ".volley"} & set(core.plain_parts(name)):
                return None
            return path if path.parent.resolve().is_relative_to(tree) else None

        for line in (read_note(tree, "moves.txt", 20000) or "").splitlines():
            line = re.sub(r"^[-*]\s+", "", line.strip())
            if not line:
                continue
            old, arrow, new = line.partition(" -> ")
            try:
                old, new = inside(old), inside(new) if arrow else None
                # lexists: a link that points to nothing is there too, and must not be overwritten
                if not old or arrow and (not new or os.path.lexists(new)) or not (old.is_file() or old.is_symlink()):
                    if not (old and not arrow and not old.exists()):  # already gone is fine
                        undone.append(line[:200])
                elif arrow:
                    new.parent.mkdir(parents=True, exist_ok=True)
                    old.rename(new)
                else:
                    old.unlink()
            except (OSError, ValueError, RuntimeError):  # such as a folder that is a link to nothing, or a name that cannot be
                undone.append(line[:200])
        return undone

    def absent(self, checks):
        """The ignored files that explain the failed checks, if they explain every one of them."""
        found = set()
        for check in checks:
            if check["passed"]:
                continue
            text = check["output_tail"].replace("\\", "/")
            names = [n for n in self.job.get("missing") or []
                     if re.search(r"(?<![\w.-])" + re.escape(n.rstrip("/")) + (r"/+" if n.endswith("/") else r"(?![\w-])"), text)]
            if not names:
                return []
            found.update(names)
        return sorted(found)

    def snapshot(self):
        """Save the patch before checks run, so build output never gets in."""
        tree, base = self.job["tree"], self.job["base"]
        core.stage_all(tree)
        patch = core.git(tree, "diff", "--cached", "--binary", "--no-color", "--no-ext-diff", "--no-textconv",
                         "--no-renames", "--src-prefix=a/", "--dst-prefix=b/", base, raw=True)
        (self.folder / "changes.patch").write_bytes(patch)
        names = core.git(tree, "diff", "--cached", "--name-only", "--no-renames", "-z", base)
        return [n for n in names.split("\0") if n]

    def run_checks(self, deadline):
        done = []
        for number, command in enumerate(self.job["checks"]):
            self.save(status="checking", step=command[:160])
            log = self.folder / ("check-%d-%d.log" % (self.state["round"], number))
            with open(log, "wb") as out:
                proc = spawn(command, shell=True, stdout=out, stderr=subprocess.STDOUT, cwd=self.job["tree"],
                             env=dict(os.environ, VOLLEY_WORKER="1"))
                self.supervise(proc, deadline)
            passed = proc.returncode == 0 and not self.stop
            entry = {"command": command, "passed": passed}
            if not passed:
                entry["output_tail"] = log.read_text(encoding="utf-8", errors="replace")[-1500:]
            done.append(entry)
            if self.stop:
                break
        return done

    def finish(self, status, **changes):
        if status == "canceled":
            core.remove_tree(self.job)  # first, so that nobody is told "canceled" while the folder is still in use
        self.save(status=status, finished=time.time(), **changes)
        problem = " ".join(changes.get("problems") or []) if status in ("failed", "limit_reached") else ""
        log.job("result", self.job, error=log.clean(problem, self.job["repo"], self.job["tree"]) if problem else None,
                **log.outcome(self.state))

    def run(self):
        deadline = time.time() + self.job["timeout_minutes"] * 60
        self.save(status="running", step="starting", began=time.time())
        code, reader, stderr = self.run_agent(deadline)
        warnings = []
        if self.stop == "canceled":
            return self.finish("canceled")
        undone = self.move_files() if self.job.get("kind") != "review" else []
        if undone:
            warnings.append("Could not delete or rename: " + "; ".join(undone[:10]))
        files = self.snapshot()
        summary = read_note(self.job["tree"], "result.md", 3000) or (str(reader.final)[:3000] if reader.final else None)
        if self.stop:
            return self.finish(self.stop, files=files, summary=summary,
                               problems=["Stopped at the time limit (%d min)." % self.job["timeout_minutes"]])
        limit = limits.from_reply(reader.final) if self.job["to"] == "antigravity" else None
        if code or not reader.ok:
            limit = limit or reader.limit or limits.from_error(self.job["to"], reader.error) \
                or limits.from_error(self.job["to"], stderr[-3000:])
        if limit:
            resets = limits.remember(self.job["to"], limit)
            return self.finish("limit_reached", files=files, summary=read_note(self.job["tree"], "result.md", 3000),
                               resets=limits.clock(resets) if resets else "unknown", problems=[limit["text"]])
        limits.forget(self.job["to"])
        command = self.job.get("command")
        if command and reader.commands and command not in reader.commands:
            warnings.append("This Antigravity does not offer /%s, so it was probably ignored." % command)
        if (code or not reader.ok) and (agents.signed_out(reader.error) or agents.signed_out(stderr[-3000:])):
            return self.finish("failed", signed_out=True, files=files, problems=[
                "%s is not signed in on the command line." % self.job["to"].capitalize()])
        if code or not reader.ok:
            return self.finish("failed", files=files, summary=summary, problems=[
                p for p in ["Exit code %s" % code, reader.error, stderr[-800:]] if p])
        question = read_note(self.job["tree"], "question.md", 2000)
        if question:
            return self.finish("needs_input", files=files, question=question)

        # An agent can skip a blocked action and still report success.
        if reader.blocked:
            warnings.append("Blocked actions: " + ", ".join(sorted(set(reader.blocked))))
        denied = [line for line in stderr.splitlines() if re.search(r"denied|permission|approv", line, re.I)]
        if denied:
            warnings.append("The agent reported: " + " | ".join(denied)[:600])
        if self.job.get("kind") == "review":
            found = re.match(r"\W*VERDICT\W+(approve|changes)\b", summary or "", re.I)
            if files:
                warnings.append("The reviewer edited files. Those edits were discarded.")
            return self.finish("reviewed", summary=summary, warnings=warnings,
                               verdict=found.group(1).lower() if found else "unclear")
        dispute = read_note(self.job["tree"], "dispute.md", 2000)
        if dispute:
            self.state["dispute"] = dispute
            warnings.append("The worker disagrees with something. Read 'dispute' before you decide.")
        outside = [f for f in files if not core.in_scope(f, self.job["allowed_paths"])]
        if not files:
            return self.finish("no_changes", files=files, summary=summary, warnings=warnings)
        links = core.bad_links(self.job["tree"], self.job["base"], core.git(self.job["tree"], "write-tree"))
        if outside or links:  # do not execute work that broke the rules
            return self.finish("out_of_scope", files=files, summary=summary, warnings=warnings, problems=(
                ["Changed outside the allowed paths: " + ", ".join(outside[:20])] if outside else [])
                + ([core.bad_links_text(links)] if links else []))
        checks = self.run_checks(deadline)
        if self.stop:
            return self.finish(self.stop, files=files, checks=checks, problems=["Stopped while running checks."])
        if not checks:
            warnings.append("No checks were given, so nothing has been verified.")
        passed = all(c["passed"] for c in checks)
        self.finish("ready" if passed else "checks_failed", files=files, summary=summary,
                    absent=[] if passed else self.absent(checks), checks=checks, warnings=warnings)


def give_up(folder, exc):
    """The records are damaged, so there is no round to run. Say so in the job and in the log."""
    log.crash(exc, "runner")
    try:
        state = core.read_record(folder / "state.json", core.STATE_KEYS)
    except ValueError:
        state = {"round": 0, "fixes": 0, "answers": 0}
    now = time.time()
    core.write_json(folder / "state.json", dict(state, status="failed", heartbeat=now, finished=now, problems=[str(exc)]))
    log.write("result", job=folder.name, status="failed", error=log.clean(exc))


def main():
    folder = core.home() / "jobs" / sys.argv[1]
    try:
        current = Round(folder)
    except Exception as exc:
        traceback.print_exc()
        return give_up(folder, exc)
    try:
        current.run()
    except Exception as exc:  # the caller must never be left waiting
        traceback.print_exc()
        log.crash(exc, "runner")
        current.finish("failed", problems=["%s: %s" % (type(exc).__name__, exc)])


if __name__ == "__main__":
    main()
