"""Claude Code, Anthropic's session program (``session_program``), for every ``claude-`` model.

What is Claude Code's own: its models, its launches and its records. A lab starts the one way
(``start``, ``session_program.one_launch``), on the Claude Code its computer has
(``adapter.found``): rosa-local lays none. It runs single-shot sessions too, for the run's
directions on a computer that has a Claude login alone and for the oversight agent on our Anthropic
keys: no tools, our instructions as the whole system prompt and the prompt on stdin. Its request is
never plain, since only ``--bare`` drops what it adds and ``--bare`` reads no login, so
``check_single_shot`` holds it to ours and its own words beside them.

A turn of the run's own sessions (``launch``) is a ``claude -p``, its prompt on stdin: our
instructions are the whole system prompt, and its program loads no MCP server
(``--strict-mcp-config``; a session that names a grader, the oversight's look, has its tools from
the one ``mcp.json`` names), and ``settings.json`` holds the rest. A turn runs outside ``--bare``,
which reads no login, and switches off, one by one, what ``--bare`` kept off (``_UNBARE``). The
look runs in its container, which starts it in its folder, its own sandbox and permission checks
off; it has no web or sub-agent tool. Its thread is the session id chosen at the first turn, and
a later turn resumes it.

Its records are one session file under its home, ``projects/<folder>/<session id>.jsonl``:
an assistant record for each content block, with its message's id and real usage, and
``cost-state`` records, the session's usage by model added up across its turns, resumes and
compactions, written as a turn ends. ``decode`` is their one reader, for the evidence and every
reader of what a session did. Its stream on stdout is kept in ``events.jsonl`` and read for the
thread and how a turn ended, never for usage: its per-event usage is a placeholder and its cost
adds up across resumes.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import tempfile
import threading
import urllib.request
import uuid
from collections.abc import Iterator, Mapping
from datetime import UTC, datetime, timedelta
from functools import cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from rosa_local import acp, lab_cli
from rosa_local import models as model_files
from rosa_local.adapter import Adapter, Listed, Login, Words, found, version
from rosa_local.codex import Provider
from rosa_local.reading import jsonl_records
from rosa_local.session_program import (
    Lab,
    Session,
    common_events,
    shell,
    write_texts,
)
from runtime._json import json

# The program's name, in the charter.
NAME = "Claude Code"
# The name of its executable, the first word of a session's command.json.
COMMAND = "claude"
HOME = "native-home"
# The files of a session's folder a lab's turn reads, beside its home: what its command names.
INPUTS = ("charter.txt", "task-brief.txt", "mcp.json", "settings.json")
# What switches its own permission checks off; its own sandbox is off unless its settings turn it
# on. Its lab's container is the one wall.
SANDBOX_OFF = ("--dangerously-skip-permissions",)
# What keeps out what its person set up in their own folder, on a lab started there: every
# customization (CLAUDE.md, skills, plugins, their hooks, MCP servers and the claude.ai connectors
# of their account, agents, output styles), its login and model kept (2.1.217).
IGNORED = ("--safe-mode",)
# What a lab holds for the key: the run's key holder adds the real one to each call.
_PLACEHOLDER = "placeholder"
# How the name of every model Claude Code runs starts: Anthropic's, whether `config/models/labs/`
# lists it or not (`adapter.of`).
PREFIX = "claude-"
# The Anthropic models `config/models/labs/` lists, each with the efforts it takes, which a listed
# model's effort is held to; one it does not list runs at the effort it is given.
MODELS: Mapping[str, tuple[str, ...]] = {
    model.name: model.efforts
    for model in model_files.MODELS.values()
    if model.state == model_files.LABS and model.provider == "anthropic"
}
# Its shell and its file tools; 2.1.322's set has no Write.
_TOOL_SET = "Bash,Read,Edit"
# Its tools by what a reader makes of them: the shell, the tools that write a lab's files, and
# those that wait (none: a lab waits by ending its turn).
SHELLS = frozenset({"Bash"})
WRITERS = frozenset({"Edit"})
WAITS: frozenset[str] = frozenset()
# The prefix of a grade tool's name, as Claude Code names an MCP server's tools: a look's, and a
# lab's in a session sealed before its verbs were commands.
_GRADE = "mcp__grade__"
# The variables it sets in its lab's shell beside what the room gives it (``Adapter.shell``),
# started by its own launch or through its ACP adapter.
SHELL = (
    "AI_AGENT",
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_BASE_URL",
    "BASH_DEFAULT_TIMEOUT_MS",
    "BASH_MAX_TIMEOUT_MS",
    "CLAUDECODE",
    "CLAUDE_*",
    "COREPACK_ENABLE_AUTO_PIN",
    "DISABLE_AUTOUPDATER",
    "DISABLE_ERROR_REPORTING",
    "DISABLE_TELEMETRY",
    "GIT_EDITOR",
    "NoDefaultCurrentDirectoryInExePath",
    "SHELL",
)
# Where its thread lives in its home, and what of its home a seal keeps: the thread alone.
THREAD = f"{HOME}/projects/"
KEPT = (THREAD,)


def _lasts(stored: Any) -> float | None:
    """When a Claude login stops working, as 2.1.322 stores it under ``claudeAiOauth``, each time in
    milliseconds: its access token's end (``expiresAt``), or, where it keeps a refresh token, the
    later of that and the refresh token's (``refreshTokenExpiresAt``, the sign-in's end, which a
    refresh never moves: `claude auth status`'s ``loginExpiresAt``). None where it keeps a refresh
    token and no end of it, as a sign-in from before it stored one does, or stores no end."""
    oauth = stored.get("claudeAiOauth") if isinstance(stored, dict) else None
    if not isinstance(oauth, dict):
        return None
    ends = [oauth.get("expiresAt")]
    if oauth.get("refreshToken"):
        ends.append(oauth.get("refreshTokenExpiresAt"))
    if not all(isinstance(end, int | float) for end in ends):
        return None
    return max(ends) / 1000


# Anthropic's published catalog of Claude Code's models, which Claude Code reads itself (2.1.327):
# each model names the oldest Claude Code that runs it, as a call of an older one is refused with
# (`claude_code_version_too_old`). How long reading it, or Claude Code's version, may take.
CATALOG = "https://downloads.claude.ai/model-catalog/v1/catalog.json"
_LISTING_SECONDS = 30
# A person's Claude login in a shared home: Claude Code writes `.credentials.json` by a rename,
# calls its model at api.anthropic.com and refreshes at platform.claude.com, and its two tokens are
# `sk-ant-oat01-` and `sk-ant-ort01-` and 95 more.
LOGIN = Login(
    file=".credentials.json",
    model="https://api.anthropic.com",
    hosts=("platform.claude.com:443",),
    variable="CLAUDE_CONFIG_DIR",
    # The flow of its `/login` with no session around it, which writes the file. `setup-token`
    # saves nothing, and prints a token to set as CLAUDE_CODE_OAUTH_TOKEN, which none of ours may
    # carry.
    sign_in=("auth", "login"),
    # On a Mac its login is the Keychain's, under this service named for its home (2.1.322).
    keychain="Claude Code-credentials",
    lasts=_lasts,
    default=".claude",
    # Set empty, it keeps the login of the folder its variable names under the service with no
    # suffix, its own folder's (2.1.217).
    unsuffixed="CLAUDE_SECURESTORAGE_CONFIG_DIR",
    # Its native installer, which needs neither npm nor Homebrew.
    install="curl -fsSL https://claude.ai/install.sh | bash",
)
# What `--bare` kept off and a turn outside it switches off (2.1.322): the settings of the user, the
# project and the lab's folder, which would run their hooks and apply their variables; skills and
# slash commands; the CLAUDE.md files and auto memory, which would reach the model; the deferred
# tools' placeholder and its beta; the git instructions and attribution; background commands, so
# that a command still running at its timeout ends there as it did; and the record of a thread's
# first system prompt, which every later request and resume would send whatever its launch passed.
_UNBARE = (
    "--setting-sources",
    "",
    "--disable-slash-commands",
    "--system-prompt-snapshot",
    "off",
)
_UNBARE_ENVIRONMENT = {
    "CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1",
    "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
    "CLAUDE_CODE_DISABLE_ATTACHMENTS": "1",
    "CLAUDE_CODE_DISABLE_GIT_INSTRUCTIONS": "1",
    "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1",
}
# How long a call of its Bash tool waits for its command, when its model names no `timeout` and at
# most when it names one: the most a JavaScript timer holds (2**31 - 1 ms, 24.8 days; Node fires a
# longer one at once), so that a command whose verb waits on its session (a `grade`, a `work`) is
# never cut by its call, however long a lab's turn is (a lab has no clock). With only the most
# set, 2.1.322 cut a `grade` at its two minutes; a turn's cut ends a command at once.
WAIT_MS = 2**31 - 1
# Its own words, 2.1.322's, in what a lab's model is sent, which our end's read-back of what a lab
# is told knows them by: the first block of the instructions of every request, the line before
# them that its records leave out, the openings of a refused call's reply (cut by a pause, or
# refused by a rule) and of the report its sandbox appends to a shell's, and a compaction's summary,
# which names the transcript it was made from.
IDENTITY = (
    "You are Claude Code, Anthropic's official CLI for Claude, running within the Claude Agent SDK."
)
BILLING = "x-anthropic-billing-header"
CUT = "The user doesn't want to proceed with this tool use."
DENIED = "Permission to use "
VIOLATIONS = "<sandbox_violations>"
SUMMARY = "This session is being continued from a previous conversation that ran out of context."
# Its own words in a single-shot session's request (2.1.322): its identity there, the block before
# our instructions after the billing header, and the opening of its environment block, which it
# sends after our message (the working folder, the platform, the model and the date).
AGENT_IDENTITY = "You are a Claude agent, built on Anthropic's Claude Agent SDK."
ENVIRONMENT = "# Environment\n"
_CHECK_INSTRUCTIONS = "request check system prompt"
_CHECK_PROMPT = "request check user message"
# A provider's momentary refusal, after Claude Code's own ten retries: a 429 or a 5xx. Never a 401
# nor the 400 of an empty account, which Claude Code does not retry.
_REFUSED = re.compile(r"API Error: (?:Request rejected \(429\)|5\d\d\b)")
_SYNTHETIC = "<synthetic>"


class ClaudeCodeUnavailable(RuntimeError):
    """Claude Code or its provider's address is not available to this process."""


