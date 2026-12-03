#!/usr/bin/env python3
"""The research site's MCP tools as a command, for an agent that works in a shell.

    rosadelmar login [--code CODE]
        pair this computer, which signs this command in: by the page's setup code, else a code its
        person approves in a browser
    rosadelmar connect
        add rosadelmar to your agent as a local MCP server, on a computer `login` paired:
        `connect --help`
    rosadelmar mcp
        the site's MCP server on stdin and stdout, which `connect` adds to your agent
    rosadelmar tools
        the tools and their arguments, as the server lists them
    rosadelmar TOOL [ARG]… [--NAME VALUE]…
        call one: read runs summary; `rosadelmar TOOL --help` says its arguments
    rosadelmar read RUN summary --wait ended
        wait until the run is over, however long it takes, then print its summary
    rosadelmar upload TASK [FOLDER]
        send an offered task's data files that have no URL, found in FOLDER by their SHA-256,
        then ask `task.fetch`: `upload --help`
    rosadelmar play FOLDER
        play a task's folder on this computer before you offer it: its starter and each program
        its [target] try names, each one's score or why it was refused, sent nowhere: `play --help`
    rosadelmar computer setup [--code CODE]
        make this computer one that serves your runs' agents: pair it (by the page's setup code
        where it gave one), say each default setup's sign-in, turn its service on, and add
        rosadelmar to every agent installed here, as `connect --agent all` does
    rosadelmar computer status | doctor | service on|off|status
        where this computer stands, and its service's own verbs, as `--help` of each says
    rosadelmar computer harness [add WORD [-- COMMAND...] | remove WORD]
        the programs this computer's agents run on, each with its models, one added or removed
    rosadelmar computer list | pair --user-code CODE | revoke --id ID
        the site's `computer` tool, as any tool
    rosadelmar update [--now] [on|off]
        lay the newer release of this command, which our release key signed
    rosadelmar --version
        the release this computer's service serves: after an update, the one on trial, with the
        kept one beside it on stderr until the one on trial keeps itself
    rosadelmar uninstall [--all]
        this command and its service gone from this computer and from each agent here, its key and
        sign-in revoked; --all also the runs' folders and the service's own

One command with rosa-local, the program that lets a person's own Codex or Claude Code work as the
agents of their runs: both are one release, one tar for each platform with its own Python, which the
site's one line installs into the person's home (https://app.rosadelmar.com/install.sh) and which
updates itself (rosa_local.release and rosa_local.update). rosa-local's service runs only once
`computer setup` turns it on. It loads rosa-local's `site` alone, for its version and the opener its
key goes by, and the rest of rosa-local only for a `computer` verb of rosa-local's, `update` or
`--version`.

It is one more MCP client of `https://app.rosadelmar.com/mcp`, and nothing else: each call is the
server's `tools/call`, so what a tool answers, who may read what and how a long answer is cut are
the server's, and a tool or an argument the server adds is here with no change to this file. A
tool's required arguments may be given bare, in the order its schema lists them (`computer list`,
`read RUN lines`), and any as `--name value` or NAME=VALUE, the value taken as the tool's schema
says (a string as it is, but `true` and `false` as a yes or no where the tool takes one; anything
else as JSON: `--fields '["at","id"]'`), or all of them as one JSON object with `--json`. `--all`
follows a cut answer's `after` to its end.

One connection reaches every team its person is in. A call acts in their default team (their one
team, or, where they are in several, the one this computer was paired in), or in the team its
`team` argument names, by name or id, which every tool but `guide` takes: `session` lists the teams,
`rosadelmar read yours-ORG summary --team NAME` reads another's.

It signs in by this computer's key alone (``rosa_local.pair.KEY``), which `login` pairs and the site
takes as its person's bearer, never in argv, the environment or the output, and which follows no
redirect (``rosa_local.site.KEYED``). A site other than ours, named by ``ROSADELMAR_SITE``, is one
over HTTPS, or over HTTP on this computer's loopback, as a test's or a development website is.
"""

from __future__ import annotations

import argparse
import hashlib
import http.client
import io
import itertools
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from pathlib import Path

from rosa_local.site import KEYED, ours

# This command's version is rosa-local's: the two are one release.
from rosa_local.site import VERSION as __version__
from runtime._json import json

SITE = os.environ.get("ROSADELMAR_SITE", "https://app.rosadelmar.com")
RESOURCE = f"{SITE}/mcp"
# The name the team sees for these requests, as the page's `X-Agent` takes it.
AGENT = os.environ.get("ROSADELMAR_AGENT", "rosadelmar-cli")
VERSION = "2026-07-28"
META = "io.modelcontextprotocol/"
# Some fronts refuse urllib's own name.
HEADERS = {"User-Agent": f"rosadelmar-cli/{__version__}", "Accept": "application/json"}


class Refused(Exception):
    """What the site or its sign-in said no to, said to the person as it is."""


class SignedOut(Refused):
    """This computer holds no key, or one the site no longer takes: `login` is what it needs."""


class Unreached(Refused):
    """The site did not answer the call, so the same call may be made again."""


def fetch(
    address: str, *, data: bytes | None = None, headers: dict | None = None
) -> tuple[int, dict]:
    asked = urllib.request.Request(address, data, {**HEADERS, **(headers or {})})
    try:
        with KEYED.open(asked, timeout=60) as reply:
            body = reply.read()
            return reply.status, json.loads(body) if body.strip() else {}
    except urllib.error.HTTPError as reply:
        text = reply.read().decode(errors="replace")
        try:
            return reply.code, json.loads(text)
        except ValueError:
            return reply.code, {"error": text}


