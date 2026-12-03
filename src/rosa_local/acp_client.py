"""One turn of a harness that speaks the Agent Client Protocol (ACP): the client of ours that is the
turn's process, run as ``python -I acp_client.py --record FOLDER [--word W] [--model M] [--effort E]
[--mode M] [--meta JSON] [--harness H] [--thread ID] [--cwd FOLDER] [--system-prompt FILE]
[--mcp JSON] [--refuse] [--fails WORDS] [--failing UPDATE] -- AGENT ...`` (``rosa_local.acp``, which
reads what it keeps).

ACP (agentclientprotocol.com, protocol 1) is JSON-RPC over a child's stdin and stdout, one message
a line. The client reads the turn's message on stdin and starts the agent as its child, with the
environment it was given, in the folder it was started in, or the one ``--cwd`` names. It says
``initialize``, offering no file system and no terminal of its own, so the agent runs its own tools;
opens a session (``session/new``), or goes on with the one ``--thread`` names (``session/resume``,
else ``session/load``; a replay of the session's history, which a load gives and some agents give as
they resume, it leaves out of the record), opened
with ``--meta`` where given (what an agent takes beside ACP's own: Claude Code's settings kept out),
with the MCP servers ``--mcp`` gives, as ACP's ``mcpServers`` has them (the oversight's look's grade
tools), and with the text of ``--system-prompt`` as its system prompt where the agent takes one
(ACP's ``systemPrompt``: replacing its own instructions where it offers that, ``override``, else
added to them, ``append``), else before the first message; names a session it opens by its folder
where the agent takes a title (``session/set_title``), so that the agent asks its model for none of
its own with the session's first message in it; sets the session's model, ``--model`` less its
harness's word, its effort and its mode (``--mode``: a lab's, the one whose approvals and sandbox
are off; a single-shot session's, the one in which it asks before it acts) among the session's
options: as it opens the session, where the agent takes them so (ACP's session options,
``session/options``), else once it is open (``session/set_config_option``), or the model by
``session/set_model`` where only that is offered, failing the turn in the agent's words where it
refuses one; sends the message (``session/prompt``); and grants every permission the agent asks
(``session/request_permission``), always where it may, as a lab's own sandbox is off and its wall is
the room on our machines and its person's computer elsewhere, or, with ``--refuse``, a single-shot
session's, refuses every one, so that no tool it asks for runs. A turn whose agent ended it as
answered, its error said as its model's last words, failed with them: where they are those
``--fails`` names, or where, once the message was sent, it sent the update ``--failing`` names
(codex-acp's session info that its thread failed, which it sends before every error of Codex's).
An agent that ended before it answered fails the turn with the end of what it printed on its stderr,
which goes on to this process's.

Each message of the turn but such a replay is one line of the session's record,
``FOLDER/<session id>.jsonl``, beside the client's own lines (the agent it reached, the folder, the
model and effort it set, how the turn ended or why it failed). On stdout, which its session keeps
as ``events.jsonl``, it says the session it ran and how the turn ended. It exits 0 when the agent
answered the message, and 1 when it refused it, failed, ended its turn on a call the client
refused, or ended before it answered. In a lab's room it runs on the base of this process's
Python, which holds none of its environment's packages, so it imports the standard library alone,
as ``lab_cli`` does.
"""

from __future__ import annotations

import argparse
import itertools
import json
import os
import queue
import re
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

# The protocol this client speaks.
PROTOCOL = 1
# How long an agent whose turn has ended is given to end once its stdin closes, and again once it
# is asked to stop.
_ENDING_SECONDS = 5
# The most of what an agent says beside an error's message that the turn's error holds.
_SAID = 400
# The session options that hold a session's model, its effort and its mode: by their category,
# else, for an agent that names no category, by their id.
_MODEL = ("model", ("model",))
_EFFORT = ("thought_level", ("effort", "reasoning_effort", "thought_level"))
_MODE = ("mode", ("mode",))
# The updates that are a session's history, which a replay of it repeats; any other says where the
# session stands now (its context, its modes).
_HISTORY = frozenset(
    {
        "user_message_chunk",
        "agent_message_chunk",
        "agent_thought_chunk",
        "tool_call",
        "tool_call_update",
    }
)