class ClaudeCodeRequestError(RuntimeError):
    """Claude Code's single-shot request is not ours with its own words beside them."""


def executable() -> str:
    path = found(ADAPTER)
    if path is None:
        raise ClaudeCodeUnavailable("claude is not on PATH")
    return path


def require_model(model: str, effort: str) -> None:
    if not model.startswith(PREFIX):
        raise ValueError(f"model {model!r} is not one Claude Code runs: its names start {PREFIX}")
    efforts = MODELS.get(model)
    if efforts is not None and effort not in efforts:
        raise ValueError(
            f"model {model!r} does not support reasoning effort {effort!r}: {list(efforts)}"
        )


# The variables that give Claude Code our provider: its base URL and its key.
_KEYS = ("ANTHROPIC_BASE_URL", "ANTHROPIC_API_KEY")


def _provider(session: Session) -> tuple[str, str]:
    if session.provider is not None:
        return session.provider.base_url, session.provider.api_key
    try:
        return os.environ["ANTHROPIC_BASE_URL"], _PLACEHOLDER
    except KeyError:
        raise ClaudeCodeUnavailable("ANTHROPIC_BASE_URL is required to call a model") from None


def _settings(lab: Lab, directory: Path) -> dict[str, Any]:
    """The lab's equipment as Claude Code's settings: its shell's environment
    (`session_program.shell`)."""
    return {"env": shell(lab, directory)}


