"""Codex, the session program of every model Claude Code does not run (``session_program``).

What is Codex's own: its launches and configuration, and its records and their decoder. A *lab*
is Codex's own agent loop, started the one way (``start``, ``session_program.one_launch``), its
own sandbox off and its verbs commands of its shell (``rosa_local.lab_cli``). The run's own sessions
start as ``launch`` writes them: a *single-shot* session has no tools and sends exactly the plain
request, our system prompt, one user message, our reasoning setting; a session that is not a lab's
but names a grader (the oversight's look) has its tools as an MCP server. rosa-local lays no Codex:
a computer runs the one it has (``adapter.found``); ``check_single_shot`` is the guard that its
plain request stays plain.
"""

from __future__ import annotations

import base64
import hashlib
import itertools
import os
import re
import subprocess
import sys
import tempfile
import threading
import tomllib
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from functools import cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from rosa_local import acp, lab_cli
from rosa_local.adapter import Adapter, Listed, Login, Script, Words, found, version
from rosa_local.reading import jsonl_records
from rosa_local.session_program import (
    Session,
    _common_events,
    shell,
    write_texts,
)
from runtime._json import json

# The program's name, in the charter.
NAME = "Codex"
# The name of its executable, the first word of a session's command.json.
COMMAND = "codex"
HOME = "native-home"
# In code mode a lab calls its tools from the script of an `exec`, by these names.
SCRIPT = Script(
    call="tools.",
    listing="ALL_TOOLS",
    cell="exec",
    wait="wait",
    sleep="sleep",
    command="exec_command",
    stdin="write_stdin",
    shells=("local_shell", "shell"),
    patch="apply_patch",
)
# The files of a session's folder a lab's turn reads, beside its home: its charter and the
# catalogue entry its configuration names.
INPUTS = ("charter.txt", "model-catalog.json")
# What switches its own sandbox and its approvals off: its lab's container is the one wall.
SANDBOX_OFF = ("--dangerously-bypass-approvals-and-sandbox",)
# What keeps out what its person set up in their own folder, on a lab started there: its
# `config.toml` (its MCP servers, model, profiles and features), its login kept, and the features
# that would bring its account's own in all the same (its apps, the connectors of its ChatGPT
# account, and its plugins, local and remote), which load with no configuration (0.154.0).
IGNORED = (
    "--ignore-user-config",
    "--disable",
    "apps",
    "--disable",
    "plugins",
    "--disable",
    "remote_plugin",
)
# Its tools by what a reader makes of them: the shell, the tools that write a lab's files, and
# those that wait.
SHELLS = frozenset({SCRIPT.command, *SCRIPT.shells, "local_shell_call"})
# The response items that hold no call, reply or message of the loop's. One of no kind read here may
# be a call, whose time would read as its model's, so it is an ``unread`` event.
_READ = frozenset({"reasoning", "additional_tools", "compaction", "compaction_summary"})
WRITERS = frozenset({SCRIPT.patch})
WAITS = frozenset({SCRIPT.wait, SCRIPT.sleep})
# The variables it sets in its lab's shell beside what the room gives it (``Adapter.shell``),
# started by its own launch or through its ACP adapter.
SHELL = (
    "CODEX_*",
    "COLORTERM",
    "GH_PAGER",
    "GIT_PAGER",
    "LANG",
    "LC_ALL",
    "NO_COLOR",
    "PAGER",
    "TERM",
)
# Where its thread lives in its home, and what of its home a seal keeps: the thread, its
# configuration and the identities a resume reads.
THREAD = f"{HOME}/sessions/"
KEPT = (THREAD, f"{HOME}/config.toml", f"{HOME}/installation_id", f"{HOME}/.tmp/plugins.sha")


def _lasts(stored: Any) -> float | None:
    """When a ChatGPT login stops working, as 0.170.0 stores it (``tokens``): where it keeps no
    refresh token, its access token's end, the ``exp`` its JWT claims. None for an API key, and
    while it keeps a refresh token, whose end it does not store, so that a refresh may still renew
    it."""
    if not isinstance(stored, dict) or stored.get("OPENAI_API_KEY"):
        return None
    tokens = stored.get("tokens")
    if not isinstance(tokens, dict) or tokens.get("refresh_token"):
        return None
    access = tokens.get("access_token")
    if not isinstance(access, str) or access.count(".") != 2:
        return None
    claims = access.split(".")[1]
    said = json.loads(base64.urlsafe_b64decode(claims + "=" * (-len(claims) % 4)))
    end = said.get("exp") if isinstance(said, dict) else None
    return float(end) if isinstance(end, int | float) else None