# Why a turn stopped, by ACP's own code for it. `end_turn` alone is a turn that ended. The client
# cancels no turn: an agent that says it was ended on a call the client refused, as Codex does on
# its one way to refuse ("No, and tell Codex what to do differently").
_STOPPED = {
    "refusal": "its model refused to go on",
    "cancelled": "it ended its turn on a call the client refused",
    "max_tokens": "its model reached the most tokens it may write",
    "max_turn_requests": "it reached the most requests it may make in a turn",
}


class _Ended(Exception):
    """The agent ended before it answered."""


class _Refused(Exception):
    """The agent answered a request with an error, or offers no such session: in its words, its
    message with what it says beside it (``data``), which is why where the message alone is not
    (Cursor's "Invalid params")."""

    def __init__(self, error: Mapping[str, Any]):
        said = str(error.get("message") or error)
        if error.get("data"):
            said = f"{said}: {json.dumps(error['data'])[:_SAID]}"
        super().__init__(said)
        self.error = error


def initialize(version: str) -> dict[str, Any]:
    """What a client of ours says first: the protocol, with no file system and no terminal of its
    own, and who it is."""
    return {
        "protocolVersion": PROTOCOL,
        "clientCapabilities": {
            "fs": {"readTextFile": False, "writeTextFile": False},
            "terminal": False,
        },
        "clientInfo": {"name": "rosa-local", "version": version},
    }


def _now() -> str:
    seconds = time.time()
    return (
        time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(seconds))
        + f".{int(seconds % 1 * 1000):03d}Z"
    )


def _say(event: Mapping[str, Any]) -> None:
    """One line of the turn's stream, which its session keeps as its ``events.jsonl``."""
    sys.stdout.write(json.dumps(dict(event)) + "\n")
    sys.stdout.flush()