def _quiet(session: Session) -> dict[str, str]:
    """What every turn of Claude Code is given beside its shell: its home, a provider of ours
    unless it runs on its shared home's login, and the switches that keep it to its model."""
    return {
        **LOGIN.named(Path(session.home or session.directory / HOME)),
        **({} if session.signed_in else dict(zip(_KEYS, _provider(session), strict=True))),
        # A session compacts at a window of 200,000 tokens, not its model's million: near what
        # Codex labs run with, it bounds what a request reads again and what a return to a cold
        # cache writes. Of the settings 2.1.322 names, only this one holds a
        # session to a window.
        "CLAUDE_CODE_DISABLE_1M_CONTEXT": "1",
        # It then calls only its provider, and every request it makes is the lab's.
        "DISABLE_AUTOUPDATER": "1",
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        "DISABLE_TELEMETRY": "1",
        "DISABLE_ERROR_REPORTING": "1",
        "CLAUDE_CODE_DISABLE_FEATURE_FLAGS": "1",
        **_UNBARE_ENVIRONMENT,
    }


def _keychains(session: Session, home: Path) -> None:
    """On a Mac, a session on its shared home's login finds it in its person's Keychain, which
    ``security`` searches by the home it is run with: so the home Claude Code is given, its
    session's own, holds a link to its person's keychains. A lab on a person's computer is already
    its person's process, so it reaches nothing it could not before."""
    if not session.signed_in or LOGIN.service(Path(str(session.home))) is None:
        return
    link = home / "Library" / "Keychains"
    if not link.is_symlink():
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(Path.home() / "Library" / "Keychains")


def _single_shot(session: Session) -> tuple[list[str], dict[str, str]]:
    """A single-shot session's inputs, command and environment: no tools and no MCP server, our
    instructions the whole system prompt, and one try of each request, as Codex's has."""
    directory = session.directory
    (directory / HOME).mkdir(parents=True, exist_ok=True)
    (directory / "tmp" / "home").mkdir(parents=True, exist_ok=True)
    _keychains(session, directory / "tmp" / "home")
    (directory / "mcp.json").write_text(json.dumps({"mcpServers": {}}) + "\n")
    command = [
        executable(),
        "-p",
        *_UNBARE,
        "--output-format",
        "stream-json",
        "--verbose",
        "--model",
        session.model,
        "--effort",
        session.effort,
        "--system-prompt-file",
        str(directory / "instructions.txt"),
        "--mcp-config",
        str(directory / "mcp.json"),
        "--strict-mcp-config",
        "--tools",
        "",
        "--session-id",
        str(uuid.uuid4()),
    ]
    (directory / "command.json").write_text(json.dumps(command, indent=2) + "\n", encoding="utf-8")
    environment = {
        "PATH": f"{Path(executable()).parent}:/usr/bin:/bin",
        "HOME": str(directory / "tmp" / "home"),
        "TMPDIR": str(directory / "tmp"),
        **_quiet(session),
        "CLAUDE_CODE_MAX_RETRIES": "1",
    }
    return command, environment


def launch(session: Session) -> tuple[list[str], dict[str, str]]:
    """Write a session's inputs and Claude Code's own settings under its folder; return the command
    and the environment its first turn starts with."""
    lab, directory = session.lab, session.directory
    if lab is None:
        return _single_shot(session)
    home = directory / HOME
    home.mkdir(parents=True, exist_ok=True)
    (directory / "tmp" / "home").mkdir(parents=True, exist_ok=True)
    _keychains(session, directory / "tmp" / "home")
    if lab.grader:
        # Claude Code tells its model why a call failed only from the reply's text.
        grader = {"command": lab.grader[0], "args": [*lab.grader[1:], "--error-text"]}
        (directory / "mcp.json").write_text(json.dumps({"mcpServers": {"grade": grader}}) + "\n")
    (directory / "settings.json").write_text(json.dumps(_settings(lab, directory), indent=2) + "\n")
    command = [
        executable(),
        "-p",
        *_UNBARE,
        "--output-format",
        "stream-json",
        "--verbose",
        "--model",
        session.model,
        "--effort",
        session.effort,
        "--system-prompt-file",
        str(directory / "charter.txt"),
        "--append-system-prompt-file",
        str(directory / "task-brief.txt"),
        *(("--mcp-config", str(directory / "mcp.json")) if lab.grader else ()),
        "--strict-mcp-config",
        "--tools",
        _TOOL_SET,
        *SANDBOX_OFF,
        "--settings",
        str(directory / "settings.json"),
        "--session-id",
        str(uuid.uuid4()),
    ]
    (directory / "command.json").write_text(json.dumps(command, indent=2) + "\n", encoding="utf-8")
    environment = {
        # Its shell shares its environment.
        **shell(lab, directory),
        **_quiet(session),
        "BASH_DEFAULT_TIMEOUT_MS": str(WAIT_MS),
        "BASH_MAX_TIMEOUT_MS": str(WAIT_MS),
    }
    return command, environment


def start(
    model: str | None, effort: str | None, persons: bool, directory: Path
) -> tuple[list[str], dict[str, str]]:
    """A lab's one launch of Claude Code: ``claude -p``, its permission checks off, its stream in
    JSON lines, its first message on stdin, at the ``model`` and ``effort`` its session names where
    it names them, on a session id of its own, what its person set up kept out on a folder that is
    ``persons`` (``IGNORED``); and its Bash tool's waits, which a command whose verb waits on its
    session (a ``grade``, a ``work``) is never cut by (``WAIT_MS``)."""
    command = [
        COMMAND,
        "-p",
        "--output-format",
        "stream-json",
        "--verbose",
        *SANDBOX_OFF,
        *(IGNORED if persons else ()),
        *(("--model", model) if model is not None else ()),
        *(("--effort", effort) if effort is not None else ()),
        "--session-id",
        str(uuid.uuid4()),
    ]
    return command, {"BASH_DEFAULT_TIMEOUT_MS": str(WAIT_MS), "BASH_MAX_TIMEOUT_MS": str(WAIT_MS)}


