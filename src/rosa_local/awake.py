"""A person's computer kept awake while ``rosa_local.host`` holds a session there.

A run's clock and its machine dollars run on while its computer sleeps, and the labs of a computer
that is away are ended five minutes after their run ends, with what had come up of them, so what
they had not pushed is lost. So while the host holds a session, opening, working or resting, it
holds its system's inhibitor of sleep, and lets it go once it holds none (``host._Standing``):

- on a Mac, ``caffeinate -i``, which keeps it from sleeping while idle;
- on Linux, logind's lock, ``systemd-inhibit --what=idle:sleep --mode=block``, which keeps it from
  sleeping. logind's polkit gives that lock to a process of a person at the computer, a service of
  theirs while they are logged in to its screen among them, and asks an administrator for it
  otherwise (a service while its person is logged out, a host run over SSH), which nothing here can
  answer: so there it takes ``--what=idle`` alone, which polkit gives anyone, and which keeps
  logind's own idle action from acting but not a desktop's suspend; and none where neither is
  given (no logind, no polkit), each refusal said in ``refused``.

Each command holds its inhibitor while the program it runs lives, here a shell that says it
started and then reads the host's pipe to its end: so the inhibitor goes as the host lets it go,
and as the host ends, however it ends. Neither keeps a computer awake whose lid is closed (a Mac's,
or logind's lid switch, which ignores the lock unless its person set it not to).

``probe`` and ``wakeful`` are the doctor's: what this computer holds as a session opens, taken
once and let go; and why it does not sleep by itself, as many servers do not.
"""

from __future__ import annotations

import subprocess
import sys
import threading

# Whether this computer is a Mac, read as each inhibitor is taken.
MAC = sys.platform == "darwin"
_NAMED = ("--who=rosa-local", "--why=a lab of a run is on this computer")
# The ways each system holds its computer awake, best first: what each keeps the computer from, as
# its person reads it, and the command that holds it while the program it runs lives.
MAC_WAYS = (("sleeping while idle", ("caffeinate", "-i")),)
# Each asks no password: where polkit wants an administrator's, as outside a local session, the lock
# is refused at once and the next way is taken, and no prompt reaches the person's terminal.
LINUX_WAYS = (
    (
        "sleeping",
        ("systemd-inhibit", "--no-ask-password", "--what=idle:sleep", "--mode=block", *_NAMED),
    ),
    (
        "going idle",
        ("systemd-inhibit", "--no-ask-password", "--what=idle", "--mode=block", *_NAMED),
    ),
)
# Asks logind whether the computer can suspend. It answers `s "na"` where the computer cannot, and
# else `s "yes"`, "challenge" (with a password) or "no" (not by this person).
CAN_SUSPEND = (
    "busctl",
    "call",
    "org.freedesktop.login1",
    "/org/freedesktop/login1",
    "org.freedesktop.login1.Manager",
    "CanSuspend",
)
# What each command runs: a line once it runs, which is once its inhibitor is held, then the host's
# pipe read to its end.
_WHILE = ("/bin/sh", "-c", "echo && exec cat >/dev/null")


class Awake:
    """This computer's inhibitor of sleep, held while it is wanted (``want``): taken as it comes to
    be wanted, the best of its system's ways its system gives (``held``, None where it gives none,
    each refusal in ``refused``), and let go as it stops being wanted. So a refused way is asked for
    again only as a computer that held no session opens one."""

    def __init__(self) -> None:
        self.held: str | None = None
        self.refused: str | None = None
        self._wanted = False
        self._process: subprocess.Popen[bytes] | None = None
        self._lock = threading.Lock()

    def want(self, wanted: bool) -> None:
        with self._lock:
            if wanted == self._wanted:
                return
            self._wanted = wanted
            if wanted:
                self._take()
            elif self._process is not None:
                process, self._process, self.held = self._process, None, None
                # Its program reads the pipe to its end and ends, and the inhibitor with it.
                process.communicate()

    def _take(self) -> None:
        refused = []
        for held, command in MAC_WAYS if MAC else LINUX_WAYS:
            try:
                process = subprocess.Popen(
                    [*command, *_WHILE],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )
            except OSError as error:
                refused.append(f"{held} ({error})")
                continue
            assert process.stdout is not None
            if process.stdout.readline():
                self._process, self.held = process, held
                break
            said = process.communicate()[1].decode(errors="replace").strip()
            refused.append(f"{held} ({said or f'{command[0]} ended {process.returncode}'})")
        self.refused = "; ".join(refused) or None


def probe() -> tuple[str | None, str | None]:
    """What this computer is kept from as a session opens and why not more (``Awake``'s ``held``
    and ``refused``), as this process is: taken once and let go."""
    awake = Awake()
    awake.want(True)
    try:
        return awake.held, awake.refused
    finally:
        awake.want(False)


# The sessions on this computer, one a line, and the kind of screen one is on.
SESSIONS = ("loginctl", "list-sessions", "--no-legend")
SESSION_TYPE = ("loginctl", "show-session", "--property=Type", "--value")
# The kinds of screen a desktop's session is on, its sign-in screen's among them.
DESKTOPS = {"x11", "wayland", "mir"}


def _said(command: tuple[str, ...]) -> str | None:
    """What a command that asks logind prints, or None where it does not answer."""
    try:
        asked = subprocess.run(
            command, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return asked.stdout.strip() if asked.returncode == 0 else None


def wakeful(held: str | None) -> str | None:
    """Why this computer does not go to sleep by itself, as its person reads it, where it is kept
    from ``held`` (``probe``); None where it may, or where nothing says. A Linux whose logind says
    it cannot suspend cannot. One with no desktop has nothing that suspends it but logind's own
    idle action, which the host's lock holds (``LINUX_WAYS``)."""
    if MAC:
        return None
    if _said(CAN_SUSPEND) == 's "na"':
        return "this computer cannot sleep"
    sessions = _said(SESSIONS) if held is not None else None
    if sessions is None:
        return None
    kinds = [_said((*SESSION_TYPE, line.split()[0])) for line in sessions.splitlines() if line]
    if None in kinds or DESKTOPS & set(kinds):
        return None
    return "this computer has no desktop, so nothing puts it to sleep by itself"


__all__ = ["LINUX_WAYS", "MAC_WAYS", "Awake", "probe", "wakeful"]