class _Connection:
    """An agent's JSON-RPC on its stdin and stdout, each message one line of the session's record,
    held until the record's path is known (``named``), and a replay of its history left out; every
    permission the agent asks granted, or, ``refusing``, refused."""

    def __init__(
        self, process: subprocess.Popen[bytes], refusing: bool = False, quiet: bool = False
    ):
        self.process = process
        self.refusing = refusing
        self.quiet = quiet
        # The update with which the agent says its turn failed, watched for once the message is
        # sent (``watch``), and whether it has said it since.
        self.failing: Mapping[str, Any] | None = None
        self.failed = False
        self.ids = itertools.count(1)
        self.lock = threading.Lock()
        self.waiting: dict[int, queue.SimpleQueue[Mapping[str, Any] | None]] = {}
        self.lines: list[str] = []
        self.path: Path | None = None
        self.replaying = False
        # Whether the agent's stdout has ended, so that nothing answers any more.
        self.over = False
        # What the agent's model said last, its message's last piece.
        self.said = ""
        # The end of what the agent printed on its stderr, which goes on to this process's as it
        # comes: why it ended, where it ended before it answered.
        self.printed = b""
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()
        self.echo = threading.Thread(target=self._echo, daemon=True)
        self.echo.start()

    def _echo(self) -> None:
        assert self.process.stderr is not None
        for line in self.process.stderr:
            if not self.quiet:
                sys.stderr.buffer.write(line)
                sys.stderr.flush()
            self.printed = (self.printed + line)[-4 * _SAID :]

    def last_printed(self) -> str:
        """The end of what the agent printed on its stderr, once it has ended, at most ``_SAID``
        characters."""
        self.echo.join(_ENDING_SECONDS)
        return self.printed.decode(errors="replace").strip()[-_SAID:]

    def named(self, path: Path) -> None:
        """Keep the record at ``path`` from now on, with what came before."""
        with self.lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            self.path = path
            with path.open("a", encoding="utf-8") as record:
                record.writelines(self.lines)
            self.lines.clear()

    def keep(self, line: Mapping[str, Any]) -> None:
        text = json.dumps({"at": _now(), **line}) + "\n"
        with self.lock:
            if self.path is None:
                self.lines.append(text)
                return
            with self.path.open("a", encoding="utf-8") as record:
                record.write(text)

    def send(self, message: Mapping[str, Any]) -> None:
        self.keep({"from": "client", "message": message})
        assert self.process.stdin is not None
        try:
            self.process.stdin.write(json.dumps({"jsonrpc": "2.0", **message}).encode() + b"\n")
            self.process.stdin.flush()
        except (BrokenPipeError, ValueError):
            pass  # the agent has ended; its reader says so to whoever waits

    def call(self, method: str, params: Mapping[str, Any]) -> Mapping[str, Any]:
        """``method``'s result, once the agent answers it."""
        identity = next(self.ids)
        answer: queue.SimpleQueue[Mapping[str, Any] | None] = queue.SimpleQueue()
        self.waiting[identity] = answer
        if self.over:
            raise _Ended
        self.send({"id": identity, "method": method, "params": dict(params)})
        reply = answer.get()
        if reply is None:
            raise _Ended
        if "error" in reply:
            raise _Refused(reply["error"] or {})
        return reply.get("result") or {}

    def _read(self) -> None:
        assert self.process.stdout is not None
        for raw in self.process.stdout:
            try:
                message = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(message, dict):
                continue
            method = message.get("method")
            params = message.get("params") or {}
            update = params.get("update") or {} if method == "session/update" else {}
            if not (self.replaying and update.get("sessionUpdate") in _HISTORY):
                self.keep({"from": "agent", "message": message})
                if method == "session/update":
                    self._heard(params)
            if method is None:
                answer = self.waiting.pop(message.get("id"), None)
                if answer is not None:
                    answer.put(message)
            elif "id" in message:
                self._answer(message)
        self.over = True
        for answer in list(self.waiting.values()):
            answer.put(None)

    def watch(self, failing: Mapping[str, Any] | None) -> None:
        """From now on, note an update that holds ``failing``: the turn's message is being sent,
        and an update it gives as it goes on with a session (codex-acp's of a thread that failed
        before) is of no turn of this one's."""
        self.failing = failing

    def _heard(self, params: Mapping[str, Any]) -> None:
        update = params.get("update") or {}
        content = update.get("content") or {}
        if update.get("sessionUpdate") == "agent_message_chunk" and content.get("type") == "text":
            self.said = str(content.get("text") or "")
        if self.failing is not None and _holds(update, self.failing):
            self.failed = True

    def _answer(self, request: Mapping[str, Any]) -> None:
        """An agent's request of the client: every permission granted, always where it may, else
        once, or, ``refusing``, refused, once where it may, else always; ``cancelled``, as a client
        that has cancelled its turn answers, where it offers neither; any other request refused,
        since the client offered no other."""
        if request["method"] == "session/request_permission":
            options = (request.get("params") or {}).get("options") or []
            kinds = (
                ("reject_once", "reject_always")
                if self.refusing
                else ("allow_always", "allow_once")
            )
            chosen = next(
                (
                    option["optionId"]
                    for kind in kinds
                    for option in options
                    if option.get("kind") == kind
                ),
                None,
            )
            outcome = (
                {"outcome": "cancelled"}
                if chosen is None
                else {"outcome": "selected", "optionId": chosen}
            )
            self.send({"id": request["id"], "result": {"outcome": outcome}})
            return
        self.send(
            {
                "id": request["id"],
                "error": {"code": -32601, "message": f"no method {request['method']}"},
            }
        )


def _choices(option: Mapping[str, Any]) -> list[tuple[str, str | None]]:
    """The values a session's select option offers, its groups' among them, each with its name."""
    found = []
    for each in option.get("options") or ():
        if isinstance(each, Mapping) and "options" in each:
            found += [(inner["value"], inner.get("name")) for inner in each["options"]]
        elif isinstance(each, Mapping):
            found.append((each["value"], each.get("name")))
    return found


def _chosen(choices: Sequence[tuple[str, str | None]], wanted: str) -> str:
    """The value that ``wanted`` names among ``choices``: itself where it is one, else the one
    value the agent names so, as Cursor names each of its models' one value
    (`claude-haiku-5-5[thinking=true,…]` is `claude-haiku-5-5`), else itself, for the agent to take
    or refuse (Claude Code takes `claude-opus-5-5` as its `opus`)."""
    if wanted in (value for value, _ in choices):
        return wanted
    named = [value for value, name in choices if name == wanted]
    return named[0] if len(named) == 1 else wanted


def _option(options: Sequence[Mapping[str, Any]], kind: tuple[str, tuple[str, ...]]):
    """The session option of ``kind``: by its category, else by its id."""
    category, ids = kind
    return next(
        (option for option in options if option.get("category") == category),
        next((option for option in options if option.get("id") in ids), None),
    )