def provided(folder: Path, session: Session) -> dict[str, str]:
    """``folder``, a session's own, where Claude Code keeps what it writes, its settings denying its
    web tools where the session's lab's network reaches no host; and the variables that give it
    the provider this process's environment names (its base URL and key), keep it to that provider
    alone, hold it to a window of 200,000 tokens (``_quiet``), and, for a single-shot session
    through its ACP adapter (``rosa_local.acp``), one try of each request, as Codex's has."""
    base_url, key = _provider(session)
    if session.lab is not None and not session.lab.network.reach:
        denied = {"permissions": {"deny": ["WebSearch", "WebFetch"]}}
        (folder / "settings.json").write_text(json.dumps(denied, indent=2) + "\n")
    return {
        "ANTHROPIC_BASE_URL": base_url,
        "ANTHROPIC_API_KEY": key,
        "DISABLE_AUTOUPDATER": "1",
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        "DISABLE_TELEMETRY": "1",
        "DISABLE_ERROR_REPORTING": "1",
        "CLAUDE_CODE_DISABLE_FEATURE_FLAGS": "1",
        "CLAUDE_CODE_DISABLE_1M_CONTEXT": "1",
        **({"CLAUDE_CODE_MAX_RETRIES": "1"} if session.lab is None else {}),
    }


def model(session: Session) -> str:
    """The base URL of the model a session's turns call."""
    return LOGIN.model if session.signed_in else _provider(session)[0]


def listed(path: str, folder: Path) -> Listed:
    """Claude Code's version, as ``path --version`` says it, and the models Anthropic's published
    catalog of Claude Code names (``catalogued``), each with the oldest Claude Code that runs it.
    The catalog names no account, so ``folder`` is not read."""
    said = subprocess.run(
        [path, "--version"],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=_LISTING_SECONDS,
        check=True,
    )
    with urllib.request.urlopen(CATALOG, timeout=_LISTING_SECONDS) as response:
        document = json.loads(response.read())
    number = version(said.stdout)
    if number is None:
        raise ValueError(f"claude --version says no version: {said.stdout.strip()!r}")
    return Listed(
        number, catalogued(document), "the models Anthropic's catalog lists for Claude Code"
    )


def catalogued(document: Mapping[str, Any]) -> dict[str, str | None]:
    """Each model the catalog ``document`` names for Claude Code (its ``cc`` surface) on
    Anthropic's own API (``first_party``), with the oldest Claude Code that runs it."""
    return {
        model["id"]: model.get("min_claude_code_version")
        for entry in document["surfaces"]["cc"]["model_selector_config"]
        for model in entry["models"]
        if "first_party" in model.get("offered_on", ())
    }


def resume(command: list[str], thread: str) -> list[str]:
    """The command of a later turn of ``thread``: the first turn's, resuming it."""
    at = command.index("--session-id")
    return [*command[:at], "--resume", thread, *command[at + 2 :]]


def _stream(directory: Path) -> Iterator[Mapping[str, Any]]:
    events = directory / "events.jsonl"
    if events.is_file():
        for record in jsonl_records(events):
            if "document" in record:
                yield record["document"]


def thread_of(directory: Path) -> str | None:
    """The thread a session runs: the one its first turn named, None before one has."""
    return next(
        (
            event["session_id"]
            for event in _stream(directory)
            if event.get("type") == "system" and event.get("subtype") == "init"
        ),
        None,
    )


def failure(directory: Path) -> str | None:
    """The error that ended a session's last failed turn, as Claude Code said it, or None."""
    results = [event for event in _stream(directory) if event.get("type") == "result"]
    if not results or not results[-1].get("is_error"):
        return None
    return str(results[-1].get("result") or results[-1].get("subtype"))


def refusal(directory: Path) -> str | None:
    """The provider's momentary refusal that ended a session's last turn, as Claude Code said it,
    or None."""
    error = failure(directory)
    return error if error and _REFUSED.search(error) else None


def rollouts(directory: Path, home: str = HOME) -> list[Path]:
    """A session's files: its own, and a fork's copy of its parent's thread under its own id,
    written plain or compressed where its seal left them; in its home, or in ``home``, the folder
    of its own in the session's home that Claude Code's ACP adapter lays it (``rosa_local.acp``)."""
    return sorted(
        path
        for path in (directory / home / "projects").glob("*/*")
        if path.name.endswith((".jsonl", ".jsonl.zst")) and not path.name.startswith(".")
    )


def thread_files(home: Path, thread: str) -> list[Path]:
    """The files of ``thread`` in a Claude Code home, relative to it: its session file, in the
    folder of its lab's."""
    return sorted(path.relative_to(home) for path in (home / "projects").glob(f"*/{thread}.jsonl"))


def thread_file(name: str) -> bool:
    """Whether a file a session's folder names is one of its thread's: a session file."""
    return THREAD in name and Path(name).name.removesuffix(".zst").endswith(".jsonl")


def instructions(charter: str, brief: str) -> str:
    """The model instructions a lab is sent, as the decoder gives them: its blocks joined by a
    blank line, Claude Code's identity first, then the charter with the brief appended."""
    return f"{IDENTITY}\n\n{charter}\n\n{brief}"


def clear_caches(directory: Path) -> None:
    """Remove what a stopped session kept only as a cache, once its evidence is read: everything
    of its home but its session files."""
    for path in (directory / HOME).iterdir():
        if path.name == "projects":
            continue
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        else:
            path.unlink()


def assistant_text(directory: Path) -> str:
    return "".join(
        event["text"]
        for event in _events(directory)
        if event["kind"] == "message" and event["role"] == "assistant"
    )


# A cost-state's counts by model, as a response's usage gives them.
_COUNTS = (
    "inputTokens",
    "cacheReadInputTokens",
    "cacheCreationInputTokens",
    "outputTokens",
    "thinkingTokens",
)


