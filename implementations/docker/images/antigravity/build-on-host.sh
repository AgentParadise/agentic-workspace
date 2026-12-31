#!/bin/bash
# Build and smoke-test the Antigravity image on top of a published toolchain image.
# It stops at the first thing that is wrong, and it pushes nothing.
#
# Usage: implementations/docker/images/antigravity/build-on-host.sh TOOLCHAIN
#   TOOLCHAIN  ghcr.io/agentparadise/agentic-workspace-toolchain@sha256:<64 hex>
set -euo pipefail

base="${1:?usage: build-on-host.sh TOOLCHAIN@sha256:DIGEST}"
tag=agentic-workspace-antigravity:latest
cd "$(dirname "${BASH_SOURCE[0]}")/../../../.."

die() { echo "ERROR: $*" >&2; exit 1; }

[[ "$base" =~ ^ghcr\.io/agentparadise/agentic-workspace-toolchain@sha256:[0-9a-f]{64}$ ]] \
  || die "not a toolchain image by digest: $base"
[ -z "$(git status --porcelain)" ] || die "the checkout has changes; the base was built without them"

docker pull "$base"
revision="$(docker image inspect "$base" \
  --format '{{index .Config.Labels "org.opencontainers.image.revision"}}')"
[[ "$revision" =~ ^[0-9a-f]{40}$ ]] || die "the base names no commit"
[ "$(git rev-parse HEAD)" = "$revision" ] \
  || die "the base was built from another commit. Run: git fetch origin $revision && git checkout --detach $revision"

uv run scripts/build-provider.py antigravity --tag "$tag" \
  --build-arg "TOOLCHAIN_IMAGE=$base" --build-arg "TOOLCHAIN_DIGEST=${base#*@}"
implementations/docker/images/antigravity/smoke/run.sh "$tag" "$base"
docker image inspect "$tag" --format "built $tag {{.Id}}"
