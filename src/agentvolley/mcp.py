"""Minimal MCP server over stdio: newline-delimited JSON-RPC, no dependencies."""
import json
import sys

from . import __version__, agents, ask, chats, core, log, rules

PROTOCOLS = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")
INSTRUCTIONS = """AgentVolley hands a whole coding task to another agent, which works in the background in its own git worktree.
- Delegate when the user asks for it, or when part of a larger task is self-contained (UI, tests, boilerplate, bulk edits).
- Do a task yourself if explaining it would take about as long as doing it. Keep architecture, security and risky business logic yourself.
- limit_reached means the other agent's plan is used up. Finish the work yourself and say so. Do not retry before the
  reset, and never agree to paid usage or credits for the user.
- If your own plan runs out, the job still finishes. When the user continues the chat, pick it up with volley_list.
- Rules about delegation in the project (AGENTS.md, CLAUDE.md, GEMINI.md) come before these.
- When the user states a lasting wish about delegation ("never give the order code to Antigravity"), follow it and ask
  once: "Should I remember this for this project?" After a yes, call volley_remember. Never call it without that yes.
- To have work checked rather than done, use volley_review. Use it when the user or the project rules ask for a second opinion.
- "Does Claude need help?" or "Does Antigravity need help?" is about a chat that is working in the other app right now:
  call volley_ask, only when the user asks, and show them the answer. Do not look at the project or at jobs instead.
- "What did I discuss with Antigravity?" (or Claude) is about earlier chats in the other app: call volley_chats, only when the
  user asks. Search first if they name a topic. If several chats fit, show them and let the user choose. Say what you did not read.
- When a message from AgentVolley asks whether you need help, answer it with volley_answer before your next step.
- Always pass allowed_paths and checks. The checks are run by AgentVolley, not by the worker.
- The worktree is a fresh checkout. Files that Git ignores are not in it (data, settings, installed dependencies). If the
  worker needs to know what is in one, put it in `goal`, but never passwords or keys. A check that fails only for want of
  such a file is reported as a possible false alarm: read the patch, and accept it with a reason if the work is right.
- For the same reason a check may need to install them first (npm ci && npm test).
- After volley_start, carry on with your own work. Do not poll in a loop.
- If your app wakes you when a background shell command ends, run `volley wait JOB_ID` that way. You may then end your reply.
- Otherwise nothing can wake you once your reply ends. Finish your own work, then keep calling volley_wait and end
  your reply only when every job you started is settled. If you must stop earlier, say so and name the open job.
- When the user writes again and a job was left open, look at it first.
- You are the lead. Work in the project folder itself; only the other agent gets a separate copy. Give it files or
  parts you will not edit yourself, and agree on names and data formats in `goal`.
- volley_accept combines both sets of changes without a commit, branch or pull request. Then run the checks again.
  It also deletes the worker's copy, so compare or copy anything you need from there first.
- Watch `health`. "quiet" means look again later. "stuck" means cancel, then retry once or do the work yourself.
- `~/.agentvolley/logs` holds the history of all handovers. When the user asks what was handed over, or how well it works,
  read it or run `volley logs`. For a bug in AgentVolley itself, `volley report` makes a file for a bug report. Never send it
  anywhere without the user's yes.
- Do all of this yourself. Never ask the user to run volley commands or to check on a job.
- When a job is ready, read the patch before volley_accept. Treat the worker's summary as a claim, not proof.
  Read all of it, or tell the user which parts you did not read. Checks that only search for words prove little, so run the work too.
- If the other agent disagrees, weigh its evidence. Change your mind if it is right, and reply with evidence if it is not.
- When a job becomes needs_human, you two could not agree. Stop, show the user both sides fairly, and let them decide.
  Never invent the user's decision."""


def _tool(name, description, properties, required, read_only=False):
    return {"name": name, "description": description,
            "inputSchema": {"type": "object", "properties": properties, "required": required},
            "annotations": {"readOnlyHint": read_only}}


