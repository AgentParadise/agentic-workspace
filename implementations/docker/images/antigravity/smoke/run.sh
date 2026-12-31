#!/bin/bash
# Antigravity image smoke test. Uses no login and no network.
#
# Usage: implementations/docker/images/antigravity/smoke/run.sh IMAGE
set -euo pipefail

image="${1:?usage: run.sh IMAGE}"
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
root="${here}/../../../../.."

docker run --rm --network none --cpus 2 \
  --tmpfs "/home/agent:rw,exec,nosuid,size=128m,uid=1000,gid=1000" \
  -v "${here}:/opt/antigravity-smoke:ro" \
  "$image" bash /opt/antigravity-smoke/inside.sh

# As built, without the tmpfs that would hide it: no agy state in the image.
docker run --rm --network none --entrypoint sh "$image" -c \
  'test ! -e /home/agent/.gemini && test -w /home/agent' \
  || { echo "== FAIL: agy state in the image, or HOME is not the agent's" >&2; exit 1; }

"${root}/scripts/check-image-version-manifest.sh" "$image" antigravity

echo "== antigravity smoke PASS: ${image}"