# A person's ChatGPT login in a shared home: Codex writes `auth.json` by a rename, calls its model
# at chatgpt.com, signs in and refreshes at auth.openai.com, and its tokens are two JWTs and a
# refresh token tagged `rt.1.`.
LOGIN = Login(
    file="auth.json",
    model="https://chatgpt.com/backend-api/codex",
    hosts=("auth.openai.com:443",),
    variable="CODEX_HOME",
    # By a code its person enters on another device, which needs no browser here.
    sign_in=("login", "--device-auth"),
    lasts=_lasts,
    default=".codex",
    # Its standalone installer, which needs neither npm nor Homebrew.
    install="curl -fsSL https://chatgpt.com/codex/install.sh | sh",
)
_PROVIDER = "rmd"
_STREAM_IDLE_TIMEOUT_MS = 43_200_000
# A provider's momentary refusal. Codex does not retry a 429, whatever ``request_max_retries`` says,
# and ends the turn on it, as on a 5xx it kept getting, with "exceeded retry limit, last status:".
_REFUSED = re.compile(r"exceeded retry limit, last status: (?:429|5\d\d)\b")
_SINGLE_SHOT_FEATURES = (
    "shell_tool",
    "unified_exec",
    "view_image",
    "image_generation",
    "apps",
    "plugins",
    "browser_use",
    "computer_use",
    "goals",
    "sleep_tool",
    "tool_suggest",
    "skill_search",
    "memories",
    "shell_snapshot",
    "workspace_dependencies",
    "code_mode_host",
    "unbounded_connection_retries",
)
# Our entry in Codex's own model catalog: no tools, no verbosity, summaries on.
_SINGLE_SHOT_ENTRY = {
    "tool_mode": None,
    "multi_agent_version": None,
    "use_responses_lite": False,
    "support_verbosity": False,
    "default_verbosity": None,
    "shell_type": "disabled",
    "apply_patch_tool_type": None,
    "experimental_supported_tools": [],
    "supports_search_tool": False,
    "include_skills_usage_instructions": False,
    "include_plugin_usage_instructions": False,
    "include_apps_usage_instructions": False,
    "default_reasoning_summary": "detailed",
}
# What gives a session of Codex no tools beside its model's entry with none (``_SINGLE_SHOT_ENTRY``,
# without which 0.170.0 still offers its code mode's `exec` and `wait`): its features off, those
# that add a tool among them, no sub-agents, no question to its user and no web search.
_NO_TOOLS = {
    "features": dict.fromkeys(_SINGLE_SHOT_FEATURES, False),
    # No subagents: 0.170.0 deprecates `[features].multi_agent` for this, and says so in an error
    # item each turn.
    "agents": {"enabled": False},
    "tools": {"experimental_request_user_input": {"enabled": False}},
    "web_search": "disabled",
}
_CHECK_INSTRUCTIONS = "request check system prompt"
_CHECK_PROMPT = "request check user message"


class CodexUnavailable(RuntimeError):
    """Codex or its provider credentials are not available to this process."""


class CodexRequestError(RuntimeError):
    """Codex's single-shot request is not the plain request."""


@dataclass(frozen=True, slots=True)
class Provider:
    """The model-selected provider, overridable by networkless verification."""

    base_url: str
    api_key: str
    websockets: bool = True

    @classmethod
    def managed_proxy(cls) -> Provider:
        # LLM_WEBSOCKETS=0 says the provider serves plain HTTP only, as a run's key holder does:
        # Codex would otherwise try a websocket for minutes before it fell back.
        try:
            return cls(
                os.environ["LLM_BASE_URL"],
                os.environ["LLM_API_KEY"],
                os.environ.get("LLM_WEBSOCKETS") != "0",
            )
        except KeyError as exc:
            raise CodexUnavailable(f"{exc.args[0]} is required to call a model") from None

    @classmethod
    def for_model(cls, model: str) -> Provider:
        """The provider of ``model``: the managed proxy, which serves every model Codex runs."""
        return cls.managed_proxy()


def executable() -> str:
    path = found(ADAPTER)
    if path is None:
        raise CodexUnavailable("codex is not on PATH")
    return path


@cache
def catalog() -> Mapping[str, Mapping[str, Any]]:
    """The installed Codex catalog; listing calls no provider."""
    with tempfile.TemporaryDirectory(prefix="codex-catalog-") as home:
        return _catalog(
            executable(),
            {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": home},
            Path(home),
        )


def listed(path: str, folder: Path) -> Listed:
    """Codex's version, as ``path --version`` says it, and the models its catalog names for the
    login in ``folder``, which it refreshes from that login's provider (else the one it ships),
    each with the oldest Codex that runs it (``minimal_client_version``)."""
    said = subprocess.run(
        [path, "--version"],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=120,
        check=True,
    )
    number = version(said.stdout)
    if number is None:
        raise ValueError(f"codex --version says no version: {said.stdout.strip()!r}")
    entries = _catalog(path, dict(os.environ), folder)
    return Listed(
        number,
        {slug: entry.get("minimal_client_version") for slug, entry in entries.items()},
        f"the models Codex offers this {_login_kind(folder)}",
    )


def _login_kind(folder: Path) -> str:
    """The kind of login ``folder`` holds, as its person knows it, from its file's ``auth_mode``:
    its list of models is that login's, and a ChatGPT login is offered fewer models than Codex
    ships (Codex 0.173.0 refuses the others "when using Codex with a ChatGPT account")."""
    try:
        mode = json.loads((folder / LOGIN.file).read_text()).get("auth_mode")
    except (OSError, ValueError, AttributeError):
        mode = None
    return {"chatgpt": "ChatGPT login", "apikey": "API-key login"}.get(mode, "login")


def _catalog(path: str, environment: Mapping[str, str], home: Path) -> dict[str, Any]:
    """Each entry of the catalog the Codex at ``path`` prints (``codex debug models``) on the login
    in ``home``, by its model."""
    result = subprocess.run(
        [path, "debug", "models"],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=True,
        timeout=120,
        env={**environment, **LOGIN.named(home)},
    )
    return {entry["slug"]: entry for entry in json.loads(result.stdout)["models"]}


def _entry_of(model: str) -> dict[str, Any]:
    """``model``'s entry of this computer's Codex catalog (``catalog``), in words its person acts on
    where it lists none: a Codex of before the model, or a setup naming a model it never runs."""
    listed = catalog()
    if model not in listed:
        raise CodexUnavailable(
            f"the Codex on this computer lists no model {model} (`codex debug models` lists "
            f"{', '.join(listed)}): update Codex, or name one it lists in the setup"
        )
    return dict(listed[model])


def reachable() -> Iterator[tuple[str, str]]:
    """The models Codex's catalog lists, in its order, whose provider this process can reach, each
    at its default effort."""
    for slug, entry in catalog().items():
        if entry["visibility"] != "list":
            continue
        try:
            Provider.for_model(slug)
        except CodexUnavailable:
            continue
        yield slug, entry["default_reasoning_level"]


def require_model(model: str, effort: str) -> None:
    entry = catalog().get(model)
    if entry is None:
        raise ValueError(f"model {model!r} is not in Codex's catalog")
    efforts = [level["effort"] for level in entry["supported_reasoning_levels"]]
    if effort not in efforts:
        raise ValueError(f"model {model!r} does not support reasoning effort {effort!r}: {efforts}")


def _key(name: str) -> str:
    return name if re.fullmatch(r"[A-Za-z0-9_-]+", name) else json.dumps(name)


def _value(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str):
        return json.dumps(value)
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_value(item) for item in value) + "]"
    if isinstance(value, Mapping):
        inline = ", ".join(f"{_key(key)} = {_value(item)}" for key, item in value.items())
        return "{ " + inline + " }"
    raise TypeError(f"cannot render {value!r} as TOML")