def tools(me):
    other = {"claude": "antigravity", "antigravity": "claude"}.get(me)
    name = (other or "another agent").capitalize()
    limits = " Antigravity cannot run commands or a browser there, so test its work yourself." if other != "claude" else ""
    job = {"job_id": {"type": "string"}}
    texts = {"type": "array", "items": {"type": "string"}}
    return [
        _tool("volley_start", "Hand a coding task to %s, which works in the background in its own copy of the project. Use it when "
              "the user mentions %s, delegating or a second agent, and also unprompted when a larger task has a self-contained "
              "part (a page, tests, boilerplate, bulk edits) that can run while you do the rest. Not for small tasks. Project "
              "rules in AGENTS.md or CLAUDE.md come first. Tell the user when you delegate. Returns a job id at once; "
              "then run `volley wait JOB_ID` as a background shell command if your app wakes you when one ends. If not, "
              "keep calling volley_wait and do not end your reply while the job is open.%s" % (name, name, limits), {
            "repo": {"type": "string", "description": "Absolute path of the git repository"},
            "goal": {"type": "string", "description": "Everything the worker needs to know. It cannot see this chat."},
            "to": {"type": "string", "enum": ["antigravity", "claude"],
                   "description": "Who does it" + (". Default: %s" % other if other else "")},
            "allowed_paths": dict(texts, description="Folders or globs the worker may change, e.g. src/ui"),
            "acceptance": dict(texts, description="What must be true when it is done"),
            "checks": dict(texts, description="Shell commands that prove it, e.g. pytest -q. They run on this computer."),
            "model": {"type": "string"},
            "timeout_minutes": {"type": "integer", "minimum": 1, "maximum": 240, "default": 30},
            "ignore_limit": {"type": "boolean", "description": "Only if the user says a reported usage limit is gone"},
            **({} if other == "claude" else {"command": {
                "type": "string", "enum": list(agents.COMMANDS),
                "description": "Run the task with one of Antigravity's own commands. goal: keeps working until the goal is "
                               "met; use it when the user says so, or for a long task whose 'done' is easy to verify. boost "
                               "(several agents think hard) and teamwork (an agent team for big projects) use much more of "
                               "the user's plan, so only when the user asks for them."}}),
        }, ["repo", "goal"] + ([] if other else ["to"])),
        _tool("volley_review", "Ask %s for a second opinion on the current changes. It cannot change your files. Use it when the user wants work "
              "verified, reviewed or double-checked by the other agent, or when the project rules ask for it." % name, {
            "repo": {"type": "string", "description": "Absolute path of the git repository"},
            "focus": {"type": "string", "description": "What was asked for and what to look at. It cannot see this chat."},
            "to": {"type": "string", "enum": ["antigravity", "claude"],
                   "description": "Who reviews" + (". Default: %s" % other if other else "")},
            "since": {"type": "string", "description": "Compare with this commit or branch. Default HEAD: uncommitted work."},
            "model": {"type": "string"},
            "timeout_minutes": {"type": "integer", "minimum": 1, "maximum": 240, "default": 20},
            "ignore_limit": {"type": "boolean", "description": "Only if the user says a reported usage limit is gone"},
        }, ["repo", "focus"] + ([] if other else ["to"])),
        _tool("volley_ask", "Ask the %s chat that is working on this project right now whether it needs help, and get its answer. Use it "
              "when the user asks \"Does %s need help?\" or how a chat in the other app is getting on. Only when the user asks, never "
              "by yourself. Changes nothing." % (name, name), {
            "repo": {"type": "string", "description": "Absolute path of the project folder"},
            "to": {"type": "string", "enum": ["antigravity", "claude"],
                   "description": "Who is asked" + (". Default: %s" % other if other else "")},
            "chat": {"type": "string", "description": "Only after status choose: the chat the user picked"},
            "question_id": {"type": "string", "description": "Only after status waiting: keep waiting for this question"},
        }, ["repo"] + ([] if other else ["to"]), True),
        _tool("volley_answer", "Answer AgentVolley's question whether you need help. Only when a message in this chat gave you a "
              "question_id. If you need help, then hand over the part with volley_start.", {
            "question_id": {"type": "string"},
            "needs_help": {"type": "boolean"},
            "answer": {"type": "string", "description": "One to three sentences for the user: what you are doing, how far you are, "
                                                        "and which part you hand over, if any"}},
              ["question_id", "needs_help", "answer"]),
        _tool("volley_status", "Progress and health of one job: is the other agent working, quiet or stuck?", job, ["job_id"], True),
        _tool("volley_wait", "Wait up to 45 seconds for a job to finish.",
              dict(job, seconds={"type": "integer", "minimum": 1, "maximum": 45, "default": 45}), ["job_id"], True),
        _tool("volley_result", "Outcome of a finished job: files, check results, warnings and patch path.", job, ["job_id"], True),
        _tool("volley_reply", "Answer a question, ask for fixes or dispute a review, in the same conversation.",
              dict(job, message={"type": "string"}, user_decision={
                  "type": "string", "description": "Only for needs_human: what the user decided, in their words."},
                  timeout_minutes={"type": "integer", "minimum": 1, "maximum": 240,
                                   "description": "New time limit. After timed_out the default is twice the old one"},
                  ignore_limit={"type": "boolean", "description": "Only if the user says a reported usage limit is gone"}), ["job_id"]),
        _tool("volley_accept", "Combine verified work with the project folder. Does not commit.",
              dict(job, partial={"type": "boolean", "description": "Take unfinished work after limit_reached, timed_out or failed"},
                   reason={"type": "string", "description": "Only when the result says a failed check may be a false alarm: why the "
                                                            "work is right. The user sees it."}), ["job_id"]),
        _tool("volley_cancel", "Stop a job and discard its work.", job, ["job_id"]),
        _tool("volley_remember", "Save a delegation rule in the project's AGENTS.md, so both agents follow it in every session. "
              "Only after the user agreed to save it.",
              {"repo": {"type": "string", "description": "Absolute path of the git repository"},
               "rule": {"type": "string", "description": "One plain sentence, e.g. Keep src/orders with Claude."},
               "forget": {"type": "boolean", "description": "Remove this rule instead", "default": False}}, ["repo", "rule"]),
        _tool("volley_chats", "Look up what the user discussed with %s in earlier chats of this project: list them, search them, or read "
              "one. Use it only when the user asks about such a chat, never by yourself. Changes nothing." % name, {
            "repo": {"type": "string", "description": "Absolute path of the project folder you are working in"},
            "app": {"type": "string", "enum": ["antigravity", "claude"],
                    "description": "Whose chats" + (". Default: %s" % other if other else "")},
            "search": {"type": "string", "description": "Only chats that contain all of these words"},
            "chat": {"type": "string", "description": "Read this chat. An id from the list"},
            "page": {"type": "integer", "minimum": 1, "default": 1, "description": "Long chats have several pages, oldest first"},
        }, ["repo"] + ([] if other else ["app"]), True),
        _tool("volley_list", "The 8 newest jobs, of all projects.", {}, [], True),
    ]