def computer_key() -> Path:
    """Where this computer's key is kept (``rosa_local.pair.KEY``): its one credential, which opens
    the relay and acts as its person on the site."""
    from rosa_local import pair

    return pair.KEY.expanduser()


def kept() -> str:
    """What this command calls the site with: this computer's key."""
    key = computer_key()
    if not key.is_file():
        raise SignedOut("not signed in: run `rosadelmar login` first, which pairs this computer")
    return key.read_text().strip()


def refused() -> SignedOut:
    """The site would not take this computer's key."""
    return SignedOut(
        "the site refused this computer's key, revoked or its person no longer in its "
        f"organisation: remove {computer_key()} and run `rosadelmar login`, which pairs it again"
    )


def login(argv: list[str]) -> int:
    """This computer paired, its service left as it is: by the setup code its person's page gave,
    else by their one browser step (``rosa_local.cli.paired``). Its key is then this command's one
    sign-in."""
    parser = argparse.ArgumentParser(prog="rosadelmar login", description=login.__doc__)
    parser.add_argument("--code", help="the setup code the page gave, which pairs with no approval")
    parser.add_argument(
        "--name",
        default=socket.gethostname().split(".")[0],
        help="this computer's name, as its person sees it: its host name unless named",
    )
    parser.add_argument("--json", action="store_true", help="JSON lines for an agent")
    options = parser.parse_args(argv)
    from rosa_local import cli as rosa_local

    rosa_local.paired(options.name, options.code, options.json)
    return 0


def mcp(method: str, params: dict, name: str | None = None) -> dict:
    """One stateless MCP request, as 2026-07-28 has it, with this computer's key."""
    key = kept()
    message = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": method,
        "params": {
            **params,
            "_meta": {f"{META}protocolVersion": VERSION, f"{META}clientInfo": {"name": AGENT}},
        },
    }
    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
        "MCP-Protocol-Version": VERSION,
        "Mcp-Method": method,
        "X-Agent": AGENT,
        **({"Mcp-Name": name} if name else {}),
    }
    try:
        status, answer = fetch(RESOURCE, data=json.dumps(message).encode(), headers=headers)
    except (OSError, http.client.HTTPException) as error:
        raise Unreached(f"the site did not answer: {type(error).__name__}: {error}") from error
    if status == 401:
        raise refused()
    if status == 429 or status >= 500:
        raise Unreached(f"the site did not answer: HTTP {status}")
    if "error" in answer:
        raise Refused(f"{method}: {answer['error'].get('message', answer['error'])}")
    return answer["result"]


def arguments(tool: dict, given: list[str]) -> dict:
    """A tool's arguments as its schema types them, or one object after --json. Its required ones
    may be given bare, in the order its schema lists them, and any as `--name value`,
    `--name=value` or NAME=VALUE: `computer list`, `read RUN lines --kind made`, `read log=RUN
    view=lines`. A word with `=` is a pair only where NAME is one of the tool's arguments, so a
    bare text may hold one."""
    if given[:1] == ["--json"]:
        return json.loads(given[1])
    schema = tool.get("inputSchema", {})
    properties = schema.get("properties", {})
    named, bare = [], []
    words = iter(given)
    for word in words:
        if word.startswith("--") and len(word) > 2:
            name, sep, value = word[2:].partition("=")
            if not sep:
                value = next(words, None)
                if value is None:
                    raise Refused(f"--{name} wants a value: --{name} VALUE")
            named.append((name.replace("-", "_"), value))
        elif _NAME.match(word) and (not properties or word.partition("=")[0] in properties):
            name, _, value = word.partition("=")
            named.append((name, value))
        else:
            bare.append(word)
    given_names = {name for name, _ in named}
    open_ = [name for name in schema.get("required", []) if name not in given_names]
    if len(bare) > len(open_):
        takes = " ".join(name.upper() for name in open_) or "nothing"
        raise Refused(
            f"{tool['name']} takes {takes} bare, and the rest as --NAME VALUE: not "
            f"{bare[len(open_)]!r}"
        )
    out = {}
    for name, value in [*zip(open_, bare), *named]:
        if properties and name not in properties:
            raise Refused(
                f"{tool['name']} has no argument {name!r}: {', '.join(properties)} (`rosadelmar "
                f"{tool['name']} --help`)"
            )
        types = properties.get(name, {}).get("type", "string")
        types = types if isinstance(types, list) else [types]
        as_it_is = "string" in types and not ("boolean" in types and value in ("true", "false"))
        out[name] = value if as_it_is else json.loads(value)
    return out


# A word that names an argument: NAME=VALUE.
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")


def usage(tool: dict) -> str:
    """A tool's help: how it is called, its description, and each argument with what it takes."""
    schema = tool.get("inputSchema", {})
    properties, required = schema.get("properties", {}), schema.get("required", [])
    flags = " ".join(f"[--{name} {name.upper()}]" for name in properties if name not in required)
    lines = [
        " ".join(
            filter(
                None,
                [
                    "rosadelmar",
                    tool["name"],
                    *(name.upper() for name in required),
                    flags,
                    "[--all]",
                ],
            )
        )
    ]
    if tool.get("description"):
        lines += ["", tool["description"]]
    if properties:
        lines.append("")
    for name, spec in properties.items():
        kind = (
            "|".join(spec["enum"])
            if spec.get("enum")
            else "|".join(spec["type"])
            if isinstance(spec.get("type"), list)
            else spec.get("type", "")
        )
        said = f"  {name}{' (required)' if name in required else ''}: {kind}"
        lines.append(f"{said}. {spec['description']}" if spec.get("description") else said)
    return "\n".join(lines)