def _counts(usage: Mapping[str, Any]) -> dict[str, int]:
    """A response's usage as a ``cost-state`` counts it."""
    details = usage.get("output_tokens_details") or {}
    return {
        "inputTokens": int(usage.get("input_tokens") or 0),
        "cacheReadInputTokens": int(usage.get("cache_read_input_tokens") or 0),
        "cacheCreationInputTokens": int(usage.get("cache_creation_input_tokens") or 0),
        "outputTokens": int(usage.get("output_tokens") or 0),
        "thinkingTokens": int(details.get("thinking_tokens") or 0),
    }


def _usage(counts: Mapping[str, int]) -> dict[str, int]:
    """Usage in our words: ``input_tokens`` is every token sent, Anthropic's uncached input with
    what was read from the cache and what was written to it."""
    read, written = counts["cacheReadInputTokens"], counts["cacheCreationInputTokens"]
    return {
        "input_tokens": counts["inputTokens"] + read + written,
        "cached_input_tokens": read,
        "cache_write_input_tokens": written,
        "output_tokens": counts["outputTokens"],
        "reasoning_output_tokens": counts["thinkingTokens"],
    }


_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def _milliseconds(timestamp: str | None) -> float | None:
    """A record's time, ISO 8601 with its zone, in milliseconds since the epoch."""
    if not timestamp:
        return None
    return (datetime.fromisoformat(timestamp) - _EPOCH) / timedelta(milliseconds=1)


def _typed(name: str, arguments: Mapping[str, Any]) -> str:
    """What the model typed in a call: the shell's command, an edit's new text, or else the
    tool's arguments as JSON."""
    if name in SHELLS:
        return str(arguments.get("command", ""))
    if name in WRITERS:
        return str(arguments.get("new_string", ""))
    return json.dumps(arguments, ensure_ascii=False)


def _text(content: Any) -> list[str]:
    """A message's or a tool result's text, part by part."""
    if isinstance(content, str):
        return [content]
    return [
        part.get("text", "")
        for part in content or ()
        if isinstance(part, dict) and part.get("type") == "text"
    ]


def decode(records, *, source, state=None):
    """The one decoder of a Claude Code session file, from wherever its records were read: the
    common view Codex's ``decode`` gives, with each record's place, and null for a fact Claude Code
    does not record (when a response's first item came, a command's process).

    A request is a message id: each of its blocks is a record, written together as it ends with
    the message's whole usage, and its ``usage`` follows its last block. A compaction's requests
    write no message: their usage is what the session's next ``cost-state`` adds past the messages
    since the last one, given as a ``usage`` of its own. Rows marked ``inherited`` are a fork's
    parent's and say nothing, but their last ``cost-state`` is where the fork's own begins.
    ``state`` keeps what that takes between reads of a file as it grows: the last ``cost-state``,
    the usage given since, the calls not yet answered and the instructions of each request shape."""
    state = {} if state is None else state
    pending: list[Any] = []

    def flush():
        if not pending:
            return
        base, identity, counts, model = pending
        pending.clear()
        if state.get("message") == identity:
            return  # an earlier read gave it
        state["message"] = identity
        since = state.setdefault("since", {}).setdefault(model, dict.fromkeys(_COUNTS, 0))
        for key in _COUNTS:
            since[key] += counts[key]
        yield {
            **base,
            "kind": "usage",
            "response_id": identity,
            "model": model,
            "usage": _usage(counts),
        }

    for record in records:
        if "document" not in record:
            yield from flush()
            yield {"kind": "diagnostic", "source": source, **record}
            continue
        row = record["document"]
        kind, message = row.get("type"), row.get("message") or {}
        inherited = bool(row.get("inherited"))
        answer = kind == "assistant" and not inherited and message.get("model") != _SYNTHETIC
        if not (answer and pending and pending[1] == message.get("id")):
            yield from flush()
        if row.get("timestamp"):
            state["at"] = row["timestamp"]
        base = {
            "source": source,
            "start": record["start"],
            "end": record["end"],
            "timestamp": row.get("timestamp") or state.get("at"),
        }
        if kind == "api-request-shape":
            system = "\n\n".join(_text((row.get("shape") or {}).get("system")))
            state.setdefault("shapes", {})[row.get("shapeHash")] = (
                len(system),
                hashlib.sha256(system.encode()).hexdigest(),
            )
        elif kind == "cost-state":
            counts = {
                model: {key: int(found.get(key) or 0) for key in _COUNTS}
                for model, found in (row.get("modelUsage") or {}).items()
            }
            for model, found in counts.items() if not inherited else ():
                before = state.get("counts", {}).get(model, {})
                given = state.get("since", {}).get(model, {})
                rest = {
                    key: max(found[key] - before.get(key, 0) - given.get(key, 0), 0)
                    for key in _COUNTS
                }
                if any(rest.values()):
                    yield {
                        **base,
                        "kind": "usage",
                        "response_id": f"cost-state@{record['start']}/{model}",
                        "model": model,
                        "usage": _usage(rest),
                    }
            state["counts"], state["since"] = counts, {}
        if inherited:
            continue
        if kind == "api-request":
            params = row.get("params") or {}
            shape = row.get("shapeHash")
            if shape != state.get("shape") and shape in state.get("shapes", {}):
                state["shape"] = shape
                characters, digest = state["shapes"][shape]
                yield {
                    **base,
                    "kind": "session",
                    "instructions_characters": characters or None,
                    "instructions_sha256": digest if characters else None,
                    "id": row.get("sessionId"),
                    "cli_version": row.get("version"),
                    "model_provider": None,
                }
            yield {**base, "kind": "input"}
            yield {
                **base,
                "kind": "context",
                "model": params.get("model"),
                "effort": (params.get("output_config") or {}).get("effort"),
                "context": {},
            }
        elif kind == "assistant" and not answer:
            for words in _text(message.get("content")):
                yield {
                    **base,
                    "kind": "native_notice",
                    "message": words,
                    "error_kind": "synthetic",
                    "classification": "unclassified",
                    "classification_basis": "Claude Code's own words in place of an answer",
                }
        elif kind == "assistant":
            yield from _answer(base, message, state)
            usage = _counts(message.get("usage") or {})
            pending[:] = [base, message.get("id"), usage, message.get("model")]
        elif kind == "user" and row.get("isCompactSummary"):
            summary = "".join(_text(message.get("content")))
            yield {
                **base,
                "kind": "compacted",
                "replacement_messages": None,
                "replacement": [(len(summary), summary[:64])],
                "summary_characters": len(summary),
                "summary_sha256": hashlib.sha256(summary.encode()).hexdigest(),
            }
        elif kind == "user":
            content = message.get("content")
            if words := _text(content):
                yield {**base, "kind": "message", "role": "user", "text": "".join(words)}
            for block in content if isinstance(content, list) else ():
                if isinstance(block, dict) and block.get("type") == "tool_result":
                    yield from _result(row, base, block, state)
        elif kind == "system" and row.get("subtype") == "api_error":
            error = row.get("error") or {}
            yield {
                **base,
                "kind": "transport_error",
                "error_kind": str(error.get("status") or "api_error"),
                "message": error.get("formatted") or error.get("message") or "",
            }
    yield from flush()


