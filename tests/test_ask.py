import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from agentvolley import ask, cli, core, hooks, log, mcp  # noqa: E402

FAKE = str(ROOT / "tests" / "fake_agent.py")


class Base(unittest.TestCase):
    def setUp(self):
        self.base = Path(tempfile.mkdtemp(prefix="volley-")).resolve()
        self.addCleanup(shutil.rmtree, self.base, ignore_errors=True)
        self.repo = self.base / "my repo"
        (self.repo / "web").mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        patcher = mock.patch.dict(os.environ, {
            "VOLLEY_HOME": str(self.base / "home"), "FAKE_CHATS": "[]",
            "VOLLEY_AGY_CMD": json.dumps([sys.executable, FAKE, "agy"]),
            "VOLLEY_CLAUDE_CMD": json.dumps([sys.executable, FAKE, "claude"])})
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("VOLLEY_WORKER", None)
        os.environ.pop("CLAUDE_CONFIG_DIR", None)


class AskTest(Base):
    def hook(self, app, event, chat="one", folder=None, text="Build the shop"):
        """What the app does at each step of a chat."""
        folder = str(folder or self.repo)
        data = {"session_id": chat, "cwd": folder, "prompt": text} if app == "claude" else \
            {"conversationId": chat, "rootConversationId": chat, "workspacePaths": [folder], "lastUserInput": text, "fullyIdle": True}
        out = subprocess.run([sys.executable, "-S", "-E", str(hooks.SCRIPT), app, event], input=json.dumps(data).encode(),
                             stdout=subprocess.PIPE, check=True).stdout
        return json.loads(out)

    def name(self, app, chat="one"):
        return "%s-%s" % (app, hashlib.sha1(chat.encode()).hexdigest()[:12])

    def ask(self, to="claude", seconds=0, **kw):
        return ask.ask(str(self.repo), to, "antigravity" if to == "claude" else "claude", seconds=seconds, **kw)

    def test_question_and_answer_in_both_directions(self):
        for to, event in (("claude", "PostToolUse"), ("antigravity", "PreInvocation")):
            with self.subTest(to=to):
                self.hook(to, "UserPromptSubmit" if to == "claude" else event)
                out = self.ask(to)
                self.assertEqual(out["status"], "waiting", out)
                self.assertIn(out["question_id"], json.dumps(self.hook(to, event)))
                self.assertEqual(self.hook(to, event), {})  # asked once, not at every step
                threading.Timer(0.5, ask.answer, (out["question_id"], True, "Half done.\nYou can have the tests.")).start()
                got = self.ask(to, 20, question_id=out["question_id"])
                self.assertEqual((got["status"], got["needs_help"], got["answer"]),
                                 ("answered", True, "Half done. You can have the tests."))
        events = [e for e in log.read(1) if e["event"] in ("asked", "answered")]
        self.assertEqual([e["event"] for e in events], ["asked", "answered"] * 2)
        self.assertNotIn("Half done", json.dumps(events))
        self.assertNotIn("shop", json.dumps(events))

    def test_the_question_says_what_to_do(self):
        self.hook("claude", "UserPromptSubmit")
        self.ask()
        text = self.hook("claude", "PostToolUse")["hookSpecificOutput"]["additionalContext"]
        for part in ('"Does Claude need help?"', "volley_answer", "volley_start", "Antigravity", "approves nothing"):
            self.assertIn(part, text)
        self.assertLess(len(text), 2000)

    def test_nobody_is_working(self):
        self.assertEqual(self.ask()["status"], "nobody_working")
        self.hook("antigravity", "PreInvocation")  # the other app, and another project
        self.hook("claude", "UserPromptSubmit", folder=self.base)
        self.hook("claude", "UserPromptSubmit", "sibling", folder=str(self.repo) + "-old")
        self.assertEqual(self.ask()["status"], "nobody_working")
        self.hook("claude", "UserPromptSubmit", "two")
        self.hook("claude", "Stop", "two")
        self.assertEqual(self.ask()["status"], "nobody_working")
        self.assertFalse((core.home() / "questions").exists())

    def test_a_chat_in_a_subfolder_or_written_differently_counts(self):
        self.hook("claude", "UserPromptSubmit", folder=self.repo / "web")
        self.assertEqual(len(ask.working("claude", str(self.repo))), 1)
        if os.name == "nt":
            self.assertEqual(len(ask.working("claude", str(self.repo).upper().replace("\\", "/"))), 1)

    def test_a_chat_without_a_sign_of_life_is_gone(self):
        self.hook("claude", "UserPromptSubmit")
        path = core.home() / "chats" / (self.name("claude") + ".json")
        os.utime(path, (time.time() - ask.WORKING - 1,) * 2)
        self.assertEqual(self.ask()["status"], "nobody_working")

    def test_an_interrupted_claude_chat_is_not_working(self):
        self.hook("claude", "UserPromptSubmit")
        for listed, status in (('[{"sessionId": "one", "status": "idle"}]', "nobody_working"), ("not json", "waiting"),
                               ('[{"sessionId": "one", "status": "busy"}]', "waiting")):
            with self.subTest(listed=listed), mock.patch.dict(os.environ, {"FAKE_CHATS": listed}):
                self.assertEqual(self.ask()["status"], status)

    def test_several_chats_the_user_chooses(self):
        self.hook("claude", "UserPromptSubmit", "one", text="Build the shop")
        self.hook("claude", "UserPromptSubmit", "two", text="Fix the mail, password=hunter22")
        out = self.ask()
        self.assertEqual(out["status"], "choose")
        self.assertEqual({c["chat"] for c in out["chats"]}, {self.name("claude"), self.name("claude", "two")})
        self.assertIn("Build the shop", json.dumps(out))
        self.assertEqual({c["last_step_minutes_ago"] for c in out["chats"]}, {0.0})
        self.assertNotIn("hunter22", json.dumps(out))
        with mock.patch.dict(os.environ, {"FAKE_CHATS": '[{"sessionId": "two", "status": "busy", "name": "Mail repair"}]'}):
            self.assertEqual({c["about"] for c in self.ask()["chats"]}, {"Build the shop", "Mail repair"})
        self.assertEqual(self.ask(chat=self.name("claude", "two"))["status"], "waiting")
        self.assertEqual(self.hook("claude", "PostToolUse", "one"), {})
        self.assertNotEqual(self.hook("claude", "PostToolUse", "two"), {})
        self.assertEqual(self.ask(chat="../../x")["status"], "nobody_working")

    def test_no_answer_in_time(self):
        self.hook("claude", "UserPromptSubmit")
        with mock.patch.object(ask, "ANSWER_WITHIN", 1):
            began = time.time()
            out = self.ask(seconds=30)
        self.assertEqual(out["status"], "no_answer")
        self.assertLess(time.time() - began, 10)
        self.assertIn("long step", out["next"])
        self.assertEqual(self.hook("claude", "PostToolUse"), {})  # too late to ask now
        question = next((core.home() / "questions").glob("q-*.json")).stem
        late = ask.answer(question, True, "Take the tests.")
        self.assertEqual(late["status"], "too_late")
        self.assertNotIn("volley_start", late["next"])
        self.assertIn("do not hand anything over", late["next"])
        self.assertEqual(self.ask(question_id=question)["status"], "no_answer")

    def test_a_stopped_antigravity_chat_is_named_as_a_possible_reason(self):
        # Antigravity runs no hook when the user presses Stop, seen in the real app.
        ask._folder("chats").mkdir(parents=True)
        for app, told in (("antigravity", True), ("claude", False)):
            question = {"id": "q-00000000", "chat": app + "-1", "to": app, "expires": 0}
            core.write_json(ask._folder("chats") / (app + "-1.json"), {"seen": 1})
            out = ask._wait(question, 0)
            self.assertEqual(out["status"], "no_answer")
            self.assertEqual("pressed Stop" in out["next"], told)

    def test_the_user_never_waits_longer_than_three_minutes(self):
        self.assertLessEqual(ask.ANSWER_WITHIN, 170)
        self.assertLess(ask.WAIT, 60)

    def test_it_finishes_before_it_answers(self):
        self.hook("claude", "UserPromptSubmit")
        question = self.ask()["question_id"]
        self.hook("claude", "Stop")
        self.assertEqual(self.ask(seconds=20, question_id=question)["status"], "finished")

    def test_an_answer_counts_although_the_chat_finished_after_it(self):
        self.hook("claude", "UserPromptSubmit")
        question = self.ask()["question_id"]
        ask.answer(question, False, "Nearly done.")
        self.hook("claude", "Stop")
        self.assertEqual(self.ask(question_id=question)["answer"], "Nearly done.")

    def test_no_talking_in_circles(self):
        self.hook("claude", "UserPromptSubmit")
        first = self.ask()["question_id"]
        self.assertEqual(self.ask()["question_id"], first)  # still open: the same question
        self.hook("claude", "PostToolUse")
        ask.answer(first, False, "No, thanks.")
        with self.assertRaisesRegex(core.VolleyError, "already answered"):
            ask.answer(first, True, "Oh, yes")
        again = self.ask()
        self.assertEqual((again["answer"], "note" in again), ("No, thanks.", True))
        self.assertEqual(self.hook("claude", "PostToolUse"), {})
        with mock.patch.object(ask, "ASK_AGAIN", 0), mock.patch.object(ask, "ANSWER_WITHIN", 0):
            for _ in range(ask.PER_HOUR - 1):
                self.ask()
            with self.assertRaisesRegex(core.VolleyError, "already 10 questions"):
                self.ask()

    def test_workers_and_bad_input(self):
        self.hook("claude", "UserPromptSubmit")
        question = self.ask()["question_id"]
        for bad in (("../x", True, "a"), (None, True, "a"), ("q-00000000", True, "a"), (question, "yes", "a"), (question, True, " ")):
            with self.subTest(bad=bad), self.assertRaises(core.VolleyError):
                ask.answer(*bad)
        with self.assertRaises(core.VolleyError):
            ask.ask("relative", "claude", "antigravity")
        with mock.patch.dict(os.environ, {"VOLLEY_WORKER": "1"}):
            with self.assertRaisesRegex(core.VolleyError, "delegated"):
                self.ask()
            with self.assertRaisesRegex(core.VolleyError, "delegated"):
                ask.answer(question, True, "a")

    def test_old_files_are_cleared(self):
        self.hook("claude", "UserPromptSubmit")
        self.ask()
        for path in core.home().glob("*/*.json"):
            os.utime(path, (1, 1))
        self.ask()
        self.assertEqual(list(core.home().glob("chats/*")) + list(core.home().glob("questions/*")), [])

    def test_a_question_changes_nothing_in_the_project(self):
        (self.repo / "a.txt").write_text("a")
        before = core.git(self.repo, "status", "--porcelain")
        self.hook("claude", "UserPromptSubmit")
        ask.answer(self.ask()["question_id"], True, "Yes.")
        self.assertEqual(core.git(self.repo, "status", "--porcelain"), before)
        self.assertFalse((core.home() / "jobs").exists())

    def test_an_older_chat_answers_with_a_command(self):
        """An app that was not restarted since an update does not have the tool yet."""
        self.hook("claude", "UserPromptSubmit")
        question = self.ask()["question_id"]
        text = self.hook("claude", "PostToolUse")["hookSpecificOutput"]["additionalContext"]
        self.assertIn('volley answer %s yes "' % question, text)
        with contextlib.redirect_stdout(io.StringIO()) as shown:
            self.assertEqual(cli.main(["answer", question, "no", "Nearly done."]), 0)
        self.assertIn("Go on with your work", shown.getvalue())
        out = self.ask(question_id=question)
        self.assertEqual((out["needs_help"], out["answer"]), (False, "Nearly done."))

    def test_the_tools(self):
        listed = {t["name"]: t for t in mcp.tools("claude")}
        self.assertIn("Does Antigravity need help?", listed["volley_ask"]["description"])
        self.assertEqual(listed["volley_ask"]["inputSchema"]["required"], ["repo"])
        self.assertEqual(mcp.tools(None)[2]["inputSchema"]["required"], ["repo", "to"])
        self.hook("antigravity", "PreInvocation")
        with mock.patch.object(ask, "WAIT", 0), mock.patch.object(ask.ask, "__defaults__", (None, None, 0)):
            question = mcp.call("claude", "volley_ask", {"repo": str(self.repo)})["question_id"]
        out = mcp.call("antigravity", "volley_answer", {"question_id": question, "needs_help": True, "answer": "Take the page."})
        self.assertIn("to Claude with volley_start", out["next"])
        self.assertEqual(mcp.call("claude", "volley_ask", {"repo": str(self.repo), "question_id": question})["answer"], "Take the page.")