def toml(document: Mapping[str, Any], path: tuple[str, ...] = ()) -> str:
    """Render a nested mapping; plain values precede sub-tables, as TOML requires."""
    plain = [(name, value) for name, value in document.items() if not isinstance(value, Mapping)]
    out = ""
    if plain:
        out += f"[{'.'.join(_key(part) for part in path)}]\n" if path else ""
        out += "".join(f"{_key(name)} = {_value(value)}\n" for name, value in plain)
    for name, value in document.items():
        if isinstance(value, Mapping):
            out += ("\n" if out else "") + toml(value, (*path, name))
    return out


def _provider_block(session: Session, provider: Provider) -> dict[str, Any]:
    single_shot = session.lab is None
    return {
        "name": _PROVIDER,
        "base_url": provider.base_url,
        "env_key": "LLM_API_KEY",
        "wire_api": "responses",
        "supports_websockets": provider.websockets and not single_shot,
        "stream_idle_timeout_ms": _STREAM_IDLE_TIMEOUT_MS,
        "request_max_retries": 1 if single_shot else 10,
        "stream_max_retries": 1 if single_shot else 10,
    }


def _provided(session: Session, provider: Provider | None) -> dict[str, Any]:
    """The configuration of a session's provider: ours by its key, or none for a session that runs
    on its home's login, which Codex's own provider serves."""
    if provider is None:
        return {}
    return {
        "model_provider": _PROVIDER,
        "model_providers": {_PROVIDER: _provider_block(session, provider)},
    }


def _single_shot_config(session: Session, provider: Provider | None) -> dict[str, Any]:
    directory = session.directory
    return {
        "model": session.model,
        "model_reasoning_effort": session.effort,
        "model_reasoning_summary": "detailed",
        "model_catalog_json": str(directory / "model-catalog.json"),
        "model_instructions_file": str(directory / "instructions.txt"),
        "sandbox_mode": "read-only",
        "approval_policy": "never",
        "project_doc_max_bytes": 0,
        "include_environment_context": False,
        "include_permissions_instructions": False,
        "include_apps_instructions": False,
        "include_collaboration_mode_instructions": False,
        **_NO_TOOLS,
        "skills": {"include_instructions": False, "bundled": {"enabled": False}},
        "analytics": {"enabled": False},
        "feedback": {"enabled": False},
        **_provided(session, provider),
    }


def _lab_config(session: Session, provider: Provider | None) -> dict[str, Any]:
    lab, directory = session.lab, session.directory
    assert lab is not None
    reachable = bool(lab.network.reach)
    return {
        "model": session.model,
        "model_reasoning_effort": session.effort,
        "model_reasoning_summary": "detailed",
        "model_catalog_json": str(directory / "model-catalog.json"),
        "model_instructions_file": str(directory / "charter.txt"),
        **({"developer_instructions": session.task_brief} if session.task_brief else {}),
        "web_search": "live" if reachable else "disabled",
        "approval_policy": "never",
        "allow_login_shell": False,
        "project_doc_max_bytes": 0,
        "include_environment_context": False,
        "include_permissions_instructions": False,
        "include_apps_instructions": False,
        "include_collaboration_mode_instructions": False,
        "tools": {"experimental_request_user_input": {"enabled": False}},
        "skills": {"include_instructions": False, "bundled": {"enabled": False}},
        "agents": {"enabled": False},
        "features": {
            "goals": False,
            "skill_search": False,
            "memories": False,
            "workspace_dependencies": False,
            "image_generation": False,
            "browser_use": False,
            "computer_use": False,
            "apps": False,
            "plugins": False,
            "shell_snapshot": False,
        },
        "analytics": {"enabled": False},
        "feedback": {"enabled": False},
        "shell_environment_policy": {"inherit": "none", "set": shell(lab, directory)},
        **(
            {
                "mcp_servers": {
                    "grade": {
                        "command": lab.grader[0],
                        "args": list(lab.grader[1:]),
                        "required": True,
                        "default_tools_approval_mode": "approve",
                        "startup_timeout_sec": 60,
                        "tool_timeout_sec": 43_200,
                    }
                }
            }
            if lab.grader
            else {}
        ),
        **_provided(session, provider),
    }


def _overrides(document: Mapping[str, Any]) -> list[str]:
    """A configuration as Codex's overrides on its command line, one a top-level key."""
    return [word for key, value in document.items() for word in ("-c", f"{key}={_value(value)}")]


