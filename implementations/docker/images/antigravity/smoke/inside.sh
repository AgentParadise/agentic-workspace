#!/bin/bash
# Runs INSIDE the image as the agent user. Driven by run.sh.
set -euo pipefail

fail() { printf '[smoke] FAIL: %s\n' "$*" >&2; exit 1; }

[ "$(id -u)" = 1000 ] || fail "not the agent user"
want="$(python3 -c 'import json; print(json.load(open("/opt/agentic/version.json"))["components"]["agy_cli"])')"
got="$(agy --version)"
[ "$got" = "$want" ] || fail "agy reports '$got', the manifest says '$want'"
echo "[smoke] agy ${got}"

# The agent can replace neither the program nor its wrapper.
for path in /usr/local/bin/agy /usr/local/bin /usr/local/lib/antigravity/antigravity /usr/local/lib/antigravity; do
  [ -e "$path" ] || fail "$path is missing"
  [ "$(stat -c %U "$path")" = root ] || fail "$path is not owned by root"
  [ ! -w "$path" ] || fail "the agent can write $path"
done
echo "[smoke] agy is root's and cannot be replaced"

# No startup file named in BASH_ENV reaches what the wrapper starts.
grep -qx 'unset BASH_ENV ENV' /usr/local/bin/agy || fail "the wrapper keeps BASH_ENV"

claude --version > /dev/null || fail "claude does not start"
codex --version > /dev/null || fail "codex does not start"
echo "[smoke] claude and codex still start"
