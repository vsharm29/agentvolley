import contextlib
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from agentvolley import chats, cli, core, log, mcp  # noqa: E402

COLUMNS = "conversation_id, title, workspace_uris, parent_conversation_id, last_modified_time"


def asked(text, **more):
    return dict({"source": "USER_EXPLICIT", "type": "USER_INPUT", "created_at": "2026-12-26T10:00:00Z",
                 "content": "<USER_REQUEST>\n%s\n</USER_REQUEST>\n<ADDITIONAL_METADATA>\nsecret place\n</ADDITIONAL_METADATA>" % text}, **more)


def replied(text, **more):
    return dict({"source": "MODEL", "type": "PLANNER_RESPONSE", "created_at": "2026-12-26T10:01:00Z", "content": text}, **more)


def user(content, **more):
    return dict({"type": "user", "timestamp": "2026-12-26T10:00:00Z", "message": {"role": "user", "content": content}}, **more)


def claude_says(*blocks):
    return {"type": "assistant", "timestamp": "2026-12-26T10:01:00Z", "message": {"role": "assistant", "content": list(blocks)}}


class Base(unittest.TestCase):
    def setUp(self):
        self.base = Path(tempfile.mkdtemp(prefix="volley-")).resolve()
        self.addCleanup(shutil.rmtree, self.base, ignore_errors=True)
        self.repo, self.user = self.base / "my repo", self.base / "user"
        (self.repo / "web").mkdir(parents=True)
        self.user.mkdir()
        self.git("init", "-q")
        for patcher in (mock.patch.dict(os.environ, {"VOLLEY_HOME": str(self.base / "home"), "GIT_CEILING_DIRECTORIES": str(self.base)}),
                        mock.patch.object(Path, "home", lambda: self.user)):
            patcher.start()
            self.addCleanup(patcher.stop)
        os.environ.pop("VOLLEY_WORKER", None)
        os.environ.pop("CLAUDE_CONFIG_DIR", None)

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=T", "-c", "user.email=t@example.com"] + list(args),
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def antigravity(self, chat, folder, steps=None, title="", parent="", app="antigravity", full=True, changed="0001-01-01 00:00:00+00:00"):
        """A made-up Antigravity chat. steps=None: listed, but without a transcript."""
        place = self.user / ".gemini" / app
        place.mkdir(parents=True, exist_ok=True)
        uri = folder if isinstance(folder, str) else folder.as_uri()
        with contextlib.closing(sqlite3.connect(place / "conversation_summaries.db")) as db:
            db.execute("CREATE TABLE IF NOT EXISTS conversation_summaries (%s)" % COLUMNS)
            db.execute("INSERT INTO conversation_summaries VALUES (?, ?, ?, ?, ?)", (chat, title, json.dumps([uri]), parent, changed))
            db.commit()
        if steps is None:
            return None
        path = place / "brain" / chat / ".system_generated" / "logs" / ("transcript_full.jsonl" if full else "transcript.jsonl")
        return self.lines(path, steps)

    def claude(self, chat, folder, entries=None, title="", below=""):
        entries = [dict(e, cwd=str(folder)) for e in (entries or [user("Hello")])]
        if title:
            entries.append({"type": "ai-title", "aiTitle": title})
        return self.lines(self.user / ".claude" / "projects" / "some-folder" / below / (chat + ".jsonl"), entries)

    def add(self, app, chat, folder, text="Hello", **more):
        if app == "claude":
            return self.claude(chat, folder, [user(text)], **more)
        return self.antigravity(chat, folder, [asked(text)], **more)

    def lines(self, path, entries):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(e) + "\n" for e in entries), encoding="utf-8")
        return path

    def ids(self, app):
        return sorted(c["id"] for c in chats.find(app, str(self.repo)))

    def fails(self, words, action, *args, **kw):
        with self.assertRaises(core.VolleyError) as caught:
            action(*args, **kw)
        self.assertIn(words, str(caught.exception))
        return str(caught.exception)