def call(tool: dict, given: dict) -> tuple[str, bool]:
    result = mcp("tools/call", {"name": tool["name"], "arguments": given}, tool["name"])
    # A fault of the site's own, which its answer marks: the same call may be made again.
    again = bool(result.get("_meta", {}).get("rosadelmar/again"))
    text = "\n".join(
        part["text"] for part in result.get("content", []) if part.get("type") == "text"
    )
    if again:
        raise Unreached(text)
    return text, bool(result.get("isError"))


def last_line(text: str) -> dict:
    """An answer's last line, which says where the read stands; empty where it is no object."""
    try:
        last = json.loads(text.rpartition("\n")[2])
    except ValueError:
        return {}
    return last if isinstance(last, dict) else {}


# While it waits for a run's end: the least time between the starts of two calls, and how long the
# site may go without an answer before the wait gives up.
AGAIN_SECONDS = 5
SILENT_SECONDS = 15 * 60


def call_until_ended(tool: dict, given: dict) -> tuple[str, bool]:
    """`--wait ended`: the same call, made again while its answer says the run is not over
    (`"ended": false`) or the site did not answer. A refusal ends it at once."""
    answered = time.monotonic()
    while True:
        started = time.monotonic()
        try:
            text, failed = call(tool, given)
        except Unreached as error:
            if time.monotonic() - answered > SILENT_SECONDS:
                raise
            print(f"rosadelmar: {error}; trying again", file=sys.stderr, flush=True)
        else:
            if failed or last_line(text).get("ended") is not False:
                return text, failed
            answered = time.monotonic()
        time.sleep(max(0, started + AGAIN_SECONDS - time.monotonic()))


# An agent on a computer `login` paired: `connect` adds this command to it as a local MCP server,
# `rosadelmar mcp`, which sends each message on to the site's /mcp with this computer's key.

CONNECT = """\
rosadelmar connect [--agent auto|codex|claude-code|all|none]

Adds rosadelmar to your agent as a local MCP server, `rosadelmar mcp`, on a computer `rosadelmar
login` paired, whose key signs it in as its person, and prints what it changed:

  - this command as the agent's MCP server, `rosadelmar mcp`, by the release's launcher, so that it
    follows each update;
  - the agent's MCP config: Codex by `codex mcp add`, Claude Code by `claude mcp add --scope user`.

It takes no code: on a computer with no key, run `rosadelmar login` first, which pairs it.

--agent auto (the default) adds it to the agent this runs inside, as its environment says; `all` to
every one installed here; `none` to none, printing the command to add by hand. Running it again does
each step again. A Claude Code that holds this site's connector already, from its person's claude.ai
account, has the same tools and is left as it is: `--agent claude-code` adds this one beside it.
"""

# The site this file names when none other is said, beside which an agent's config says no address.
SITE_DEFAULT = "https://app.rosadelmar.com"
# The name an agent gives itself, as the site takes it (`X-Agent`).
AGENT_NAME = re.compile(r"^[\w .:/@+-]{1,64}$")
# What says which agent this runs inside. Codex's shells carry CODEX_THREAD_ID, and
# CODEX_SANDBOX_NETWORK_DISABLED in its sandbox (as `codex sandbox` sets it), CODEX_SANDBOX on a
# Mac's; Claude Code's carry CLAUDECODE=1.
INSIDE = {
    "codex": ("CODEX_THREAD_ID", "CODEX_SANDBOX", "CODEX_SANDBOX_NETWORK_DISABLED", "CODEX_CI"),
    "claude-code": ("CLAUDECODE",),
}
PROGRAMS = {"codex": "codex", "claude-code": "claude"}
TITLES = {"codex": "Codex", "claude-code": "Claude Code"}
# The JSON-RPC error an agent is told where this computer's key is missing or refused.
RPC_SIGNED_OUT = -32001


def shown_path(path: Path) -> str:
    """A path as a person reads it, under ~ where it is."""
    home = str(Path.home())
    return "~" + str(path)[len(home) :] if str(path).startswith(home + os.sep) else str(path)


def launched() -> list[str]:
    """How a shell or an agent starts this command so that it follows every update: the release's
    launcher through ``current`` where this is a release laid as rosa-local's are
    (``rosa_local.release``), else this interpreter on this module, as a checkout runs it."""
    from rosa_local import release

    if release.laid():
        return [str(release.ROOT / release.CURRENT / "bin" / "rosadelmar")]
    return [sys.executable, "-I", "-m", "rosadelmar.cli"]


def inside() -> list[str]:
    """The agents this command runs inside, as their environment says."""
    return [agent for agent, names in INSIDE.items() if any(os.environ.get(name) for name in names)]


def installed() -> list[str]:
    """The agents installed here, by their commands on the PATH."""
    return [agent for agent in PROGRAMS if shutil.which(PROGRAMS[agent])]


def server_command() -> tuple[list[str], dict]:
    """The command an agent starts as rosadelmar's MCP server, and what of the environment it
    needs: the site, where it is not this file's own."""
    return [*launched(), "mcp"], ({} if SITE == SITE_DEFAULT else {"ROSADELMAR_SITE": SITE})


