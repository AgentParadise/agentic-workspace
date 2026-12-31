#!/bin/bash
# Antigravity image smoke test. Uses no login and no network.
#
# Usage: implementations/docker/images/antigravity/smoke/run.sh IMAGE
set -euo pipefail

image="${1:?usage: run.sh IMAGE}"
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
root="${here}/../../../../.."

fail() { echo "== FAIL: $*" >&2; exit 1; }

# What the recipe pins, not what the image says about itself.
version="$(sed -n 's/^ARG AGY_CLI_VERSION=\([0-9.]*\)$/\1/p' "${here}/../Dockerfile")"
[ -n "$version" ] || fail "the recipe pins no version"

config() { docker image inspect "$image" --format "$1"; }
[ "$(config '{{json .Config.Entrypoint}}')" = '["/opt/agentic/toolchain-entrypoint.sh"]' ] || fail "not toolchain's entrypoint"
[ "$(config '{{json .Config.Cmd}}')" = '["bash"]' ] || fail "not toolchain's command"
[ "$(config '{{.Config.User}}')" = agent ] || fail "does not run as the agent"
[ "$(config '{{index .Config.Labels "agentic.provider"}}')" = antigravity ] || fail "labelled as another image"
[ "$(config '{{index .Config.Labels "agentic.agy_cli_version"}}')" = "$version" ] || fail "labelled with another agy"

docker run --rm --network none --cpus 2 \
  --tmpfs "/home/agent:rw,exec,nosuid,size=128m,uid=1000,gid=1000" \
  -v "${here}:/opt/antigravity-smoke:ro" \
  "$image" bash /opt/antigravity-smoke/inside.sh "$version"

# As built, without the tmpfs that would hide it.
docker run --rm --network none --entrypoint sh "$image" -c \
  'test ! -e /home/agent/.gemini && test -w /home/agent' \
  || fail "agy state in the agent's home, or the home is not the agent's"

"${root}/scripts/check-image-version-manifest.sh" "$image" antigravity

echo "== antigravity smoke PASS: ${image}"