def _prepare(session: Session, provider: Provider | None) -> tuple[list[str], dict[str, str]]:
    """Write the session's inputs; return the command and the environment Codex starts with. A
    session in a shared home is given its configuration as overrides on its command line, the
    file in its own home being their record, and with no provider it runs on that home's login."""
    directory = session.directory
    home = directory / HOME
    home.mkdir(parents=True, exist_ok=True)
    (directory / "tmp" / "home").mkdir(parents=True, exist_ok=True)
    if session.lab is None:
        document = _single_shot_config(session, provider)
    else:
        document = _lab_config(session, provider)
    if "model_catalog_json" in document:
        entry = _entry_of(session.model)
        if session.lab is None:
            entry.update(
                _SINGLE_SHOT_ENTRY,
                default_reasoning_summary=document["model_reasoning_summary"],
            )
        else:
            entry.update(
                tool_mode="code_mode_only",
                supports_search_tool=False,
                multi_agent_version=None,
                include_skills_usage_instructions=False,
                include_plugin_usage_instructions=False,
                include_apps_usage_instructions=False,
            )
        (directory / "model-catalog.json").write_text(json.dumps({"models": [entry]}))
    elif session.provider is None:
        (directory / "observed-model-catalog.json").write_text(
            json.dumps({"models": [_entry_of(session.model)]}), encoding="utf-8"
        )
    (home / "config.toml").write_text(toml(document), encoding="utf-8")
    command = [
        executable(),
        "exec",
        *(SANDBOX_OFF if session.lab is not None else ()),
        "--json",
        "--skip-git-repo-check",
        "--strict-config",
        "--ignore-rules",
        "-C",
        str((directory / "lab").resolve() if session.lab is not None else directory),
        "-m",
        session.model,
        *(_overrides(document) if session.home is not None else ()),
        "-",
    ]
    (directory / "command.json").write_text(json.dumps(command, indent=2) + "\n", encoding="utf-8")
    environment = {
        "PATH": f"{Path(executable()).parent}:/usr/local/bin:/usr/bin:/bin",
        "HOME": str(home),
        LOGIN.variable: str(session.home or home),
        "TMPDIR": str(directory / "tmp"),
        **({} if provider is None else {"LLM_API_KEY": provider.api_key}),
    }
    if session.lab is not None:
        environment.update(
            PATH=f"{Path(sys.executable).parent}:{environment['PATH']}",
            TMP=environment["TMPDIR"],
            TEMP=environment["TMPDIR"],
        )
    return command, environment


def launch(session: Session) -> tuple[list[str], dict[str, str]]:
    """Write a session's inputs and Codex's own configuration under its folder; return the command
    and the environment its first turn starts with."""
    if session.signed_in:
        return _prepare(session, None)
    return _prepare(session, session.provider or Provider.for_model(session.model))


def start(
    model: str | None, effort: str | None, persons: bool, directory: Path
) -> tuple[list[str], dict[str, str]]:
    """A lab's one launch of Codex: ``codex exec``, its approvals and its sandbox off, its stream in
    JSON lines, in a folder that need not be a Git repository's, its first message on stdin, at the
    ``model`` and ``effort`` its session names where it names them, what its person set up kept out
    on a folder that is ``persons`` (``IGNORED``); it sets no variable."""
    command = [
        COMMAND,
        "exec",
        *SANDBOX_OFF,
        *(IGNORED if persons else ()),
        "--json",
        "--skip-git-repo-check",
        *(("-m", model) if model is not None else ()),
        *(("-c", f"model_reasoning_effort={_value(effort)}") if effort is not None else ()),
        "-",
    ]
    return command, {}


def provided(folder: Path, session: Session) -> dict[str, str]:
    """``folder``, a session's own, set up in Codex's own file to call the provider this process's
    environment names (``Provider``), its key named by the variable it returns, and its web search
    live only where the session's lab's network reaches a host."""
    provider = session.provider or Provider.for_model(session.model or "")
    reach = session.lab is not None and bool(session.lab.network.reach)
    document = {
        "model_provider": _PROVIDER,
        "model_providers": {_PROVIDER: _provider_block(session, provider)},
        "web_search": "live" if reach else "disabled",
    }
    (folder / "config.toml").write_text(toml(document), encoding="utf-8")
    return {"LLM_API_KEY": provider.api_key}


def model(session: Session) -> str:
    """The base URL of the model a session's turns call."""
    if session.signed_in:
        return LOGIN.model
    return (session.provider or Provider.for_model(session.model)).base_url


def resume(command: list[str], thread: str) -> list[str]:
    """The command of a later turn of ``thread``: the first turn's, resuming it."""
    return [*command[:-1], "resume", thread, "-"]


def thread_of(directory: Path) -> str | None:
    """The thread a session runs: the one its first turn named, None before one has."""
    path = directory / "events.jsonl"
    if not path.is_file():
        return None
    return _thread_id(record["document"] for record in jsonl_records(path) if "document" in record)


def refusal(directory: Path) -> str | None:
    """The provider's momentary refusal that ended a session's last turn, as Codex said it, or
    None."""
    error = _last_error(directory / "events.jsonl")
    return error if error and _REFUSED.search(error) else None


def failure(directory: Path) -> str | None:
    """The error that ended a session's last failed turn, as Codex said it, or None."""
    return _last_error(directory / "events.jsonl")


def clear_caches(directory: Path) -> None:
    """Remove what a stopped session kept only as a cache, once its evidence is read: its
    rollouts own its evidence; Codex's SQLite files are caches."""
    for path in (directory / HOME).glob("*.sqlite*"):
        path.unlink()


def _thread_id(documents: Iterable[Mapping[str, Any]]) -> str | None:
    """The thread a session runs: the one its first thread.started event names."""
    return next(
        (event["thread_id"] for event in documents if event.get("type") == "thread.started"), None
    )


def _last_error(events: Path) -> str | None:
    if not events.is_file():
        return None
    errors = {}
    for record in jsonl_records(events):
        document = record.get("document", {})
        kind = document.get("type")
        if kind in {"error", "turn.failed"}:
            error = document.get("message") or (document.get("error") or {}).get("message")
            errors[kind] = str(error or kind)
    return errors.get("turn.failed") or errors.get("error")