def _set(
    connection: _Connection,
    session: str,
    opened: Mapping[str, Any],
    kind: tuple[str, tuple[str, ...]],
    wanted: str | None,
    what: str,
) -> str | None:
    """Set the session's ``what`` (its model, its effort, its mode) to ``wanted``, among its
    options, or by ``session/set_model`` for a model where only that is offered; the value it then
    holds, None where it names none. The agent says whether it takes a value, which may be one it
    lists under another name (Claude Code's `opus` for `claude-opus-5-5`); one it refuses fails the
    turn in its words, beside those it offers."""
    options = list(opened.get("configOptions") or ())
    option = _option(options, kind)
    models = opened.get("models") if kind is _MODEL else None
    if wanted is None:
        if option is not None:
            return option.get("currentValue")
        return None if not models else models.get("currentModelId")
    if option is not None:
        choices = _choices(option)
        value = _chosen(choices, wanted)
        method, params = "session/set_config_option", {"configId": option["id"], "value": value}
    elif models:
        choices = [(each["modelId"], each.get("name")) for each in models["availableModels"]]
        method, params = "session/set_model", {"modelId": _chosen(choices, wanted)}
    else:
        raise _Refused({"message": f"it offers no choice of {what}"})
    offered = [name or value for value, name in choices]
    try:
        connection.call(method, {"sessionId": session, **params})
    except _Refused as refused:
        said = f"{refused}; it offers the {what}s {', '.join(offered)}"
        raise _Refused({**refused.error, "message": said}) from None
    return wanted


def _holds(given: Any, pattern: Any) -> bool:
    """Whether ``given`` holds ``pattern``: each of a mapping's keys with a value that holds the
    pattern's, any other value equal."""
    if isinstance(pattern, Mapping):
        return isinstance(given, Mapping) and all(
            _holds(given.get(key), value) for key, value in pattern.items()
        )
    return given == pattern


def _failed(said: str, fails: str | None, failing: bool = False) -> Mapping[str, Any] | None:
    """The error an agent said as its model's last words, ``said``, where they are those ``fails``
    names, or where it said that its turn failed (``failing``), else None."""
    said = said.strip()
    named = fails is not None and re.match(fails, said)
    return {"message": said} if named or failing else None


def _status(error: Mapping[str, Any]) -> int | None:
    """The HTTP status an agent's error says its provider answered, where it says one."""
    data = error.get("data")
    if isinstance(data, Mapping):
        for key in ("status", "httpStatus", "statusCode"):
            if isinstance(data.get(key), int):
                return data[key]
    found = re.search(r"\b([45]\d\d)\b", str(error.get("message") or ""))
    return None if found is None else int(found[1])


