"""Minimal MCP server over stdio: newline-delimited JSON-RPC, no dependencies."""
import json
import sys

from . import __version__, core

PROTOCOLS = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")
INSTRUCTIONS = """AgentVolley hands a whole coding task to another agent, which works in the background in its own git worktree.
- Delegate self-contained work (UI, tests, boilerplate, bulk edits). Keep architecture and risky logic yourself.
- Always pass allowed_paths and checks. The checks are run by AgentVolley, not by the worker.
- The worktree is a fresh checkout without installed dependencies, so a check may need to install them first (npm ci && npm test).
- After volley_start, carry on with your own work. Do not poll in a loop.
- If you can run shell commands in the background, run `volley wait JOB_ID` there; it exits when the job ends.
- Otherwise finish your own work first, then call volley_wait until the job ends.
- Do all of this yourself. Never ask the user to run volley commands or to check on a job.
- When a job is ready, read the patch before volley_accept. Treat the worker's summary as a claim, not proof.
- After two failed fix rounds, stop and ask the user."""


def _tool(name, description, properties, required, read_only=False):
    return {"name": name, "description": description,
            "inputSchema": {"type": "object", "properties": properties, "required": required},
            "annotations": {"readOnlyHint": read_only}}


def tools(me):
    other = {"claude": "antigravity", "antigravity": "claude"}.get(me)
    job = {"job_id": {"type": "string"}}
    texts = {"type": "array", "items": {"type": "string"}}
    return [
        _tool("volley_start", "Give a coding task to another agent. Returns a job id at once.", {
            "repo": {"type": "string", "description": "Absolute path of the git repository"},
            "goal": {"type": "string", "description": "Everything the worker needs to know. It cannot see this chat."},
            "to": {"type": "string", "enum": ["antigravity", "claude"],
                   "description": "Who does it" + (". Default: %s" % other if other else "")},
            "allowed_paths": dict(texts, description="Folders or globs the worker may change, e.g. src/ui"),
            "acceptance": dict(texts, description="What must be true when it is done"),
            "checks": dict(texts, description="Shell commands that prove it, e.g. pytest -q. They run on this computer."),
            "model": {"type": "string"},
            "timeout_minutes": {"type": "integer", "minimum": 1, "maximum": 240, "default": 30},
        }, ["repo", "goal"] + ([] if other else ["to"])),
        _tool("volley_status", "Short progress report for one job.", job, ["job_id"], True),
        _tool("volley_wait", "Wait up to 45 seconds for a job to finish.",
              dict(job, seconds={"type": "integer", "minimum": 1, "maximum": 45, "default": 45}), ["job_id"], True),
        _tool("volley_result", "Outcome of a finished job: files, check results, warnings and patch path.", job, ["job_id"], True),
        _tool("volley_reply", "Answer the worker's question or ask for fixes, in the same conversation.",
              dict(job, message={"type": "string"}), ["job_id", "message"]),
        _tool("volley_accept", "Stage a verified patch in the user's checkout. Does not commit.", job, ["job_id"]),
        _tool("volley_cancel", "Stop a job and discard its work.", job, ["job_id"]),
        _tool("volley_list", "Recent jobs.", {}, [], True),
    ]


def call(me, name, args):
    if name == "volley_start":
        args = dict(args)
        args.setdefault("to", {"claude": "antigravity", "antigravity": "claude"}.get(me))
        return core.start(sender=me or "another agent", **args)
    if name == "volley_wait":
        return core.wait(args["job_id"], max(1, min(int(args.get("seconds", 45)), 45)))
    if name == "volley_accept":
        return core.accept(args["job_id"])  # force is for humans, on the command line
    if name == "volley_reply":
        return core.reply(args["job_id"], args["message"])
    simple = {"volley_status": core.status, "volley_result": core.result, "volley_cancel": core.cancel}
    if name in simple:
        return simple[name](args["job_id"])
    if name == "volley_list":
        return {"jobs": core.list_jobs()}
    raise core.VolleyError("Unknown tool: %s" % name)


def handle(me, request):
    method, params = request.get("method"), request.get("params") or {}
    if method == "initialize":
        asked = params.get("protocolVersion")
        return {"protocolVersion": asked if asked in PROTOCOLS else PROTOCOLS[-1], "capabilities": {"tools": {}},
                "serverInfo": {"name": "agentvolley", "version": __version__}, "instructions": INSTRUCTIONS}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": tools(me)}
    if method == "tools/call":
        try:
            data, failed = call(me, params.get("name"), params.get("arguments") or {}), False
        except core.VolleyError as exc:
            data, failed = {"error": str(exc)}, True
        except (KeyError, TypeError, ValueError) as exc:
            data, failed = {"error": "Bad arguments: %s" % exc}, True
        except Exception as exc:
            data, failed = {"error": "%s: %s" % (type(exc).__name__, exc)}, True
        return {"content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}], "isError": failed}
    return None


def serve(me=None):
    out = sys.stdout.buffer
    for line in sys.stdin.buffer:
        if not line.strip():
            continue
        try:
            request = json.loads(line.decode("utf-8"))
        except ValueError:
            reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
        else:
            if not isinstance(request, dict) or "id" not in request:
                continue  # notification
            reply = {"jsonrpc": "2.0", "id": request["id"]}
            result = handle(me, request)
            if result is None:
                reply["error"] = {"code": -32601, "message": "Method not found"}
            else:
                reply["result"] = result
        out.write(json.dumps(reply).encode("utf-8") + b"\n")
        out.flush()