def _rollouts(directory: Path, home: str = HOME) -> list[Path]:
    """A session's rollouts, written plain or already compressed where a capture stopped short, in
    its ``home`` (``rollouts``)."""
    return sorted(
        path
        for path in (directory / home / "sessions").rglob("*")
        if path.name.endswith((".jsonl", ".jsonl.zst")) and not path.name.startswith(".")
    )


def thread_files(home: Path, thread: str) -> list[Path]:
    """The files of ``thread`` in a Codex home, relative to it: its rollouts."""
    return sorted(
        path.relative_to(home) for path in (home / "sessions").rglob(f"rollout-*-{thread}.jsonl")
    )


def thread_file(name: str) -> bool:
    """Whether a file a session's folder names is one of its thread's: a rollout."""
    return Path(name).name.startswith("rollout-") and ".jsonl" in Path(name).name


def instructions(charter: str, brief: str) -> str:
    """The model instructions a lab is sent: the charter, the brief being a developer message."""
    return charter


def rollouts(directory: Path, home: str = HOME) -> list[Path]:
    """A session's rollout files, in order: the live ones and the packed ones sealing leaves; in
    its home, or in ``home``, the folder of its own in the session's home that Codex's ACP adapter
    lays it (``rosa_local.acp``)."""
    folder = directory / home / "sessions"
    found = sorted(folder.rglob("rollout-*.jsonl*")) if folder.is_dir() else []
    return [
        path
        for path in found
        if not path.name.startswith(".") and not path.name.endswith("sealed-link.zst")
    ]


# What a code-mode script typed for the shell and, before a lab's verbs were commands, the board,
# and how a part of its reply opens: a laboratory tool's whole result, printed by the script.
_COMMAND = re.compile(r"cmd\"?\s*:\s*\"((?:[^\"\\]|\\.)*)\"", re.S)
_POST = re.compile(r"mcp__grade__post\(\{\s*text\s*:\s*\"((?:[^\"\\]|\\.)*)\"", re.S)
_TOOL = re.compile(r'^\{"content":\[\],"structuredContent":\{"(\w+)"')


def _unescaped(text: str) -> str:
    """Typed text arrives inside a string of a script, sometimes nested once."""
    return (
        text.replace("\\\\n", "\n")
        .replace("\\n", "\n")
        .replace('\\"', '"')
        .replace("\\'", "'")
        .replace("\\\\", "\\")
    )


def command_line(command: Any) -> str:
    """A decoded command as its shell was given it: the script of a shell's argv (``-c`` or
    ``-lc``), the words of any other argv joined, or the text of one recorded as text."""
    command = command or []
    if isinstance(command, str):
        return command
    return command[2] if len(command) >= 3 and command[1] in ("-c", "-lc") else " ".join(command)


def typed_text(call: Mapping[str, Any]) -> str:
    """What a decoded call typed, as it was typed: its script's strings read once."""
    return _unescaped(str(call.get("arguments") or ""))


def typed_commands(call: Mapping[str, Any]) -> list[str]:
    """The shell commands a decoded call's script ran, in order."""
    return [_unescaped(found) for found in _COMMAND.findall(str(call.get("arguments") or ""))]


def typed_posts(call: Mapping[str, Any]) -> list[str]:
    """What a decoded call's script posted on the board: each ``post`` its commands ran, and in a
    session sealed before a lab's verbs were commands, each post tool it called."""
    return [post for command in typed_commands(call) for post in lab_cli.posted(command)] + [
        _unescaped(found) for found in _POST.findall(str(call.get("arguments") or ""))
    ]


def reply_part(part: str, call: Mapping[str, Any] | None) -> tuple[str, str]:
    """What a part of a reply is, for a reader of what a lab was told: ``shell`` and what a command
    printed, ``board`` and the board's text, ``results``, ``posts`` or ``plumbing`` whole, or
    ``text``. A code-mode script prints each tool's result whole, so the part says what it is."""
    if part.startswith('{"chunk_id"'):
        try:
            return "shell", json.loads(part).get("output") or ""
        except ValueError:
            found = re.search(r'"output":"(.*)', part, re.S)
            return "shell", _unescaped(found.group(1)) if found else part
    if match := _TOOL.match(part):
        if match.group(1) == "board":
            try:
                return "board", json.loads(part)["structuredContent"]["board"]
            except (ValueError, KeyError, TypeError):
                return "posts", part
        return ("results" if match.group(1) == "request_id" else "plumbing"), part
    if part.startswith(('{"current_time"', "Wall time")) or (
        part.startswith("Script ") and "Wall time" in part[:60]
    ):
        return "plumbing", part
    return "text", part


def assistant_text(directory: Path) -> str:
    events = _common_events([(path.name, path) for path in _rollouts(directory)])
    return "".join(
        event["text"]
        for event in events
        if event["kind"] == "message" and event["role"] == "assistant"
    )


