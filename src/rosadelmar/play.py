"""`rosadelmar play FOLDER`: an offered task's folder played on this computer, before it is offered.

The command's side (`main`) reads the folder's `task.toml`, makes the target as an offer makes it,
from the files its `[target]` names, and lays a room: the task's own files, its `target.zip`, its
data rows' files, and `scenario_process.py`, the file every room and agent of ours is given, which
stands in for our harness here as it does there. Then it plays the starter and each program
`[target] try` names, each in a process of its own on the Python it runs on (the release's own, or
the one `--python` names), on seeds it draws: the same seeds for every program, never a grade's,
which stay ours. A program that breaks, is refused by the grading or runs past the task's deadline
for those seeds ends its own play, and the next one plays.

The room's side is this same file, run by its path in that process (`_room`): it imports nothing
of the command, so any Python with the standard library from 3.11 runs it.

What it cannot play it refuses by name: a task that calls a model, reads runs or builds an
environment, whose grading only our machines can run (`task.check`). What it does not test it says:
our Linux machines, our library versions and our security limits, which a room's processes run
under. A local score is never sent anywhere: a run's first grade, of the starter, is ours.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import tomllib
import zipfile
from pathlib import Path

PLAY = """\
rosadelmar play FOLDER [--seeds N] [--part feedback|holdout] [--data FOLDER] [--target FOLDER]
    [--python PYTHON]

Plays an offered task's folder on this computer, before you offer it: its starter and each program
its [target] try names, each in a process of its own, with its grading.py and the stand-in for our
harness every room of ours runs, scenario_process.py. Each program plays the same seeds, which it
draws, and it prints each one's score, or why it was refused, broke or ran past the task's deadline.
It sends nothing anywhere.

  --seeds N        how many seeds each program plays: 20 unless set
  --part P         feedback, unless holdout: the part data.part names to the grading
  --data FOLDER    where the task's [[data]] rows' files are, each found by its size and SHA-256,
                   as `rosadelmar upload` finds them
  --target FOLDER  the folder of the target's files, for a [target] in another repository; else
                   the Git repository FOLDER is in
  --python PYTHON  the Python to play on: the one that has the task's [libraries], 3.11 or newer

A task that calls a model, reads runs or builds an [environment] is refused by name: task.check
plays it on our machines. It ends with what it did not test: our Linux machines, our library
versions and our security limits. It ends with status 1 when the starter does not score or the
grading itself fails.
"""
# The stand-in for our harness, as the release and a checkout both lay it beside this package.
SCENARIO_PROCESS = (
    Path(__file__).resolve().parents[1] / "research/tasks/offered" / "scenario_process.py"
)
# The task's own files a room holds, beside its target.zip.
TASK_FILES = ("task.toml", "grading.py", "program_call.py")
STARTER, STARTER_FOLDER, ENTRY = "starter.py", "starter", "program.py"
# What a seed is: a whole number below 2^62.
SEEDS_BELOW = 2**62
# The Python the stand-in needs: tomllib's.
OLDEST = (3, 11)
# The tables of task.toml whose grading only our machines can play, and why.
UNPLAYABLE = {
    "model": "its grading calls a model ([model]), which only our grading reaches",
    "reads": "its data is our runs ([reads]), which only our machines are lent",
    "environment": "it builds an [environment], whose image only our machines build",
}
# The last lines of a play's own output that a failure shows.
TAIL = 12
# A distribution's name, without what a requirement adds to it.
DISTRIBUTION = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
# What the room's process prints of the Python it runs on and the libraries it lacks.
PROBE = """
import importlib.metadata, json, sys
lacks = []
for name in sys.argv[1:]:
    try:
        importlib.metadata.distribution(name)
    except importlib.metadata.PackageNotFoundError:
        lacks.append(name)
