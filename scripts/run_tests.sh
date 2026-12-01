#!/bin/sh
# The one verification entry point for this repo.
#
#   ./scripts/run_tests.sh          unit tests (fast, no Docker, no network)
#   ./scripts/run_tests.sh --full   unit tests plus the CP2 contained-run battery
#
# `--full` needs the rootless Docker context and a cached worker image; it makes no network calls
# and uses synthetic credentials only. Both modes exit non-zero on the first failure.
#
# Two corrections, both measured at 4dfdd4a:
#
#   1. Every step used to be piped through `tail`, so this script's exit status was tail's. A red suite
#      returned 0, and the truncated output meant the failing test could not even be identified from it.
#      Nothing is piped now: each step's own status is the script's status, and its output is printed whole.
#   2. It ran bare `python3`, which is 3.14 on the build machine — outside the 3.11-3.13 range the gate
#      supports. A result from an unsupported interpreter is not evidence, so the script refuses rather
#      than producing one. Set CODE_SHIPPER_PYTHON to choose an interpreter; it is validated the same way,
#      so the override selects a supported Python rather than skipping the check.
set -eu

cd "$(dirname "$0")/.."

PYTHON="${CODE_SHIPPER_PYTHON:-python3}"

# The gate is 3.11-3.13 (`scripts/local-ci.sh`). Asked of the interpreter itself, not parsed from a
# version banner: `python3 -V` prints to stderr on some builds, and its format has changed before.
VERSION="$("$PYTHON" -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null || true)"
case "$VERSION" in
  3.11|3.12|3.13)
    ;;
  *)
    echo "refusing to run: $PYTHON reports Python ${VERSION:-unknown}, outside the supported 3.11-3.13 range." >&2
    echo "A result from an unsupported interpreter is not gate evidence, so no test will be run." >&2
    echo "Choose a supported interpreter, for example:" >&2
    echo "    CODE_SHIPPER_PYTHON=python3.12 $0 ${1:-}" >&2
    echo "or run ./scripts/local-ci.sh, which selects its own interpreters." >&2
    exit 2
    ;;
esac

# -B: never write bytecode. A stale .pyc once made a reverted fix look applied, because the edit
# preserved the file size and CPython's mtime check is second-granular.
PYTHONDONTWRITEBYTECODE=1
export PYTHONDONTWRITEBYTECODE

echo "== unit tests (Python $VERSION)"
# No pipe, no `tail`: the status below is the suite's, and the whole report is printed. `-v` went with the
# tail, because its only purpose was to make the last twenty lines informative.
"$PYTHON" -B -m unittest discover -s tests -t .

[ "${1:-}" = "--full" ] || exit 0

echo
echo "== CP2: contained run"
"$PYTHON" -B spikes/b1/cp2_run.py

echo
echo "== CP2: fail closed, broker stopped before the run"
"$PYTHON" -B spikes/b1/cp2_run.py --stop-broker-before-run

echo
echo "== CP2: fail closed, broker stopped mid-run"
"$PYTHON" -B spikes/b1/cp2_run.py --stop-broker-mid-run

echo
echo "== CP3: real Hermes model call through the broker"
"$PYTHON" -B spikes/b1/cp3_run.py

echo
echo "== CP3: fail closed, broker stopped before the run"
"$PYTHON" -B spikes/b1/cp3_run.py --stop-broker-before-run

# Mid-run takes ~3.5 minutes of real Hermes retries. Opt in separately:
#   ./scripts/run_tests.sh --full --slow
if [ "${2:-}" = "--slow" ]; then
  echo
  echo "== CP3: fail closed, broker stopped mid-run"
  "$PYTHON" -B spikes/b1/cp3_run.py --stop-broker-mid-run
fi