def decode(records, *, source, state=None):
    """The one decoder of a Codex session's records, from wherever they were read: the common
    visible view of what the model said, called and was told, with each record's place. A Codex
    record says all it means alone, but for a response's usage, whose model is its turn's: the
    model the file's last ``turn_context`` names, which ``state`` keeps between reads.

    Reasoning content and encrypted payloads are deliberately absent. A supplied
    reasoning summary keeps its wire meaning; it is never treated as full reasoning.
    A result keeps each of its parts: the runtime's status and each text() a code-mode
    script printed.
    """
    state = {} if state is None else state
    for record in records:
        if "document" not in record:
            yield {"kind": "diagnostic", "source": source, **record}
            continue
        row = record["document"]
        payload = row.get("payload", {})
        if row.get("inherited") or not isinstance(payload, dict):
            continue
        base = {
            "source": source,
            "start": record["start"],
            "end": record["end"],
            "timestamp": row.get("timestamp"),
        }
        kind, subtype = row.get("type"), payload.get("type")
        if kind == "item.completed" and (row.get("item") or {}).get("type") == "error":
            message = row["item"].get("message", "")
            yield {
                **base,
                "kind": "native_notice",
                "message": message,
                "error_kind": "item.error",
                "classification": "long_thread_warning"
                if message.startswith("Heads up: Long threads")
                else "unclassified",
                "classification_basis": (
                    "versioned text pattern; native item.error does not establish transport failure"
                ),
            }
        elif kind == "session_meta":
            instructions = payload.get("base_instructions") or {}
            instructions = (
                instructions.get("text", "")
                if isinstance(instructions, dict)
                else str(instructions)
            )
            yield {
                **base,
                "kind": "session",
                "instructions_characters": len(instructions) if instructions else None,
                "instructions_sha256": hashlib.sha256(instructions.encode()).hexdigest()
                if instructions
                else None,
                **{key: payload.get(key) for key in ("id", "cli_version", "model_provider")},
            }
        elif kind == "turn_context":
            state["model"] = payload.get("model")
            yield {
                **base,
                "kind": "context",
                "model": payload.get("model"),
                "effort": payload.get("effort"),
                "context": {
                    key: payload[key]
                    for key in (
                        "cwd",
                        "approval_policy",
                        "sandbox_policy",
                        "model_context_window",
                        "truncation_policy",
                    )
                    if key in payload
                },
            }
        elif kind == "compacted":
            summary = payload.get("message") or ""
            history = payload.get("replacement_history")
            yield {
                **base,
                "kind": "compacted",
                "replacement_messages": len(history) if isinstance(history, list) else None,
                # What a compaction hands back, by size and opening, the way call text is kept.
                "replacement": [
                    (len(text), text[:64])
                    for text in (
                        "".join(
                            part.get("text", "")
                            for part in item.get("content", ())
                            if isinstance(part, dict)
                        )
                        for item in (history if isinstance(history, list) else ())
                        if isinstance(item, dict)
                    )
                ],
                "summary_characters": len(summary),
                "summary_sha256": hashlib.sha256(summary.encode()).hexdigest()
                if isinstance(summary, str)
                else None,
            }
        elif kind in {"truncated", "context_truncated"}:
            yield {**base, "kind": "truncation"}
        elif kind == "token_usage_record":
            yield {
                **base,
                "kind": "usage",
                "response_id": payload.get("response_id"),
                "model": state.get("model"),
                "usage": payload.get("usage", {}),
            }
        elif kind == "event_msg":
            if subtype == "task_started":
                yield {**base, "kind": "input"}
            elif subtype == "token_count":
                yield {
                    **base,
                    "kind": "token_count",
                    "info": payload.get("info"),
                }
            elif subtype == "item_completed":
                item = payload.get("item") or {}
                timed = {
                    **base,
                    "item_id": item.get("id"),
                    "item_type": item.get("type"),
                    "started_at_ms": payload.get("started_at_ms"),
                    "completed_at_ms": payload.get("completed_at_ms"),
                }
                if item.get("type") in {"Reasoning", "AgentMessage"}:
                    yield {**timed, "kind": "first_item"}
                elif item.get("type") == "CommandExecution":
                    # ``cwd`` is the folder the shell ran it in, a ``file://`` URL. What it printed
                    # is kept as its size, the way call text is.
                    printed = item.get("aggregated_output")
                    command = item.get("command")
                    yield {
                        **timed,
                        "kind": "command",
                        "command": command,
                        **{
                            key: item.get(key)
                            for key in ("cwd", "exit_code", "duration", "process_id")
                        },
                        "output_characters": None if printed is None else len(printed),
                    }
                    # Each verb of the lab's it ran, as a grade tool's call reads, by what it
                    # printed.
                    for operation in lab_cli.operations(
                        command_line(command), printed or "", item.get("exit_code") not in (None, 0)
                    ):
                        yield {**timed, "kind": "operation", "call_id": item.get("id"), **operation}
                elif item.get("type") == "McpToolCall":
                    yield {
                        **timed,
                        "kind": "operation",
                        "call_id": item.get("id"),
                        **{key: item.get(key) for key in ("tool", "arguments", "result", "error")},
                    }
                elif item.get("type") == "FileChange":
                    # A patch is kept as its digest and size, the way call text is.
                    changes = json.dumps(item.get("changes"), ensure_ascii=False)
                    yield {
                        **timed,
                        "kind": "patch",
                        "sha256": hashlib.sha256(changes.encode()).hexdigest(),
                        "characters": len(changes),
                    }
        elif kind == "response_item":
            created = (payload.get("internal_chat_message_metadata_passthrough") or {}).get(
                "create_time"
            )
            if isinstance(created, (int, float)):
                yield {**base, "kind": "first_item", "started_at_ms": created * 1000}
            if subtype in {"function_call", "custom_tool_call"}:
                yield {
                    **base,
                    "kind": "call",
                    "call_id": payload.get("call_id"),
                    "name": payload.get("name"),
                    "namespace": payload.get("namespace"),
                    "arguments": payload.get("arguments", payload.get("input", "")),
                }
            elif subtype in {"function_call_output", "custom_tool_call_output"}:
                output = payload.get("output", "")
                if isinstance(output, list):
                    parts = [part.get("text", "") for part in output if isinstance(part, dict)]
                    output = "".join(parts)
                else:
                    parts = [output] if isinstance(output, str) else []
                yield {
                    **base,
                    "kind": "reply",
                    "call_id": payload.get("call_id"),
                    "output": output,
                    "parts": parts,
                }
            elif subtype == "message":
                yield {
                    **base,
                    "kind": "message",
                    "role": payload.get("role"),
                    "text": "".join(
                        p.get("text", "") for p in payload.get("content", []) if isinstance(p, dict)
                    ),
                }
            elif subtype == "reasoning" and payload.get("summary"):
                yield {
                    **base,
                    "kind": "summary",
                    "text": "\n".join(
                        p.get("text", "") for p in payload["summary"] if isinstance(p, dict)
                    ),
                }
            elif subtype == "tool_search_output":
                yield {**base, "kind": "tool_listing", "tools": payload.get("tools", [])}
            elif subtype not in _READ:
                yield {**base, "kind": "unread", "what": f"{kind} {subtype}"}
        elif kind in {"error", "turn.failed"}:
            yield {
                **base,
                "kind": "transport_error",
                "error_kind": (row.get("error") or {}).get("code") or kind,
                "message": row.get("message") or (row.get("error") or {}).get("message", ""),
            }


