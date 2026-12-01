#!/usr/bin/env bash
# Idempotent environment setup for this repository.
# Works with macOS bash 3.2 and Linux bash. Safe to run any number of times.
#
# Exit codes: 0 ok, 1 a check failed, 2 usage error or missing prerequisite.

set -euo pipefail

usage() {
    cat <<'USAGE'
Usage: ./init.sh [--help]

Sets up the development environment:
  1. checks that uv is installed
  2. installs the Python version from .python-version through uv
  3. creates or refreshes uv.lock (uv lock; keeps existing pins, adds what pyproject.toml
     added, for example after a template update), then installs it (uv sync --locked)
  4. verifies .venv/bin/python matches .python-version
  5. creates runtime folders harness/logs and harness/state
  6. points git at harness/git-hooks (once that folder exists)
  7. runs harness/doctor.py (once it exists)
USAGE
}

case "${1:-}" in
    -h|--help) usage; exit 0 ;;
    "") ;;
    *) echo "init.sh: unknown argument: $1" >&2; usage >&2; exit 2 ;;
esac

ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"

step() { printf '==> %s\n' "$1"; }

step "Checking uv"
if ! command -v uv >/dev/null 2>&1; then
    echo "init.sh: uv is not installed. Install it with: brew install uv" >&2
    exit 2
fi
uv --version

step "Installing Python $(cat .python-version) through uv"
uv python install

step "Locking dependencies (uv.lock belongs to this project)"
uv lock

step "Syncing .venv with uv.lock"
uv sync --locked

step "Verifying .venv interpreter"
PY="$ROOT/.venv/bin/python"
if [ ! -x "$PY" ]; then
    echo "init.sh: $PY was not created" >&2
    exit 1
fi
WANT="$(tr -d '[:space:]' < .python-version)"
if [ "$("$PY" -c 'import sys; print("%d.%d" % sys.version_info[:2])')" != "$WANT" ]; then
    echo "init.sh: $PY is not Python $WANT ($("$PY" --version 2>&1))" >&2
    exit 1
fi
"$PY" --version

step "Creating runtime folders"
mkdir -p harness/logs harness/state
touch harness/logs/.gitkeep harness/state/.gitkeep

if [ -d harness/git-hooks ]; then
    step "Installing git hooks (core.hooksPath = harness/git-hooks)"
    git config core.hooksPath harness/git-hooks
fi

if [ -f harness/doctor.py ]; then
    step "Running harness doctor"
    "$PY" harness/doctor.py
fi

step "Done"