def adding(agent: str, command: list[str], env: dict) -> list[list[str]]:
    """The commands that add rosadelmar to `agent`, in order. Codex's `mcp add` replaces a server
    of the same name whole (0.170.0), an address's as well as a command's; Claude Code's refuses
    one that exists, so it is removed first, at the user's scope, which every project of theirs
    reads. Claude Code's flags are its documented ones, untested here."""
    if agent == "codex":
        return [
            [
                "codex",
                "mcp",
                "add",
                "rosadelmar",
                *[word for key, value in env.items() for word in ("--env", f"{key}={value}")],
                "--",
                *command,
            ]
        ]
    flags = [word for key, value in env.items() for word in ("-e", f"{key}={value}")]
    return [
        removing(agent),
        ["claude", "mcp", "add", "--scope", "user", *flags, "rosadelmar", "--", *command],
    ]


def removing(agent: str) -> list[str]:
    """The command that removes rosadelmar from `agent`, where `adding` added it: Claude Code's at
    the user's scope."""
    if agent == "codex":
        return ["codex", "mcp", "remove", "rosadelmar"]
    return ["claude", "mcp", "remove", "--scope", "user", "rosadelmar"]


def removed(agent: str) -> None:
    """Remove rosadelmar from `agent` by its own command, or say why not. Codex's remove succeeds
    where there is none (0.170.0); Claude Code's fails, saying `No MCP server named`, which is
    nothing to remove."""
    step = removing(agent)
    try:
        done = subprocess.run(
            step, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60
        )
    except subprocess.TimeoutExpired as error:
        raise Refused(f"`{shlex.join(step)}` took over {error.timeout} seconds: run it yourself")
    said = " ".join((done.stdout.strip() or done.stderr.strip()).splitlines()[-1:])
    if done.returncode != 0 and "No MCP server named" not in said:
        raise Refused(
            f"`{shlex.join(step)}` failed (exit {done.returncode}: {said or 'no word'}): run it "
            f"yourself, with permission to write {config_of(agent)}"
        )


def config_of(agent: str) -> str:
    """Where `agent` keeps what its command writes, as a person reads it."""
    if agent == "codex":
        return shown_path(
            Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "config.toml"
        )
    return shown_path(Path.home() / ".claude.json")