def _lab_resources(directory: Path) -> dict[str, Any]:
    """A lab's resources, unknown where a full disk emptied the file: the rollouts still count."""
    try:
        return {"lab_resources": json.loads((directory / "lab-resources.json").read_text())}
    except (FileNotFoundError, ValueError):
        return {}


def read_evidence(directory: Path, home: str = HOME) -> dict[str, Any]:
    """Reduce a session's rollouts once, in its ``home`` (``rollouts``), keeping unavailable
    evidence explicit."""
    events = directory / "events.jsonl"
    diagnostics = []

    def records(path: Path):
        for record in jsonl_records(path):
            if "document" in record:
                yield record["document"]
            else:
                diagnostics.append({"artifact": str(path.relative_to(directory)), **record})

    primary_id = _thread_id(records(events)) if events.is_file() else None
    rollouts = _rollouts(directory, home)
    responses: dict[str, dict[str, Any]] = {}
    response_times: dict[str, str] = {}
    response_models: dict[str, str | None] = {}
    calls: dict[str, dict[str, Any]] = {}
    session_ids: set[str] = set()
    model_settings: set[tuple[str, str | None]] = set()
    primary_model_settings: set[tuple[str, str | None]] = set()
    opaque_reasoning = 0
    plaintext_characters = 0
    for rollout in rollouts:
        session_id = active_model = None
        for row in records(rollout):
            payload = row.get("payload", {})
            if row.get("type") == "session_meta" and session_id is None:
                session_id = payload["id"]
                session_ids.add(session_id)
            if row.get("inherited"):
                continue
            if row.get("type") == "turn_context":
                active_model = payload["model"]
                model_settings.add((payload["model"], payload.get("effort")))
                if primary_id is not None and session_id == primary_id:
                    primary_model_settings.add((payload["model"], payload.get("effort")))
            if row.get("type") == "token_usage_record":
                identity = payload["response_id"]
                if identity in responses and responses[identity] != payload["usage"]:
                    raise ValueError("response usage changed under one response identity")
                responses[identity] = payload["usage"]
                if "timestamp" in row:
                    response_times[identity] = row["timestamp"]
                response_models[identity] = (
                    active_model
                    if identity not in response_models or response_models[identity] == active_model
                    else None
                )
            if row.get("type") != "response_item":
                continue
            if payload.get("type") in {"function_call", "custom_tool_call"}:
                calls[payload["call_id"]] = payload
            if payload.get("type") == "reasoning":
                plaintext_characters += sum(
                    len(item["text"]) for item in payload.get("content", []) if "text" in item
                )
                opaque_reasoning += bool(payload.get("encrypted_content"))
    # What the model's reasoning said is the decoder's: its summaries, joined here once.
    summaries = [
        event["text"]
        for event in _common_events([(path.name, path) for path in rollouts])
        if event["kind"] == "summary" and event["text"]
    ]
    usage = (
        {
            key: sum(value.get(key, 0) for value in responses.values())
            for key in (
                "input_tokens",
                "output_tokens",
                "cached_input_tokens",
                "reasoning_output_tokens",
            )
        }
        if responses
        else None
    )
    return {
        **_lab_resources(directory),
        "primary_session_id": primary_id,
        "native_session_ids": sorted(session_ids),
        "observed_model_settings": [
            {"model": model, "reasoning_effort": effort}
            for model, effort in sorted(model_settings, key=lambda item: (item[0], item[1] or ""))
        ],
        "observed_primary_model_settings": [
            {"model": model, "reasoning_effort": effort}
            for model, effort in sorted(
                primary_model_settings, key=lambda item: (item[0], item[1] or "")
            )
        ],
        "usage_models": sorted(set(response_models.values()), key=lambda value: value or ""),
        "rollouts": [str(path.relative_to(directory)) for path in rollouts],
        "response_usage": responses,
        "response_times": response_times,
        "usage": usage,
        "num_total_queries": len(responses) if responses else None,
        "num_tool_calls": len(calls) if rollouts else None,
        "reasoning_summary": "\n\n".join(summaries) if summaries else None,
        "opaque_reasoning_items": opaque_reasoning if rollouts else None,
        "plaintext_reasoning_characters": plaintext_characters if rollouts else None,
        "native_evidence_diagnostics": diagnostics,
    }


