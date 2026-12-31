#!/bin/bash
# Antigravity image smoke test. Uses no login and no network.
#
# Usage: implementations/docker/images/antigravity/smoke/run.sh IMAGE [TOOLCHAIN@sha256:DIGEST]
set -euo pipefail

image="${1:?usage: run.sh IMAGE [TOOLCHAIN@sha256:DIGEST]}"
base="${2:-}"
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

# A label left out here would be the base's, and name the wrong image.
label() {
  local got
  got="$(config "{{index .Config.Labels \"$1\"}}")"
  [ "$got" = "$2" ] || fail "label $1 is '$got', expected '$2'"
}
args="$(uv run --no-project "${root}/scripts/version_manifest.py" build-args antigravity)"
arg() { sed -n "s/^$1=//p" <<<"$args"; }
label agentic.provider antigravity
label agentic.provider.version "$(arg AGENTIC_PROVIDER_VERSION)"
label agentic.agy_cli_version "$version"
label agentic.image.channel local
label org.opencontainers.image.title agentic-workspace-antigravity
label org.opencontainers.image.version "$(arg AGENTIC_PROVIDER_VERSION)"
label org.opencontainers.image.revision "$(arg AGENTIC_BUILD_COMMIT)"
if [ -n "$base" ]; then
  label org.opencontainers.image.base.name "$base"
  label org.opencontainers.image.base.digest "${base#*@}"
fi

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