def hosted(agent: str) -> str | None:
    """The name of the connector `agent` already holds to this site and is signed in to, other
    than this command: Claude Code's from its person's claude.ai account (`claude.ai rosadelmar`),
    which its own command lists and no command of ours removes. None where it holds none, cannot
    say, or is Codex, which has no connector of an account and whose `mcp add` replaces a server
    of our name."""
    if agent != "claude-code":
        return None
    try:
        done = subprocess.run(
            ["claude", "mcp", "list"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    for line in done.stdout.splitlines():
        name, found, rest = line.partition(": ")
        if (
            found
            and name != "rosadelmar"
            and rest.startswith(f"{SITE}/mcp ")
            and rest.endswith("Connected")
        ):
            return name
    return None


def configured(agent: str, command: list[str], env: dict, beside: bool = False) -> str:
    """Add rosadelmar to `agent` by its own command: what was done, as a line, or what to run by
    hand where it could not be (no such command here, or one its sandbox refused). An agent that
    holds the site's connector already (``hosted``) is left as it is, with the command that adds
    this one beside it, unless ``beside``: both are the same tools as the same person, so the two
    cost a session every tool twice and tell it nothing of which to call."""
    steps = adding(agent, command, env)
    last = shlex.join(steps[-1])
    if shutil.which(PROGRAMS[agent]) is None:
        return (
            f"{TITLES[agent]}: `{PROGRAMS[agent]}` is not installed here, so nothing was "
            f"changed. Where it is, run:\n      {last}"
        )
    if not beside and (name := hosted(agent)) is not None:
        return (
            f"{TITLES[agent]}: holds this site's connector already (`{name}`), the same tools, "
            "so nothing was changed. To add this command beside it, run:\n      "
            f"{shlex.join([*launched(), 'connect', '--agent', agent])}"
        )
    for step in steps:
        try:
            done = subprocess.run(
                step, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            done = subprocess.CompletedProcess(step, 1, "", str(error))
        # Removing what is not there fails, and is nothing.
        if step is not steps[-1]:
            continue
        said = " ".join((done.stdout.strip() or done.stderr.strip()).splitlines()[-1:])
        if done.returncode != 0:
            return (
                f"{TITLES[agent]}: `{last}` failed (exit {done.returncode}: {said or 'no word'}), "
                "so nothing was changed. Run it "
                f"yourself, with permission to write {config_of(agent)} (outside a sandbox):\n    "
                f"  {last}"
            )
        return (
            f"{TITLES[agent]}: ran `{last}`{f' ({said})' if said else ''}, which wrote "
            f"{config_of(agent)}."
        )
    raise AssertionError("no step")


def connect(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="rosadelmar connect", usage=CONNECT.split("\n\n")[0], add_help=False
    )
    parser.add_argument(
        "--agent", choices=["auto", "codex", "claude-code", "all", "none"], default="auto"
    )
    parser.add_argument("-h", "--help", action="store_true")
    options = parser.parse_args(argv)
    if options.help:
        print(CONNECT)
        return 0
    if not computer_key().is_file():
        raise SignedOut(
            "this computer is not paired: run `rosadelmar login` first, which pairs it, then "
            "`rosadelmar connect` again"
        )
    if os.environ.get("CODEX_SANDBOX_NETWORK_DISABLED"):
        raise Refused(
            "Codex's sandbox gives this command no network, and it asks the site who this "
            "computer's key is: run the same line again outside the sandbox (ask the user to "
            "approve that), which also lets it write ~/.codex."
        )
    agents = {"auto": inside(), "all": installed(), "none": []}.get(options.agent, [options.agent])
    # One call of the site with the key, so a key that does not act is said now, and the page sees
    # the agent at once.
    email, team, teams = "this computer's person", "its organisation", []
    try:
        who = json.loads(call({"name": "session"}, {})[0])
        email, team = who.get("email"), (who.get("org") or {}).get("name") or "no team"
        teams = [one.get("name") or one["id"] for one in who.get("teams") or []]
        changed = [f"{SITE}: takes this computer's key, as {email} in {team}."]
    except (Refused, OSError, KeyError, TypeError, ValueError, AttributeError) as error:
        changed = [
            f"{SITE}: did not take this computer's key yet ({error}): run "
            f"`{shlex.join([*launched(), 'session'])}` to see why."
        ]
    command, env = server_command()
    changed.append(
        f"{shlex.join(command)}: this command, version {__version__}, which your agent runs as its "
        "MCP server, and which follows each update."
    )
    for agent in agents:
        # An agent named is added whatever it holds: its person asked for this one by name.
        changed.append(configured(agent, command, env, beside=options.agent == agent))
    print(f"Signed in as {email}, in {team}. Changed:")
    for line in changed:
        print(f"  - {line}")
    if len(teams) > 1:
        print(
            f"Your teams: {', '.join(teams)}. Each tool acts in {team} unless its `team` names "
            "another, for your agent and from a shell alike."
        )
    if not agents:
        snippet = {
            "mcpServers": {
                "rosadelmar": {
                    "command": command[0],
                    "args": command[1:],
                    **({"env": env} if env else {}),
                }
            }
        }
        print(
            "No agent was changed: none was named, and this runs inside none this command knows "
            "(Codex or Claude Code)."
        )
        print(
            "Add rosadelmar to your agent as a local (stdio) MCP server that runs:\n      "
            f"{shlex.join(command)}"
        )
        if env:
            print(
                f"  with {' '.join(f'{key}={value}' for key, value in env.items())} in its "
                "environment."
            )
        print(f"As JSON, as Cursor's ~/.cursor/mcp.json takes it:\n      {json.dumps(snippet)}")
        print(
            "Or run this again with --agent all, for every agent installed here, or --agent codex "
            "or claude-code."
        )
    else:
        print(
            "Your agent loads its MCP servers when a session starts: start a new session for "
            "rosadelmar's tools."
        )
    print(
        f"Until then the same tools work from a shell: {shlex.join(launched())} read runs summary"
    )
    return 0


def posted(address: str, data: bytes, headers: dict) -> tuple[int, str]:
    """A POST's status and body as text, whatever its status."""
    asked = urllib.request.Request(address, data, {**HEADERS, **headers})
    try:
        with KEYED.open(asked, timeout=120) as reply:
            return reply.status, reply.read().decode(errors="replace")
    except urllib.error.HTTPError as reply:
        return reply.code, reply.read().decode(errors="replace")


class Relay:
    """The site's MCP server as a local one: each message on stdin, a line of JSON-RPC, sent on
    to /mcp with this computer's key, and the site's answer written to stdout as a line. Nothing
    else is written there."""

    def __init__(self, source=None, out=None) -> None:
        self.source = source or io.TextIOWrapper(sys.stdin.buffer, encoding="utf-8")
        self.out = out or io.TextIOWrapper(
            sys.stdout.buffer, encoding="utf-8", newline="\n", write_through=True
        )
        self.writing = threading.Lock()
        # The version `initialize` agreed, sent with each later message that names none of its own,
        # and the name it gave itself.
        self.version: str | None = None
        self.client: str | None = None

    def write(self, message) -> None:
        with self.writing:
            self.out.write(json.dumps(message, separators=(",", ":")) + "\n")
            self.out.flush()

    def agent(self) -> str:
        """What the team sees these requests as: a name given this command, the one its agent gives
        itself, or this command's."""
        if os.environ.get("ROSADELMAR_AGENT"):
            return AGENT
        if isinstance(self.client, str) and AGENT_NAME.match(self.client):
            return self.client
        return AGENT

    def failure(self, message: dict, code: int, text: str) -> dict | None:
        """A JSON-RPC error for a request; a notification is answered nothing."""
        if not isinstance(message, dict) or "id" not in message or "method" not in message:
            return None
        return {"jsonrpc": "2.0", "id": message["id"], "error": {"code": code, "message": text}}

    def forward(self, message) -> dict | None:
        """One message to the site, and its answer, or None where it answers nothing (a
        notification)."""
        if not isinstance(message, dict):
            return {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32600, "message": "a message is a JSON-RPC object"},
            }
        method, params = message.get("method"), message.get("params")
        params = params if isinstance(params, dict) else {}
        if method == "initialize" and isinstance(params.get("clientInfo"), dict):
            self.client = params["clientInfo"].get("name")
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        meta = params.get("_meta") if isinstance(params.get("_meta"), dict) else {}
        modern = meta.get(f"{META}protocolVersion")
        if isinstance(modern, str):
            headers.update({"MCP-Protocol-Version": modern, "Mcp-Method": str(method)})
            if method == "tools/call" and isinstance(params.get("name"), str):
                headers["Mcp-Name"] = params["name"]
        elif self.version is not None:
            headers["MCP-Protocol-Version"] = self.version
        try:
            key = kept()
        except SignedOut as out:
            return self.failure(message, RPC_SIGNED_OUT, f"rosadelmar mcp: {out}")
        try:
            status, text = posted(
                RESOURCE,
                json.dumps(message).encode(),
                {**headers, "Authorization": f"Bearer {key}", "X-Agent": self.agent()},
            )
        except OSError as error:
            return self.failure(
                message,
                -32603,
                f"the site at {SITE} could not be reached: {type(error).__name__}: {error}",
            )
        if status == 401:
            return self.failure(message, RPC_SIGNED_OUT, f"rosadelmar mcp: {refused()}")
        if not text.strip():
            return None
        try:
            answer = json.loads(text)
        except ValueError:
            answer = None
        if not isinstance(answer, dict) or answer.get("jsonrpc") != "2.0":
            return self.failure(message, -32603, f"the site answered {status}: {text[:300]}")
        if (
            method == "initialize"
            and isinstance(answer.get("result"), dict)
            and isinstance(answer["result"].get("protocolVersion"), str)
        ):
            self.version = answer["result"]["protocolVersion"]
        return answer

    def handle(self, message) -> None:
        try:
            if isinstance(message, list):
                answers = [
                    one for one in (self.forward(each) for each in message) if one is not None
                ]
                if answers:
                    self.write(answers)
                return
            answer = self.forward(message)
        except Exception as error:  # noqa: BLE001 - the relay answers every request, whatever went wrong
            print(f"rosadelmar mcp: {type(error).__name__}: {error}", file=sys.stderr, flush=True)
            answer = self.failure(
                message, -32603, f"rosadelmar mcp failed at it: {type(error).__name__}: {error}"
            )
        if answer is not None:
            self.write(answer)

    def serve(self) -> int:
        going = []
        for line in self.source:
            if not line.strip():
                continue
            try:
                message = json.loads(line)
            except ValueError:
                self.write(
                    {
                        "jsonrpc": "2.0",
                        "id": None,
                        "error": {"code": -32700, "message": "a message is one line of JSON"},
                    }
                )
                continue
            # `initialize` is answered before the next message is read, since what follows it says
            # the version it agrees; every other message in a thread of its own, so a ping is not
            # held behind a tool that waits on the box.
            if isinstance(message, dict) and message.get("method") == "initialize":
                self.handle(message)
                continue
            thread = threading.Thread(target=self.handle, args=(message,))
            thread.start()
            going = [one for one in going if one.is_alive()] + [thread]
        for thread in going:
            thread.join()
        return 0


# A person's computer: its verbs are rosa-local's (rosa_local.cli), run in this process, and every
# other `computer` call is the site's `computer` tool (`computer list`, `pair --user-code CODE`,
# `revoke --id ID`). rosa-local's own `pair` is no verb here: `computer pair` is the tool's, and
# `computer setup` pairs wherever this computer keeps no key.
ROSA_LOCAL_VERBS = ("setup", "status", "doctor", "service", "harness")


def rosa_local(argv: list[str]) -> int:
    """One of rosa-local's verbs, as `rosadelmar computer VERB` or `rosadelmar update`: rosa-local's
    command, which exits. `computer setup` then adds this command to the agents installed here, on a
    computer it paired, however its doctor ended (``joined``)."""
    from rosa_local import cli

    try:
        cli.main(argv, prog="rosadelmar computer" if argv[:1] != ["update"] else "rosadelmar")
    except SystemExit as ended:
        if argv[:1] == ["setup"] and not {"-h", "--help"} & set(argv) and computer_key().is_file():
            joined(ended.code in (0, None), "--json" in argv)
        raise
    return 0


def joined(served: bool, as_json: bool) -> None:
    """After `computer setup` on a computer it paired: this command added to every agent installed
    here, as `connect --agent all` adds it (so not to one that holds the site's connector
    already), since setup runs in a terminal of its person's, inside no agent, under `curl | sh`;
    each agent said in a line, one that failed with the command to run
    by hand, and none of it failing setup. Where it served, its last line says what to do next."""
    command, env = server_command()
    lines = [configured(agent, command, env) for agent in installed()] or [
        "no Codex or Claude Code is installed here to add rosadelmar to yet: "
        "`rosadelmar computer setup` adds it once one is"
    ]
    if served:
        lines.append("next: start a new session of your agent and ask it to start a run")
    for line in lines:
        if as_json:
            print(json.dumps({"event": "step", "step": "connect", "said": line}), flush=True)
        else:
            print(f"rosadelmar: {line}", flush=True)


def uninstall(argv: list[str]) -> int:
    """This computer's command and rosa-local gone from it: its service off; its key revoked at the
    site, as the key itself asks (the `computer` tool's `revoke` with no id), and removed, so that a
    copy of it opens nothing; rosadelmar removed from each agent installed here, which would
    otherwise start a command that is gone; and the releases and the links of ours to them. With
    `--all`, also what rosa-local
    kept for its runs and labs: its runs' folders and cache, and rosa-local's own folder of its key
    and setups. Each step that fails is said, and the next goes on."""
    from rosa_local import pair, release, service

    if argv not in ([], ["--all"]):
        raise Refused("rosadelmar uninstall [--all]")
    key = pair.KEY.expanduser()
    steps = []

    def step(what: str, done) -> None:
        try:
            done()
            steps.append(f"{what}: done")
        except (Refused, OSError, subprocess.CalledProcessError, ValueError) as error:
            steps.append(f"{what}: not done ({error})")

    if service.launched() or service.status()["on"]:
        step("the service, off", service.off)
    if key.is_file():

        def revoked() -> None:
            text, failed = call({"name": "computer"}, {"action": "revoke"})
            if failed:
                raise Refused(f"{text}: revoke it at {SITE}, Settings, Connections")

        step("this computer's key, revoked at the site", revoked)
        step("this computer's key, removed", key.unlink)
    for agent in installed():
        step(f"rosadelmar, removed from {TITLES[agent]}", lambda agent=agent: removed(agent))
    for named in release.links(release.BIN, release.ROOT):
        step(f"{shown_path(named)}, removed", named.unlink)
    if release.ROOT.exists():
        step(f"{shown_path(release.ROOT)}, removed", lambda: shutil.rmtree(release.ROOT))
    if argv == ["--all"]:
        for folder in (Path("~/rosa-local").expanduser(), key.parent):
            if folder.exists():
                step(f"{shown_path(folder)}, removed", lambda folder=folder: shutil.rmtree(folder))
    for line in steps:
        print(f"  - {line}")
    return 0 if all(line.endswith(": done") for line in steps) else 1


def version() -> int:
    """The release this computer's service serves, alone on stdout: the version on trial here,
    where `rosadelmar update` laid one (`rosa_local.release.trial`), else this command's own. Where
    the two differ, the kept one, which this command runs until the one on trial keeps itself, is
    said beside it on stderr. A command run from a checkout, no release laid, says its own."""
    from rosa_local import release

    trying = release.trial(release.ROOT) if release.laid() else None
    served = __version__ if trying is None else trying[0]
    print(served)
    if served != __version__:
        print(
            f"rosadelmar: {served} is on trial, which this computer's service serves; "
            f"{__version__} is kept, which this command runs until {served} keeps itself",
            file=sys.stderr,
        )
    return 0


UPLOAD = """\
rosadelmar upload TASK [FOLDER] [--team TEAM]

Sends an offered task's data files that have no URL (its [[data]] and [[environment.rows]] rows
with none) to rosadelmar, then asks `task.fetch`, which brings the task's data into its cluster.

It asks `task.upload` for a link to each file rosadelmar does not hold yet, finds that file in
FOLDER (this folder unless named) by its SHA-256 and size, at its row's path or anywhere beneath,
and sends it. A link takes that file's bytes alone, once, so a file of other bytes is never sent.
A file it cannot find is named, and nothing is fetched until rosadelmar holds every one: run it
again once they are there. Each file's line is on stderr, and on stdout `task.fetch`'s answer, or,
where a file is missing, what was sent, kept and missing, as JSON.
"""

# The most of an answer's text one call of the site's `text` reads.
TEXT_MOST = 40_000


def _answer(tools: dict, given: dict) -> tuple[dict, str]:
    """A request's line, and its answer's text whole: beside the line where it fits in one answer,
    else read from the asker's log with `text`."""
    text, failed = call(tools["ask"], given)
    line, _, rest = text.partition("\n")
    if failed:
        raise Refused(text)
    said = json.loads(line)
    if said.get("state") != "done":
        raise Refused(f"{given['verb']}: {said.get('state')}: {said.get('detail') or said}")
    if rest or not isinstance(said.get("text"), list):
        return said, rest
    team = {"team": given["team"]} if "team" in given else {}
    session = json.loads(call(tools["session"], team)[0])
    log = "runs-requests" if session["staff"] else f"yours-{session['org']['id']}"
    (at, size), parts = said["text"], []
    while size > 0:
        take = min(size, TEXT_MOST)
        part, failed = call(tools["text"], {"log": log, "at": at, "size": take, **team})
        if failed:
            raise Refused(part)
        parts.append(part)
        at, size = at + take, size - take
    return said, "".join(parts)


def _found(folder: Path, entry: dict, digests: dict) -> Path | None:
    """The file in `folder` that is `entry`'s, by its size and SHA-256: at one of its rows' paths,
    else anywhere beneath, each file of that size hashed once (`digests`)."""

    def digest(path: Path) -> str:
        if path not in digests:
            with path.open("rb") as handle:
                digests[path] = hashlib.file_digest(handle, "sha256").hexdigest()
        return digests[path]

    def matches(path: Path) -> bool:
        return path.is_file() and path.stat().st_size == entry["bytes"]

    def beneath() -> Iterator[Path]:
        for root, folders, names in os.walk(folder):
            folders[:] = [one for one in folders if one != ".git"]
            yield from (Path(root) / name for name in names)

    at_rows = (folder / path for path in entry["paths"])
    for path in itertools.chain(at_rows, beneath()):
        if matches(path) and digest(path) == entry["sha256"]:
            return path
    return None


def _sent(path: Path, entry: dict) -> tuple[int, str]:
    """Send one file to its link: the status, and the store's words where it refused. Only the
    link's own headers go with it, never this computer's key."""
    with path.open("rb") as handle:
        asked = urllib.request.Request(
            entry["url"],
            data=handle,
            method="PUT",
            headers={
                **entry["headers"],
                "Content-Length": str(entry["bytes"]),
                "Content-Type": "application/octet-stream",
            },
        )
        try:
            with urllib.request.urlopen(asked, timeout=300) as reply:
                return reply.status, ""
        except urllib.error.HTTPError as reply:
            return reply.code, reply.read().decode(errors="replace")
        except (OSError, http.client.HTTPException) as error:
            # No answer at all, which sends nothing: the same send may be made again.
            return 0, f"{type(error).__name__}: {error}"


def upload(argv: list[str]) -> int:
    """`rosadelmar upload TASK [FOLDER]`: what `UPLOAD` says."""
    if argv[:1] in (["-h"], ["--help"]):
        print(UPLOAD)
        return 0
    parser = argparse.ArgumentParser(prog="rosadelmar upload", add_help=False)
    parser.add_argument("task")
    parser.add_argument("folder", nargs="?", default=".")
    parser.add_argument("--team")
    options = parser.parse_args(argv)
    folder = Path(options.folder)
    if not folder.is_dir():
        raise Refused(f"{folder} is not a folder")
    tools = {tool["name"]: tool for tool in mcp("tools/list", {})["tools"]}
    team = {"team": options.team} if options.team else {}
    asked = {"verb": "task.upload", "params": {"task": options.task}, **team}
    said = json.loads(_answer(tools, asked)[1])
    kept, sent, missing, failed, digests = list(said["kept"]), [], [], [], {}
    for path in said["kept"]:
        print(f"{path}: rosadelmar holds it already", file=sys.stderr)
    entries, again = list(said["upload"]), True
    while entries:
        expired = []
        for entry in entries:
            named = ", ".join(entry["paths"])
            found = _found(folder, entry, digests)
            if found is None:
                missing.append({key: entry[key] for key in ("paths", "sha256", "bytes")})
                print(f"{named}: no file in {folder} of its size and SHA-256", file=sys.stderr)
                continue
            status, words = _sent(found, entry)
            if status == 200:
                sent.extend(entry["paths"])
                print(f"{named}: sent from {found}", file=sys.stderr)
            elif status == 412:
                # Another send put the same bytes there first.
                kept.extend(entry["paths"])
                print(f"{named}: rosadelmar holds it already", file=sys.stderr)
            elif status == 403 and again:
                expired.append(entry["sha256"])
            else:
                failed.append({"paths": entry["paths"], "status": status, "said": words})
                print(f"{named}: refused, HTTP {status}: {words}", file=sys.stderr)
        # A link that ended before its file went is asked for again, once.
        entries, again = [], False
        if expired:
            fresh = json.loads(_answer(tools, asked)[1])["upload"]
            entries = [entry for entry in fresh if entry["sha256"] in expired]
    if missing or failed:
        print(
            json.dumps(
                {
                    "task": options.task,
                    "sent": sorted(sent),
                    "kept": sorted(kept),
                    "missing": missing,
                    "failed": failed,
                }
            )
        )
        return 1
    # A fetch still going answers where to read its line, which is no failure.
    text, refused = call(
        tools["ask"], {"verb": "task.fetch", "params": {"task": options.task}, **team}
    )
    line = text.partition("\n")[0]
    print(line, file=sys.stderr if refused else sys.stdout)
    return 1 if refused or json.loads(line).get("state") in ("refused", "failed", "unknown") else 0


def main(argv: list[str]) -> int:
    if argv[:1] == ["--version"]:
        return version()
    if not argv or argv[0] in {"-h", "--help", "help"}:
        print(__doc__)
        print(f"This is rosadelmar {__version__}.")
        return 0
    if argv[0] == "play":
        # It asks no site, so it needs neither a key nor ROSADELMAR_SITE.
        from rosadelmar import play

        return play.main(argv[1:])
    if not (SITE.startswith("https://") or ours(SITE)):
        raise Refused(
            f"ROSADELMAR_SITE is {SITE}: this computer's key goes only to a site over https://, "
            "or over http:// on this computer's loopback"
        )
    if argv[0] not in ("mcp", "update"):
        from rosa_local.cli import notice

        if said := notice():
            print(f"rosadelmar: {said}", file=sys.stderr)
    if argv[0] == "login":
        return login(argv[1:])
    if argv[0] == "connect":
        return connect(argv[1:])
    if argv[0] == "mcp":
        return Relay().serve()
    if argv[0] == "update":
        return rosa_local(argv)
    if argv[0] == "uninstall":
        return uninstall(argv[1:])
    if argv[0] == "upload":
        return upload(argv[1:])
    # `computer setup|status|doctor|service|harness` are rosa-local's; `computer NAME=VALUE…` is the
    # tool's, as any tool.
    if argv[0] == "computer" and argv[1:2] and argv[1] in ROSA_LOCAL_VERBS:
        return rosa_local(argv[1:])
    tools = {tool["name"]: tool for tool in mcp("tools/list", {})["tools"]}
    if argv[0] == "tools":
        for tool in tools.values():
            print(
                json.dumps(
                    {
                        "name": tool["name"],
                        "description": tool["description"],
                        "arguments": tool["inputSchema"],
                    }
                )
            )
        return 0
    if argv[0] not in tools:
        raise Refused(f"no tool {argv[0]!r}: one of {', '.join(tools)}")
    tool, rest = tools[argv[0]], argv[1:]
    if rest[:1] in (["-h"], ["--help"]):
        print(usage(tool))
        return 0
    follow = "--all" in rest
    given = arguments(tool, [one for one in rest if one != "--all"])
    ask = call_until_ended if given.get("wait") == "ended" else call
    while True:
        text, failed = ask(tool, given)
        if failed:
            print(text, file=sys.stderr)
            return 1
        last = last_line(text)
        # A cut answer's last line says where to go on from; a followed read prints only the last of
        # them.
        if not (follow and "cut" in last and "after" in last):
            print(text)
            return 0
        print(text.rpartition("\n")[0], flush=True)
        given = {**given, "after": last["after"]}


def command() -> None:
    """The installed command's entry, and the file's."""
    try:
        sys.exit(main(sys.argv[1:]))
    except Refused as refused:
        print(str(refused).lstrip(), file=sys.stderr)
        sys.exit(getattr(refused, "code", 2))


if __name__ == "__main__":
    command()
