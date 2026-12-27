import sys
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from agentvolley import log  # noqa: E402


class LogPrivacyCase(unittest.TestCase):
    def test_clean_removes_private_data_and_keeps_errors_readable(self):
        cases = (
            (
                'File "/home/bobby/My Projects/app/main.py", line 42, in run',
                ("bobby", "My Projects"),
                ("main.py", "line 42", "in run"),
            ),
            (
                r'File "C:\Users\bobby\Work\app\main.py", line 10, in load',
                ("bobby", "Users", "Work"),
                ("main.py", "line 10", "in load"),
            ),
            (
                "at Object.<anonymous> (/Users/bobby/dev/site/index.js:12:5)",
                ("bobby", "Users", "dev"),
                ("index.js:12:5", "Object.<anonymous>"),
            ),
            (
                r"at Module._compile (C:\Users\bobby\dev\site\index.js:99:14)",
                ("bobby", "Users", "dev"),
                ("index.js:99:14", "Module._compile"),
            ),
            (
                r"Error: ENOENT: no such file or directory, open 'C:\Users\bobby\My Docs\cfg.json'",
                ("bobby", "My Docs", "Users"),
                ("ENOENT", "cfg.json"),
            ),
            (
                r'{"error": "missing", "path": "C:\\Users\\bobby\\secret\\mcp.json"}',
                ("bobby", "secret", "Users"),
                ("missing", "mcp.json"),
            ),
            (
                "fatal: Unable to create '/home/bobby/repo/.git/index.lock': File exists.",
                ("bobby", ".git", "repo"),
                ("index.lock", "File exists."),
            ),
            (
                r"PATH=C:\Windows\system32;C:\Users\bobby\bin;D:\Tools\git\cmd",
                ("bobby", "Windows", "Users", "Tools"),
                ("PATH=<path>/;<path>/;<path>/",),
            ),
            (
                "ANTHROPIC_API_KEY=plain_secret_value1 GITHUB_TOKEN=tok_value_999 PGPASSWORD=my_db_pass",
                ("plain_secret_value1", "tok_value_999", "my_db_pass"),
                ("ANTHROPIC_API_KEY=<secret>", "GITHUB_TOKEN=<secret>", "PGPASSWORD=<secret>"),
            ),
            (
                "GET https://api.example.com/v1/items?access_token=abc123xyz&api_key=def456uvw&page=2",
                ("abc123xyz", "def456uvw"),
                ("https://api.example.com/v1/items", "page=2", "<secret>"),
            ),
            (
                "keys: AKIAIOSFODNN7EXAMPLE xoxb-1234567890-abcdef AIzaSyD-1234567890 pypi-AgEIcHlwaS5vcmc",
                ("AKIAIOSFODNN7EXAMPLE", "xoxb-1234567890-abcdef", "AIzaSyD-1234567890", "pypi-AgEIcHlwaS5vcmc"),
                ("keys:", "<secret>"),
            ),
            (
                "bad sk-proj-abcdefghij1234 github_pat_11ABCDEFG ya29.a0AfH6SMC123 eyJhbGciOiJIUzI1.eyJzdWIiOiIxIn0.sig123456",
                ("sk-proj-abcdefghij1234", "github_pat_11ABCDEFG", "ya29.a0AfH6SMC123", "eyJhbGciOiJIUzI1"),
                ("bad", "<secret>"),
            ),
            (
                "authorization: bearer tok.123-abc url=https://ghp_1234567890ab@github.com/org/repo.git",
                ("tok.123-abc", "ghp_1234567890ab"),
                ("authorization: bearer <secret>", "github.com/org/repo.git"),
            ),
            (
                "Login failed for BOBBY (code 401)",
                ("BOBBY", "bobby"),
                ("Login failed for <user>", "code 401"),
            ),
            (
                "POST https://api.github.com/repos/a/b returned 404 for src/app/main.py (text/plain, 3/4)",
                ("<path>", "<secret>", "<user>"),
                ("https://api.github.com/repos/a/b", "src/app/main.py", "text/plain", "3/4", "404"),
            ),
            (
                "rmdir /home/bobby/secret-dir/ failed: busy",
                ("bobby", "secret-dir"),
                ("<path>/", "failed: busy"),
            ),
            (
                "cannot stat 'C:/Users/bobby/My Repo/data.csv'",
                ("bobby", "My Repo", "Users"),
                ("cannot stat", "data.csv"),
            ),
            (
                "Error:\n  open /home/bobby/a/b.txt\n  status=500",
                ("bobby", "\n"),
                ("Error:", "b.txt", "status=500"),
            ),
            (
                '{"error": "invalid key", "value": "sk-ant-api03-1234567890"}',
                ("sk-ant-api03-1234567890",),
                ("invalid key", "<secret>"),
            ),
            (
                r"TEMP=C:\Users\bobby\AppData\Local\Temp\x.tmp",
                ("bobby", "AppData", "Users"),
                ("TEMP=", "x.tmp"),
            ),
            # Found by attacking the first version of the filter
            (r"Could not spawn C:\Program Files\My App\claude.exe now", ("Program", "My App"), ("spawn <path>/claude.exe",)),
            ("at file:///home/bobby/secret/index.mjs:12:5", ("bobby", "secret"), ("at <path>/index.mjs:12:5",)),
            ("import file:///C:/Users/bobby/secret/a.mjs", ("bobby", "secret"), ("import <path>/a.mjs",)),
            (r'{"error":"open C:\\Users\\bobby\\secret\\x.json"}', ("bobby", "Users", '\\secret'), ("open <path>/x.json",)),
            (r"open \\server\share\hidden\a.txt", ("server", "share", "hidden"), ("open <path>/a.txt",)),
            (r"open \\?\C:\Users\bobby\hidden\a.txt", ("bobby", "hidden"), ("<path>/a.txt",)),
            ('API_KEY="plain123" {"password": "pw 1"} Authorization: Basic dXNlcjpwYXNz', ("plain123", "pw 1", "dXNlc"), ("API_KEY=",)),
            ("clone https://alice:s3cr3t@github.com/org/repo.git", ("alice", "s3cr3t"), ("https://<secret>@github.com/org/repo.git",)),
            ("bobby.smith@company.com alice@acme.org", ("smith", "company", "alice"), ("<email> <email>",)),
            ("PATH=/usr/bin:/home/bobby/hidden/bin", ("bobby", "hidden"), ("PATH=<path>/:<path>/",)),
            ("ASIA1234567890ABCDEF sk_live_123456789 glpat-123456789 hf_123456789 npm_123456789", ("123456789",), ("<secret>",)),
            ("not a git repository: /home/bobby/client-x", ("bobby", "client-x"), ("not a git repository: <path>/",)),
            ("API_KEY = s1abc CLIENT_SECRET=s2abc x-api-key: s3abc", ("s1abc", "s2abc", "s3abc"), ("CLIENT_SECRET=",)),
            ("sort(key=len) monkey=banana, bearer token is expired", ("<secret>",), ("key=len", "monkey=banana", "is expired")),
            ("Unexpected token: } in line 3", ("<secret>",), ("Unexpected token: }",)),
            ('"/home/bobby/a/b.py: cannot open r/w"', ("bobby",), ("<path>/b.py: cannot open r/w",)),
            ("\"/home/bobby/O'Brien/a.py\"", ("bobby", "Brien"), ("<path>/a.py",)),
            ("open /home/bobby/My Docs/a.py", ("bobby", "Docs"), ("<path>/a.py",)),
            ("user bobby_dev failed", ("bobby",), ("failed",)),
        )
        with mock.patch.object(Path, "home", return_value=Path("/home/bobby")):
            for text, hidden, kept in cases:
                with self.subTest(text=text):
                    out = log.clean(text)
                    for word in hidden:
                        self.assertNotIn(word, out)
                    for word in kept:
                        self.assertIn(word, out)

    def test_a_user_name_that_is_an_ordinary_word(self):
        for user, text, clean in (
                ("dev", "the dev server failed, see package.json devDependencies", "the dev server failed, see package.json devDependencies"),
                ("user", "Unknown user: ask the user", "Unknown user: ask the user"),
                ("dev", r"open C:\Users\dev\shop\x.json failed", "open <path>/x.json failed"),
                ("dev", "open '/home/dev/My Shop/x.json' in dev mode", "open '<path>/x.json' in dev mode"),
                ("user", "open /Users/user/shop/x.json", "open <path>/x.json"),
                ("dev", "in /home/dev: busy", "in <path>/: busy"),
                ("dev", "see ~dev/shop and C--Users-dev-shop", "see ~<user>/shop and C--Users-<user>-shop"),
                ("dev", r"cannot open Users\dev\x", r"cannot open Users\<user>\x"),
                ("bobby", "bobby failed in dev mode", "<user> failed in dev mode")):
            with self.subTest(user=user, text=text), mock.patch.object(Path, "home", return_value=Path("/home") / user):
                self.assertEqual(log.clean(text), clean)

    def test_hide_secrets_keeps_the_rest(self):
        text = "Mail me@shop.example\nC:\\Users\\me\\shop\\a.py " + "x" * 5000
        self.assertEqual(log.hide_secrets(text), text)
        self.assertEqual(log.hide_secrets("token = abc123"), "token = <secret>")

    def test_hide_secrets_after_a_colon(self):
        for name in ("client_secret", "access_token", "pwd", "DB_PASSWD"):
            self.assertEqual(log.hide_secrets(name + ": hunter2 x"), name + ": <secret> x")
        for text in ("max_tokens: 4096", "the token: it expires"):
            self.assertEqual(log.hide_secrets(text), text)

    def test_long_text_is_quick(self):
        for text in ("abcdefghij" * 3000, "a-" * 5000):  # took minutes when a rule started again at each character
            began = time.perf_counter()
            self.assertEqual(log.hide_secrets(text), text)
            self.assertLess(time.perf_counter() - began, 1)
        self.assertEqual(log.hide_secrets("run --db-password=abc x"), "run --db-password=<secret> x")


if __name__ == "__main__":
    unittest.main()
