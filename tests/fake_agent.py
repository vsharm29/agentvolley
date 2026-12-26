"""Stands in for agy or claude. Behaviour is chosen by words in the task."""
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

kind, args = sys.argv[1], sys.argv[2:]
if args == ["auth", "status"]:
    print(json.dumps({"loggedIn": "FAKE_SIGNED_OUT" not in os.environ}))
    sys.exit(0)
if args == ["agents", "--json"]:
    print(os.environ.get("FAKE_CHATS", "[]"))
    sys.exit(0)
chat = args == ["acp"]
prompt_id = None


def send(message):
    print(json.dumps(dict(message, jsonrpc="2.0")), flush=True)


def note(update):
    send({"method": "session/update", "params": {"sessionId": "a-1", "update": update}})


if chat:  # follow the Agent Client Protocol up to the prompt
    resumed = False
    while prompt_id is None:
        ask = json.loads(sys.stdin.readline() or sys.exit(0))
        reply = {}
        if ask["method"] == "initialize":
            reply = {"protocolVersion": 1, "agentCapabilities": {"loadSession": True, "sessionCapabilities": {"resume": {}}}}
        elif ask["method"] == "session/new" and "FAKE_SIGNED_OUT" in os.environ:
            send({"id": ask["id"], "error": {"code": -32000, "message": "Authentication required"}})
            continue
        elif ask["method"] == "session/new":
            assert ask["params"]["mcpServers"] == []
            reply = {"sessionId": "a-1", "modes": {"currentModeId": "default", "availableModes": [
                {"id": "default", "name": "Default"}, {"id": "accept-edits", "name": "Accept edits"}]}}
        elif ask["method"] == "session/resume":
            assert ask["params"]["sessionId"] == "a-1"
            resumed = True
            note({"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "OLD HISTORY"}})
        elif ask["method"] == "session/prompt":
            prompt_id = ask["id"]
            asked = ask["params"]["prompt"][0]["text"]
            note({"sessionUpdate": "available_commands_update", "availableCommands": [{"name": "goal"}]})
            if "only OK" in ask["params"]["prompt"][0]["text"]:
                note({"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "OK"}})
                send({"id": prompt_id, "result": {"stopReason": "end_turn"}})
                sys.exit(0)
            break
        send({"id": ask["id"], "result": reply})


def permission(kind_, title, path=None):
    send({"id": "p-1", "method": "session/request_permission", "params": {"sessionId": "a-1", "toolCall": {
        "toolCallId": "t", "kind": kind_, "title": title, "locations": [{"path": path}] if path else []},
        "options": [{"optionId": "yes", "kind": "allow_once"}, {"optionId": "no", "kind": "reject_once"}]}})
    return json.loads(sys.stdin.readline())["result"]["outcome"].get("optionId") == "yes"


task = Path(".volley/task.md").read_text(encoding="utf-8")
if not chat:
    resumed = "--conversation" in args or "--resume" in args


def emit(event):
    print(json.dumps(event), flush=True)


def tool(name, path, error=None):
    if chat:
        note({"sessionUpdate": "tool_call", "toolCallId": path, "title": name, "kind": "edit", "locations": [{"path": path}]})
    elif kind == "claude":
        emit({"type": "assistant", "session_id": "s-1", "message": {"content": [
            {"type": "tool_use", "name": name, "input": {"file_path": path}}]}})
    else:
        info = {"name": name, "parameters": {"Path": path}}
        if error:
            info["error"] = {"message": error}
        emit({"event": "step_update", "step_update": {"conversation_id": "c-1", "step_type": "tool",
              "state": "ERROR" if error else "ACTIVE", "tool_info": info}})


def done(ok=True):
    if chat:
        note({"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "done"}})
        send({"id": prompt_id, "result": {"stopReason": "end_turn"}} if ok else
             {"id": prompt_id, "error": {"code": -32000, "message": "quota"}})
        sys.stdin.read()  # like the real one, wait until the client hangs up
    elif kind == "claude":
        emit({"type": "result", "subtype": "success", "is_error": not ok, "result": "done", "session_id": "s-1"})
    else:
        denied = [{"action": "command", "display_name": "Bash"}] if "DENIED" in task else []
        emit({"event": "result", "result": {"status": "SUCCESS" if ok else "ERROR", "conversation_id": "c-1",
              "response": "" if denied else "done", "error": None if ok else "quota", "denied_actions": denied}})


if not chat:
    emit({"event": "init", "conversation_id": "c-1", "init": {}} if kind == "agy" else {"type": "system", "subtype": "init", "session_id": "s-1"})
if "SLEEP" in task:
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    Path("child.pid").write_text(str(child.pid))
    tool("Write", "slow.txt")
    time.sleep(120)
if "FAKE_SIGNED_OUT" in os.environ:
    emit({"type": "result", "subtype": "success", "is_error": True, "result": "Not logged in \u00b7 Please run /login"})
    sys.exit(1)
if "LIMIT" in task and not resumed:
    Path("app").mkdir(exist_ok=True)
    Path("app/page.txt").write_text("half")
    text = "\u26a0 Individual quota reached. Please upgrade your subscription to increase your limits. Resets in 3h32m38s."
    if kind == "claude":
        emit({"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "resetsAt": int(time.time()) + 7200}})
        emit({"type": "result", "subtype": "success", "is_error": True, "session_id": "s-1",
              "result": "You've hit your limit \u00b7 resets 3pm (Asia/Calcutta)"})
        sys.exit(1)
    note({"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "Working on it.\n\n" + text}})
    send({"id": prompt_id, "result": {"stopReason": "end_turn"}})  # yes, agy really calls this a normal end
    sys.exit(0)
if "CRASH" in task:
    done(ok=False)
    print("quota exceeded", file=sys.stderr)
    sys.exit(1)
if "ASK" in task and not resumed:
    Path(".volley/question.md").write_text("Which colour?")
    done()
    sys.exit(0)
if task.startswith("# Review"):
    diff = Path(".volley/changes.diff").read_text(encoding="utf-8")
    if "MEDDLE" in task:
        Path("extra.txt").write_text("x")
    if "NOVERDICT" not in task:
        good = "+good" in diff
        Path(".volley/result.md").write_text("VERDICT: %s\n%s" % ("approve" if good else "changes", "fine" if good else "bad line"))
    done()
    sys.exit(0)
if "NOTHING" in task or "DENIED" in task:
    done()
    sys.exit(0)
if "HASTY" in task and chat:  # like the real agy: a refused command ends the turn, twice here
    for number in range(2):
        assert not permission("execute", "Get-ChildItem")
        send({"id": prompt_id, "result": {"stopReason": "end_turn"}})
        ask = json.loads(sys.stdin.readline())
        assert ask["method"] == "session/prompt" and "Continue the task" in ask["params"]["prompt"][0]["text"], ask
        prompt_id = ask["id"]
if "RULES" in task:
    outside = str(Path.cwd().parent / "other.txt")
    answers = [permission("edit", "Edit", str(Path.cwd() / "app" / "x")), permission("execute", "npm test"),
               permission("edit", "Edit outside", outside), permission("edit", "Edit git", str(Path.cwd() / ".git"))]
    assert answers == [True, False, False, False], answers
if "BLOCKED" in task and not chat:
    tool("run_command", "npm test", "permission denied by policy")
    print("notice: run_command was denied", file=sys.stderr)
if "SHARED" in task:
    shared = Path("both.txt").read_text()
    assert "not committed" in shared
    Path("both.txt").write_text(shared.replace("line 19\n", "worker was here\n"))
    Path("old.txt").unlink()
Path("app").mkdir(exist_ok=True)
if "COMMAND" in task:
    Path("app/command.txt").write_text(asked)
tool("Write", "app/page.txt")
if "DISPUTE" in task and resumed:
    Path(".volley/dispute.md").write_text("The spec says otherwise")
good = resumed or "BROKEN" not in task
Path("app/page.txt").write_text("good नमस्ते\n" if good else "bad\n", encoding="utf-8")
for name, target in re.findall(r"LINK (\S+) to (\S+)", task):
    os.symlink(target, name)
if "NULLPATH" in task:
    assert not permission("edit", "Edit null", "app/\0x")
if "MOVES" in task:
    Path(".volley/moves.txt").write_text("- `old.txt`\nmy pic.bin -> art/my pic.bin\n../outside.txt\n.git\ngone.txt\nart/x -> ../y\n")
if "STRAY" in task:
    Path("secret.txt").write_text("x")
Path(".volley/result.md").write_text("Wrote the page. resumed=%s" % resumed)
done()