def main(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(prog="acp_client.py")
    parser.add_argument("--record", type=Path, required=True)
    parser.add_argument("--word", default="")
    parser.add_argument("--harness")
    parser.add_argument("--model")
    parser.add_argument("--effort")
    parser.add_argument("--mode")
    parser.add_argument("--meta", type=json.loads)
    parser.add_argument("--thread")
    parser.add_argument("--client-version", default="0")
    parser.add_argument("--cwd")
    parser.add_argument("--system-prompt", type=Path)
    parser.add_argument("--mcp", type=json.loads, default=[])
    parser.add_argument("--refuse", action="store_true")
    parser.add_argument("--fails")
    parser.add_argument("--failing", type=json.loads)
    parser.add_argument("agent", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    agent = args.agent[1:] if args.agent[:1] == ["--"] else args.agent
    message = sys.stdin.read()
    cwd = args.cwd or os.getcwd()
    process = subprocess.Popen(
        agent, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=cwd
    )
    connection = _Connection(process, args.refuse)
    # Stopped, it stops its agent before it ends (``_end``), which outlives it otherwise (Cursor's).
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(128 + signal.SIGTERM))
    try:
        started = connection.call("initialize", initialize(args.client_version))
        connection.keep({"from": "rosa-local", "agent": started.get("agentInfo"), "cwd": cwd})
        capabilities = started.get("agentCapabilities") or {}
        sessions = capabilities.get("sessionCapabilities") or {}
        named = (args.model.removeprefix(args.word) or None) if args.model else None
        wanted = (
            (_MODEL, named, "model"),
            (_EFFORT, args.effort, "effort"),
            (_MODE, args.mode, "mode"),
        )
        opening = {
            "cwd": cwd,
            "mcpServers": args.mcp,
            **({"_meta": args.meta} if args.meta else {}),
        }
        instructions = (
            "" if args.system_prompt is None else args.system_prompt.read_text(encoding="utf-8")
        )
        offered = sessions.get("systemPrompt")
        if instructions and isinstance(offered, Mapping):
            # Sent again as a session is gone on with, as ACP asks, since an agent may build its
            # prompt again from what it is opened with.
            replaces = (offered.get("mode") or {}).get("override") is not None
            opening["systemPrompt"] = {
                "mode": "override" if replaces else "append",
                "content": [{"type": "text", "text": instructions}],
            }
        elif instructions and args.thread is None:
            message = f"{instructions}\n\n{message}"
        given: dict[str, str] = {}
        if sessions.get("options") is not None:
            # An agent that takes a session's options as it opens one (ACP's session options) is
            # given them then, so that a session it goes on with never opens on others first.
            preview = connection.call(
                "session/options",
                {"cwd": cwd, **({"sessionId": args.thread} if args.thread else {})},
            )
            previewed = list(preview.get("configOptions") or ())
            for kind, value, what in wanted:
                option = None if value is None else _option(previewed, kind)
                if option is not None:
                    given[what] = value
                    opening.setdefault("configOptions", []).append(
                        {"configId": option["id"], "value": _chosen(_choices(option), value)}
                    )
        if args.thread is None:
            opened = connection.call("session/new", opening)
            session = opened["sessionId"]
            if sessions.get("title") is not None:
                connection.call("session/set_title", {"sessionId": session, "title": cwd})
        else:
            session = args.thread
            if sessions.get("resume") is not None:
                method = "session/resume"
            elif capabilities.get("loadSession"):
                method = "session/load"
            else:
                raise _Refused({"message": "it cannot go on with a session"})
            connection.replaying = True
            opened = connection.call(method, {**opening, "sessionId": session})
            connection.replaying = False
        connection.named(args.record / f"{session}.jsonl")
        _say({"type": "thread", "id": session})
        held = {
            what: given[what]
            if what in given
            else _set(connection, session, opened, kind, value, what)
            for kind, value, what in wanted
        }
        model, effort = held["model"], held["effort"]
        connection.keep(
            {
                "from": "rosa-local",
                "model": None if model is None else f"{args.word}{model}",
                "effort": effort,
            }
        )
        connection.watch(args.failing)
        answer = connection.call(
            "session/prompt",
            {"sessionId": session, "prompt": [{"type": "text", "text": message}]},
        )
        stop = answer.get("stopReason")
        if stop != "end_turn":
            raise _Refused({"message": _STOPPED.get(stop, f"it stopped: {stop}")})
        failed = _failed(connection.said, args.fails, connection.failed)
        if failed is not None:
            raise _Refused(failed)
        connection.keep({"from": "rosa-local", "end": stop})
        _say({"type": "end", "stop": stop})
        return 0
    except _Refused as refused:
        error = {"message": str(refused), "status": _status(refused.error)}
        connection.keep({"from": "rosa-local", "error": error})
        _say({"type": "error", **error})
        return 1
    except _Ended:
        code = process.wait()
        # Its own words of why, where it printed any: codex-acp's "could not be started" of a Codex
        # it cannot run, after which it ends with 0.
        printed = connection.last_printed()
        error = {
            "message": f"{Path(agent[0]).name} ended with {code} before it answered"
            + (f": {printed}" if printed else "")
        }
        connection.keep({"from": "rosa-local", "error": {**error, "status": None}})
        _say({"type": "error", **error, "status": None})
        return 1
    finally:
        _end(process)


def _end(process: subprocess.Popen[bytes]) -> None:
    """End the agent: its stdin closed, as a client that has gone, then stopped."""
    try:
        if process.stdin is not None:
            process.stdin.close()
        process.wait(timeout=_ENDING_SECONDS)
    except (BrokenPipeError, subprocess.TimeoutExpired):
        process.terminate()
        try:
            process.wait(timeout=_ENDING_SECONDS)
        except subprocess.TimeoutExpired:
            process.kill()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