@cache
def check_single_shot(model: str, effort: str) -> None:
    """Run Codex once against a local capture server, with no model call, and compare its request.

    Raises ``CodexRequestError`` naming every difference from the plain request.
    """
    require_model(model, effort)
    captured: list[dict[str, Any]] = []

    class Capture(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
            body = self.rfile.read(int(self.headers.get("content-length", 0)))
            captured.append(json.loads(body))
            answer = b'{"error": {"message": "request check", "type": "request_check"}}'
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
        with tempfile.TemporaryDirectory(prefix="codex-request-check-") as temporary:
            provider = Provider(f"http://127.0.0.1:{server.server_address[1]}/v1", "unused", False)
            session = Session(
                Path(temporary), model, effort, _CHECK_PROMPT, instructions=_CHECK_INSTRUCTIONS
            )
            write_texts(session)
            command, environment = _prepare(session, provider)
            subprocess.run(
                command,
                input=_CHECK_PROMPT,
                capture_output=True,
                text=True,
                env=environment,
                timeout=120,
                check=False,
            )
    finally:
        server.shutdown()
        server.server_close()
    if differences := _request_differences(captured, model=model, effort=effort):
        raise CodexRequestError(
            f"Codex's single-shot request to {model} at {effort} is not the plain request: "
            + "; ".join(differences)
        )


def _request_differences(captured: list[dict[str, Any]], *, model: str, effort: str) -> list[str]:
    if not captured:
        return ["Codex sent no request"]
    request = captured[0]
    found: list[str] = []
    if request.get("model") != model:
        found.append(f"model is {request.get('model')!r}")
    # Codex 0.162 sends base instructions as the first input message, never in `instructions`.
    if "instructions" in request:
        found.append("it carries top-level instructions")
    if request.get("tools"):
        found.append(f"it carries tools {[tool.get('name') for tool in request['tools']]}")
    rows = request.get("input") or []
    messages = [
        (row.get("type"), row.get("role"), [part.get("text") for part in row.get("content", [])])
        for row in rows
    ]
    if messages != [
        ("message", "developer", [_CHECK_INSTRUCTIONS]),
        ("message", "user", [_CHECK_PROMPT]),
    ]:
        found.append(
            f"input is {[row.get('role') or row.get('type') for row in rows]}, "
            "not the system prompt then one user message"
        )
    if "text" in request:
        found.append(f"it carries text controls {request['text']}")
    if request.get("reasoning") != {"effort": effort, "summary": "detailed"}:
        found.append(f"reasoning is {request.get('reasoning')}")
    return found


# What Codex provides, as the one record a session program is (``adapter.Adapter``).
# Codex over ACP, which its labs start as while the run's own sessions run its own launch
# (``Adapter.acp``): the ACP project's adapter, `codex-acp` (2.13.0), which its person installs
# beside Codex, and a run's machine is given with it, and which runs the Codex this computer has
# (`CODEX_PATH`, else its own), on the login in `CODEX_HOME`, in its mode with no approvals and no
# sandbox. It gives Codex the session's configuration it is started with (`CODEX_CONFIG`,
# ``_configured``).
def _servers() -> dict[str, dict[str, bool]]:
    """Each MCP server its person set up in their own Codex folder, off by its name."""
    assert LOGIN.default is not None
    try:
        held = (Path.home() / LOGIN.default / "config.toml").read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    return {name: {"enabled": False} for name in tomllib.loads(held).get("mcp_servers", {})}


def _configured(
    model: str | None, effort: str | None, persons: bool, tools: bool, directory: Path
) -> dict[str, str]:
    """What `codex-acp` gives each session of Codex: the model and effort it runs at, which a
    session it goes on with must resume at, as Codex resolves them again as it resumes one and warns
    in its reply where they differ; on its person's own folder, the features of what keeps their
    setup out (``IGNORED``) and each MCP server they set up there off (``_servers``), since the
    `app-server` it starts takes no `--ignore-user-config`, and adds what it is given to what their
    file holds; and to a session with no tools, none (``_NO_TOOLS``), its model's entry of this
    computer's Codex catalog with none laid in its folder (``_SINGLE_SHOT_ENTRY``), as a single-shot
    session of Codex's own launch has them. Its shell inherits all but its provider's key
    (``provided``), as Codex's own launch of a lab gives its shell none of it."""
    features = {
        **(
            {name: False for flag, name in itertools.pairwise(IGNORED) if flag == "--disable"}
            if persons
            else {}
        ),
        **({} if tools else _NO_TOOLS["features"]),
    }
    if not tools:
        entry = _entry_of(model)
        entry.update(_SINGLE_SHOT_ENTRY)
        (directory / "model-catalog.json").write_text(json.dumps({"models": [entry]}))
    config = {
        **({"model": model} if model is not None else {}),
        **({"model_reasoning_effort": effort} if effort is not None else {}),
        **(
            {}
            if tools
            else {**_NO_TOOLS, "model_catalog_json": str(directory / "model-catalog.json")}
        ),
        **({"features": features} if features else {}),
        **({"mcp_servers": _servers()} if persons else {}),
        "shell_environment_policy": {"exclude": ["LLM_API_KEY"]},
    }
    return {"CODEX_CONFIG": json.dumps(config)}


ACP = acp.Harness(
    name=NAME,
    command="codex-acp",
    serve=(),
    prefix="",
    login=LOGIN,
    mode="agent-full-access",
    asking="read-only",
    install="npm install -g @agentclientprotocol/codex-acp",
    runs=("CODEX_PATH", COMMAND),
    thread=THREAD.removeprefix(f"{HOME}/"),
    shell=SHELL,
    provided=provided,
    environment=_configured,
    # codex-acp ends a turn its provider refused as one its model answered, with Codex's error as
    # the model's last words, to a client of protocol 1: a momentary refusal is one still.
    fails=_REFUSED.pattern,
)
ADAPTER = Adapter(
    name=NAME,
    command=COMMAND,
    prefix=None,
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
    reachable=reachable,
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
    script=SCRIPT,
    provider=None,
    words=(
        Words(
            "summary",
            "as a compaction's summary of the thread, under the opening Codex 0.163.0 gives it",
            "Another language model started to solve this problem",
        ),
        Words("kept", "as each earlier message a compaction hands back, of its kind"),
    ),
    acp=acp.adapter(ACP),
)


__all__ = [
    "ADAPTER",
    "CodexRequestError",
    "CodexUnavailable",
    "HOME",
    "Provider",
    "catalog",
    "executable",
    "toml",
]
