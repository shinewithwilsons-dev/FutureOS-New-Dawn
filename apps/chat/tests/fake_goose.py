# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Stands in for `goose acp`. What the question says decides what it does."""
import json
import os
import subprocess
import sys

n = 100
log = open(os.environ["FAKE_LOG"], "a")
stop_after = None


def out(d):
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", **d}) + "\n")
    sys.stdout.flush()


def update(**u):
    out({"method": "session/update", "params": {"sessionId": "s", "update": u}})


def tool(name, args, do):
    global n
    n += 1
    ident = f"c{n}"
    update(sessionUpdate="tool_call", toolCallId=ident, title=f"{name} · x", rawInput=args,
           _meta={"goose": {"toolCall": {"toolName": name}}})
    out({"id": n, "method": "session/request_permission", "params": {"sessionId": "s", "toolCall": {
        "toolCallId": ident, "title": name, "rawInput": args}, "options": [
        {"optionId": k, "kind": k, "name": k} for k in ("allow_always", "allow_once", "reject_once", "reject_always")]}})
    r = json.loads(sys.stdin.readline())["result"]["outcome"]
    log.write(f"answer {r.get('optionId')}\n")
    log.flush()
    if r.get("optionId") == "allow_once":
        do()
        update(sessionUpdate="tool_call_update", toolCallId=ident, status="completed",
               content=[{"type": "content", "content": {"type": "text", "text": "did it"}}])
    else:
        update(sessionUpdate="tool_call_update", toolCallId=ident, status="failed", content=[])


for line in sys.stdin:
    m = json.loads(line)
    if m.get("method") == "initialize":
        log.write(f"start mode={os.environ.get('GOOSE_MODE')} limit={os.environ.get('GOOSE_CONTEXT_LIMIT')}\n")
        out({"id": m["id"], "result": {"protocolVersion": 1}})
    elif m.get("method") == "session/new":
        out({"id": m["id"], "result": {"sessionId": "s", "modes": {"currentModeId": "approve"}}})
    elif m.get("method") == "session/prompt":
        q = m["params"]["prompt"][0]["text"]
        log.write("prompt " + json.dumps(q) + "\n")
        log.flush()
        ask = q.rsplit("The user now says:", 1)[-1]
        reason = "end_turn"
        if "WRITE" in ask:
            path = ask.split("WRITE ")[1].split()[0]
            tool("write", {"path": path, "content": "new"}, lambda: open(path, "w").write("new"))
        if "RUN" in ask:
            cmd = ask.split("RUN ")[1].split(" /")[0]
            tool("shell", {"command": cmd}, lambda: subprocess.run(cmd, shell=True))
        if "LOOK" in ask:
            tool("tree", {"path": "."}, lambda: None)
        if "DIE" in ask:
            sys.exit(1)
        if "WAIT" in ask:
            update(sessionUpdate="agent_message_chunk", content={"type": "text", "text": "part"})
            while json.loads(sys.stdin.readline()).get("method") != "session/cancel":
                pass
            reason = "cancelled"
        else:
            update(sessionUpdate="agent_thought_chunk", content={"type": "text", "text": "hmm"})
            for w in ("Hello ", "there"):
                update(sessionUpdate="agent_message_chunk", content={"type": "text", "text": w})
        out({"id": m["id"], "result": {"stopReason": reason, "usage": {"inputTokens": 50, "outputTokens": 2}}})
