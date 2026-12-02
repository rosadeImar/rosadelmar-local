#!/bin/sh
# Install rosadelmar, the command your agent reaches the website by and whose service lets your own
# Codex, Claude Code or Cursor work as the agents of your runs (rosa-local, inside it), into your
# home, with no root, on a Mac on Apple silicon or on Linux on x86-64 or ARM64, and set this
# computer up. The website serves this file at its origin (/install.sh):
#
#     curl -fsSL https://app.rosadelmar.com/install.sh | sh
#
# It asks the website for the release this computer takes (a plain line, `VERSION URL SHA256`, read
# by nothing but sh), lays it, and runs the laid release's setup, `rosadelmar computer setup`, which
# pairs the computer, turns its service on and adds rosadelmar to the agents installed here. A
# computer with no key pairs by its person's one approval in a browser, at the link setup prints; one
# paired already keeps its key (~/.config/rosa-local/computer-key), which the release is asked by,
# and its pairing. So the same line installs, sets up, and puts right a rosadelmar too old for the
# relay: the release it lays is checked by the SHA-256 the website names, whatever key signed it,
# where a rosadelmar's own update lays only a release signed by a key it carries.
#
# With --setup CODE, the setup code the website shows a signed-in person in its own line, the code
# pairs the computer with no approval. With --url and --sha256 it lays the release they name and
# stops there. --update, which older lines say, is the line itself.
#
# It downloads the release, checks it is the one named by its SHA-256, extracts it in a folder of
# its own inside ~/.local/share/rosa-local, and runs the release's own Python to lay itself there
# (`python -m rosa_local.release --lay`): each version in its own folder, `current` linking the one this
# computer runs, and each command linked from ~/.local/bin through it.
#
# The website is https://app.rosadelmar.com unless --site or ROSA_LOCAL_SITE names another (a staging
# page), which its setup is given too. The body is one function called on the last line, so a
# download cut off part-way runs nothing.
set -eu

rosa_local_install() {
  url='' sha='' code='' laid_only='' site=${ROSA_LOCAL_SITE:-https://app.rosadelmar.com}
  while [ $# -gt 0 ]; do
    case "$1" in
      --url) url=$2; shift 2 ;;
      --sha256) sha=$2; shift 2 ;;
      --setup) code=$2; shift 2 ;;
      --update) shift ;;
      --site) site=$2; shift 2 ;;
      *) echo "install: $1 is no option of this script: it takes --setup CODE, or --url and --sha256, or none" >&2; exit 2 ;;
    esac
  done
  site=${site%/}
  if [ -n "$url$sha" ]; then
    if [ -z "$url" ] || [ -z "$sha" ] || [ -n "$code" ]; then
      echo "install: give --url and --sha256 together, and not with --setup" >&2
      exit 2
    fi
    laid_only=1
  elif [ -n "$code" ]; then
    case "$code" in
      "" | *[!A-Za-z0-9_-]*) echo "install: $code is no setup code: copy the line again from $site/computer" >&2; exit 2 ;;
    esac
  fi
  keyed="$HOME/.config/rosa-local/computer-key"
  case "$(uname -s) $(uname -m)" in
    "Darwin arm64") platform=mac ;;
    "Linux x86_64") platform=linux-amd64 ;;
    "Linux aarch64") platform=linux-arm64 ;;
    *) echo "install: no release of rosadelmar is built for $(uname -s) $(uname -m): ask for one at $site/settings/connections, Another computer?" >&2; exit 3 ;;
  esac
  if command -v sha256sum > /dev/null; then hash="sha256sum"; else hash="shasum -a 256"; fi

  share="$HOME/.local/share/rosa-local"
  mkdir -p "$share"
  incoming=$(mktemp -d "$share/.incoming-XXXXXX")
  trap 'rm -rf "$incoming"' EXIT
  if [ -n "$code" ]; then
    asked="$site/api/v1/computers/setup/$code?platform=$platform&format=text"
    if ! status=$(curl -sSL -o "$incoming/release.txt" -w '%{http_code}' "$asked"); then
      echo "install: $site is out of reach: try the line again" >&2
      exit 5
    fi
    case "$status" in
      200) ;;
      404) echo "install: $site knows no setup code $code: copy a fresh line from $site/computer" >&2; exit 6 ;;
      410) echo "install: the setup code $code is spent or has expired: copy a fresh line from $site/computer (where rosadelmar is installed already, run \`rosadelmar computer setup\`)" >&2; exit 6 ;;
      *) echo "install: $site answered $status for the setup code: try the line again" >&2; exit 5 ;;
    esac
    read -r version url sha < "$incoming/release.txt"
    echo "install: rosadelmar $version for $platform"
  elif [ -z "$url" ]; then
    # The key, where this computer keeps one, goes in a header read from a file of this folder, which
    # only this user may enter, so that no other user sees it in curl's arguments; `read` and
    # `printf` are the shell's own. A computer with none asks as anyone may.
    : > "$incoming/authorization"
    if [ -r "$keyed" ]; then
      read -r key < "$keyed"
      printf 'Authorization: Bearer %s\n' "$key" > "$incoming/authorization"
    fi
    asked="$site/api/v1/computers/releases?platform=$platform&format=text"
    if ! status=$(curl -sSL -H "@$incoming/authorization" -o "$incoming/release.txt" -w '%{http_code}' "$asked"); then
      echo "install: $site is out of reach: try the line again" >&2
      exit 5
    fi
    case "$status" in
      200) ;;
      401 | 403) echo "install: $site refuses this computer's key (revoked, or its person is in no team now): remove $keyed and run this line again, which pairs it afresh" >&2; exit 6 ;;
      409) echo "install: $site names no release of rosadelmar for $platform" >&2; exit 6 ;;
      *) echo "install: $site answered $status for this computer's release: try the line again" >&2; exit 5 ;;
    esac
    read -r version url sha < "$incoming/release.txt"
    echo "install: rosadelmar $version for $platform"
  fi
  curl -fsSL -o "$incoming/release.tar.gz" "$url"
  got=$($hash "$incoming/release.tar.gz" | cut -d ' ' -f 1)
  if [ "$got" != "$sha" ]; then
    echo "install: what came from $url is $got, not the release named $sha: nothing is installed" >&2
    exit 4
  fi
  tar -xzf "$incoming/release.tar.gz" -C "$incoming"
  "$incoming/rosa-local/python/bin/python3" -I -m rosa_local.release --lay
  # The person's command: rosadelmar, whose `computer` verbs are rosa-local's.
  case ":$PATH:" in
    *":$HOME/.local/bin:"*) ;;
    *) echo "install: put $HOME/.local/bin on your PATH to run rosadelmar by name" >&2 ;;
  esac
  [ -z "$laid_only" ] || return 0
  # Setup reads nothing of stdin, which under `curl | sh` is this script: a pairing that needs its
  # person prints the link they approve at, and a sign-in that needs them reads their terminal
  # itself. On a computer that keeps its key it pairs nothing.
  if [ -n "$code" ]; then set -- --code "$code"; else set --; fi
  if ROSA_LOCAL_SITE=$site "$share/current/bin/rosadelmar" computer setup "$@" < /dev/null; then
    return 0
  else
    ended=$?
  fi
  echo "install: rosadelmar is installed, but this computer is not ready yet (setup ended $ended): do what it says above, then run \`rosadelmar computer setup\` again to finish${code:+ (not this line: its setup code may be spent)}" >&2
  exit "$ended"
}

rosa_local_install "$@"