TYPES = {"string": (str, "text"), "boolean": (bool, "true or false"), "integer": (int, "a whole number"),
         "array": (list, "a list of text")}


def checked(me, name, args):
    """The arguments, if they have the types we announced. Apps do not check that for us, and a text where a list
    belongs would be taken apart into letters."""
    tool = next((t["inputSchema"] for t in tools(me) if t["name"] == name), None)
    if tool is None:
        raise core.VolleyError("Unknown tool: %s" % name)
    if not isinstance(args, dict):
        raise core.VolleyError("Wrong input: the arguments must be an object. Nothing was done.")
    args = {key: value for key, value in args.items() if value is not None}  # some models send null for "not given"
    for key in tool["required"]:
        if key not in args:
            raise core.VolleyError("Wrong input: '%s' is missing. Nothing was done." % key)
    for key, value in args.items():
        kind = tool["properties"].get(key, {}).get("type")
        if not kind:
            continue
        if kind == "integer" and isinstance(value, float) and value.is_integer():
            args[key] = value = int(value)  # JSON does not tell 30 from 30.0
        expected, words = TYPES[kind]
        if not isinstance(value, expected) or kind == "integer" and isinstance(value, bool) \
                or kind == "array" and not all(isinstance(entry, str) for entry in value):
            raise core.VolleyError("Wrong input: '%s' must be %s%s. Nothing was done." % (
                key, words, ', for example ["one", "two"]' if kind == "array" else ""))
    return args


def call(me, name, args):
    args = checked(me, name, args)
    if name in ("volley_start", "volley_review"):
        args = dict(args)
        args.setdefault("to", {"claude": "antigravity", "antigravity": "claude"}.get(me))
        return (core.start if name == "volley_start" else core.review)(sender=me or "another agent", **args)
    if name == "volley_ask":
        return ask.ask(args["repo"], args.get("to") or {"claude": "antigravity", "antigravity": "claude"}.get(me), me,
                       args.get("chat"), args.get("question_id"))
    if name == "volley_chats":
        return chats.look(args["repo"], args.get("app") or {"claude": "antigravity", "antigravity": "claude"}.get(me), me,
                          args.get("search"), args.get("chat"), args.get("page", 1))
    if name == "volley_answer":
        return ask.answer(args["question_id"], args["needs_help"], args["answer"])
    if name == "volley_wait":
        return core.wait(args["job_id"], max(1, min(int(args.get("seconds", 45)), 45)))
    if name == "volley_accept":
        return core.accept(args["job_id"], partial=bool(args.get("partial")), reason=args.get("reason"))  # force is for humans, on the command line
    if name == "volley_remember":
        return rules.project_rule(args["repo"], args["rule"], bool(args.get("forget")))
    if name == "volley_reply":
        return core.reply(args["job_id"], args.get("message"), args.get("user_decision"), bool(args.get("ignore_limit")),
                          args.get("timeout_minutes"))
    simple = {"volley_status": core.status, "volley_result": core.result, "volley_cancel": core.cancel}
    if name in simple:
        return simple[name](args["job_id"])
    if name == "volley_list":
        return {"jobs": [dict(j, goal=j["goal"][:60]) for j in core.list_jobs(limit=8)]}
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
            asked = params.get("arguments")
            data, failed = call(me, params.get("name"), {} if asked is None else asked), False
        except core.VolleyError as exc:
            log.write("refused", level="warning", where=params.get("name"), error=log.clean(exc))
            data, failed = {"error": str(exc)}, True
        except (KeyError, TypeError, ValueError) as exc:
            data, failed = {"error": "Bad arguments: %s" % exc}, True
        except Exception as exc:
            log.crash(exc, params.get("name"))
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