print(json.dumps({"version": list(sys.version_info[:3]), "lacks": lacks}))
"""


class Refused(Exception):
    """What cannot be played, said to the person as it is."""


def main(argv: list[str]) -> int:
    if argv[:1] in (["-h"], ["--help"]):
        print(PLAY)
        return 0
    parser = argparse.ArgumentParser(prog="rosadelmar play", add_help=False)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--seeds", type=int, default=20)
    parser.add_argument("--part", choices=("feedback", "holdout"), default="feedback")
    parser.add_argument("--data", type=Path)
    parser.add_argument("--target", type=Path)
    parser.add_argument("--python", default=sys.executable)
    options = parser.parse_args(argv)
    try:
        return play(options)
    except Refused as refused:
        print(f"rosadelmar play: {refused}", file=sys.stderr)
        return 2


def play(options: argparse.Namespace) -> int:
    """Each program's play, said on stdout: the starter's first."""
    folder = options.folder
    if not (folder / "task.toml").is_file():
        raise Refused(f"{folder} holds no task.toml: name a task's folder")
    task = tomllib.loads((folder / "task.toml").read_text())
    if found := [why for table, why in UNPLAYABLE.items() if table in task]:
        raise Refused(f"{'; '.join(found)}. Offer it and ask task.check, which plays it on ours")
    if options.seeds < 1:
        raise Refused("--seeds is 1 or more")
    python = shutil.which(options.python) or options.python
    probed = _probe(python, task.get("libraries", {}).get("graded", []))
    target = task.get("target", {})
    root = _target_root(folder, target, options.target)
    seeds = [random.SystemRandom().randrange(SEEDS_BELOW) for _ in range(options.seeds)]
    limit = _limit(task, options.part, len(seeds))
    entry = task.get("program", {}).get("file", ENTRY)
    version = ".".join(map(str, probed["version"]))
    print(f"{task['name']}: {len(seeds)} seeds of its {options.part} part, on Python {version}")
    if probed["lacks"]:
        print(
            f"  this Python lacks {', '.join(probed['lacks'])}, which [libraries] graded lists: "
            "name one that has them with --python"
        )
    with tempfile.TemporaryDirectory(prefix="rosadelmar-play-") as scratch:
        room = Path(scratch) / "room"
        _lay_room(folder, task, root, options.data, room)
        failed = False
        for number, (name, files) in enumerate(_programs(folder, target, root, entry)):
            if files is None:
                print(f"  {name}: no such file")
                failed |= number == 0
                continue
            place = Path(scratch) / f"program-{number}"
            for path, data in files.items():
                (place / path).parent.mkdir(parents=True, exist_ok=True)
                (place / path).write_bytes(data)
            said = _played(python, room, place, entry, options.part, seeds, limit)
            print(f"  {name}: {_said(said)}")
            failed |= "failed" in said or (number == 0 and "score" not in said)
            for line in said.get("tail", []):
                print(f"      {line}")
    print(
        "Not tested here: our Linux machines, our library versions and our security limits (each "
        "scenario in a process of its own that can write no file and start none, with no "
        "network). task.check plays it on ours."
    )
    return 1 if failed else 0


def _probe(python: str, graded: list[str]) -> dict:
    """The Python's version and the libraries of ``graded`` it lacks, as it says them."""
    names = [found[0] for name in graded if (found := DISTRIBUTION.match(name))]
    try:
        done = subprocess.run(
            [python, "-I", "-c", PROBE, *names], capture_output=True, text=True, check=False
        )
    except OSError as exc:
        raise Refused(f"{python} does not run: {exc}") from None
    if done.returncode:
        raise Refused(f"{python} does not run: {done.stderr.strip()[-500:]}")
    probed = json.loads(done.stdout)
    if tuple(probed["version"][:2]) < OLDEST:
        older = ".".join(map(str, probed["version"]))
        raise Refused(
            f"{python} is Python {older}, and scenario_process.py needs 3.11 or newer: name one "
            "with --python"
        )
    return probed


