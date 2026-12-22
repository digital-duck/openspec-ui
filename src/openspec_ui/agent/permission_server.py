"""The permission prompt tool for `claude -p`: a minimal stdio MCP server.

Claude Code calls its one tool, `ask`, for anything it may not run without an answer. The request is passed to the runner
over a private Unix socket and the runner's answer returned. Standard library only: it is run by path with `python -I`.
Any failure to get an answer is a denial.
"""

from __future__ import annotations

import json
import socket
import sys
import threading

TOOL = {"name": "ask", "description": "Ask the Console user for permission or for an answer.",
        "inputSchema": {"type": "object", "properties": {"tool_name": {"type": "string"}, "input": {"type": "object"},
                                                         "tool_use_id": {"type": "string"}}, "required": ["tool_name", "input"]}}
_out = threading.Lock()


def send(msg_id, result) -> None:
    with _out:
        sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": msg_id, "result": result}) + "\n")
        sys.stdout.flush()


def answer(path: str, arguments: dict) -> dict:
    try:
        with socket.socket(socket.AF_UNIX) as sock:
            sock.connect(path)
            sock.sendall(json.dumps(arguments).encode() + b"\n")
            with sock.makefile("rb") as reply:
                return json.loads(reply.readline())
    except (OSError, ValueError) as e:
        return {"behavior": "deny", "message": f"the Console could not be asked: {e}"}


def call(path: str, msg_id, arguments: dict) -> None:
    send(msg_id, {"content": [{"type": "text", "text": json.dumps(answer(path, arguments))}]})


def main(path: str) -> None:
    for line in sys.stdin:
        msg = json.loads(line)
        msg_id, method = msg.get("id"), msg.get("method")
        if method == "initialize":
            send(msg_id, {"protocolVersion": msg["params"]["protocolVersion"], "capabilities": {"tools": {}},
                          "serverInfo": {"name": "openspec_ui", "version": "1"}})
        elif method == "tools/list":
            send(msg_id, {"tools": [TOOL]})
        elif method == "tools/call":
            # in a thread: a second request must not wait behind an unanswered one
            threading.Thread(target=call, args=(path, msg_id, msg["params"]["arguments"]), daemon=True).start()
        elif msg_id is not None:
            send(msg_id, {})


if __name__ == "__main__":
    main(sys.argv[1])
