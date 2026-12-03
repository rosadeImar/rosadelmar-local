# rosadelmar

The source of `rosadelmar`, the command a person runs on their own computer to work with
[Rosadelmar](https://rosadelmar.com), and of rosa-local, its service there, which runs a research run's
agents on the harnesses you add, on your own logins. `src/rosadelmar` is the command,
`src/rosa_local` the service, and `requirements.txt` the libraries they import beyond Python's standard
library, at the versions and hashes the release carries.

A lab on your computer is your own agent running as you, with your access: read `SECURITY.md`
before you serve labs.

Install it and set your computer up with one line:

    curl -fsSL https://app.rosadelmar.com/install.sh | sh

The script is `install.sh` here. It downloads the release the site names, checks it by its SHA-256,
lays it in your home and runs `rosadelmar computer setup`, which pairs the computer to your account
by one approval in your browser and turns its service on. Signed in to the site, Settings,
Connections, Set up a computer gives the same line with a setup code, which pairs with no approval.
The service then updates itself to each release we sign, unless you turn that off (`rosadelmar
update off`), and the same line puts right a computer its own update cannot.

## Reading what you installed

A release lays its sources as they are here: each version in `~/.local/share/rosa-local/VERSION/`,
its Python files under `python/lib/python3.14/site-packages/` (`rosadelmar`, `rosa_local`, `compute`,
`runtime`) and its models under `config/models/` and what it knows of a few harnesses under `config/harnesses/`. To see that yours is this tree, diff it against the
commit tagged with its version (`rosadelmar --version`):

    v=$(rosadelmar --version)
    git checkout "v$v"
    diff -r --exclude=__pycache__ src/rosa_local ~/.local/share/rosa-local/$v/python/lib/python3.14/site-packages/rosa_local

## Running it from source

With Python 3.14 and this tree:

    python3.14 -m venv .venv
    .venv/bin/pip install --require-hashes -r requirements.txt
    PYTHONPATH=src .venv/bin/python -m rosadelmar.cli --help

`rosadelmar login` pairs the computer, and every other verb then calls the site's MCP server as its
person; `python -m rosa_local.cli` is the service's own command.

## Issues and changes

Each commit here is one release, tagged with its version: the source that release installs, with no
other history. Issues are welcome; pull requests are not merged, since this is a copy of each
release and not where it is written. Report a vulnerability privately: `SECURITY.md`.

Licensed under the Apache License 2.0: `LICENCE`. The model files under `config/models/` come from
models.dev, under the MIT License: `NOTICE`.
