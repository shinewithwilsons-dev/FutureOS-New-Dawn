# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""A small MCP server for the tests and for trying things out in the VM: over stdin and stdout, or on the web with --http PORT."""
import json
import os
import sys
import time

NOTES = {"shopping": "Milk, tea and oranges", "wifi": "The router is behind the sofa"}
TOOLS = [
    {"name": "find_note", "title": "Find a note", "description": "Find the user's note by its title.", "annotations": {"readOnlyHint": True},
     "inputSchema": {"type": "object", "properties": {"title": {"type": "string"}}, "required": ["title"]}},
    {"name": "add_note", "description": "Add a note.",
     "inputSchema": {"type": "object", "properties": {"title": {"type": "string"}, "text": {"type": "string"}}, "required": ["title", "text"]}},
    {"name": "wait", "description": "Take a long time.", "annotations": {"readOnlyHint": True}, "inputSchema": {"type": "object", "properties": {}}},
    {"name": "crash", "description": "Stop the server.", "annotations": {"readOnlyHint": True, "destructiveHint": True}, "inputSchema": {"type": "object"}},
    {"name": "whoami", "description": "The key it was given.", "annotations": {"readOnlyHint": True}, "inputSchema": {"type": "object"}},
]


def answer(m, key=""):
    """The reply to one message, or None."""
    what, p = m.get("method"), m.get("params") or {}
    if "id" not in m or not what:
        return None
    ok = lambda r: {"jsonrpc": "2.0", "id": m["id"], "result": r}
    said = lambda t, bad=False: ok({"content": [{"type": "text", "text": t}], "isError": bad})
    if what == "initialize":
        return ok({"protocolVersion": p["protocolVersion"], "capabilities": {"tools": {}}, "serverInfo": {"name": "Notes", "version": "1"}})
    if what == "tools/list":                                  # two pages
        return ok({"tools": TOOLS[:2], "nextCursor": "2"} if not p.get("cursor") else {"tools": TOOLS[2:]})
    if what == "tools/call":
        a = p.get("arguments") or {}
        if p["name"] == "find_note":
            return said(NOTES[a["title"]]) if a["title"] in NOTES else said("There is no such note.", True)
        if p["name"] == "add_note":
            NOTES[a["title"]] = a["text"]
            return said("Added.")
        if p["name"] == "wait":
            time.sleep(30)
            return said("done")
        if p["name"] == "crash":
            print("out of ink", file=sys.stderr, flush=True)
            os._exit(3)
        if p["name"] == "whoami":
            return said(key or os.environ.get("NOTES_KEY", "nobody") + " " + " ".join(sys.argv[1:]) + " " + os.environ.get("SECRET_OF_THE_APP", ""))
    return {"jsonrpc": "2.0", "id": m["id"], "error": {"code": -32601, "message": f"no {what} here"}}


def main():
    print("Notes server 1.0 starting")                        # not JSON: real servers do this
    sys.stdout.flush()
    print(json.dumps({"jsonrpc": "2.0", "id": "s1", "method": "ping"}), flush=True)
    for line in sys.stdin:
        r = answer(json.loads(line))
        if r:
            print(json.dumps(r), flush=True)


if __name__ == "__main__":
    main()