def _answer(base: dict[str, Any], message: Mapping[str, Any], state: dict[str, Any]):
    """An answer's blocks: what the model wrote, its thinking as Claude Code records it (a
    summary, or nothing where it withheld it) and each call it made."""
    for block in message.get("content") or ():
        if not isinstance(block, dict):
            continue
        if block.get("type") == "text":
            yield {**base, "kind": "message", "role": "assistant", "text": block["text"]}
        elif block.get("type") in {"thinking", "redacted_thinking"}:
            yield {**base, "kind": "summary", "text": block.get("thinking") or ""}
        elif block.get("type") == "tool_use":
            name, arguments = block.get("name") or "", block.get("input") or {}
            state.setdefault("calls", {})[block["id"]] = (name, arguments, base["timestamp"])
            yield {
                **base,
                "kind": "call",
                "call_id": block["id"],
                "name": name.removeprefix(_GRADE),
                "namespace": _GRADE.removesuffix("__") if name.startswith(_GRADE) else None,
                "arguments": _typed(name, arguments),
            }
        else:
            yield {**base, "kind": "unread", "what": f"assistant {block.get('type')}"}


_EXIT = re.compile(r"Exit code (\d+)")


def _result(
    row: Mapping[str, Any], base: dict[str, Any], block: Mapping[str, Any], state: dict[str, Any]
):
    """A tool's result: its reply, and what the call it answers did, by its tool: a command the
    shell ran, an edit, or a grade tool's operation."""
    parts = _text(block.get("content"))
    output = "".join(parts)
    identity, failed = block.get("tool_use_id"), bool(block.get("is_error"))
    yield {**base, "kind": "reply", "call_id": identity, "output": output, "parts": parts}
    name, arguments, called = state.get("calls", {}).pop(identity, ("", {}, None))
    timed = {
        **base,
        "item_id": identity,
        "item_type": name,
        "started_at_ms": _milliseconds(called),
        "completed_at_ms": _milliseconds(row.get("timestamp")),
    }
    if name in SHELLS:
        # A command that failed says its exit code; one that ran whole exited 0; one cut short
        # (a pause, its time limit) or refused said none.
        code = _EXIT.match(output) if failed else None
        result = row.get("toolUseResult")
        whole = not failed and isinstance(result, dict) and not result.get("interrupted")
        exit_code = int(code[1]) if code else 0 if whole else None
        yield {
            **timed,
            "kind": "command",
            "command": arguments.get("command"),
            "cwd": row.get("cwd"),
            "exit_code": exit_code,
            "duration": None,
            "process_id": None,
            "output_characters": len(output),
        }
        # Each verb of the lab's it ran, as a grade tool's call reads, by what it printed.
        for operation in lab_cli.operations(
            command_line(arguments.get("command")), output, exit_code != 0
        ):
            yield {**timed, "kind": "operation", "call_id": identity, **operation}
    elif name in WRITERS and not failed:
        # An edit is kept as its digest and size, the way call text is.
        edit = json.dumps(arguments, ensure_ascii=False)
        yield {
            **timed,
            "kind": "patch",
            "sha256": hashlib.sha256(edit.encode()).hexdigest(),
            "characters": len(edit),
        }
    elif name.startswith(_GRADE):
        structured = (row.get("mcpMeta") or {}).get("structuredContent")
        yield {
            **timed,
            "kind": "operation",
            "call_id": identity,
            "tool": name.removeprefix(_GRADE),
            "arguments": dict(arguments),
            "result": {
                "content": [{"type": "text", "text": part} for part in parts],
                **({} if structured is None else {"structuredContent": structured}),
            },
            "error": output if failed else None,
        }


def command_line(command: Any) -> str:
    """A decoded command as its shell was given it, which is how Claude Code records it; what a
    malformed call gave in its place is no command."""
    return command if isinstance(command, str) else ""


def typed_text(call: Mapping[str, Any]) -> str:
    """What a decoded call typed, as it was typed: its arguments are the model's text."""
    return str(call.get("arguments") or "")


def typed_commands(call: Mapping[str, Any]) -> list[str]:
    """The shell command a decoded call ran: a shell call's own."""
    return [str(call.get("arguments") or "")] if call.get("name") in SHELLS else []


def typed_posts(call: Mapping[str, Any]) -> list[str]:
    """What a decoded call posted on the board: each ``post`` its command ran, or, in a session
    sealed before a lab's verbs were commands, a post call's text."""
    if call.get("name") in SHELLS:
        return [post for command in typed_commands(call) for post in lab_cli.posted(command)]
    if call.get("namespace") != _GRADE.removesuffix("__") or call.get("name") != "post":
        return []
    try:
        return [str(json.loads(str(call.get("arguments") or "")).get("text") or "")]
    except (ValueError, AttributeError):
        return []


