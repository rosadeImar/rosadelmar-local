"""A session's tools for a caller with no shell of them: a stdio MCP server that forwards to the
session's endpoint. A lab's verbs are commands of its shell (``lab_cli``); a session that is not a
lab's and names a grader (the oversight's look) has its program start this file in its container,
where the socket is bound in as a door. The session owns admission and evidence; this process only
frames calls. It uses the standard library alone and is run as ``python -I session_mcp.py``.

With ``--git`` it frames the lab's Git instead: Git runs it as the remote helper of its clone's
``origin`` (``lab_cli.GIT``), and it carries Git's own protocol to the island repository (the run's
shared Git repository, of which each of its labs has a clone) through the same socket (``git``).
"""

from __future__ import annotations

import argparse
import json
import socket
import sys
import threading
import uuid

_CHUNK = 64 * 1024


def _call(bridge: str, operation: str, arguments: dict) -> dict:
    call_id = uuid.uuid4().hex
    request = {"operation": operation, "call_id": call_id, **arguments}
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.connect(bridge)
        with connection.makefile("rwb") as stream:
            stream.write(json.dumps(request).encode() + b"\n")
            stream.flush()
            response = json.loads(stream.readline())
    if response.get("call_id") != call_id:
        raise ValueError(f"{operation} returned a different invocation identity")
    del response["call_id"]
    return response


def _answer(message: dict, bridge: str, tools: list[dict], error_text: bool = False) -> dict | None:
    method, identity = message.get("method"), message.get("id")
    if identity is None:
        return None  # notifications need no reply
    if method == "initialize":
        version = (message.get("params") or {}).get("protocolVersion", "2025-06-18")
        result = {
            "protocolVersion": version,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "grade", "version": "1"},
        }
    elif method == "tools/list":
        result = {"tools": tools}
    elif method == "tools/call":
        params = message.get("params") or {}
        name, arguments = params.get("name"), params.get("arguments") or {}
        if not any(tool["name"] == name for tool in tools):
            return {
                "jsonrpc": "2.0",
                "id": identity,
                "error": {"code": -32602, "message": f"unknown tool: {name}"},
            }
        try:
            response = _call(bridge, name, arguments)
        except Exception as exc:  # noqa: BLE001 - the model sees the failure as a tool error
            response = {"error_kind": "transport", "error": f"{type(exc).__name__}: {exc}"}
        # Codex shows the model the whole result, so the reply travels once, as structuredContent;
        # MCP requires the content key, and an empty list is the least it can hold. Claude Code
        # shows the model only the text of a call that failed, "Unknown error" when it has none,
        # so for it (`--error-text`) a failed call's reply travels as text as well.
        failed = "error" in response
        result = {
            "structuredContent": response,
            "content": [{"type": "text", "text": json.dumps(response)}]
            if failed and error_text
            else [],
            "isError": failed,
        }
    elif method == "ping":
        result = {}
    else:
        return {
            "jsonrpc": "2.0",
            "id": identity,
            "error": {"code": -32601, "message": f"method not found: {method}"},
        }
    return {"jsonrpc": "2.0", "id": identity, "result": result}


def git(bridge: str) -> int:
    """Git's remote helper, of Git's ``connect`` capability: asked to connect to a service, it calls
    ``git`` with it on the session's socket, and once the session accepts, carries Git's own
    protocol both ways between Git and the service the session runs on the island repository,
    until the session's end closes. Git asks for nothing else."""
    stdin, stdout = sys.stdin.buffer, sys.stdout.buffer
    if stdin.readline() == b"capabilities\n":
        stdout.write(b"connect\n\n")
        stdout.flush()
    line = stdin.readline()
    if not line.startswith(b"connect "):
        return 0
    call_id = uuid.uuid4().hex
    request = {"operation": "git", "call_id": call_id, "service": line.split()[1].decode()}
    connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        connection.connect(bridge)
        connection.sendall(json.dumps(request).encode() + b"\n")
        # Buffered: Git's protocol may follow the session's answer in the same read.
        session = connection.makefile("rb")
        answer = json.loads(session.readline())
    except (OSError, ValueError) as error:
        answer = {"error": f"the session's socket: {type(error).__name__}: {error}"}
    if "error" in answer or answer.get("call_id") != call_id:
        sys.stderr.write(f"fatal: {answer.get('error', 'the session answered another call')}\n")
        return 128
    stdout.write(b"\n")
    stdout.flush()

    def up() -> None:
        try:
            while data := stdin.read1(_CHUNK):
                connection.sendall(data)
            connection.shutdown(socket.SHUT_WR)
        except OSError:
            pass  # the session's end has closed, and what it said is read below

    threading.Thread(target=up, daemon=True).start()
    while data := session.read1(_CHUNK):
        stdout.write(data)
        stdout.flush()
    return 0


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--bridge", required=True)
    parser.add_argument("--error-text", action="store_true")
    # Run by Git as a remote helper, with the remote's name and its URL.
    parser.add_argument("--git", nargs="+")
    options = parser.parse_args(argv)
    if options.git is not None:
        sys.exit(git(options.bridge))
    tools = _call(options.bridge, "tools", {})["tools"]
    output_lock = threading.Lock()

    def answer(message: dict) -> None:
        reply = _answer(message, options.bridge, tools, options.error_text)
        if reply is not None:
            with output_lock:
                sys.stdout.write(json.dumps(reply) + "\n")
                sys.stdout.flush()

    for line in sys.stdin:
        if not line.strip():
            continue
        message = json.loads(line)
        if message.get("method") == "tools/call":
            threading.Thread(target=answer, args=(message,), daemon=True).start()
        else:
            answer(message)


if __name__ == "__main__":
    main()