class FindTest(Base):
    def test_only_this_project(self):
        for app in ("antigravity", "claude"):
            with self.subTest(app=app):
                for chat, folder in (("in", self.repo), ("below", self.repo / "web"), ("sibling", Path(str(self.repo) + "-old")),
                                     ("above", self.base)):
                    self.add(app, chat, folder)
                self.assertEqual(self.ids(app), ["below", "in"])

    def test_worktrees_of_the_project(self):
        self.git("commit", "-q", "--allow-empty", "-m", "x")
        tree, job = self.base / "tree", self.base / "home" / "worktrees" / "v-1"
        for path in (tree, job):
            self.git("worktree", "add", "-q", "--detach", str(path))
        for app in ("antigravity", "claude"):
            with self.subTest(app=app):
                self.add(app, "tree", tree)
                self.add(app, "job", job)
                self.assertEqual(self.ids(app), ["tree"])

    def test_without_git_or_at_home(self):
        for app in ("antigravity", "claude"):
            for name, root in (("plain", self.base / "plain"), ("at-home", self.user)):
                with self.subTest(app=app, root=name):
                    (root / "below").mkdir(parents=True, exist_ok=True)
                    if name == "at-home":
                        subprocess.run(["git", "init", "-q", str(root)], check=True)
                    self.add(app, name, root)
                    self.add(app, name + "-below", root / "below")
                    self.assertEqual([c["id"] for c in chats.find(app, str(root))], [name])

    def test_helper_chats_are_left_out(self):
        self.antigravity("helper", self.repo, [asked("Hi")], parent="main")
        self.claude("agent-1", self.repo, below="session/subagents")
        self.claude("side", self.repo, [user("Hi", isSidechain=True)])
        self.assertEqual(self.ids("antigravity") + self.ids("claude"), [])

    def test_newest_first(self):
        for app in ("antigravity", "claude"):
            for chat, when in (("old", 1_700_000_000), ("new", 1_800_000_000)):
                os.utime(self.add(app, chat, self.repo), (when, when))
        self.antigravity("never", self.repo)
        self.antigravity("listed", self.repo, changed="2025-03-01 10:00:00.1234567+05:30")
        self.assertEqual([c["id"] for c in chats.find("claude", str(self.repo))], ["new", "old"])
        found = chats.find("antigravity", str(self.repo))
        self.assertEqual([c["id"] for c in found], ["new", "listed", "old", "never"])
        self.assertEqual((found[1]["when"], found[3]["when"]), (1_740_803_400, None))

    def test_same_chat_in_two_folders(self):
        self.antigravity("one", self.repo)
        path = self.antigravity("one", self.repo, [asked("Hi")], app="antigravity-cli", full=False)
        found = chats.find("antigravity", str(self.repo))
        self.assertEqual([(c["id"], c["file"]) for c in found], [("one", path)])

    def test_path_spelling(self):
        uri = self.repo.as_uri()
        self.assertIn("%20", uri)
        if os.name == "nt":
            self.antigravity("case", uri[:8] + uri[8].swapcase() + uri[9:], [asked("Hi")])
            self.antigravity("coded", uri[:9] + "%3A" + uri[10:], [asked("Hi")])
            self.claude("case", str(self.repo).swapcase())
            self.assertEqual((self.ids("antigravity"), self.ids("claude")), (["case", "coded"], ["case"]))
        self.antigravity("remote", "vscode-remote://ssh/" + self.repo.as_posix(), [asked("Hi")])
        self.assertNotIn("remote", self.ids("antigravity"))

    def test_an_id_is_never_a_path(self):
        self.antigravity("../../x", self.repo)
        self.assertEqual(self.ids("antigravity"), [])

    def test_titles(self):
        self.antigravity("a", self.repo, title="Shop, password: hunter2")
        self.assertEqual(chats.find("antigravity", str(self.repo))[0]["title"], "Shop, password: <secret>")
        self.claude("both", self.repo, [user("Hi"), {"type": "custom-title", "customTitle": "First"},
                                        {"type": "custom-title", "customTitle": "Mine"}], title="Generated")
        self.claude("made", self.repo, title="Generated")
        self.claude("none", self.repo)
        self.assertEqual({c["id"]: c["title"] for c in chats.find("claude", str(self.repo))},
                         {"both": "Mine", "made": "Generated", "none": ""})

    def test_missing_or_broken_storage(self):
        self.assertEqual(self.ids("antigravity") + self.ids("claude"), [])
        place = self.user / ".gemini" / "antigravity"
        place.mkdir(parents=True)
        (place / "conversation_summaries.db").write_bytes(b"junk" * 500)
        self.claude("fine", self.repo)
        self.fails("cannot be read", self.ids, "antigravity")
        self.assertEqual(self.ids("claude"), ["fine"])
        self.antigravity("cli", self.repo, app="antigravity-cli")
        self.assertEqual(self.ids("antigravity"), ["cli"])

    def test_nothing_is_written(self):
        self.antigravity("a", self.repo, [asked("Hi")])
        self.claude("c", self.repo)

        def state():
            return sorted((str(p), p.stat().st_size, p.stat().st_mtime_ns) for p in self.user.rglob("*") if p.is_file())
        before = state()
        for app in ("antigravity", "claude"):
            for chat in chats.find(app, str(self.repo)):
                chats.messages(app, chat["file"])
        self.assertEqual(state(), before)

    def test_a_worktree_of_the_home_folder(self):
        subprocess.run(["git", "init", "-q", str(self.user)], check=True)
        dots = self.base / "dots"
        for args in (["-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "x"],
                     ["worktree", "add", "-q", "--detach", str(dots)]):
            subprocess.run(["git", "-C", str(self.user)] + args, check=True, stderr=subprocess.DEVNULL)
        for app in ("antigravity", "claude"):
            self.add(app, "dots", dots)
            self.add(app, "private", self.user / "client")
            self.assertEqual([c["id"] for c in chats.find(app, str(dots))], ["dots"])

    def test_a_project_above_or_below_a_home_with_git(self):
        for folder in (self.base, self.user):
            subprocess.run(["git", "init", "-q", str(folder)], check=True)
        plain = self.user / "plain"
        plain.mkdir()
        self.claude("below", plain)
        self.claude("other", self.user / "client")
        self.assertEqual(chats.find("claude", str(self.base)), [])
        self.assertEqual([c["chat"] for c in chats.look(str(plain), "claude")["chats"]], ["below"])

    def test_another_project_in_the_place_of_an_old_worktree(self):
        self.git("commit", "-q", "--allow-empty", "-m", "x")
        tree = self.base / "tree"
        self.git("worktree", "add", "-q", "--detach", str(tree))
        (tree / ".git").unlink()
        subprocess.run(["git", "init", "-q", str(tree)], check=True)
        self.claude("other", tree)
        self.assertEqual(self.ids("claude"), [])

    def test_where_the_chat_began_counts(self):
        path = self.claude("moved-in", self.base)
        with open(path, "a", encoding="utf-8") as out:
            out.write(json.dumps(user("Now here", cwd=str(self.repo))) + "\n")
        self.claude("nowhere", "")
        with contextlib.chdir(self.repo) if hasattr(contextlib, "chdir") else contextlib.nullcontext():
            self.assertEqual(self.ids("claude"), [])

    def test_the_newest_copy_wins(self):
        for app, when in (("antigravity", 1_700_000_000), ("antigravity-cli", 1_800_000_000), ("antigravity-ide", 1_750_000_000)):
            path = self.antigravity("one", self.repo, [asked(app)], app=app)
            os.utime(path, (when, when))
        self.assertIn("antigravity-cli", str(chats.find("antigravity", str(self.repo))[0]["file"]))

    def test_one_list_of_two_is_locked(self):
        self.antigravity("cli-chat", self.repo, [asked("Hi")], app="antigravity-cli")
        self.antigravity("app-chat", self.repo, [asked("Hi")])
        path = self.user / ".gemini" / "antigravity" / "conversation_summaries.db"
        with contextlib.closing(sqlite3.connect(path, isolation_level=None)) as db, mock.patch.object(chats, "BUSY", 0.1):
            db.execute("BEGIN EXCLUSIVE")
            got = chats.look(str(self.repo), "antigravity")
            self.assertEqual([c["chat"] for c in got["chats"]], ["cli-chat"])
            self.assertIn("in use", got["warning"])
            (self.user / ".gemini" / "antigravity-cli" / "conversation_summaries.db").unlink()
            self.fails("in use", self.ids, "antigravity")
        self.assertNotIn("warning", chats.look(str(self.repo), "antigravity"))

    def test_a_closed_app_leaves_no_new_files(self):
        self.antigravity("a", self.repo)
        place = self.user / ".gemini" / "antigravity"
        with contextlib.closing(sqlite3.connect(place / "conversation_summaries.db")) as db:
            db.execute("PRAGMA journal_mode=WAL")
        before = sorted(p.name for p in place.iterdir())
        self.assertEqual(self.ids("antigravity"), ["a"])
        self.assertEqual(sorted(p.name for p in place.iterdir()), before)

    def test_the_latest_changes_of_an_open_app(self):
        self.antigravity("a", self.repo)
        with contextlib.closing(sqlite3.connect(self.user / ".gemini" / "antigravity" / "conversation_summaries.db")) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("UPDATE conversation_summaries SET conversation_id = 'b'")
            db.commit()
            self.assertEqual(self.ids("antigravity"), ["b"])

    def test_one_bad_row(self):
        self.antigravity("day", self.repo, changed="2025-02-30 10:00:00+00:00")
        self.antigravity("null", self.repo.as_uri() + "%00")
        self.assertIn("day", self.ids("antigravity"))

    def test_claude_chats_without_a_folder(self):
        self.lines(self.user / ".claude" / "projects" / "x" / "new.jsonl", [{"type": "user", "directory": "x"}])
        self.fails("may have changed", self.ids, "claude")


class MessagesTest(Base):
    def said(self, app, entries, tail=""):
        path = self.lines(self.base / "chat.jsonl", entries)
        with open(path, "a", encoding="utf-8") as out:
            out.write(tail)
        return chats.messages(app, path)

    def test_antigravity_messages(self):
        got = self.said("antigravity", [
            asked("Build it"), replied("On it", thinking="hmm", tool_calls=[{"name": "run"}]), replied(None),
            {"type": "PLANNER_RESPONSE", "source": "MODEL", "tool_calls": []}, {"type": "GENERIC", "source": "MODEL", "content": "file text"},
            {"type": "SYSTEM_MESSAGE", "source": "SYSTEM", "content": "inserted"}])
        self.assertEqual(got, [{"who": "user", "when": "2026-12-26T10:00:00Z", "text": "Build it"},
                               {"who": "agent", "when": "2026-12-26T10:01:00Z", "text": "On it"}])

    def test_claude_messages(self):
        got = self.said("claude", [
            user("Build it"), user([{"type": "text", "text": "With"}, {"type": "image"}, {"type": "text", "text": "tests"}]),
            user("typed", origin={"kind": "human"}),
            claude_says({"type": "thinking", "thinking": "hmm"}, {"type": "text", "text": "Done"}, {"type": "tool_use", "input": {}}),
            user([{"type": "tool_result", "content": "file text"}]), user("a", isMeta=True), user("b", isCompactSummary=True),
            user("c", isSidechain=True), user("d", origin={"kind": "peer"}), {"type": "system", "content": "e"}])
        self.assertEqual([(m["who"], m["text"]) for m in got],
                         [("user", "Build it"), ("user", "With\ntests"), ("user", "typed"), ("agent", "Done")])

    def test_messages_the_app_inserts(self):
        inserted = ["<command-name>/x</command-name>", "<local-command-stdout>x", "<task-notification>x", '<wake reason="x">', "<relay from=x>"]
        got = self.said("claude", [user(t) for t in inserted] + [
            user("<system-reminder>\nnot mine\n</system-reminder>\nMine"), user("<div> is broken")])
        self.assertEqual([m["text"] for m in got], ["Mine", "<div> is broken"])

    def test_what_the_user_ran_or_selected(self):
        got = self.said("claude", [
            user("<bash-input>cat x</bash-input>"), user("<bash-stdout>FILE</bash-stdout><bash-stderr></bash-stderr>"),
            user([{"type": "text", "text": "<ide_selection>CODE</ide_selection>"}, {"type": "text", "text": "Why?"}]),
            user("<ide_opened_file>a.py</ide_opened_file>"),
            user("<command-message>review</command-message>\n<command-name>/review</command-name>\n<command-args>focus on ads</command-args>"),
            user("<command-name>/clear</command-name>\n<command-args></command-args>")])
        self.assertEqual([m["text"] for m in got], ["Why?", "/review focus on ads"])

    def test_messages_typed_while_the_agent_works(self):
        def queued(prompt, **more):
            return {"type": "attachment", "timestamp": "t", "attachment": dict(
                {"type": "queued_command", "commandMode": "prompt", "prompt": prompt, "origin": {"kind": "human"}}, **more)}
        got = self.said("claude", [
            user("Hi"), queued("Also ads"), queued([{"type": "text", "text": "And a page"}, {"type": "image"}]),
            queued("a", commandMode="task-notification"), queued("b", isMeta=True), queued("c", origin={"kind": "peer"}),
            {"type": "attachment", "attachment": {"type": "environment", "prompt": "d"}}])
        self.assertEqual([(m["who"], m["text"]) for m in got], [("user", "Hi"), ("user", "Also ads"), ("user", "And a page")])

    def test_a_cut_request_shows_no_metadata(self):
        for tail in ("", "\n<ADDITIONAL_METADATA>\nplace"):
            got = self.said("antigravity", [dict(asked(""), content="<USER_REQUEST>\nBuild the" + tail, truncated_fields=["content"])])
            self.assertEqual((got[0]["text"], got[0]["shortened"]), ("Build the", True))

    def test_a_file_that_is_gone(self):
        self.fails("cannot be read right now", chats.messages, "claude", self.base / "gone.jsonl")

    def test_shortened(self):
        got = self.said("antigravity", [asked("a", truncated_fields=["content"]), replied("b", truncated_fields=["tool_calls"])])
        self.assertEqual([m.get("shortened") for m in got], [True, None])

    def test_half_last_line(self):
        self.assertEqual(len(self.said("claude", [user("Hi")], '{"type": "us')), 1)

    def test_unknown_format(self):
        for app in ("antigravity", "claude"):
            with self.subTest(app=app):
                self.fails("may have changed the format", self.said, app, [{"kind": "v2", "body": "private words"}])
                self.assertEqual(self.said(app, []), [])

    def test_secrets(self):
        key = "-----BEGIN RSA PRIVATE KEY-----\nabc\ndef\n-----END RSA PRIVATE KEY-----"
        text = self.said("claude", [user("Use sk-%s\npassword: hunter2\n%s\nthanks" % ("a" * 20, key))])[0]["text"]
        self.assertEqual(text, "Use <secret>\npassword: <secret>\n<secret>\nthanks")


class LookTest(Base):
    def look(self, app="claude", **kw):
        return chats.look(str(self.repo), app, **kw)

    def test_list(self):
        for n in range(21):
            path = self.add("claude", "chat-%02d" % n, self.repo, "First line\nand " + "x" * 100, title="" if n == 20 else "Shop")
            os.utime(path, (1_700_000_000 + n, 1_700_000_000 + n))
        got = self.look()
        self.assertEqual((len(got["chats"]), got["more"], got["not_readable"]), (20, 1, 0))
        self.assertEqual(got["chats"][0]["chat"], "chat-20")
        self.assertEqual(got["chats"][0]["title"], ("First line and " + "x" * 100)[:80])
        self.assertEqual(got["chats"][1]["title"], "Shop")
        self.assertRegex(got["chats"][0]["when"], r"^2023-11-1\d \d\d:\d\d$")

    def test_nothing_there(self):
        got = self.look("antigravity")
        self.assertEqual(got["chats"], [])
        self.assertIn("no Antigravity chats", got["next"])

    def test_search(self):
        self.claude("both", self.repo, [user("Where do ads go?"), claude_says({"type": "text", "text": "On the last page"})])
        self.claude("loads", self.repo, [user("It loads a page")])
        self.claude("title", self.repo, title="Ads page")
        self.assertEqual(sorted(c["chat"] for c in self.look(search="ADS page")["chats"]), ["both", "title"])

    def test_search_excerpts(self):
        self.claude("a", self.repo, [user("before\n" * 40 + "the ads\nare here " + "after " * 40) for _ in range(5)])
        got = self.look(search="ads")["chats"][0]["excerpts"]
        self.assertEqual(len(got), 3)
        for text in got:
            self.assertIn("the ads are here", text)
            self.assertLess(len(text), 180)

    def test_search_cannot_find_a_secret(self):
        self.claude("a", self.repo, [user("password: hunter2")])
        self.assertEqual(self.look(search="hunter2")["chats"], [])

    def test_search_counts_unreadable(self):
        self.antigravity("gone", self.repo)
        self.antigravity("new-format", self.repo, [{"kind": "v2"}], title="Shop")
        self.antigravity("fine", self.repo, [asked("ads")], title="Shop")
        got = self.look("antigravity", search="ads")
        self.assertEqual(([c["chat"] for c in got["chats"]], got["not_readable"]), (["fine"], 2))
        self.assertEqual({c["chat"]: c["readable"] for c in self.look("antigravity")["chats"]},
                         {"gone": False, "new-format": False, "fine": True})

    def test_pages(self):
        long = "".join(chr(97 + n % 26) for n in range(50000))
        self.claude("long-chat", self.repo, [user(long)], title="Long")
        pages = [self.look(chat="long-chat", page=n) for n in (1, 2, 3)]
        self.assertEqual([p["pages"] for p in pages], [3, 3, 3])
        self.assertEqual("".join(m["text"] for p in pages for m in p["messages"]), long)
        self.assertEqual([p["messages"][0].get("continued") for p in pages], [None, True, True])
        self.assertEqual((pages[0]["title"], pages[0]["note"]), ("Long", chats.NOTE))
        self.fails("has 3 pages", self.look, chat="long-chat", page=4)
        self.claude("whole-one", self.repo, [user("a" * 15000), user("b" * 15000)])  # a message is not cut without need
        self.assertEqual([len(m["text"]) for m in self.look(chat="whole-one", page=1)["messages"]], [15000])

    def test_read_by_short_id(self):
        for chat in ("12345678-aaaa", "abcdefgh-1", "abcdefgh-2"):
            self.claude(chat, self.repo)
        self.assertEqual(self.look(chat="12345678")["chat"], "12345678-aaaa")
        for short in ("1234567", "abcdefgh"):
            self.fails("No such chat in this project", self.look, chat=short)

    def test_what_cannot_be_read(self):
        self.antigravity("listed-only", self.repo)
        self.fails("no readable text", self.look, "antigravity", chat="listed-only")
        self.claude("elsewhere", self.base)
        self.assertNotIn("elsewhere", self.fails("No such chat in this project", self.look, chat="elsewhere"))

    def test_wrong_input(self):
        self.claude("one-chat", self.repo)
        for kw in ({"search": "a", "chat": "one-chat"}, {"search": "  "}, {"chat": "one-chat", "page": 0}, {"app": "codex"}):
            with self.subTest(kw=kw):
                self.fails("", self.look, **kw)

    def test_not_for_workers(self):
        with mock.patch.dict(os.environ, {"VOLLEY_WORKER": "1"}):
            self.fails("delegated task", self.look)

    def test_working_elsewhere(self):
        place = core.home() / "chats"
        place.mkdir(parents=True)

        def note(name, folder):
            (place / (name + ".json")).write_text(json.dumps({"folders": [str(folder)]}), encoding="utf-8")
        self.look("antigravity", me="claude")
        note("antigravity-y", self.base / "other")
        self.look("antigravity", me="claude")
        note("claude-x", self.base / "other")
        self.fails("another project", self.look, "antigravity", me="claude")
        self.look("antigravity")  # a person in a terminal
        note("claude-z", self.repo / "web")
        self.look("antigravity", me="claude")
        (place / "claude-z.json").unlink()
        os.utime(place / "claude-x.json", (time.time() - 3600,) * 2)
        self.look("antigravity", me="claude")


class ToolTest(Base):
    def test_the_tool_reads_the_other_app(self):
        self.add("claude", "from-claude", self.repo)
        self.add("antigravity", "from-antigravity", self.repo)
        for me, other in (("claude", "antigravity"), ("antigravity", "claude")):
            got = mcp.call(me, "volley_chats", {"repo": str(self.repo)})
            self.assertEqual((got["app"], [c["chat"] for c in got["chats"]]), (other, ["from-" + other]))

    def test_the_tool_without_a_known_app(self):
        tool = {t["name"]: t for t in mcp.tools(None)}["volley_chats"]
        self.assertEqual((tool["inputSchema"]["required"], tool["annotations"]["readOnlyHint"]), (["repo", "app"], True))
        self.assertEqual({t["name"]: t for t in mcp.tools("claude")}["volley_chats"]["inputSchema"]["required"], ["repo"])

    def test_nothing_in_the_log(self):
        self.claude("one-chat", self.repo, [user("A zebra")], title="Zebra plan")
        for more, failed in (({}, False), ({"search": "zebra"}, False), ({"chat": "one-chat"}, False), ({"chat": "zebra-chat"}, True)):
            out = mcp.handle("antigravity", {"method": "tools/call", "params": {
                "name": "volley_chats", "arguments": dict(more, repo=str(self.repo))}})
            self.assertEqual(out["isError"], failed, out)
        self.assertEqual([e["event"] for e in log.read(1)], ["refused"])
        self.assertNotIn("zebra", "".join(p.read_text(encoding="utf-8") for p in log.folder().glob("*.jsonl")).lower())

    def test_in_a_terminal(self):
        self.claude("12345678-aaaa", self.repo, [user("A zebra")], title="Shop plan")

        def run(*args):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(cli.main(["chats", "claude"] + list(args) + ["--repo", str(self.repo)]), 0)
            return out.getvalue()
        listed = run()
        self.assertIn("Shop plan", listed)
        self.assertIn("12345678", listed)
        self.assertIn("A zebra", run("--search", "zebra"))
        self.assertIn("A zebra", run("12345678"))


if __name__ == "__main__":
    unittest.main()