class SettingsTest(Base):
    CLAUDE = {"model": "opus", "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "mine.sh"}]}],
                                         "PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "guard"}]}]}}
    ANTIGRAVITY = {"mine": {"Stop": [{"command": "x"}]}}

    def setUp(self):
        super().setUp()
        self.home = self.base / "user"
        patcher = mock.patch.object(Path, "home", return_value=self.home)
        patcher.start()
        self.addCleanup(patcher.stop)

    def write(self, app, data):
        path = hooks.settings_file(app)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
        return path

    def setup_says(self, answer, *args, tty=True):
        shown = io.StringIO()
        with mock.patch("sys.stdin") as stdin, mock.patch("builtins.input", return_value=answer) as asked, \
                contextlib.redirect_stdout(shown):
            stdin.isatty.return_value = tty
            cli.set_questions(cli.APPS, *(args or (None,)))
        return asked.call_count, shown.getvalue()

    def test_added_once_and_removed_without_a_trace(self):
        for app, before in (("claude-code", self.CLAUDE), ("claude-code", {}), ("antigravity", self.ANTIGRAVITY), ("antigravity", {})):
            with self.subTest(app=app, before=before):
                path = self.write(app, before)
                self.assertEqual(hooks.change(app, True), path)
                self.assertTrue(hooks.active(app))
                once = path.read_text(encoding="utf-8")
                self.assertIsNone(hooks.change(app, True))
                self.assertEqual(path.read_text(encoding="utf-8"), once)
                for mine in ("mine.sh", "guard") if before is self.CLAUDE else ():
                    self.assertIn(mine, once)
                hooks.change(app, False)
                self.assertEqual(core.read_json(path), before)
                self.assertFalse(hooks.active(app))

    def test_a_backup_is_made(self):
        path = self.write("claude-code", self.CLAUDE)
        hooks.change("claude-code", True)
        self.assertEqual(core.read_json(next(path.parent.glob("settings.json.*.bak"))), self.CLAUDE)

    def test_our_handler_in_a_shared_group_and_an_old_path(self):
        ours = {"type": "command", "command": "py", "args": ["C:\\old\\agentvolley\\hook.py", "claude", "Stop"]}
        path = self.write("claude-code", {"hooks": {"Stop": [{"hooks": [ours, {"type": "command", "command": "mine.sh"}]}]}})
        hooks.change("claude-code", True)
        self.assertNotIn("old", path.read_text(encoding="utf-8"))
        hooks.change("claude-code", False)
        self.assertEqual(core.read_json(path), {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "mine.sh"}]}]}})

    def test_settings_we_do_not_understand_are_left_alone(self):
        for app, text in (("claude-code", "{ // mine\n}"), ("claude-code", "[]"), ("claude-code", '{"hooks": []}'),
                          ("claude-code", '{"hooks": {"Stop": {}}}'), ("antigravity", "{,}")):
            with self.subTest(text=text):
                path = self.write(app, text)
                with self.assertRaises(core.VolleyError):
                    hooks.change(app, True)
                self.assertEqual(path.read_text(encoding="utf-8"), text)
                self.assertFalse(hooks.active(app))

    def test_setup_asks_first(self):
        self.assertEqual(self.setup_says("n")[0], 1)
        self.assertEqual(self.setup_says("", tty=False)[0], 0)
        self.assertFalse(self.home.exists())
        self.assertEqual(self.setup_says("")[0], 1)
        self.assertTrue(hooks.active("claude-code") and hooks.active("antigravity"))
        self.assertEqual(self.setup_says("n")[0], 0)  # yes is remembered, so it is only brought up to date
        self.assertTrue(hooks.active("claude-code"))
        self.setup_says("", False)
        self.assertFalse(hooks.active("claude-code") or hooks.active("antigravity"))

    def test_the_commands(self):
        with contextlib.redirect_stdout(io.StringIO()), mock.patch.object(cli, "in_project_venv", return_value=False), \
                mock.patch.object(cli, "setup", return_value=0), mock.patch.object(cli, "set_auto"), \
                mock.patch.object(cli.widget, "forget"):
            self.assertEqual(cli.main(["setup", "antigravity", "--questions"]), 0)
            self.assertEqual((hooks.active("antigravity"), hooks.active("claude-code")), (True, False))
            self.assertEqual(cli.main(["setup", "--no-questions"]), 0)
            self.assertFalse(hooks.active("antigravity"))
            hooks.change("antigravity", True)
            hooks.change("claude-code", True)
            self.assertEqual(cli.main(["setup", "claude-code", "--remove"]), 0)
            self.assertEqual((hooks.active("antigravity"), hooks.active("claude-code")), (True, False))
            self.assertEqual(cli.main(["setup", "--remove"]), 0)
            self.assertFalse(hooks.active("antigravity"))

    def test_the_commands_really_run(self):
        """As each app starts them: a command line for Antigravity, a list of arguments for Claude."""
        hooks.change("antigravity", True)
        hooks.change("claude-code", True)
        line = core.read_json(hooks.settings_file("antigravity"))["agentvolley"]["PreInvocation"][0]["command"]
        entry = core.read_json(hooks.settings_file("claude-code"))["hooks"]["UserPromptSubmit"][0]["hooks"][0]
        for command, shell, data in ((line, True, {"conversationId": "a", "workspacePaths": ["x"]}),
                                     ([entry["command"]] + entry["args"], False, {"session_id": "c", "cwd": "x"})):
            proc = subprocess.run(command, shell=shell, input=json.dumps(data).encode(), stdout=subprocess.PIPE)
            self.assertEqual((proc.returncode, proc.stdout.strip()), (0, b"{}"))
        self.assertEqual(sorted(p.name.split("-")[0] for p in (core.home() / "chats").iterdir()), ["antigravity", "claude"])

    def run_setup(self, *args, setup=0, auto=True):
        """`volley setup` with these arguments. Connecting the apps and the personal rules are only pretended."""
        shown = io.StringIO()
        with mock.patch.object(cli, "in_project_venv", return_value=False), mock.patch.object(cli, "installed", return_value=True), \
                mock.patch.object(cli, "setup", return_value=setup) as connected, mock.patch.object(cli, "set_auto", return_value=auto), \
                mock.patch.object(cli, "check_agents", return_value=True), mock.patch.object(cli, "set_widget"), \
                mock.patch.object(cli.widget, "forget"), mock.patch("sys.stdin") as stdin, contextlib.redirect_stdout(shown):
            stdin.isatty.return_value = False
            code = cli.main(["setup", *args])
        return code, shown.getvalue(), [c.args[0] for c in connected.call_args_list if not c.kwargs.get("remove")]

    def test_a_failed_removal_is_reported(self):
        for args, app in ((("--remove",), "antigravity"), (("--remove",), "claude-code"), (("claude-code", "--remove"), "claude-code"),
                          (("antigravity", "--remove"), "antigravity")):
            with self.subTest(args=args, app=app):
                path = self.write(app, "{ // agentvolley/hook.py")
                code, text, _ = self.run_setup(*args)
                self.assertEqual(code, 1)
                self.assertIn("Could not read %s" % path, text)
                self.assertIn("Not finished", text)
                self.assertNotIn("pip uninstall", text)
                path.unlink()
                self.assertEqual(self.run_setup(*args)[0], 0)
                self.assertEqual(self.run_setup(*args, setup=1)[0], 1)
        self.assertEqual(self.run_setup("--remove", auto=False)[0], 1)
        self.assertIn("pip uninstall", self.run_setup("--remove")[1])

    def test_the_hooks_go_although_the_claude_command_is_gone(self):
        hooks.change("claude-code", True)
        with mock.patch.object(cli.agents, "base_command", return_value=None), contextlib.redirect_stdout(io.StringIO()) as shown:
            self.assertEqual(cli.main(["setup", "claude-code", "--remove"]), 1)
        self.assertIn("not found", shown.getvalue())
        self.assertEqual(hooks.state("claude-code"), "off")

    def test_claude_refuses_to_remove_the_server(self):
        for said, code in ((b"No MCP server named agentvolley in user scope", 0), (b"Could not write", 1)):
            with self.subTest(said=said), contextlib.redirect_stdout(io.StringIO()), \
                    mock.patch.object(cli.subprocess, "run", return_value=mock.Mock(returncode=1, stdout=said)):
                self.assertEqual(cli.setup("claude-code", remove=True), code)

    def test_one_yes_still_connects_the_apps(self):
        hooks.change("antigravity", True)
        code, _, connected = self.run_setup("--auto", "--no-questions")
        self.assertEqual((code, connected, hooks.state("antigravity")), (0, list(cli.APPS), "off"))
        self.assertEqual(self.run_setup("--no-auto", "--questions")[2], list(cli.APPS))
        self.assertEqual(hooks.state("antigravity"), "on")
        self.assertEqual(self.run_setup("antigravity", "--auto", "--no-questions")[2], ["antigravity"])
        self.assertEqual(hooks.state("antigravity"), "off")
        self.assertEqual(self.run_setup("--no-auto", "--no-questions")[2], [])  # only takes something back

    def test_claude_desktop_has_no_questions_to_turn_on(self):
        code, text, connected = self.run_setup("claude-desktop", "--questions")
        self.assertEqual((code, connected), (0, ["claude-desktop"]))
        self.assertIn("Changes nothing in Claude Desktop", text)
        self.assertNotIn("Changes nothing", self.run_setup("claude-desktop", "--remove")[1])

    def test_chats_and_questions_go_with_the_hooks(self):
        def fill():
            for name in ("chats/claude-1.json", "chats/antigravity-1.json", "questions/q-00000001.delivered", "questions/q-00000001.answer.json"):
                (core.home() / name).parent.mkdir(parents=True, exist_ok=True)
                (core.home() / name).write_text("{}")
            core.write_json(core.home() / "questions" / "q-00000001.json", {"to": "claude"})
        def left():
            return sorted(p.name for p in core.home().glob("[cq]*/*"))
        for args in (("--no-questions",), ("--remove",)):
            with self.subTest(args=args):
                fill()
                self.assertEqual(self.run_setup(*args)[0], 0)
                self.assertEqual(left(), [])
        fill()
        self.run_setup("antigravity", "--no-questions")
        self.assertEqual(left(), ["claude-1.json", "q-00000001.answer.json", "q-00000001.delivered", "q-00000001.json"])
        self.run_setup("claude-code", "--remove")
        self.assertEqual(left(), [])

    def doctor(self):
        shown = io.StringIO()
        with mock.patch.object(cli, "check_agents", return_value=True), mock.patch.object(cli, "show_connections", return_value=True), \
                mock.patch.object(cli, "installed", return_value=True), contextlib.redirect_stdout(shown):
            return cli.main(["doctor"]), shown.getvalue()

    def test_doctor_on_hooks(self):
        self.assertRegex(self.doctor()[1], "Asking for help +Off")
        hooks.change("antigravity", True)
        self.assertRegex(self.doctor()[1], "Only in Antigravity")
        hooks.change("claude-code", True)
        code, text = self.doctor()
        self.assertEqual(code, 0)
        self.assertRegex(text, "Asking for help +On")
        with mock.patch.object(hooks, "SECONDS", 5):
            self.assertIn("From another version in Claude Code and Antigravity", self.doctor()[1])
        with mock.patch.object(hooks, "SCRIPT", self.base / "agentvolley" / "hook.py"):
            hooks.change("claude-code", True)
        code, text = self.doctor()
        self.assertEqual(code, 1)
        self.assertIn("Broken in Claude Code", text)

    def test_doctor_survives_files_it_cannot_read(self):
        for app in hooks.EVENTS:
            hooks.settings_file(app).mkdir(parents=True)  # opening a folder fails for every user, also for root
        code, text = self.doctor()
        self.assertEqual(code, 1)
        self.assertIn("The settings of Claude Code and Antigravity cannot be read", text)
        self.assertEqual(cli.connection(hooks.settings_file("antigravity")), "cannot be read")
        broken = self.base / "c.json"
        for text in ('{"mcpServers": {"agentvolley": 1}}', '{"mcpServers": 1}', '{"mcpServers": {"agentvolley": {"command": 1}}}', "[]"):
            broken.write_text(text)
            self.assertIn("cannot be read", cli.connection(broken))

    def test_links_stay_links(self):
        for app in hooks.EVENTS:
            with self.subTest(app=app):
                real = self.base / "dotfiles" / (app + ".json")
                real.parent.mkdir(exist_ok=True)
                real.write_text("{}")
                link = hooks.settings_file(app)
                link.parent.mkdir(parents=True, exist_ok=True)
                try:
                    link.symlink_to(real)
                except OSError:
                    self.skipTest("this Windows user may not make links")
                hooks.change(app, True)
                self.assertTrue(link.is_symlink())
                self.assertIn("agentvolley", real.read_text())

    @unittest.skipIf(os.name == "nt", "Windows has no such permissions")
    def test_permissions_stay(self):
        for mode in (0o600, 0o640):
            with self.subTest(mode=mode):
                path = self.write("claude-code", self.CLAUDE)
                path.chmod(mode)
                hooks.change("claude-code", True)
                self.assertEqual(path.stat().st_mode & 0o777, mode)
                self.assertEqual({p.stat().st_mode & 0o777 for p in path.parent.glob("*.bak")}, {mode})
                for old in path.parent.glob("*.bak"):
                    old.unlink()

    def started(self, app, script):
        """Runs our hook the way the app does, with another script in place of ours. Returns exit code, output and errors."""
        with mock.patch.object(hooks, "SCRIPT", script):
            hooks.change(app, True)
        settings = core.read_json(hooks.settings_file(app))
        if app == "antigravity":
            command = settings["agentvolley"]["PreInvocation"][0]["command"]
        else:
            entry = settings["hooks"]["UserPromptSubmit"][0]["hooks"][0]
            command = [entry["command"]] + entry["args"]
        proc = subprocess.run(command, shell=app == "antigravity", input=b"{}", stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        return proc.returncode, proc.stdout, proc.stderr

    def test_a_missing_or_broken_script_never_blocks_the_app(self):
        """Exit code 2 would block the user's message in Claude Code, and that is what `python missing.py` returns."""
        folder = self.base / "it's here" / "agentvolley"
        folder.mkdir(parents=True)
        script = folder / "hook.py"
        for text in (None, "def broken(:", "import sys; sys.exit(2)", "raise KeyboardInterrupt", "\0", "import no_such_module"):
            if text is not None:
                script.write_text(text, encoding="utf-8")
            for app in hooks.EVENTS:
                with self.subTest(app=app, text=text):
                    self.assertEqual(self.started(app, script), (0, b"", b""))

    def test_the_old_and_the_new_form_are_found(self):
        old = {"claude-code": {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": sys.executable, "timeout": 10,
                                                              "args": ["-S", "-E", str(hooks.SCRIPT), "claude", "Stop"]}]}]}},
               "antigravity": {"agentvolley": {"Stop": [{"type": "command", "timeout": 10, "command": '"%s" -S -E "%s" antigravity Stop' % (
                   sys.executable, hooks.SCRIPT)}]}}}
        for app, before in old.items():
            with self.subTest(app=app):
                path = self.write(app, before)
                self.assertEqual(hooks.state(app), "old")
                hooks.change(app, False)
                self.assertEqual(core.read_json(path), {})
                self.write(app, before)
                hooks.change(app, True)
                self.assertEqual(hooks.state(app), "on")
                self.assertNotIn(json.dumps(["-S", "-E", str(hooks.SCRIPT)])[:-1], path.read_text(encoding="utf-8"))
                hooks.change(app, False)
                self.assertEqual((core.read_json(path), hooks.state(app)), ({}, "off"))

    def test_a_dead_hook_is_noticed(self):
        for app in hooks.EVENTS:
            for name, value in (("SCRIPT", self.base / "agentvolley" / "hook.py"), ("sys", mock.Mock(executable=str(self.base / "python")))):
                with self.subTest(app=app, gone=name):
                    with mock.patch.object(hooks, name, value):
                        hooks.change(app, True)
                    self.assertEqual(hooks.state(app), "broken")
                    self.assertTrue(hooks.active(app))  # so that setup repairs it
            hooks.change(app, True)
            self.assertEqual(hooks.state(app), "on")
        self.write("antigravity", {"agentvolley": "?"})
        self.assertEqual(hooks.state("antigravity"), "broken")

    def test_moving_our_hook_does_not_make_it_old(self):
        path = self.write("claude-code", self.CLAUDE)
        hooks.change("claude-code", True)
        data = core.read_json(path)
        data["hooks"]["Stop"].reverse()
        self.write("claude-code", data)
        self.assertEqual(hooks.state("claude-code"), "on")


if __name__ == "__main__":
    unittest.main()