def reply_part(part: str, call: Mapping[str, Any] | None) -> tuple[str, str]:
    """What a part of a reply is, as ``codex.reply_part`` says, read by the call it answers: a
    shell call's reply is what its command printed, a grade tool's its result's JSON (the board's
    text under ``board``), an edit's Claude Code's own line, and a read the file it read."""
    name = None if call is None else call.get("name")
    if name in SHELLS:
        return "shell", part
    if name in WRITERS:
        return "plumbing", part
    if call is not None and call.get("namespace") == _GRADE.removesuffix("__"):
        try:
            result = json.loads(part)
        except ValueError:
            return "plumbing", part
        if isinstance(result, dict) and isinstance(result.get("board"), str):
            return "board", result["board"]
        return (
            "results" if isinstance(result, dict) and "request_id" in result else "plumbing"
        ), part
    return "text", part


def _events(directory: Path):
    """What a session's files say, through the one decoder."""
    return common_events([(str(path.relative_to(directory)), path) for path in rollouts(directory)])


def _lab_resources(directory: Path) -> dict[str, Any]:
    """A lab's resources, unknown where a full disk emptied the file: the session files still
    count."""
    try:
        return {"lab_resources": json.loads((directory / "lab-resources.json").read_text())}
    except (FileNotFoundError, ValueError):
        return {}


def read_evidence(directory: Path, home: str = HOME) -> dict[str, Any]:
    """Reduce a session's files once, in its ``home`` (``rollouts``), through the decoder, into the
    evidence document every program's has. Its usage is its responses' and its compactions'
    (``decode``): what its last ``cost-state`` holds past its parent's, and the responses of a turn
    still going on."""
    diagnostics: list[dict[str, Any]] = []
    files = rollouts(directory, home)
    primary = thread_of(directory)
    session_ids: set[str] = set()
    settings: set[tuple[str, str | None]] = set()
    primary_settings: set[tuple[str, str | None]] = set()
    responses: dict[str, dict[str, int]] = {}
    times: dict[str, str] = {}
    models: set[str] = set()
    calls: set[str] = set()
    summaries: list[str] = []
    opaque = 0
    for path in files:
        name = str(path.relative_to(directory))
        for event in decode(jsonl_records(path), source=name):
            kind = event["kind"]
            if kind == "diagnostic":
                found = {key: event[key] for key in event if key not in ("kind", "source")}
                diagnostics.append({"artifact": name, **found})
            elif kind == "session" and event["id"]:
                session_ids.add(event["id"])
            elif kind == "context":
                settings.add((event["model"], event["effort"]))
                if path.name.split(".")[0] == primary:
                    primary_settings.add((event["model"], event["effort"]))
            elif kind == "usage":
                responses[event["response_id"]] = event["usage"]
                times[event["response_id"]] = event["timestamp"]
                models.add(event["model"])
            elif kind == "call":
                calls.add(event["call_id"])
            elif kind == "summary" and event["text"]:
                summaries.append(event["text"])
            elif kind == "summary":
                opaque += 1
    keys = ("input_tokens", "cached_input_tokens", "cache_write_input_tokens", "output_tokens")
    usage = (
        {
            key: sum(value[key] for value in responses.values())
            for key in (*keys, "reasoning_output_tokens")
        }
        if responses
        else None
    )

    def listed(found: set[tuple[str, str | None]]) -> list[dict[str, str | None]]:
        return [
            {"model": model, "reasoning_effort": effort}
            for model, effort in sorted(found, key=lambda item: (item[0], item[1] or ""))
        ]

    return {
        **_lab_resources(directory),
        "primary_session_id": primary,
        "native_session_ids": sorted(session_ids),
        "observed_model_settings": listed(settings),
        "observed_primary_model_settings": listed(primary_settings),
        "usage_models": sorted(models),
        "rollouts": [str(path.relative_to(directory)) for path in files],
        "response_usage": responses,
        "response_times": times,
        "usage": usage,
        "num_total_queries": len(responses) if responses else None,
        "num_tool_calls": len(calls) if files else None,
        "reasoning_summary": "\n\n".join(summaries) if summaries else None,
        "opaque_reasoning_items": opaque if files else None,
        # Claude Code never returns a model's thinking whole, only its summaries.
        "plaintext_reasoning_characters": 0 if files else None,
        "native_evidence_diagnostics": diagnostics,
    }


@cache
def check_single_shot(model: str, effort: str) -> None:
    """Run Claude Code once against a local capture server, with no model call, and compare its
    request with ours and its own words beside them: the billing header, its identity and our
    instructions as the system prompt, then our message and its environment block, with no tools
    and our effort.

    Raises ``ClaudeCodeRequestError`` naming every difference."""
    require_model(model, effort)
    captured: list[dict[str, Any]] = []

    class Capture(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
            body = self.rfile.read(int(self.headers.get("content-length", 0)))
            captured.append(json.loads(body))
            answer = (
                b'{"type": "error", "error": {"type": "invalid_request_error", "message": "check"}}'
            )
            self.send_response(400)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(answer)))
            self.end_headers()
            self.wfile.write(answer)

        def log_message(self, *_args: object) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Capture)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with tempfile.TemporaryDirectory(prefix="claude-request-check-") as temporary:
            provider = Provider(f"http://127.0.0.1:{server.server_address[1]}", "unused", False)
            session = Session(
                Path(temporary),
                model,
                effort,
                _CHECK_PROMPT,
                instructions=_CHECK_INSTRUCTIONS,
                provider=provider,
            )
            write_texts(session)
            command, environment = _single_shot(session)
            subprocess.run(
                command,
                input=_CHECK_PROMPT,
                capture_output=True,
                text=True,
                env=environment,
                cwd=temporary,
                timeout=120,
                check=False,
            )
    finally:
        server.shutdown()
        server.server_close()
    if differences := _request_differences(captured, model=model, effort=effort):
        raise ClaudeCodeRequestError(
            f"Claude Code's single-shot request to {model} at {effort} is not ours with its own "
            "words: " + "; ".join(differences)
        )


