#!/usr/bin/env bash
# Run every test suite in this repo: the python unittest suites, then the node suites the
# mirrored skills ship. Stops on the first failing suite.
#
#     bash scripts/run-tests.sh
#
# Node 24's `node --test <dir>` fails with MODULE_NOT_FOUND (it treats the directory as a
# module), so the node suites are passed as explicit *.test.mjs file globs.

set -euo pipefail

cd "$(dirname "$0")/.."

for dir in scripts skills/machine-health/scripts skills/ux-tournament/scripts; do
  echo "== python: $dir"
  python3 -m unittest discover -s "$dir" -p 'test_*.py'
done

echo "== node: skill suites"
node --test --test-concurrency=1 \
  skills/build-status/test/*.test.mjs \
  skills/lead-keeper/test/*.test.mjs \
  skills/lipstick-on-a-deadline/test/*.test.mjs

echo "== node: skills/ux-tournament/scripts/test-gate.mjs"
node skills/ux-tournament/scripts/test-gate.mjs

echo "all suites passed."
