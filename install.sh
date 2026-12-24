#!/bin/sh
# Install Draftmaru in Codex and set it up. Usage: sh install.sh [--ref TAG] [options of tools/quick_setup.py]
set -eu

field() {
  "$python" -c 'import json, sys; print(json.loads(sys.argv[1])[sys.argv[2]])' "$1" "$2"
}

installed_folder() {
  "$python" -c 'import os, pathlib
home = pathlib.Path(os.environ.get("CODEX_HOME") or pathlib.Path.home() / ".codex")
found = sorted((path for path in (home / "plugins/cache").glob("*/draftmaru/*") if path.is_dir()), key=lambda path: path.stat().st_mtime)
print(found[-1] if found else "")'
}

main() {
  source=${FIGMA_FLOW_SOURCE:-jonsoku-dev/draftmaru}
  ref=
  if [ "${1-}" = --ref ]; then
    ref=${2:?--ref needs a tag}
    shift 2
  fi
  guide=https://github.com/jonsoku-dev/draftmaru/blob/main/docs/installation.md#windows
  case $(uname -s) in
    MINGW* | MSYS* | CYGWIN*) echo "On Windows, Draftmaru runs inside WSL2 (Linux in Windows). The steps: $guide" >&2; exit 1 ;;
  esac
  case $(uname -r):$(command -v codex) in
    *[Mm]icrosoft*:/mnt/*) echo "This is the Codex of Windows. Install the Codex CLI inside Linux too. The steps: $guide" >&2; exit 1 ;;
  esac
  command -v codex >/dev/null || { echo "Install the Codex CLI first: https://developers.openai.com/codex/cli" >&2; exit 1; }
  python=
  # uv keeps its Pythons outside PATH. Nothing is downloaded here.
  for name in python3 python3.15 python3.14 python3.13 "$(uv python find --no-python-downloads '>=3.13' 2>/dev/null || true)"; do
    # A package that the setup installs refuses 3.14.1.
    if [ -n "$name" ] && command -v "$name" >/dev/null && "$name" -c 'import sys; sys.exit(sys.version_info < (3, 13) or sys.version_info[:3] == (3, 14, 1))' 2>/dev/null; then
      python=$name
      break
    fi
  done
  [ -n "$python" ] || {
    echo "Python 3.13 or newer is needed (3.14.1 does not work). Do one of these, then run this again:" >&2
    echo "  - Install it from https://www.python.org/downloads/" >&2
    echo "  - If you use uv: uv python install 3.13" >&2
    exit 1
  }

  if ! reply=$(codex plugin marketplace add "$source" ${ref:+--ref "$ref"} --json); then
    # Codex refuses a second source for the same marketplace. An install that is here already keeps its source.
    installed=$(installed_folder)
    # An update that was interrupted leaves the marketplace without the plugin. Installing from it finishes that update.
    if [ -z "$installed$ref" ] && codex plugin add draftmaru@draftmaru-local --json >/dev/null 2>&1; then
      installed=$(installed_folder)
    fi
    setup=$installed/tools/quick_setup.py
    if [ -n "$installed" ] && { [ -n "$ref" ] || [ ! -f "$setup" ]; }; then
      market=${installed%/*/*}
      market=${market##*/}
      echo "Draftmaru ${installed##*/} is already installed from another source or as a fixed version, and Codex keeps that one. Remove it, then run this again:" >&2
      echo "  codex plugin remove draftmaru@$market" >&2
      echo "  codex plugin marketplace remove $market" >&2
      echo "Your workspace, your plugin in Figma and your files stay." >&2
      exit 1
    fi
    [ -n "$installed" ] || {
      echo "Codex could not add the marketplace.${ref:+ Check that $source has the tag $ref.} This is $(codex --version 2>/dev/null) at $(command -v codex). Draftmaru needs 0.139.0 or newer. If yours is older: codex update" >&2
      echo "If \`codex plugin marketplace list\` shows draftmaru-local, remove it and run this again: codex plugin marketplace remove draftmaru-local" >&2
      exit 1
    }
    echo "Draftmaru is already installed. That install is updated from its own source."
    exec "$python" -B "$setup" --update "$@" </dev/null
  fi
  market=$(field "$reply" marketplaceName)
  # Adding a known marketplace again does not fetch new versions.
  if [ "$(field "$reply" alreadyAdded)" = True ]; then
    codex plugin marketplace upgrade "$market" >/dev/null 2>&1 || echo "The marketplace was not refreshed. The version that is already here is used." >&2
  fi
  reply=$(codex plugin add "draftmaru@$market" --json)
  setup=$(field "$reply" installedPath)/tools/quick_setup.py
  [ -f "$setup" ] || { echo "The plugin is installed, but this version has no setup command. Set it up by hand: docs/installation.md#register-workspace" >&2; exit 1; }
  # A piped script has the pipe as its input, so the setup reads nothing from it.
  exec "$python" -B "$setup" "$@" </dev/null
}

main "$@"
