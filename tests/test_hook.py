import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
HOOK = str(ROOT / "src" / "agentvolley" / "hook.py")


def chat_name(app, chat_id):
    return "%s-%s" % (app, hashlib.sha1(chat_id.encode("utf-8")).hexdigest()[:12])


class HookTest(unittest.TestCase):
    def setUp(self):
        self.base = Path(tempfile.mkdtemp(prefix="volley-hook-"))
        self.addCleanup(shutil.rmtree, str(self.base), ignore_errors=True)
        self.home = self.base / "home"
        self.env = dict(os.environ, VOLLEY_HOME=str(self.home))
        self.env.pop("VOLLEY_WORKER", None)

    def run_hook(self, app, event, payload=None, raw=None, env=None, args=None):
        cmd = [sys.executable, "-S", "-E", HOOK]
        cmd += [app, event] if args is None else list(args)
        if raw is None:
            raw = json.dumps(payload or {}, ensure_ascii=False).encode("utf-8")
        proc = subprocess.run(cmd, input=raw, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              env=self.env if env is None else env, timeout=10)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, b"")
        return json.loads(proc.stdout.decode("ascii"))

    def chat_file(self, app, chat_id):
        return self.home / "chats" / (chat_name(app, chat_id) + ".json")

    def read_chat(self, app, chat_id):
        return json.loads(self.chat_file(app, chat_id).read_text(encoding="utf-8"))

    def write_question(self, filename, chat, text="Need help?", expires=None, qid="wrong-id"):
        qdir = self.home / "questions"
        qdir.mkdir(parents=True, exist_ok=True)
        data = {
            "id": qid,
            "chat": chat,
            "text": text,
            "created": time.time(),
            "expires": time.time() + 60 if expires is None else expires,
        }
        (qdir / filename).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def test_claude_chat_file_unicode_and_cut(self):
        prompt = "  caf\u00e9\t\u65e5\u672c\u8a9e\n" + "x" * 100
        out = self.run_hook("claude", "UserPromptSubmit", {
            "session_id": "sess-1",
            "cwd": "/repo/one",
            "prompt": prompt,
        })
        self.assertEqual(out, {})
        saved = self.read_chat("claude", "sess-1")
        expected = ("caf\u00e9 \u65e5\u672c\u8a9e " + "x" * 100)[:80]
        self.assertEqual(saved["chat"], chat_name("claude", "sess-1"))
        self.assertEqual(saved["app"], "claude")
        self.assertEqual(saved["id"], "sess-1")
        self.assertEqual(saved["folders"], ["/repo/one"])
        self.assertEqual(saved["doing"], expected)
        self.assertEqual(len(saved["doing"]), 80)
        self.assertIsInstance(saved["since"], float)
        self.assertIsInstance(saved["seen"], float)

    def test_antigravity_chat_file_unicode_cut_and_folder_fallback(self):
        prompt = "  \u00fcber   \u03b1\u03b2\n" + "y" * 100
        out = self.run_hook("antigravity", "PreInvocation", {
            "conversationId": "conv-1",
            "workspacePaths": ["", "/ws/a", "/ws/b"],
            "cwd": "/fallback",
            "lastUserInput": prompt,
        })
        self.assertEqual(out, {})
        saved = self.read_chat("antigravity", "conv-1")
        self.assertEqual(saved["chat"], chat_name("antigravity", "conv-1"))
        self.assertEqual(saved["app"], "antigravity")
        self.assertEqual(saved["id"], "conv-1")
        self.assertEqual(saved["folders"], ["/ws/a", "/ws/b"])
        self.assertEqual(saved["doing"], ("\u00fcber \u03b1\u03b2 " + "y" * 100)[:80])
        self.assertEqual(len(saved["doing"]), 80)

        self.run_hook("antigravity", "PreInvocation", {
            "conversationId": "conv-2",
            "workspacePaths": [""],
            "cwd": "/fallback",
        })
        self.assertEqual(self.read_chat("antigravity", "conv-2")["folders"], ["/fallback"])

    def test_missing_id_or_folder_writes_nothing(self):
        self.assertEqual(self.run_hook("claude", "PostToolUse", {"cwd": "/repo"}), {})
        self.assertEqual(self.run_hook("claude", "PostToolUse", {"session_id": "s1", "cwd": ""}), {})
        self.assertEqual(self.run_hook("antigravity", "PreInvocation", {"conversationId": "c1", "workspacePaths": []}), {})
        self.assertFalse((self.home / "chats").exists())

    def test_doing_and_since_preserved_and_renewed(self):
        self.run_hook("claude", "UserPromptSubmit", {"session_id": "s1", "cwd": "/r", "prompt": "first task"})
        first = self.read_chat("claude", "s1")
        time.sleep(0.03)
        self.run_hook("claude", "PostToolUse", {"session_id": "s1", "cwd": "/r"})
        later = self.read_chat("claude", "s1")
        self.assertEqual(later["doing"], "first task")
        self.assertEqual(later["since"], first["since"])
        self.assertGreater(later["seen"], first["seen"])

        time.sleep(0.03)
        self.run_hook("claude", "UserPromptSubmit", {"session_id": "s1", "cwd": "/r", "prompt": "second task"})
        renewed = self.read_chat("claude", "s1")
        self.assertEqual(renewed["doing"], "second task")
        self.assertGreater(renewed["since"], first["since"])

        self.run_hook("antigravity", "PreInvocation", {"conversationId": "c1", "cwd": "/r", "lastUserInput": "ag task"})
        ag1 = self.read_chat("antigravity", "c1")
        time.sleep(0.03)
        self.run_hook("antigravity", "PreInvocation", {"conversationId": "c1", "cwd": "/r"})
        ag2 = self.read_chat("antigravity", "c1")
        self.assertEqual(ag2["doing"], "ag task")
        self.assertEqual(ag2["since"], ag1["since"])
        self.assertGreater(ag2["seen"], ag1["seen"])

    def test_stop_and_session_end(self):
        for event in ("Stop", "SessionEnd"):
            self.run_hook("claude", "UserPromptSubmit", {"session_id": "s1", "cwd": "/r", "prompt": "hi"})
            self.assertTrue(self.chat_file("claude", "s1").exists())
            self.assertEqual(self.run_hook("claude", event, {"session_id": "s1", "cwd": "/r"}), {})
            self.assertFalse(self.chat_file("claude", "s1").exists())

        self.run_hook("antigravity", "PreInvocation", {"conversationId": "c1", "cwd": "/r"})
        self.assertEqual(self.run_hook("antigravity", "Stop", {"conversationId": "c1", "fullyIdle": True}), {})
        self.assertFalse(self.chat_file("antigravity", "c1").exists())

    def test_stop_exceptions(self):
        self.run_hook("claude", "UserPromptSubmit", {"session_id": "s1", "cwd": "/r"})
        self.assertEqual(self.run_hook("claude", "Stop", {"session_id": "s1", "agent_id": "sub-1"}), {})
        self.assertTrue(self.chat_file("claude", "s1").exists())

        self.run_hook("antigravity", "PreInvocation", {"conversationId": "c1", "cwd": "/r"})
        self.assertEqual(self.run_hook("antigravity", "Stop", {
            "conversationId": "sub-1",
            "rootConversationId": "c1",
        }), {})
        self.assertTrue(self.chat_file("antigravity", "c1").exists())

        self.assertEqual(self.run_hook("antigravity", "Stop", {
            "conversationId": "c1",
            "fullyIdle": False,
        }), {})
        self.assertTrue(self.chat_file("antigravity", "c1").exists())

    def test_question_delivery_formats_and_once_only(self):
        c_name = chat_name("claude", "s1")
        a_name = chat_name("antigravity", "c1")
        self.write_question("q-c1.json", c_name, text="Can you check \u2713?")
        self.write_question("q-a1.json", a_name, text="Need a review \u03b1")

        # Wrong chat gets nothing.
        self.assertEqual(self.run_hook("claude", "PostToolUse", {"session_id": "other", "cwd": "/r"}), {})
        self.assertFalse((self.home / "questions" / "q-c1.delivered").exists())

        out_c = self.run_hook("claude", "PostToolUse", {"session_id": "s1", "cwd": "/r"})
        self.assertEqual(out_c, {"hookSpecificOutput": {
            "hookEventName": "PostToolUse",
            "additionalContext": "Can you check \u2713?",
        }})
        self.assertTrue((self.home / "questions" / "q-c1.delivered").exists())
        self.assertFalse((self.home / "questions" / "wrong-id.delivered").exists())
        self.assertEqual(self.run_hook("claude", "PostToolUse", {"session_id": "s1", "cwd": "/r"}), {})

        out_a = self.run_hook("antigravity", "PreInvocation", {"conversationId": "c1", "cwd": "/r"})
        self.assertEqual(out_a, {"injectSteps": [{"systemMessage": {"systemMessage": "Need a review \u03b1"}}]})
        self.assertTrue((self.home / "questions" / "q-a1.delivered").exists())
        self.assertEqual(self.run_hook("antigravity", "PreInvocation", {"conversationId": "c1", "cwd": "/r"}), {})

    def test_at_most_one_question_per_run(self):
        c_name = chat_name("claude", "s1")
        self.write_question("q-1.json", c_name, text="first")
        self.write_question("q-2.json", c_name, text="second")
        out1 = self.run_hook("claude", "PostToolUse", {"session_id": "s1", "cwd": "/r"})
        out2 = self.run_hook("claude", "PostToolUse", {"session_id": "s1", "cwd": "/r"})
        out3 = self.run_hook("claude", "PostToolUse", {"session_id": "s1", "cwd": "/r"})
        texts = [out1["hookSpecificOutput"]["additionalContext"], out2["hookSpecificOutput"]["additionalContext"]]
        self.assertEqual(sorted(texts), ["first", "second"])
        self.assertEqual(out3, {})

    def test_expired_answer_and_wrong_event_not_delivered(self):
        c_name = chat_name("claude", "s1")
        self.write_question("q-exp.json", c_name, text="too late", expires=time.time() - 1)
        self.write_question("q-ans.answer.json", c_name, text="already answered")
        self.assertEqual(self.run_hook("claude", "PostToolUse", {"session_id": "s1", "cwd": "/r"}), {})
        self.assertFalse((self.home / "questions" / "q-exp.delivered").exists())
        self.assertFalse((self.home / "questions" / "q-ans.answer.delivered").exists())

        self.write_question("q-live.json", c_name, text="live")
        self.assertEqual(self.run_hook("claude", "UserPromptSubmit", {"session_id": "s1", "cwd": "/r", "prompt": "p"}), {})
        self.assertFalse((self.home / "questions" / "q-live.delivered").exists())

    def test_subagent_gets_nothing_and_is_only_a_sign_of_life(self):
        main = {"claude": ("PostToolUse", {"session_id": "root", "cwd": "/main", "prompt": "main task"}),
                "antigravity": ("PreInvocation", {"conversationId": "root", "workspacePaths": ["/main"], "lastUserInput": "main task"})}
        sub = {"claude": {"session_id": "root", "agent_id": "sub", "cwd": "/elsewhere", "prompt": "small part"},
               "antigravity": {"conversationId": "sub", "rootConversationId": "root", "workspacePaths": ["/elsewhere"],
                               "lastUserInput": "small part", "invocationNum": 0}}
        for app, (event, payload) in main.items():
            with self.subTest(app=app):
                self.write_question("q-%s.json" % app, chat_name(app, "root"))
                self.assertEqual(self.run_hook(app, event, sub[app]), {})
                self.assertFalse(self.chat_file(app, "root").exists())  # never brings back a chat that is finished
                self.run_hook(app, "UserPromptSubmit" if app == "claude" else event, payload)
                (self.home / "questions" / ("q-%s.delivered" % app)).unlink(missing_ok=True)
                before = self.read_chat(app, "root")
                os.utime(self.chat_file(app, "root"), (1000, 1000))
                self.assertEqual(self.run_hook(app, event, sub[app]), {})
                self.assertFalse((self.home / "questions" / ("q-%s.delivered" % app)).exists())
                self.assertEqual(self.read_chat(app, "root"), before)
                self.assertGreater(self.chat_file(app, "root").stat().st_mtime, time.time() - 60)

    def test_a_failed_tool_counts_like_one_that_worked(self):
        self.write_question("q-f.json", chat_name("claude", "s1"), text="Need help?")
        out = self.run_hook("claude", "PostToolUseFailure", {"session_id": "s1", "cwd": "/r", "error": "exit 1"})
        self.assertEqual(out, {"hookSpecificOutput": {"hookEventName": "PostToolUseFailure", "additionalContext": "Need help?"}})
        self.assertTrue(self.chat_file("claude", "s1").exists())

    def test_antigravity_time_starts_again_on_a_new_turn(self):
        def step(number):
            self.run_hook("antigravity", "PreInvocation", {"conversationId": "c1", "cwd": "/r", "invocationNum": number})
            return self.read_chat("antigravity", "c1")["since"]
        first = step(0)
        time.sleep(0.03)
        self.assertEqual(step(1), first)
        self.assertEqual(step(False), first)
        self.assertGreater(step(0), first)  # the Stop button reports nothing, so the old note is still there

    def test_old_files_go_on_a_new_turn(self):
        for app, event, payload in (("claude", "UserPromptSubmit", {"session_id": "s1", "cwd": "/r"}),
                                    ("antigravity", "PreInvocation", {"conversationId": "c1", "cwd": "/r", "invocationNum": 0})):
            with self.subTest(app=app):
                self.write_question("q-old.json", "x")
                self.write_question("q-new.json", "x")
                (self.home / "chats").mkdir(exist_ok=True)
                (self.home / "chats" / "claude-old.json").write_text("{}")
                old = [self.home / "questions" / "q-old.json", self.home / "chats" / "claude-old.json"]
                for path in old:
                    os.utime(path, (time.time() - 90000,) * 2)
                self.run_hook(app, event, payload)
                self.assertEqual([p.exists() for p in old], [False, False])
                self.assertTrue((self.home / "questions" / "q-new.json").exists())

    @unittest.skipUnless(os.name == "nt", "only Windows refuses while a file is open")
    def test_stop_waits_for_another_reader(self):
        self.run_hook("claude", "UserPromptSubmit", {"session_id": "s1", "cwd": "/r"})
        spec = importlib.util.spec_from_file_location("volley_hook", HOOK)
        hook = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(hook)
        path = self.chat_file("claude", "s1")
        reader = open(path, "rb")
        with mock.patch.object(hook.time, "sleep", side_effect=lambda _: reader.close()) as waited:
            hook._remove_chat(str(path))
        self.assertEqual(waited.call_count, 1)
        self.assertFalse(path.exists())

    def test_concurrent_delivery_only_once(self):
        self.write_question("q-race.json", chat_name("claude", "s1"), text="race question")
        payload_file = self.base / "payload.json"
        payload_file.write_bytes(json.dumps({"session_id": "s1", "cwd": "/r"}).encode("utf-8"))
        handles = [open(payload_file, "rb") for _ in range(4)]
        try:
            procs = [
                subprocess.Popen([sys.executable, "-S", "-E", HOOK, "claude", "PostToolUse"],
                                 stdin=fh, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=self.env)
                for fh in handles
            ]
        finally:
            for fh in handles:
                fh.close()
        results = []
        for proc in procs:
            stdout, stderr = proc.communicate(timeout=10)
            self.assertEqual(proc.returncode, 0, stderr)
            self.assertEqual(stderr, b"")
            results.append(json.loads(stdout.decode("ascii")))
        delivered = [r for r in results if r]
        self.assertEqual(len(delivered), 1)
        self.assertEqual(delivered[0]["hookSpecificOutput"]["additionalContext"], "race question")

    def test_broken_question_does_not_block_good_one(self):
        qdir = self.home / "questions"
        qdir.mkdir(parents=True, exist_ok=True)
        (qdir / "q-0-broken.json").write_text("{not valid json", encoding="utf-8")
        self.write_question("q-1-good.json", chat_name("claude", "s1"), text="still arrives")
        out = self.run_hook("claude", "PostToolUse", {"session_id": "s1", "cwd": "/r"})
        self.assertEqual(out["hookSpecificOutput"]["additionalContext"], "still arrives")

    def test_errors_fail_safely(self):
        self.assertEqual(self.run_hook("claude", "PostToolUse", raw=b"{bad"), {})
        self.assertEqual(self.run_hook("claude", "PostToolUse", raw=b""), {})
        self.assertEqual(self.run_hook("claude", "PostToolUse", raw=b"[]"), {})
        self.assertEqual(self.run_hook("claude", "PostToolUse", raw=b"\xff\xfe"), {})
        self.assertEqual(self.run_hook("", "", args=[]), {})
        self.assertEqual(self.run_hook("", "", args=["claude"]), {})
        self.assertEqual(self.run_hook("", "", args=["unknown", "PostToolUse"]), {})

        home_file = self.base / "home-is-file"
        home_file.write_text("not a dir", encoding="utf-8")
        bad_env = dict(self.env, VOLLEY_HOME=str(home_file))
        self.assertEqual(self.run_hook("claude", "UserPromptSubmit", {"session_id": "s1", "cwd": "/r"}, env=bad_env), {})

    def test_volley_worker_writes_nothing(self):
        self.write_question("q-w.json", chat_name("claude", "s1"), text="ignore me")
        worker_env = dict(self.env, VOLLEY_WORKER="1")
        out = self.run_hook("claude", "PostToolUse", {"session_id": "s1", "cwd": "/r", "prompt": "p"}, env=worker_env)
        self.assertEqual(out, {})
        self.assertFalse((self.home / "chats").exists())
        self.assertFalse((self.home / "questions" / "q-w.delivered").exists())


if __name__ == "__main__":
    unittest.main()
