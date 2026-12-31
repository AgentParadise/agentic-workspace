#!/bin/bash
# Runs INSIDE the image as the agent user. Driven by run.sh.
# Usage: inside.sh VERSION
set -euo pipefail

want="${1:?usage: inside.sh VERSION}"
fail() { printf '[smoke] FAIL: %s\n' "$*" >&2; exit 1; }

[ "$(id -u)" = 1000 ] || fail "not the agent user"
# Only toolchain's entrypoint makes this link.
[ "$(readlink "$HOME/.cargo" || true)" = /workspace/.tools/cargo ] || fail "toolchain's entrypoint did not run"

[ "$(command -v agy)" = /usr/local/bin/agy ] || fail "agy is $(command -v agy)"
got="$(agy --version)"
[ "$got" = "$want" ] || fail "agy reports '$got', the recipe pins '$want'"
listed="$(python3 -c 'import json; print(json.load(open("/opt/agentic/version.json"))["components"]["agy_cli"])')"
[ "$listed" = "$want" ] || fail "version.json lists agy '$listed', the recipe pins '$want'"
echo "[smoke] agy ${got}"

# The agent can replace neither the program nor its wrapper.
for path in /usr/local/bin/agy /usr/local/bin /usr/local/lib/antigravity/antigravity /usr/local/lib/antigravity; do
  [ ! -L "$path" ] || fail "$path is a link"
  [ -e "$path" ] || fail "$path is missing"
  [ "$(stat -c %U "$path")" = root ] || fail "$path is not owned by root"
  [ ! -w "$path" ] || fail "the agent can write $path"
done
echo "[smoke] agy is root's and cannot be replaced"

# The wrapper is exactly this: the startup files are unset BEFORE the program runs.
diff /usr/local/bin/agy - <<'EOF' || fail "the wrapper is not the expected one"
#!/bin/sh
# Harness launch wrapper: no shell startup file reaches capture hooks.
unset BASH_ENV ENV
exec /usr/local/lib/antigravity/antigravity "$@"
EOF

claude --version > /dev/null || fail "claude does not start"
codex --version > /dev/null || fail "codex does not start"
echo "[smoke] claude and codex still start"