def _target_root(folder: Path, target: dict, named: Path | None) -> Path | None:
    """The folder the target's files are read from: the one ``--target`` names, else, for a
    target that names no repository, the Git repository the task's folder is in, as an offer reads
    the folder's own repository. None for a task with no target."""
    if not target:
        return None
    if named is not None:
        if not named.is_dir():
            raise Refused(f"{named} is not a folder")
        return named
    if "repository" in target:
        raise Refused(f"its target is in {target['repository']}: name a folder of it with --target")
    done = subprocess.run(
        ["git", "-C", str(folder), "rev-parse", "--show-toplevel"],
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode:
        raise Refused(f"{folder} is in no Git repository: name its target's folder with --target")
    return Path(done.stdout.strip())


def _target_zip(root: Path | None, target: dict) -> bytes:
    """The target as an offer zips it: each file under the paths ``[target] files`` names, stored,
    in name order, with fixed dates (``snapshot_builder.zipped``). A link is refused, as an offer
    refuses it; Git's own folder and Python's caches are left out."""
    files: dict[str, bytes] = {}
    for name in target.get("files", []):
        top = root / name
        if not top.exists():
            raise Refused(f"the target's {name} is not in {root}")
        paths = [top] if top.is_file() else sorted(top.rglob("*"))
        for path in paths:
            relative = path.relative_to(root)
            if {".git", "__pycache__"} & set(relative.parts) or path.is_dir():
                continue
            if path.is_symlink():
                raise Refused(f"the target's {relative.as_posix()} is a link, not a file")
            files[relative.as_posix()] = path.read_bytes()
    out = tempfile.SpooledTemporaryFile()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as archive:
        for name in sorted(files):
            entry = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = 0o644 << 16
            archive.writestr(entry, files[name])
    out.seek(0)
    return out.read()


def _lay_room(folder: Path, task: dict, root: Path | None, data: Path | None, room: Path) -> None:
    """The room a program plays in: the task's own files, its target, its data rows' files, the
    public ones under ``data/`` and the private ones under ``private/`` (``task_data``), each found
    in ``data`` by its size and SHA-256, and the stand-in for our harness."""
    room.mkdir()
    for name in TASK_FILES:
        if (folder / name).is_file():
            shutil.copyfile(folder / name, room / name)
    (room / "target.zip").write_bytes(_target_zip(root, task.get("target", {})))
    shutil.copyfile(SCENARIO_PROCESS, room / SCENARIO_PROCESS.name)
    rows = task.get("data", [])
    if rows and data is None:
        raise Refused("its [[data]] rows' files are played from a folder: name it with --data")
    from rosadelmar.cli import _found

    missing, digests = [], {}
    for row in rows:
        entry = {"paths": [row["path"]], "bytes": row["bytes"], "sha256": row["sha256"]}
        found = _found(data, entry, digests)
        if found is None:
            missing.append(row["path"])
            continue
        laid = room / ("private" if row["scope"] == "private" else "data") / row["path"]
        laid.parent.mkdir(parents=True, exist_ok=True)
        laid.symlink_to(found.resolve())
    if missing:
        raise Refused(f"no file in {data} of the size and SHA-256 of {', '.join(missing)}")


def _programs(folder: Path, target: dict, root: Path | None, entry: str):
    """The starter, then each program ``[target] try`` names, each its name and its files by their
    paths in its folder (its one file as ``entry``), or None for one that is not there."""
    if "starter" in target:
        path = root / target["starter"]
        yield target["starter"], {entry: path.read_bytes()} if path.is_file() else None
    elif (folder / STARTER).is_file():
        yield STARTER, {entry: (folder / STARTER).read_bytes()}
    else:
        own = folder / STARTER_FOLDER
        files = {
            path.relative_to(own).as_posix(): path.read_bytes()
            for path in sorted(own.rglob("*"))
            if path.is_file() and "__pycache__" not in path.parts
        }
        yield f"{STARTER_FOLDER}/", files or None
    for name in target.get("try", []):
        path = root / name
        yield name, {entry: path.read_bytes()} if path.is_file() else None


def _limit(task: dict, part: str, seeds: int) -> float:
    """The seconds a program's play may take: its seeds' share of the task's deadline for its part,
    as a room's share is, and a build's own for a task that builds."""
    resources = task.get("resources", {})
    share = resources["inference_deadline"] / task["scenarios"][part]
    return share * seeds + resources.get("wall_time", 0)


def _played(
    python: str, room: Path, place: Path, entry: str, part: str, seeds: list[int], limit: float
) -> dict:
    """One program's play, in a process of its own (``_room``), ended with all it started past
    ``limit``: what it said, or why it said nothing, with the last lines it printed."""
    out, log = place.with_suffix(".json"), place.with_suffix(".log")
    built = place.with_name(f"{place.name}-built")
    built.mkdir()
    argv = [python, "-I", str(Path(__file__).resolve()), str(room), str(place / entry)]
    argv += [part, str(built), str(out), *map(str, seeds)]
    with log.open("wb") as printed:
        process = subprocess.Popen(
            argv,
            cwd=place,
            stdin=subprocess.DEVNULL,
            stdout=printed,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        try:
            process.wait(timeout=limit)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
            return {"hung": limit}
        finally:
            # Whatever it started is ended with it.
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
    if out.is_file():
        said = json.loads(out.read_text())
    else:
        said = {"failed": f"its process ended with status {process.returncode}, saying nothing"}
    if "score" not in said:
        said["tail"] = log.read_text(errors="replace").splitlines()[-TAIL:]
    return said


def _said(said: dict) -> str:
    """One program's play in words."""
    seed = f" on seed {said['seed']}" if said.get("seed") is not None else ""
    if "score" in said:
        return f"{said['score']:.6g} over {said['seeds']} seeds"
    if "refused" in said:
        public = f" {json.dumps(said['public'])}" if said.get("public") else ""
        return f"refused{seed}: {said['refused']}{public}"
    if "broke" in said:
        return f"broke{seed}: {said['broke']}"
    if "hung" in said:
        return f"ran past the task's deadline for these seeds, {said['hung']:.0f} s"
    return f"the grading failed{seed}: {said['failed']} (a failure of the task, not the program)"


class _Broke(BaseException):
    """The program's own failure, carried through the grading, which it may not catch."""


def _room(room: Path, entry: Path, part: str, built: Path, out: Path, seeds: list[int]) -> None:
    """A program's play in this process, as a room plays it: the task's grading and program call
    with ``scenario_process`` standing in for our harness, the program loaded afresh for each
    seed, its build once, before them, for a task that builds. What it says is written to ``out``:
    its score over the seeds, or the first seed's failure, the program's (``broke``, or ``refused``
    by the grading) or the task's own (``failed``)."""
    sys.path[:0] = [str(room)]
    sys.path.append(str(room / "target.zip"))
    import scenario_process

    def said(**words) -> None:
        out.write_text(json.dumps(words))

    scenario_process.stand_in_for_the_harness()
    data = scenario_process.task_data(room)
    given = () if data is None else (data._replace(part=part),)
    try:
        calls = scenario_process.program_calls(room, built)
        import grading
    except BaseException as exc:  # noqa: BLE001 - the task's own code
        return said(failed=scenario_process.describe(exc, room / "grading.py"), seed=None)
    try:
        if calls.build is not None:
            calls.build(entry)
            if calls.check is not None:
                calls.check(entry)
    except BaseException as exc:  # noqa: BLE001 - the program's build
        return said(broke=f"its build: {scenario_process.describe(exc, entry)}", seed=None)
    rows = []
    for seed in seeds:
        try:
            program = calls.load(entry)
        except BaseException as exc:  # noqa: BLE001 - the program's own code
            return said(broke=scenario_process.describe(exc, entry), seed=seed)

        def ask(request, program=program):
            try:
                return calls.answer(program, request)
            except BaseException as exc:  # noqa: BLE001 - the program's own code
                raise _Broke(scenario_process.describe(exc, entry)) from None

        try:
            rows.append(grading.run_scenario(seed, room / "target.zip", ask, *given))
        except _Broke as broke:
            return said(broke=str(broke), seed=seed)
        except scenario_process.CandidateInvalid as exc:
            return said(refused=str(exc), public=exc.public, seed=seed)
        except BaseException as exc:  # noqa: BLE001 - the task's own code
            return said(failed=scenario_process.describe(exc, room / "grading.py"), seed=seed)
    try:
        score = float(grading.score(rows))
    except BaseException as exc:  # noqa: BLE001 - the task's own code
        return said(failed=scenario_process.describe(exc, room / "grading.py"), seed=None)
    return said(score=score, seeds=len(seeds))


if __name__ == "__main__":
    room, entry, part, built, out, *seeds = sys.argv[1:]
    _room(Path(room), Path(entry), part, Path(built), Path(out), [int(seed) for seed in seeds])
