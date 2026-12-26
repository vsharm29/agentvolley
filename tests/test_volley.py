import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from agentvolley import acp, agents, cli, core, limits, log, mcp, rules, runner, widget  # noqa: E402

FAKE = str(ROOT / "tests" / "fake_agent.py")
CHECK = '"%s" check.py' % sys.executable


class Case(unittest.TestCase):
    def setUp(self):
        # Not TemporaryDirectory: on Windows a background process may still hold a file, and Python 3.12
        # then retries until it ends in a RecursionError.
        self.tmp = SimpleNamespace(name=tempfile.mkdtemp(prefix="volley-"))
        self.addCleanup(shutil.rmtree, self.tmp.name, ignore_errors=True)
        base = Path(self.tmp.name).resolve()
        self.repo = base / "my repo"
        self.repo.mkdir()
        env = {"VOLLEY_HOME": str(base / "home"),
               "VOLLEY_AGY_CMD": json.dumps([sys.executable, FAKE, "agy"]),
               "VOLLEY_CLAUDE_CMD": json.dumps([sys.executable, FAKE, "claude"])}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("VOLLEY_WORKER", None)
        (self.repo / "check.py").write_text(
            "import sys, pathlib\npathlib.Path('build.out').write_text('x')\n"
            "sys.exit('good' not in pathlib.Path('app/page.txt').read_text(encoding='utf-8'))\n")
        self.git("init", "-q")
        self.git("config", "user.email", "t@example.com")
        self.git("config", "user.name", "t")
        self.git("add", "-A")
        self.git("commit", "-qm", "first")

    def git(self, *args):
        return core.git(self.repo, *args)

    def go(self, goal, to="antigravity", **kw):
        kw.setdefault("checks", [CHECK])
        return core.start(str(self.repo), goal, to, **kw)["job_id"]

    def end(self, job):
        core.wait(job, 40)
        return core.result(job)

    def with_print_mode(self):
        """Use `agy -p`, the fallback, instead of `agy acp`."""
        patcher = mock.patch.dict(os.environ, {"VOLLEY_AGY_PRINT": "1"})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_project_that_ignores_our_folder(self):
        (self.repo / ".gitignore").write_text(".volley/\n")
        out = self.end(self.go("Make it good"))
        self.assertEqual((out["status"], out["files"]), ("ready", ["app/page.txt"]), out)

    def with_ignored_data(self):
        (self.repo / ".gitignore").write_text("data/\nbuild.out\n__pycache__/\n")
        (self.repo / "data").mkdir()
        (self.repo / "data/tax.json").write_text("{}")
        (self.repo / "__pycache__").mkdir()
        (self.repo / "__pycache__/x.pyc").write_text("x")
        return '"%s" -c "open(\'data/tax.json\')"' % sys.executable

    def test_false_alarm_for_want_of_an_ignored_file(self):
        needs_data = self.with_ignored_data()
        job = self.go("Build", checks=[CHECK, needs_data])
        out = self.end(job)
        self.assertEqual(out["status"], "checks_failed", out)
        self.assertIn("may be a false alarm", out["next"])
        self.assertIn("data/", out["next"])
        task = (Path(core.read_json(core.job_dir(job) / "job.json")["tree"]) / ".volley/task.md").read_text(encoding="utf-8")
        self.assertIn("`data/`", task)
        self.assertNotIn("pycache", task)
        for reason in (None, "", "ok"):
            with self.assertRaisesRegex(core.VolleyError, "Pass a reason"):
                core.accept(job, reason=reason)
        done = core.accept(job, reason="data/tax.json is ignored, the code is right")
        self.assertEqual(done["status"], "accepted")
        self.assertIn("tax.json", done["next"])
        self.assertTrue((self.repo / "app/page.txt").exists())
        self.assertIn("ignored", core.result(job)["accepted_because"])

    def test_a_reason_does_not_excuse_a_real_failure(self):
        needs_data = self.with_ignored_data()
        for checks in ([CHECK], [CHECK, needs_data]):  # one failure has nothing to do with the ignored file
            job = self.go("BROKEN", checks=checks)
            out = self.end(job)
            self.assertEqual((out["status"], out["next"]), ("checks_failed", "Reply with what to fix."))
            with self.assertRaisesRegex(core.VolleyError, "Cannot accept"):
                core.accept(job, reason="I would like to have it anyway")

    def test_deletes_and_renames_for_the_worker(self):
        (self.repo / "old.txt").write_text("old")
        (self.repo / "my pic.bin").write_bytes(bytes(range(256)))
        (self.repo.parent / "outside.txt").write_text("keep")
        out = self.end(self.go("MOVES"))
        self.assertEqual(out["status"], "ready", out)
        self.assertEqual(sorted(out["files"]), ["app/page.txt", "art/my pic.bin", "my pic.bin", "old.txt"])
        warning = " ".join(out["warnings"])
        for refused in ("../outside.txt", ".git", "art/x -> ../y"):
            self.assertIn(refused, warning)
        self.assertNotIn("gone.txt", warning)
        core.accept(out["job_id"])
        self.assertFalse((self.repo / "old.txt").exists() or (self.repo / "my pic.bin").exists())
        self.assertEqual((self.repo / "art/my pic.bin").read_bytes(), bytes(range(256)))
        self.assertTrue((self.repo.parent / "outside.txt").exists())

    def need_links(self):
        try:
            os.symlink("nothing", Path(self.tmp.name) / "try")
        except OSError:
            self.skipTest("this user may not make links")

    def tree(self, links):
        """A git tree with these links, made without the file system, so that it works everywhere."""
        env = {"GIT_INDEX_FILE": str(Path(self.tmp.name) / "links-index")}
        core.git(self.repo, "read-tree", "HEAD", env=env)
        for name, target in links.items():
            blob = core.git(self.repo, "hash-object", "-w", "--stdin", data=target.encode())
            core.git(self.repo, "update-index", "--add", "--cacheinfo", "120000,%s,%s" % (blob, name), env=env)
        return core.git(self.repo, "write-tree", env=env)

    def test_which_links_lead_out_of_the_project(self):
        for links, bad in (
                ({"a": "check.py", "app/b": "../check.py", "c": "not/there", "d": ".", "e": "app/../x"}, []),
                ({"a": "../x"}, ["a"]), ({"app/b": "../../x"}, ["app/b"]), ({"a": "app/../../x"}, ["a"]),
                ({"a": "/etc/passwd"}, ["a"]), ({"a": "C:/Users"}, ["a"]), ({"a": "C:\\Users"}, ["a"]),
                ({"a": "..\\x"}, ["a"]), ({"a": "\\\\server\\share"}, ["a"]),
                ({"a": ".git/hooks"}, ["a"]), ({"a": ".GIT./hooks"}, ["a"]),
                ({"a": "GIT~1/config"}, ["a"]), ({"app/b": "../git~1"}, ["app/b"]), ({"a": "Git~1/hooks/x"}, ["a"]),
                ({"a": "b/config", "b": "gIT~1"}, ["a", "b"]), ({"a": "GIT~10/x", "b": "my-git~1"}, []),
                ({"a": ".github/x"}, []),
                ({"deep/d": "..", "x": "deep/d/../y"}, ["x"]),  # by its letters alone, x stays inside
                ({"deep/d": "..", "x": "Deep/D/../y"}, ["x"]),
                ({"a": "b", "b": "../x"}, ["a", "b"]), ({"a": "b", "b": "a"}, ["a", "b"])):
            with self.subTest(links=links):
                self.assertEqual(core.bad_links(self.repo, "HEAD", self.tree(links)), bad)
        old = self.tree({"mine": "../shared", "in": "sub/../x"})
        self.assertEqual(core.bad_links(self.repo, old, self.tree({"mine": "../shared", "in": "sub/../x"})), [])
        self.assertEqual(core.bad_links(self.repo, old, self.tree({"mine": "../other"})), ["mine"])
        self.assertEqual(core.bad_links(self.repo, old, self.tree({"in": "sub/../x", "sub": "."})), ["in"])

    def test_a_link_out_of_the_project_is_never_offered(self):
        self.need_links()
        job = self.go("Build LINK out to ../../secret", checks=["echo ran> ran.txt"])
        out = self.end(job)
        self.assertEqual(out["status"], "out_of_scope", out)
        self.assertIn("lead out of the project are not allowed: out", out["problems"][0])
        self.assertNotIn("checks", out)
        with self.assertRaisesRegex(core.VolleyError, "lead out"):
            core.accept(job, force=True)
        # Even if the runner had missed it
        folder = core.job_dir(job)
        core.write_json(folder / "state.json", dict(core.read_json(folder / "state.json"), status="ready"))
        with self.assertRaisesRegex(core.VolleyError, "lead out"):
            core.accept(job)
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_links_inside_the_project_keep_working(self):
        self.need_links()
        self.git("config", "core.symlinks", "true")
        job = self.go("Build LINK same.py to check.py LINK later to not/there")
        self.assertEqual(self.end(job)["status"], "ready")
        self.assertEqual(core.accept(job)["status"], "accepted")
        self.assertEqual((os.readlink(self.repo / "same.py"), os.readlink(self.repo / "later").replace("\\", "/")),
                         ("check.py", "not/there"))

    def test_two_harmless_links_that_lead_out_together(self):
        self.need_links()
        self.git("config", "core.symlinks", "true")
        job = self.go("Build LINK x to sub/../y")
        self.assertEqual(self.end(job)["status"], "ready")
        os.symlink(".", self.repo / "sub", target_is_directory=True)
        with self.assertRaisesRegex(core.VolleyError, "lead out"):
            core.accept(job)
        self.assertFalse(os.path.lexists(self.repo / "x"))

    def test_moves_and_links_that_point_to_nothing(self):
        self.need_links()
        tree = Path(self.tmp.name) / "tree"
        (tree / ".volley").mkdir(parents=True)
        for name in "abcd":
            (tree / name).write_text(name)
        for name in ("taken", "gone", "old", "folder"):
            os.symlink("nothing", tree / name)
        (tree / ".volley/moves.txt").write_text("a -> taken\ngone\nold -> new\nb -> folder/b\nc -> a/c\nd\0 -> e\nd -> f\n")
        undone = runner.Round.move_files(SimpleNamespace(job={"tree": str(tree)}))
        self.assertEqual(undone, ["a -> taken", "b -> folder/b", "c -> a/c", "d\0 -> e"])
        self.assertTrue((tree / "taken").is_symlink() and (tree / "new").is_symlink() and (tree / "f").is_file())
        self.assertFalse(os.path.lexists(tree / "gone") or os.path.lexists(tree / "old"))
        self.assertEqual([(tree / n).read_text() for n in "abc"], ["a", "b", "c"])

    def test_deleting_outside_the_allowed_paths_is_out_of_scope(self):
        (self.repo / "old.txt").write_text("old")
        self.assertEqual(self.end(self.go("MOVES", allowed_paths=["app"]))["status"], "out_of_scope")

    def test_only_antigravity_gets_the_file_tool_notes(self):
        for to, told in (("antigravity", True), ("claude", False)):
            job = self.go("Build", to)
            self.end(job)
            note = Path(core.read_json(core.job_dir(job) / "job.json")["tree"]) / ".volley"
            self.assertEqual("moves.txt" in (note / "task.md").read_text(encoding="utf-8"), told)
            self.assertEqual((note / "files.txt").read_text(encoding="utf-8").split("\n")[0], "check.py")

    def test_both_positions_are_kept_when_claude_works_for_claude(self):
        job = self.go("CRASH", "claude", sender="claude")
        for _ in range(core.MAX_FIX_ROUNDS):
            self.end(job)
            core.reply(job, "again")
        self.end(job)
        self.assertEqual(core.reply(job, "still wrong")["positions"].keys(), {"claude (lead)", "claude (worker)"})

    def test_more_time_after_a_timeout(self):
        job = self.go("SLEEP", timeout_minutes=1)
        folder = core.job_dir(job)
        core.write_json(folder / "job.json", dict(core.read_json(folder / "job.json")))
        core.cancel(job)
        state = core.read_json(folder / "state.json")
        core.write_json(folder / "state.json", dict(state, status="timed_out"))
        with mock.patch.object(core, "_launch"):
            core.reply(job, "go on")
            self.assertEqual(core.read_json(folder / "job.json")["timeout_minutes"], 2)
            core.write_json(folder / "state.json", dict(state, status="timed_out"))
            core.reply(job, "go on", timeout_minutes=45)
            self.assertEqual(core.read_json(folder / "job.json")["timeout_minutes"], 45)

    def test_empty_folders_left_by_windows_are_cleared(self):
        job = self.go("Build")
        self.end(job)
        core.accept(job)
        tree = Path(core.read_json(core.job_dir(job) / "job.json")["tree"])
        self.assertFalse(tree.exists())
        tree.mkdir()
        other = self.go("Build")
        self.assertFalse(tree.exists())
        self.end(other)
        self.assertTrue(Path(core.read_json(core.job_dir(other) / "job.json")["tree"]).exists())
        shutil.rmtree(core.job_dir(other))  # cleaning up old jobs by hand is allowed
        self.end(self.go("Build"))
        self.assertFalse((core.home() / "worktrees" / other).exists())

    def test_print_mode_fallback(self):
        self.with_print_mode()
        job = self.go("BROKEN")
        self.assertEqual(self.end(job)["status"], "checks_failed")
        core.reply(job, "Make it good")
        self.assertEqual(self.end(job)["status"], "ready")

    def test_a_refused_command_does_not_end_the_job(self):
        out = self.end(self.go("HASTY", command="goal"))
        self.assertEqual((out["status"], out["files"]), ("ready", ["app/page.txt"]), out)
        self.assertIn("Get-ChildItem", out["warnings"][0])

    def test_first_message_forbids_commands_only_for_antigravity(self):
        self.assertIn("Do not run any shell command", agents.prompt("antigravity", "goal"))
        self.assertNotIn("shell command", agents.prompt("claude"))
        with mock.patch.dict(os.environ, {"VOLLEY_AGY_COMMANDS": "1"}):
            self.assertNotIn("shell command", agents.prompt("antigravity"))

    def test_only_file_work_inside_the_worktree_is_allowed(self):
        out = self.end(self.go("RULES"))
        self.assertEqual(out["status"], "ready", out)
        for name in ("npm test", "Edit outside", "Edit git"):
            self.assertIn(name, out["warnings"][0])

    def test_an_invalid_path_is_refused_and_the_job_goes_on(self):
        out = self.end(self.go("NULLPATH"))
        self.assertEqual((out["status"], out["files"]), ("ready", ["app/page.txt"]), out)
        self.assertIn("Edit null", out["warnings"][0])
        for bad in ("a\0b", "C:/a\0b"):
            self.assertFalse(acp.inside(bad, self.repo), bad)
        for error in (OSError, ValueError, RuntimeError):
            with mock.patch.object(Path, "resolve", side_effect=error):
                self.assertFalse(acp.inside("a", self.repo))
        client = acp.Client(None, agents.Reader("antigravity"), None)
        client.cwd = str(self.repo)
        options = [{"kind": "allow_once", "optionId": "yes"}, {"kind": "reject_once", "optionId": "no"}]
        for places, answer in (([{"path": "a"}], "yes"), ([{"path": "a"}, "../b"], "no"), ([{"path": 5}], "no"), (5, "no"), ({}, "no")):
            got = client._decide({"toolCall": {"kind": "edit", "locations": places}, "options": options})
            self.assertEqual(got["optionId"], answer, places)

    def run_round(self, job):
        with mock.patch.object(sys, "argv", ["runner", job]), contextlib.redirect_stderr(io.StringIO()):
            runner.main()

    def test_damaged_records_end_in_a_clear_status(self):
        for name in ("job.json", "state.json"):
            for damage in ("", '{"id": "v-', "[]", "{}", "\0\0"):
                with self.subTest(name=name, damage=damage):
                    job = self.go("NOTHING")
                    self.end(job)
                    (core.job_dir(job) / name).write_text(damage)
                    before = core.result(job)  # nobody has repaired anything yet
                    self.assertEqual(before["status"], "failed")
                    self.assertIn(name, before["problems"][0])
                    self.run_round(job)
                    out = core.result(job)
                    self.assertEqual(out["status"], "failed")
                    self.assertIn(name, out["problems"][0])
                    crash, result = self.events()[-2:]
                    self.assertEqual((crash["event"], crash["where"], result["event"], result["job"], result["status"]),
                                     ("error", "runner", "result", job, "failed"))
                    if name == "job.json":
                        for action in (core.accept, core.cancel, lambda j: core.reply(j, "again")):
                            with self.assertRaisesRegex(core.VolleyError, "records of this job are damaged"):
                                action(job)
                    else:
                        core.reply(job, "again")
                        self.assertEqual(self.end(job)["status"], "no_changes")
        self.assertEqual(self.end(self.go("Build"))["status"], "ready")  # and other jobs still start
        core.list_jobs()

    def test_git_folder_is_protected_however_it_is_spelled(self):
        folder = self.repo / "copy"
        for name in ("a.txt", "new/b.txt", ".github/x.yml", ".gitignore"):
            self.assertTrue(acp.inside(str(folder / name), folder), name)
        for name in (".git", ".GIT/hooks/x", "sub/.Git./config", "../copy2/a.txt", "../a.txt", "."):
            self.assertFalse(acp.inside(str(folder / name), folder), name)

    def test_replayed_history_is_ignored(self):
        job = self.go("NOTHING")
        self.end(job)
        core.reply(job, "again")
        self.assertEqual(self.end(job)["summary"], "done")

    def test_signed_out_agents_are_noticed(self):
        for to in agents.AGENTS:
            self.assertIs(cli.signed_in(to), True)
        with mock.patch.dict(os.environ, {"FAKE_SIGNED_OUT": "1"}):
            for to in agents.AGENTS:
                with self.subTest(to=to):
                    self.assertIs(cli.signed_in(to), False)
                    out = self.end(self.go("Build", to))
                    self.assertEqual(out["status"], "failed")
                    self.assertIn("not signed in", out["problems"][0])
                    self.assertIn(agents.login_command(to), out["next"])

    def test_sign_in_check_deletes_no_folder(self):
        # On Windows agy may still hold it. With Python 3.12 that ended in a RecursionError.
        with mock.patch("shutil.rmtree", side_effect=AssertionError), mock.patch("os.rmdir", side_effect=AssertionError):
            self.assertIs(cli.signed_in("antigravity"), True)
            self.assertIs(cli.signed_in("antigravity"), True)
        self.assertTrue((core.home() / "check").is_dir())

    def test_setup_offers_the_sign_in(self):
        for answer, logins in (("n", 0), ("", 2)):
            with mock.patch.object(cli, "signed_in", return_value=False), mock.patch("builtins.print"), \
                    mock.patch("sys.stdin") as stdin, mock.patch("builtins.input", return_value=answer), \
                    mock.patch.object(cli.subprocess, "call") as call:
                stdin.isatty.return_value = True
                self.assertFalse(cli.check_agents())
                self.assertEqual(call.call_count, logins)
        with mock.patch.object(cli.agents, "base_command", return_value=None), mock.patch("builtins.print") as shown:
            self.assertFalse(cli.check_agents())
        self.assertIn("install", str(shown.call_args_list))

    def test_doctor_live(self):
        self.assertEqual(cli.live_test("antigravity", agents.base_command("antigravity")), (True, "OK"))

    def test_setup_finds_the_packaged_windows_app(self):
        base = Path(self.tmp.name)
        folder = base / "Packages/Claude_abc/LocalCache/Roaming/Claude"
        folder.mkdir(parents=True)
        with mock.patch.object(sys, "platform", "win32"), \
                mock.patch.dict(os.environ, {"LOCALAPPDATA": str(base), "APPDATA": str(base / "Roaming")}):
            self.assertEqual(cli.config_path("claude-desktop"), folder / "claude_desktop_config.json")
            newer = base / "Claude-Data/claude_abc"
            newer.mkdir(parents=True)
            self.assertEqual(cli.config_path("claude-desktop"), newer / "claude_desktop_config.json")

    def test_both_directions_verify_and_accept(self):
        for to in agents.AGENTS:
            with self.subTest(to=to):
                out = self.end(self.go("Build", to, allowed_paths=["app"]))
                self.assertEqual(out["status"], "ready", out)
                self.assertEqual(out["files"], ["app/page.txt"])  # no build.out, no .volley
                self.assertTrue(out["checks"][0]["passed"])
                self.assertFalse((self.repo / "app").exists())  # untouched until accepted
                core.accept(out["job_id"])
                self.assertIn("नमस्ते", (self.repo / "app/page.txt").read_text(encoding="utf-8"))
                self.assertEqual(self.git("status", "--porcelain"), "?? app/")
                self.assertEqual(len(self.git("worktree", "list").splitlines()), 1)
                self.git("clean", "-fdq")

    def test_worker_claims_success_but_check_fails_then_fix(self):
        job = self.go("BROKEN")
        self.assertEqual(self.end(job)["status"], "checks_failed")
        with self.assertRaises(core.VolleyError):
            core.accept(job)
        core.reply(job, "Make it good")
        out = self.end(job)
        self.assertEqual(out["status"], "ready", out)
        self.assertIn("resumed=True", out["summary"])

    def test_fix_rounds_are_limited(self):
        job = self.go("CRASH")
        for _ in range(core.MAX_FIX_ROUNDS):
            self.assertEqual(self.end(job)["status"], "failed")
            core.reply(job, "again")
        self.assertIn("quota", " ".join(self.end(job)["problems"]))
        out = core.reply(job, "still wrong")
        self.assertEqual(out["status"], "needs_human")
        self.assertEqual(out["positions"]["the user"], "still wrong")
        self.assertIn("quota", out["positions"]["antigravity"])
        with self.assertRaisesRegex(core.VolleyError, "waits for the user"):
            core.reply(job, "again")
        core.reply(job, user_decision="Do it my way")
        self.assertIn("The user has decided", (core.home() / "worktrees" / job / ".volley/task.md").read_text(encoding="utf-8"))
        self.end(job)
        with self.assertRaisesRegex(core.VolleyError, "only for a job"):
            core.reply(job, user_decision="again")

    def test_worker_can_disagree(self):
        job = self.go("DISPUTE")
        self.end(job)
        core.reply(job, "Change it")
        out = self.end(job)
        self.assertEqual((out["status"], out["dispute"]), ("ready", "The spec says otherwise"))

    def test_review_in_both_directions(self):
        (self.repo / "new.txt").write_text("bad\n")
        before = self.git("status", "--porcelain")
        for to in agents.AGENTS:
            with self.subTest(to=to):
                (self.repo / "new.txt").write_text("bad\n")
                job = core.review(str(self.repo), to, "MEDDLE")["job_id"]
                out = self.end(job)
                self.assertEqual((out["status"], out["verdict"]), ("reviewed", "changes"), out)
                self.assertIn("discarded", out["warnings"][0])
                self.assertEqual(self.git("status", "--porcelain"), before)
                with self.assertRaises(core.VolleyError):
                    core.accept(job, force=True)
                (self.repo / "new.txt").write_text("good\n")  # the author fixes it, the reviewer looks again
                core.reply(job, "Fixed")
                self.assertEqual(self.end(job)["verdict"], "approve")
        self.assertEqual(self.end(core.review(str(self.repo), "claude", "NOVERDICT")["job_id"])["verdict"], "unclear")

    def test_review_of_committed_work_and_of_nothing(self):
        with self.assertRaisesRegex(core.VolleyError, "nothing to review"):
            core.review(str(self.repo), "claude")
        (self.repo / "new.txt").write_text("good\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "second")
        self.assertEqual(self.end(core.review(str(self.repo), "claude", since="HEAD~1")["job_id"])["verdict"], "approve")

    def test_usage_limit_in_both_directions(self):
        for to in agents.AGENTS:
            with self.subTest(to=to):
                job = self.go("LIMIT", to, allowed_paths=["app"])
                out = self.end(job)
                self.assertEqual((out["status"], out["files"]), ("limit_reached", ["app/page.txt"]), out)
                self.assertRegex(out["resets"], r"\d\d:\d\d")
                for again in (lambda: self.go("x", to), lambda: core.reply(job, "go on")):
                    with self.assertRaisesRegex(core.VolleyError, "used up its plan"):
                        again()
                with self.assertRaises(core.VolleyError):
                    core.accept(job)
                self.assertIn("unfinished", core.accept(job, partial=True)["next"])
                self.assertEqual((self.repo / "app/page.txt").read_text(), "half")
                self.git("clean", "-fdq")

    def test_work_goes_on_after_the_limit(self):
        job = self.go("LIMIT")
        self.end(job)
        core.reply(job, "Go on", ignore_limit=True)
        out = self.end(job)
        self.assertEqual((out["status"], out["fix_rounds_used"]), ("ready", 0))
        self.assertIsNone(limits.blocked_until("antigravity"))  # success clears the memory of the limit

    def test_claude_worker_gets_no_connectors(self):
        self.assertIn("--strict-mcp-config", agents.build_command("claude", 5))
        with mock.patch.dict(os.environ, {"VOLLEY_CLAUDE_MCP": "1"}):
            self.assertNotIn("--strict-mcp-config", agents.build_command("claude", 5))

    def test_limit_wording(self):
        self.assertEqual(limits.reset_in("Resets in 1d2h3m4s."), 93784)
        for text in ("I built the page. It shows when a quota is reached.", "Quota reached is now a status in app.py.", "", None):
            self.assertIsNone(limits.from_reply(text), text)
        self.assertTrue(limits.from_reply("\u26a0 Third-party quota reached. Resets in 14s."))
        self.assertTrue(limits.from_error("claude", "You've hit your session limit \u00b7 resets 1:10pm (Australia/Sydney)"))
        self.assertIsNone(limits.from_error("claude", "API Error: overloaded"))

    def test_antigravity_commands(self):
        out = self.end(self.go("COMMAND", command="/goal"))
        self.assertEqual((out["status"], out.get("warnings")), ("ready", None))
        self.assertIn("+/goal Read the file .volley/task.md", Path(out["patch"]).read_text(encoding="utf-8"))
        self.assertIn("/boost", self.end(self.go("COMMAND", command="boost"))["warnings"][0])  # not on offer
        for to, command in (("claude", "goal"), ("antigravity", "schedule"), ("antigravity", "trader-broker")):
            with self.assertRaisesRegex(core.VolleyError, "command must be"):
                self.go("x", to, command=command)

    def test_health(self):
        for quiet, steps, minutes, expected in ((5, 3, 9, "working"), (5, 0, 2, "starting"), (200, 3, 9, "quiet"), (700, 3, 20, "stuck")):
            out = {"seconds_since_output": quiet, "steps": steps, "minutes": minutes}
            self.assertEqual(core._health({"status": "running"}, out)[0], expected)
        self.assertEqual(core._health({"status": "checking"}, {"seconds_since_output": 999})[0], "checking")

    def test_waiting_ends_early_when_the_agent_is_stuck(self):
        job = self.go("SLEEP")
        with mock.patch.object(core, "STUCK_AFTER", 1):
            began = time.time()
            self.assertEqual(core.wait(job, 60)["health"], "stuck")
            self.assertLess(time.time() - began, 30)
        core.cancel(job)

    def test_question_and_answer(self):
        job = self.go("ASK")
        out = self.end(job)
        self.assertEqual((out["status"], out["question"]), ("needs_input", "Which colour?"))
        core.reply(job, "Blue")
        out = self.end(job)
        self.assertEqual((out["status"], out["fix_rounds_used"]), ("ready", 0))

    def test_scope_blocked_and_empty(self):
        self.with_print_mode()
        self.assertEqual(self.end(self.go("STRAY", allowed_paths=["app/"]))["status"], "out_of_scope")
        out = self.end(self.go("BLOCKED"))
        self.assertIn("Blocked actions: run_command", out["warnings"])
        self.assertEqual(self.end(self.go("NOTHING"))["status"], "no_changes")
        self.assertIn("nothing has been verified", " ".join(self.end(self.go("x", checks=[]))["warnings"]))

    def test_denied_command_that_agy_reports_as_success(self):
        self.with_print_mode()
        out = self.end(self.go("DENIED"))  # the shape seen with a real agy on Windows
        self.assertEqual(out["status"], "no_changes")
        self.assertIn("Blocked actions: command", out["warnings"])

    def test_only_antigravity_is_told_not_to_run_commands(self):
        for to, told in (("antigravity", True), ("claude", False)):
            job = self.go("Build", to)
            task = (core.home() / "worktrees" / job / ".volley/task.md").read_text(encoding="utf-8")
            self.assertEqual("Do not run shell commands" in task, told)
            self.end(job)

    def test_wait_without_a_job_uses_the_newest(self):
        self.end(self.go("Build"))
        job = self.go("Build")
        with mock.patch("builtins.print") as shown:
            self.assertEqual(cli.main(["wait"]), 0)
        self.assertEqual(json.loads(shown.call_args[0][0])["job_id"], job)

    def test_doctor_shows_the_message_not_the_json(self):
        self.assertEqual(agents.answer('{"usage": {"n": 1}, "result": "Not logged in"}'), "Not logged in")
        self.assertEqual(agents.answer("plain"), "plain")

    def test_status_then_cancel_kills_children(self):
        job = self.go("SLEEP")
        for _ in range(100):
            now = core.status(job)
            if now.get("steps"):
                break
            time.sleep(0.1)
        self.assertEqual((now["status"], now["current_step"]), ("running", "Write slow.txt"))
        pid = int((core.home() / "worktrees" / job / "child.pid").read_text())
        self.assertEqual(core.cancel(job)["status"], "canceled")
        self.assertFalse((core.home() / "worktrees" / job).exists())  # gone by the time we are told
        if os.name != "nt":
            time.sleep(0.3)
            state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], stdout=subprocess.PIPE).stdout.decode().strip()
            self.assertTrue(state == "" or state.startswith("Z"), state)

    def test_conflict_changes_nothing(self):
        job = self.go("Build")
        self.end(job)
        (self.repo / "app").mkdir()
        (self.repo / "app/page.txt").write_text("mine")
        out = core.accept(job)
        self.assertEqual((out["status"], out["files"]), ("conflict", ["app/page.txt"]))
        self.assertEqual((self.repo / "app/page.txt").read_text(), "mine")
        draft = (Path(out["drafts"]) / "app/page.txt").read_text(encoding="utf-8")
        self.assertIn("mine", draft)
        self.assertIn("good", draft)

    def test_both_edit_the_same_file(self):
        page = self.repo / "both.txt"
        page.write_text("".join("line %d\n" % n for n in range(20)))
        (self.repo / "old.txt").write_text("x")
        self.git("add", "-A")
        self.git("commit", "-qm", "second")
        page.write_text(page.read_text().replace("line 10\n", "not committed\n"))
        self.git("add", "both.txt")
        index = self.git("diff", "--cached")
        job = self.go("SHARED")  # changes the last line, deletes old.txt
        page.write_text(page.read_text().replace("line 0\n", "lead was here\n"))  # meanwhile, the lead edits it too
        self.assertEqual(self.end(job)["status"], "ready")
        self.assertIn("Run the checks again", core.accept(job)["next"])
        text = page.read_text()
        for part in ("lead was here", "not committed", "worker was here"):
            self.assertIn(part, text)
        self.assertFalse((self.repo / "old.txt").exists())
        self.assertEqual(self.git("diff", "--cached"), index)  # what the user staged stays as it was
        self.assertEqual(self.git("log", "--oneline").count("\n"), 1)  # no commit was made

    def test_no_delegation_loops(self):
        with mock.patch.dict(os.environ, {"VOLLEY_WORKER": "1"}):
            with self.assertRaisesRegex(core.VolleyError, "already a delegated"):
                self.go("x")

    def test_setup_keeps_other_servers(self):
        path = Path(self.tmp.name) / "c.json"
        path.write_text('{"mcpServers": {"other": {"command": "x"}}, "theme": 1}')
        with mock.patch.object(cli, "config_path", return_value=path), mock.patch("builtins.print"):
            self.assertEqual(cli.setup("antigravity"), 0)
            data = json.loads(path.read_text())
            self.assertEqual((sorted(data["mcpServers"]), data["theme"]), (["agentvolley", "other"], 1))
            path.write_text("{ // comment\n}")
            self.assertEqual(cli.setup("antigravity"), 1)
            self.assertEqual(path.read_text(), "{ // comment\n}")

    def test_personal_rules_are_added_updated_and_removed(self):
        home = Path(self.tmp.name) / "user"
        mine = home / ".claude/CLAUDE.md"
        mine.parent.mkdir(parents=True)
        for original in (b"# Mine\r\nBe brief.\r\n", "# Mine\nनमस्ते\n".encode(), b""):
            with self.subTest(original=original), mock.patch.object(Path, "home", return_value=home), \
                    mock.patch.dict(os.environ), mock.patch("builtins.print"), mock.patch("sys.stdin") as stdin:
                os.environ.pop("CLAUDE_CONFIG_DIR", None)
                mine.write_bytes(original)
                stdin.isatty.return_value = True
                with mock.patch("builtins.input", return_value="n"):
                    cli.set_auto(cli.APPS, None)
                self.assertEqual(mine.read_bytes(), original)  # no means no
                with mock.patch("builtins.input", return_value="") as asked:
                    cli.set_auto(cli.APPS, None)
                    once = mine.read_bytes()
                    cli.set_auto(cli.APPS, None)  # running setup again neither asks nor duplicates
                self.assertEqual(asked.call_count, 1)
                self.assertEqual(mine.read_bytes(), once)
                self.assertTrue(once.startswith(original))
                self.assertIn(b"to Antigravity", once)
                self.assertIn("to Claude", (home / ".gemini/GEMINI.md").read_text(encoding="utf-8"))
                cli.set_auto(cli.APPS, False)
                self.assertEqual(mine.read_bytes(), original)

    def test_setup_without_a_terminal_does_not_edit_personal_files(self):
        home = Path(self.tmp.name) / "user"
        with mock.patch.object(Path, "home", return_value=home), mock.patch("builtins.print"), mock.patch("sys.stdin") as stdin:
            stdin.isatty.return_value = False
            cli.set_auto(cli.APPS, None)
        self.assertFalse(home.exists())

    def test_project_rules(self):
        (self.repo / "CLAUDE.md").write_text("# Ours")
        (self.repo / "AGENTS.md").write_text("# Team\n\nUse tabs.\n")
        out = rules.project_rule(str(self.repo), "- Keep src/orders with Claude.")
        self.assertEqual(out["changed_files"], ["AGENTS.md", "CLAUDE.md"])
        rules.project_rule(str(self.repo), "UI goes to Antigravity.")
        out = rules.project_rule(str(self.repo), "UI goes to Antigravity.")
        self.assertEqual((len(out["rules"]), out["changed_files"]), (2, []))
        self.assertEqual((self.repo / "CLAUDE.md").read_text(), "# Ours\n\n@AGENTS.md\n")
        text = (self.repo / "AGENTS.md").read_text()
        self.assertTrue(text.startswith("# Team\n\nUse tabs.\n\n<!-- agentvolley:begin"), text)
        for rule in out["rules"]:
            rules.project_rule(str(self.repo), rule, forget=True)
        self.assertEqual((self.repo / "AGENTS.md").read_text(), "# Team\n\nUse tabs.\n")
        for bad in ("", "x --> y", "x" * 301):
            with self.assertRaises(core.VolleyError):
                rules.project_rule(str(self.repo), bad)
        with mock.patch.dict(os.environ, {"VOLLEY_WORKER": "1"}), self.assertRaises(core.VolleyError):
            rules.project_rule(str(self.repo), "x")

    def test_setup_covers_every_claude_desktop_file(self):
        base = Path(self.tmp.name)
        new, old = base / "Claude-Data/claude_abc", base / "Packages/Claude_abc/LocalCache/Roaming/Claude"
        for folder in (new, old):
            folder.mkdir(parents=True)
            (folder / "claude_desktop_config.json").write_text('{"mcpServers": {"pi": {"command": "x", "env": {"KEY": "secret"}}}}')
        with mock.patch.object(sys, "platform", "win32"), mock.patch("builtins.print"), \
                mock.patch.dict(os.environ, {"LOCALAPPDATA": str(base), "APPDATA": str(base / "Roaming")}):
            paths = cli.config_paths("claude-desktop")
            self.assertEqual([p.parent for p in paths], [new, old])
            self.assertEqual(cli.connection(paths[0]), "NOT CONNECTED; other servers: pi")
            self.assertEqual(cli.setup("claude-desktop"), 0)
            for path in paths:
                self.assertEqual(cli.connection(path), "connected; other servers: pi")

    def events(self):
        return [json.loads(line) for path in sorted(log.folder().glob("*.jsonl"))
                for line in path.read_text(encoding="utf-8").splitlines()]

    def test_the_log_tells_the_story_but_not_the_content(self):
        job = self.go("BROKEN secret-plan", sender="claude")
        self.end(job)
        core.reply(job, "Make it good, hush-hush")
        self.end(job)
        core.accept(job)
        story = [(e["event"], e.get("status"), e["level"]) for e in self.events()]
        self.assertEqual(story, [("handover", None, "info"), ("result", "checks_failed", "warning"), ("reply", "running", "info"),
                                 ("result", "ready", "info"), ("accepted", "accepted", "info")])
        first, failed = self.events()[:2]
        self.assertEqual((first["from"], first["to"], first["project"], first["job"]), ("claude", "antigravity", "my repo", job))
        self.assertEqual((failed["checks"], failed["checks_failed"], failed["files"]), (1, 1, 1))
        self.assertRegex(first["time"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d$")
        text = json.dumps(self.events())
        for private in ("secret-plan", "hush-hush", "page.txt", "check.py", str(self.repo.parent)):
            self.assertNotIn(private, text)
        only = log.handovers(log.read(1))
        self.assertEqual([(j["status"], j["rounds"]) for j in only], [("accepted", 2)])

    def test_the_log_shows_disagreements_limits_and_crashes(self):
        job = self.go("CRASH")
        for _ in range(core.MAX_FIX_ROUNDS):
            self.end(job)
            core.reply(job, "again")
        self.end(job)
        core.reply(job, "still wrong")
        core.cancel(job)
        seen = [(e["event"], e["level"]) for e in self.events()]
        self.assertIn(("needs_human", "warning"), seen)
        self.assertEqual((seen.count(("result", "error")), seen[-1]), (4, ("closed", "info")))
        self.assertIn("quota", self.events()[1]["error"])
        with mock.patch.object(core, "status", side_effect=ZeroDivisionError("oops")):
            mcp.handle("claude", {"method": "tools/call", "params": {"name": "volley_status", "arguments": {"job_id": job}}})
        last = self.events()[-1]
        self.assertEqual((last["event"], last["level"], last["error"]), ("error", "error", "ZeroDivisionError: oops"))
        self.assertIn("mcp.py:", last["at"])
        mcp.handle("claude", {"method": "tools/call", "params": {"name": "volley_status", "arguments": {"job_id": "v-0"}}})
        self.assertEqual(self.events()[-1]["event"], "refused")

    def test_private_things_are_taken_out_of_error_messages(self):
        with mock.patch.object(Path, "home", return_value=Path("/home/bobby")):
            for text, clean in (
                    (r"open C:\Users\bobby\a\x.json failed", "open <path>/x.json failed"),
                    ("No such file: '/home/bobby/My Docs/x.json'", "No such file: '<path>/x.json'"),
                    (r"in E:\work\shop\src\a.py", r"in <project>\src\a.py"),
                    ("Bobby has key sk-ant-api03-abcdefgh and ghp_abcdefghijkl", "<user> has key <secret> and <secret>"),
                    ("Authorization: Bearer abc.def-123, password=hunter2", "Authorization: Bearer <secret>, password=<secret>"),
                    ("see https://claude.ai/code/help, 3/4 done", "see https://claude.ai/code/help, 3/4 done")):
                with self.subTest(text=text):
                    self.assertEqual(log.clean(text, r"E:\work\shop"), clean)

    def test_the_log_starts_with_the_jobs_that_are_already_there(self):
        with mock.patch.dict(os.environ, {"VOLLEY_LOG": "0"}):
            job = self.go("Build")
            self.end(job)
        self.assertFalse(log.folder().exists())
        for _ in range(2):  # once is enough
            log.write("hello")
        self.assertEqual([(e["event"], e.get("job")) for e in self.events()],
                         [("handover", job), ("result", job), ("hello", None), ("hello", None)])

    def test_old_log_files_are_deleted(self):
        log.folder().mkdir(parents=True)
        for month in range(1, 13):
            (log.folder() / ("2020-%02d.jsonl" % month)).write_text("{}\nbroken")
        (log.folder() / "mine.txt").write_text("keep")
        log.write("hello")
        self.assertEqual(len(list(log.folder().glob("*.jsonl"))), log.KEEP_MONTHS)
        self.assertTrue((log.folder() / "2020-12.jsonl").exists() and (log.folder() / "mine.txt").exists())
        self.assertEqual([e["event"] for e in log.read(1)], ["hello"])

    def test_a_broken_log_never_stops_the_work(self):
        core.home().mkdir(parents=True, exist_ok=True)
        log.folder().write_text("in the way")
        job = self.go("Build")
        self.assertEqual(self.end(job)["status"], "ready")
        self.assertEqual(core.accept(job)["status"], "accepted")

    def test_parallel_jobs_do_not_mix_their_lines(self):
        code = "from agentvolley import log\nfor i in range(200): log.write('x', number=i, text='y' * 300)"
        env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
        log.folder().mkdir(parents=True)
        procs = [subprocess.Popen([sys.executable, "-c", code], env=env) for _ in range(4)]
        self.assertEqual([p.wait(60) for p in procs], [0] * 4)
        self.assertEqual(len(self.events()), 800)

    @unittest.skipUnless(os.name == "nt", "only Windows needs the lock")
    def test_no_line_is_written_without_the_lock(self):
        log.write("first")
        with core.locked(log.folder() / "lock") as mine, mock.patch.object(time, "sleep"):
            self.assertTrue(mine)
            log.write("second")  # gives up without an error
        log.write("third")
        self.assertEqual([e["event"] for e in self.events()], ["first", "third"])

    def test_limits_of_parallel_jobs_are_all_kept(self):
        code = ("import sys, time\nfrom agentvolley import limits\nfor i in range(25):\n"
                "    limits.remember(sys.argv[1], {'resets_in': 5000 + i})\n    limits.forget(sys.argv[1] + 'x')\n"
                "    limits.remember(sys.argv[1] + 'x', {'resets_in': 5000})\n    assert limits.blocked_until(sys.argv[1])")
        core.home().mkdir(parents=True, exist_ok=True)
        env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
        procs = [subprocess.Popen([sys.executable, "-c", code, "agent%d" % n], env=env) for n in range(4)]
        self.assertEqual([p.wait(60) for p in procs], [0] * 4)
        self.assertEqual(len(core.read_json(core.home() / "limits.json")), 8)

    def test_limits_are_not_saved_without_the_lock(self):
        core.home().mkdir(parents=True, exist_ok=True)
        limits.remember("claude", {"resets_in": 5000})
        with core.locked(core.home() / "limits.lock") as mine, mock.patch.object(time, "sleep"):
            self.assertTrue(mine)
            self.assertTrue(limits.remember("antigravity", {"resets_in": 5000}))  # the job still hears when
            limits.forget("claude")
        self.assertTrue(limits.blocked_until("claude"))
        self.assertFalse(limits.blocked_until("antigravity"))

    @unittest.skipUnless(os.name == "nt", "only Windows opens windows")
    def test_no_black_window_flashes_up(self):
        flags, real = [], subprocess.Popen

        class Popen(real):
            def __init__(self, *args, **kwargs):
                flags.append(kwargs.get("creationflags", 0))
                super().__init__(*args, **kwargs)

        claude = json.loads(os.environ["VOLLEY_CLAUDE_CMD"])
        with mock.patch.object(subprocess, "Popen", Popen), contextlib.redirect_stdout(io.StringIO()):
            for look in (lambda: cli.signed_in("claude"), lambda: cli.signed_in("antigravity"), lambda: cli.live_test("claude", claude),
                         lambda: cli.live_test("antigravity", json.loads(os.environ["VOLLEY_AGY_CMD"])), lambda: log.report(1),
                         lambda: cli._setup("claude-code", False), lambda: cli._setup("claude-code", True)):
                look()
            with mock.patch.object(cli, "installed", side_effect=lambda app: app == "claude-code"):
                cli.show_connections()
        self.assertGreaterEqual(len(flags), 10)
        self.assertTrue(all(f & core.NO_WINDOW for f in flags), flags)

    def test_logs_and_report_on_the_command_line(self):
        self.assertIn("None yet.", self.overview("logs")[1])
        self.end(self.go("BROKEN", sender="claude"))
        code, text, _ = self.overview("logs")
        self.assertEqual(code, 0)
        self.assertRegex(text, r"Claude to Antigravity +my repo +checks failed")
        self.assertIn("checks failed (1 of 1)", self.overview("logs", "--errors")[1])
        code, text, _ = self.overview("report")
        self.assertIn("| claude to antigravity | 1 | 0 | 0 |", text)
        self.assertIn("Nothing was sent", text)
        saved = next((core.home() / "reports").glob("*.md")).read_text(encoding="utf-8")
        self.assertIn("project-1", saved)
        self.assertNotIn("my repo", saved)

    def overview(self, *args):
        """What the user sees, with a home folder of its own."""
        base = Path(self.tmp.name)
        config = base / "user/.gemini/config/mcp_config.json"
        config.parent.mkdir(parents=True, exist_ok=True)
        shown = io.StringIO()
        with mock.patch.object(Path, "home", return_value=base / "user"), mock.patch.object(cli, "in_project_venv", return_value=False), \
                mock.patch.object(cli, "installed", side_effect=lambda app: app == "antigravity"), \
                mock.patch("sys.stdin") as stdin, contextlib.redirect_stdout(shown):
            stdin.isatty.return_value = False
            code = cli.main(list(args))
        return code, shown.getvalue(), config

    def test_setup_and_doctor_are_short_and_plain(self):
        code, text, config = self.overview("setup", "--auto")
        self.assertEqual(code, 0, text)
        self.assertRegex(text, r"\u2713 Antigravity +Connected")
        self.assertRegex(text, r"\u2713 Claude +Signed in")
        self.assertLess(len(text.splitlines()), 18, text)
        for clutter in (str(config), ".bak", "\033["):  # no paths, and no colour codes when it is not a terminal
            self.assertNotIn(clutter, text)
        code, text, _ = self.overview("doctor")
        self.assertEqual(code, 0, text)
        self.assertIn("Everything is ready.", text)
        self.assertNotIn(str(config), text)
        self.assertIn(str(config), self.overview("doctor", "--verbose")[1])

    def test_setup_twice_leaves_no_second_backup(self):
        _, _, config = self.overview("setup", "--no-auto")
        config.write_text('{"mcpServers": {}}')
        for _ in range(3):
            self.assertEqual(self.overview("setup", "antigravity")[0], 0)
        self.assertEqual(len(list(config.parent.glob("*.bak"))), 1)

    def test_doctor_says_what_to_do(self):
        code, text, _ = self.overview("doctor")
        self.assertEqual(code, 1)
        self.assertRegex(text, r"\u2717 Antigravity +Not connected")
        self.assertIn("run `volley setup`", text)
        with mock.patch.dict(os.environ, {"FAKE_SIGNED_OUT": "1"}):
            self.assertIn("Not signed in. Run:", self.overview("doctor")[1])

    def test_setup_project(self):
        (self.repo / "CLAUDE.md").write_text("# Ours\n")
        folder = self.repo / "web"
        folder.mkdir()
        with mock.patch.object(Path, "cwd", return_value=folder), mock.patch("builtins.print"), \
                mock.patch("sys.stdin") as stdin, mock.patch.object(cli, "setup_all") as everywhere:
            stdin.isatty.return_value = True
            with mock.patch("builtins.input", return_value=""):  # Enter alone is a no here
                self.assertEqual(cli.main(["setup", "--project"]), 1)
            self.assertFalse((self.repo / "AGENTS.md").exists())
            self.assertEqual(cli.main(["setup", "--project", "--yes"]), 0)
            text = (self.repo / "AGENTS.md").read_text(encoding="utf-8")
            self.assertEqual(cli.main(["setup", "--project", "--yes"]), 0)  # twice changes nothing
            self.assertEqual((self.repo / "AGENTS.md").read_text(encoding="utf-8"), text)
            self.assertEqual((self.repo / "CLAUDE.md").read_text(), "# Ours\n\n@AGENTS.md\n")
            self.assertEqual(cli.main(["setup", "--project", "--remove"]), 0)
            self.assertEqual((self.repo / "AGENTS.md").read_text(), "")
            everywhere.assert_not_called()  # the personal setup is left alone

    def test_setup_warns_in_a_project_environment(self):
        venv = Path(self.tmp.name) / "venv"
        venv.mkdir()
        with mock.patch.object(sys, "prefix", str(venv)), mock.patch.object(sys, "base_prefix", "/usr"), \
                mock.patch("builtins.print"), mock.patch("sys.stdin") as stdin, \
                mock.patch.object(cli, "setup_all", return_value=0) as everywhere:
            stdin.isatty.return_value = False
            self.assertEqual(cli.main(["setup"]), 1)
            everywhere.assert_not_called()
            (venv / "uv-receipt.toml").touch()  # `uv tool install` looks after its own environment
            self.assertEqual(cli.main(["setup"]), 0)
            everywhere.assert_called_once()

    def test_setup_remove(self):
        path = Path(self.tmp.name) / "c.json"
        path.write_text('{"mcpServers": {"other": {"command": "x"}}}')
        with mock.patch.object(cli, "config_path", return_value=path), mock.patch("builtins.print"):
            cli.setup("antigravity")
            cli.setup("antigravity", remove=True)
        self.assertEqual(json.loads(path.read_text()), {"mcpServers": {"other": {"command": "x"}}})

    @contextlib.contextmanager
    def windows(self, version=b"one"):
        """A Windows computer with the widget in the package, without touching the real one."""
        program = Path(self.tmp.name) / "package" / widget.EXE
        program.parent.mkdir(exist_ok=True)
        program.write_bytes(version)
        with mock.patch.object(widget, "packaged", return_value=program), mock.patch.object(widget.sys, "platform", "win32"), \
                mock.patch.object(widget, "has_webview", return_value=True) as webview, \
                mock.patch.object(widget, "_start_with_windows") as login, mock.patch.object(widget, "_stop") as stop, \
                mock.patch.object(widget, "_launch") as launch, mock.patch("builtins.print"):
            yield mock.Mock(webview=webview, login=login, stop=stop, launch=launch)

    def test_widget_runs_from_a_copy_and_is_replaced_by_a_newer_one(self):
        copy = widget.folder() / widget.EXE
        with self.windows() as pc:
            self.assertEqual(cli.main(["widget"]), 0)
            pc.login.assert_called_with(copy)
            pc.launch.assert_called_once_with(copy)
            self.assertEqual(cli.main(["widget"]), 0)
            self.assertEqual(pc.stop.call_count, 2)  # started afresh each time, so that it says hello
            self.assertEqual(pc.launch.call_count, 2)
        with self.windows(b"two") as pc:
            self.assertFalse(widget.current())
            cli.set_widget()  # what `volley setup` does after an upgrade
            pc.stop.assert_called_once()
            self.assertEqual(copy.read_bytes(), b"two")
            self.assertEqual(cli.main(["widget", "--off"]), 0)
            pc.login.assert_called_with(None)
            self.assertFalse(copy.exists())
            pc.launch.reset_mock()
            cli.set_widget()  # a no is remembered
            pc.launch.assert_not_called()

    def test_setup_asks_about_the_widget_once(self):
        with self.windows() as pc, mock.patch("sys.stdin") as stdin, mock.patch("builtins.input", return_value="n") as ask:
            stdin.isatty.return_value = False
            cli.set_widget()
            self.assertIsNone(widget.wanted())  # nobody was there to answer
            stdin.isatty.return_value = True
            cli.set_widget()
            cli.set_widget()
            ask.assert_called_once()
            pc.launch.assert_not_called()
            widget.forget()
            self.assertIsNone(widget.wanted())

    def test_widget_waits_for_windows_to_let_go(self):
        with self.windows(), mock.patch.object(widget.time, "sleep"):
            real, tries = widget.shutil.copyfile, []

            def busy(*args):
                tries.append(1)
                if len(tries) < 3:
                    raise PermissionError("in use")
                return real(*args)

            with mock.patch.object(widget.shutil, "copyfile", side_effect=busy):
                self.assertEqual(cli.main(["widget"]), 0)
            self.assertEqual(len(tries), 3)

    def test_widget_says_what_is_missing(self):
        with self.windows() as pc:
            pc.webview.return_value = False
            self.assertEqual(cli.main(["widget"]), 1)
            pc.launch.assert_not_called()
            self.assertIsNone(widget.wanted())
        shown = io.StringIO()
        with mock.patch.object(widget, "packaged", return_value=None), mock.patch.object(widget.sys, "platform", "linux"), \
                contextlib.redirect_stdout(shown):
            self.assertEqual(cli.main(["widget"]), 1)
            self.assertIsNone(cli.set_widget())  # setup does not mention it there
        self.assertIn("only made for Windows", shown.getvalue())
        self.assertEqual(len(shown.getvalue().splitlines()), 1)

    def tool(self, name, arguments):
        out = mcp.handle("claude", {"method": "tools/call", "params": {"name": name, "arguments": arguments}})
        return out["isError"], json.loads(out["content"][0]["text"])

    def test_wrong_types_never_start_a_job(self):
        good = {"repo": str(self.repo), "goal": "Build"}
        for wrong, says in (
                ({"checks": "pytest"}, "'checks' must be a list of text"), ({"allowed_paths": "src"}, "'allowed_paths' must be a list"),
                ({"acceptance": "works"}, "'acceptance' must be a list"), ({"checks": ["ok", 1]}, "'checks' must be a list"),
                ({"checks": {"a": 1}}, "'checks' must be a list"), ({"goal": ["Build"]}, "'goal' must be text"),
                ({"repo": 5}, "'repo' must be text"), ({"goal": None}, "'goal' is missing"), ({"model": 5}, "'model' must be text"),
                ({"timeout_minutes": "30"}, "'timeout_minutes' must be a whole number"),
                ({"timeout_minutes": True}, "'timeout_minutes' must be a whole number"),
                ({"timeout_minutes": 1.5}, "'timeout_minutes' must be a whole number"),
                ({"ignore_limit": "false"}, "'ignore_limit' must be true or false")):
            with self.subTest(wrong=wrong):
                failed, out = self.tool("volley_start", dict(good, **wrong))
                self.assertTrue(failed)
                self.assertIn(says, out["error"])
        for name, wrong in (("volley_accept", {"job_id": "v-1", "partial": "no"}), ("volley_status", {"job_id": 7}), ("volley_status", {}),
                            ("volley_status", "v-1"), ("volley_status", []), ("volley_review", dict(good, focus=["x"])), ("volley_nothing", {})):
            with self.subTest(name=name, wrong=wrong):
                failed, out = self.tool(name, wrong)
                self.assertTrue(failed)
                self.assertRegex(out["error"], "^(Wrong input|Unknown tool)")
        self.assertFalse((core.home() / "jobs").exists())

    def test_right_types_still_start_a_job(self):
        failed, out = self.tool("volley_start", {"repo": str(self.repo), "goal": "Build", "checks": [CHECK], "allowed_paths": ["app"],
                                                 "model": None, "timeout_minutes": 5.0})
        self.assertFalse(failed, out)
        self.assertEqual(self.end(out["job_id"])["status"], "ready")
        self.assertEqual(self.tool("volley_list", None)[1]["jobs"][0]["job_id"], out["job_id"])

    def test_mcp_end_to_end(self):
        env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
        proc = subprocess.Popen([sys.executable, "-m", "agentvolley", "mcp", "--as", "antigravity"], env=env,
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE)

        def ask(method, **params):
            proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode() + b"\n")
            proc.stdin.flush()
            return json.loads(proc.stdout.readline())["result"]

        try:
            self.assertIn("instructions", ask("initialize", protocolVersion="2025-06-18"))
            listed = {t["name"]: t["description"] for t in ask("tools/list")["tools"]}
            self.assertEqual(len(listed), 12)
            self.assertIn("Hand a coding task to Claude", listed["volley_start"])  # enough to be found without a hint
            out = ask("tools/call", name="volley_start", arguments={"repo": str(self.repo), "goal": "Build", "checks": [CHECK]})
            job = json.loads(out["content"][0]["text"])
            self.assertEqual(job["to"], "claude")  # Antigravity's default partner
            out = ask("tools/call", name="volley_wait", arguments={"job_id": job["job_id"]})
            self.assertEqual(json.loads(out["content"][0]["text"])["status"], "ready")
            self.assertTrue(ask("tools/call", name="volley_status", arguments={"job_id": "../x"})["isError"])
        finally:
            proc.stdin.close()
            proc.wait(10)
            proc.stdout.close()


if __name__ == "__main__":
    unittest.main()
