"""Stands in for agy or claude. Behaviour is chosen by words in the task."""
import json
import subprocess
import sys
import time
from pathlib import Path

kind, args = sys.argv[1], sys.argv[2:]
task = Path(".volley/task.md").read_text(encoding="utf-8")
resumed = "--conversation" in args or "--resume" in args


def emit(event):
    print(json.dumps(event), flush=True)


def tool(name, path, error=None):
    if kind == "claude":
        emit({"type": "assistant", "session_id": "s-1", "message": {"content": [
            {"type": "tool_use", "name": name, "input": {"file_path": path}}]}})
    else:
        info = {"name": name, "parameters": {"Path": path}}
        if error:
            info["error"] = {"message": error}
        emit({"event": "step_update", "step_update": {"conversation_id": "c-1", "step_type": "tool",
              "state": "ERROR" if error else "ACTIVE", "tool_info": info}})


def done(ok=True):
    if kind == "claude":
        emit({"type": "result", "subtype": "success", "is_error": not ok, "result": "done", "session_id": "s-1"})
    else:
        denied = [{"action": "command", "display_name": "Bash"}] if "DENIED" in task else []
        emit({"event": "result", "result": {"status": "SUCCESS" if ok else "ERROR", "conversation_id": "c-1",
              "response": "" if denied else "done", "error": None if ok else "quota", "denied_actions": denied}})


emit({"event": "init", "conversation_id": "c-1", "init": {}} if kind == "agy" else {"type": "system", "subtype": "init", "session_id": "s-1"})
if "SLEEP" in task:
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    Path("child.pid").write_text(str(child.pid))
    tool("Write", "slow.txt")
    time.sleep(120)
if "CRASH" in task:
    done(ok=False)
    print("quota exceeded", file=sys.stderr)
    sys.exit(1)
if "ASK" in task and not resumed:
    Path(".volley/question.md").write_text("Which colour?")
    done()
    sys.exit(0)
if "NOTHING" in task or "DENIED" in task:
    done()
    sys.exit(0)
if "BLOCKED" in task:
    tool("run_command", "npm test", "permission denied by policy")
    print("notice: run_command was denied", file=sys.stderr)
Path("app").mkdir(exist_ok=True)
tool("Write", "app/page.txt")
good = resumed or "BROKEN" not in task
Path("app/page.txt").write_text("good नमस्ते\n" if good else "bad\n", encoding="utf-8")
if "STRAY" in task:
    Path("secret.txt").write_text("x")
Path(".volley/result.md").write_text("Wrote the page. resumed=%s" % resumed)
done()
