"""Fast, standalone hook run by Claude and Antigravity on each chat step.

Started by the short command in hooks.py, which also covers the case that this file is gone or broken.
It imports only standard built-in modules and never fails the caller.
"""
import hashlib
import json
import os
import sys
import time

_RETRY_COUNT = 5
_RETRY_SLEEP = 0.02
_KEEP = 86400  # seconds. Chats that never reported their end, and old questions


def _home():
    return os.environ.get("VOLLEY_HOME") or os.path.expanduser("~/.agentvolley")


def _chat_name(app, chat_id):
    key = hashlib.sha1(chat_id.encode("utf-8")).hexdigest()[:12]
    return "%s-%s" % (app, key)


def _patiently(action):
    """Windows refuses while another process has the file open."""
    for _ in range(_RETRY_COUNT - 1):
        try:
            return action()
        except PermissionError:
            time.sleep(_RETRY_SLEEP)
    return action()


def _read_bytes(path):
    with open(path, "rb") as f:
        return f.read()


def _read_json(path):
    try:
        data = json.loads(_patiently(lambda: _read_bytes(path)).decode("utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_json(path, data):
    folder = os.path.dirname(path)
    os.makedirs(folder, exist_ok=True)
    tmp = "%s.%d.tmp" % (path, os.getpid())
    payload = json.dumps(data, ensure_ascii=False).encode("utf-8")
    try:
        with open(tmp, "wb") as f:
            f.write(payload)
        _patiently(lambda: os.replace(tmp, path))
        return
    except OSError:
        pass
    try:
        os.remove(tmp)
    except OSError:
        pass


def _collapse(text):
    if not isinstance(text, str):
        return ""
    return " ".join(text.split())[:80]


def _extract(app, data):
    if app == "claude":
        chat_id = data.get("session_id")
        is_subagent = bool(data.get("agent_id"))
        cwd = data.get("cwd")
        folders = [cwd] if isinstance(cwd, str) and cwd else []
        doing = _collapse(data.get("prompt"))
    else:
        conv_id = data.get("conversationId")
        root_id = data.get("rootConversationId")
        is_subagent = isinstance(root_id, str) and bool(root_id) and root_id != conv_id
        chat_id = root_id if is_subagent else conv_id
        ws = data.get("workspacePaths")
        folders = [p for p in ws if isinstance(p, str) and p] if isinstance(ws, list) else []
        if not folders:
            cwd = data.get("cwd")
            folders = [cwd] if isinstance(cwd, str) and cwd else []
        doing = _collapse(data.get("lastUserInput"))
    if not isinstance(chat_id, str) or not chat_id:
        return None, False, [], ""
    return chat_id, is_subagent, folders, doing


def _record_chat(chat_path, chat_name, app, chat_id, folders, doing, new_turn):
    old = _read_json(chat_path)
    now = time.time()
    old_since = old.get("since")
    has_since = isinstance(old_since, (int, float)) and not isinstance(old_since, bool)
    since = now if (new_turn or not has_since) else old_since
    if not doing:
        old_doing = old.get("doing")
        doing = old_doing if isinstance(old_doing, str) else ""
    _write_json(chat_path, {
        "chat": chat_name,
        "app": app,
        "id": chat_id,
        "folders": folders,
        "doing": doing,
        "since": since,
        "seen": now,
    })


def _remove_chat(chat_path):
    try:
        _patiently(lambda: os.remove(chat_path))
    except OSError:
        pass


def _touch_chat(chat_path):
    """A subagent is a sign of life of its main chat, and nothing more. It never brings a finished chat back."""
    try:
        os.utime(chat_path)
    except OSError:
        pass


def _sweep(home):
    limit = time.time() - _KEEP
    for name in ("chats", "questions"):
        try:
            with os.scandir(os.path.join(home, name)) as entries:
                old = [e.path for e in entries if e.stat().st_mtime < limit]
        except OSError:
            continue
        for path in old:
            try:
                os.remove(path)
            except OSError:
                pass


def _take_question(home, chat_name):
    qdir = os.path.join(home, "questions")
    try:
        names = sorted(os.listdir(qdir))
    except OSError:
        return None
    now = time.time()
    for fname in names:
        if not fname.endswith(".json") or fname.endswith(".answer.json"):
            continue
        q = _read_json(os.path.join(qdir, fname))
        if q.get("chat") != chat_name:
            continue
        expires = q.get("expires")
        if isinstance(expires, bool) or not isinstance(expires, (int, float)) or now >= expires:
            continue
        text = q.get("text")
        if not isinstance(text, str) or not text:
            continue
        marker = os.path.join(qdir, fname[:-5] + ".delivered")
        try:
            fd = os.open(marker, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except OSError:
            continue
        try:
            os.close(fd)
        except OSError:
            pass
        return text
    return None


def _run(argv):
    if os.environ.get("VOLLEY_WORKER"):
        return {}
    if len(argv) != 3:
        return {}
    app, event = argv[1], argv[2]
    if app not in ("claude", "antigravity"):
        return {}
    raw = sys.stdin.buffer.read()
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict):
        return {}
    chat_id, is_subagent, folders, doing = _extract(app, data)
    if not chat_id:
        return {}
    home = _home()
    name = _chat_name(app, chat_id)
    chat_path = os.path.join(home, "chats", name + ".json")

    if event in ("Stop", "SessionEnd"):
        if is_subagent or (app == "antigravity" and event == "Stop" and data.get("fullyIdle") is False):
            return {}
        _remove_chat(chat_path)
        return {}

    if is_subagent:
        _touch_chat(chat_path)
        return {}

    number = data.get("invocationNum")  # Antigravity counts the steps of one turn from 0
    new_turn = event == "UserPromptSubmit" or (event == "PreInvocation" and number == 0 and number is not False)
    if new_turn:
        _sweep(home)
    if folders:
        _record_chat(chat_path, name, app, chat_id, folders, doing, new_turn)

    if event not in ("PreInvocation", "PostToolUse", "PostToolUseFailure"):
        return {}

    text = _take_question(home, name)
    if text is None:
        return {}
    if app == "claude":
        return {"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}}
    return {"injectSteps": [{"systemMessage": {"systemMessage": text}}]}


def _emit(obj):
    try:
        sys.stdout.buffer.write((json.dumps(obj) + "\n").encode("ascii"))
        sys.stdout.buffer.flush()
    except Exception:
        pass


if __name__ == "__main__":
    try:
        out = _run(sys.argv)
    except Exception:
        out = {}
    _emit(out if isinstance(out, dict) else {})