def _texts(content: Any) -> list[str]:
    """The texts of a request's message or system prompt, a string or its blocks."""
    if isinstance(content, str):
        return [content]
    return [block.get("text", "") for block in content or ()]


def _request_differences(captured: list[dict[str, Any]], *, model: str, effort: str) -> list[str]:
    if not captured:
        return ["Claude Code sent no request"]
    request = captured[0]
    found: list[str] = []
    if request.get("model") != model:
        found.append(f"model is {request.get('model')!r}")
    if request.get("tools"):
        found.append(f"it carries tools {[tool.get('name') for tool in request['tools']]}")
    system = _texts(request.get("system"))
    if (
        len(system) != 3
        or not system[0].startswith(f"{BILLING}:")
        or system[1:] != [AGENT_IDENTITY, _CHECK_INSTRUCTIONS]
    ):
        found.append(
            f"its system prompt is {len(system)} blocks, not its header and identity, then ours"
        )
    messages = [
        (message.get("role"), _texts(message.get("content"))) for message in request["messages"]
    ]
    if (
        len(messages) != 2
        or messages[0] != ("user", [_CHECK_PROMPT])
        or messages[1][0] != "system"
        or len(messages[1][1]) != 1
        or not messages[1][1][0].startswith(ENVIRONMENT)
    ):
        found.append(
            f"its messages are {[role for role, _texts in messages]}, not ours then its environment"
        )
    if request.get("output_config") != {"effort": effort}:
        found.append(f"its effort is {request.get('output_config')}")
    return found


# What Claude Code provides, as the one record a session program is (``adapter.Adapter``).
# Claude Code over ACP, which its labs start as while the run's own sessions run its own launch
# (``Adapter.acp``): the ACP project's adapter, `claude-agent-acp` (0.114.0), which its person
# installs beside Claude Code, and a run's machine is given with it, and which runs the Claude Code
# this computer has (`CLAUDE_CODE_EXECUTABLE`, else its own), on the login of `CLAUDE_CONFIG_DIR`,
# in its mode with no permission checks, its Bash tool's waits as its one launch sets them
# (``WAIT_MS``). It takes a model's whole name, as it names it among its own. What keeps its
# person's own setup out is the settings it opens a session with: none of the user's, the project's
# or the folder's, and no MCP server but those its client gives it (`strictMcpConfig`), since those
# connected to their claude.ai account are no settings' (Slack, Notion, a calendar); and what gives
# a session no tools, none of Claude Code's own tools, its sub-agents (`Agent`) among them, and no
# such server either, as its own launch's single-shot session has `--strict-mcp-config`.
ACP = acp.Harness(
    name=NAME,
    command="claude-agent-acp",
    serve=(),
    prefix="",
    login=LOGIN,
    ignored=acp.Ignored(
        meta={"claudeCode": {"options": {"settingSources": [], "strictMcpConfig": True}}}
    ),
    mode="bypassPermissions",
    asking="default",
    toolless=acp.Ignored(meta={"claudeCode": {"options": {"tools": [], "strictMcpConfig": True}}}),
    install="npm install -g @agentclientprotocol/claude-agent-acp",
    runs=("CLAUDE_CODE_EXECUTABLE", COMMAND),
    thread=THREAD.removeprefix(f"{HOME}/"),
    # Its harness's, and its adapter's own: a program Bun built, which says so to what it starts.
    shell=(*SHELL, "BUN_ENABLE_CRASH_REPORTING"),
    provided=provided,
    environment=lambda model, effort, persons, tools, directory: {
        "BASH_DEFAULT_TIMEOUT_MS": str(WAIT_MS),
        "BASH_MAX_TIMEOUT_MS": str(WAIT_MS),
    },
)
ADAPTER = Adapter(
    name=NAME,
    command=COMMAND,
    prefix=PREFIX,
    require_model=require_model,
    launch=launch,
    start=start,
    provided=provided,
    resume=resume,
    thread_of=thread_of,
    refusal=refusal,
    failure=failure,
    model=model,
    sandbox_off=SANDBOX_OFF,
    home=HOME,
    inputs=INPUTS,
    shell=SHELL,
    single_shot=check_single_shot,
    reachable=None,
    thread=THREAD,
    kept=KEPT,
    clear_caches=clear_caches,
    thread_files=thread_files,
    login=LOGIN,
    listed=listed,
    decode=decode,
    rollouts=rollouts,
    thread_file=thread_file,
    instructions=instructions,
    assistant_text=assistant_text,
    read_evidence=read_evidence,
    typed_text=typed_text,
    typed_commands=typed_commands,
    typed_posts=typed_posts,
    reply_part=reply_part,
    command_line=command_line,
    shells=SHELLS,
    writers=WRITERS,
    waits=WAITS,
    script=None,
    provider="anthropic",
    words=(
        Words(
            "identity",
            "as the first block of the model instructions of every request, before the charter "
            "with the brief appended",
            IDENTITY,
        ),
        Words(
            "billing",
            "as a line before the model instructions of every request, which its records leave out",
            BILLING,
        ),
        Words(
            "summary",
            "as a compaction's summary of the thread, under the opening it gives it, naming the "
            "file of the whole thread it was made from",
            SUMMARY,
        ),
        Words("refused", "as the reply to a call a pause cut", CUT),
        Words("refused", "as the reply to a call its rules refused", DENIED),
        Words(
            "violations",
            "at the end of the reply to a shell command its sandbox refused something in",
            VIOLATIONS,
        ),
    ),
    acp=acp.adapter(ACP),
)


__all__ = [
    "ADAPTER",
    "ClaudeCodeRequestError",
    "ClaudeCodeUnavailable",
    "HOME",
    "executable",
]
