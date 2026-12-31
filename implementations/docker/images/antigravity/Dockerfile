# check=skip=InvalidDefaultArgInFrom
# =============================================================================
# Antigravity workspace image: BUILT BY EACH HOST, NEVER PUBLISHED
# =============================================================================
#
# toolchain plus Google's Antigravity CLI (`agy`). Everything toolchain ships is
# inherited unchanged.
#
# WHY IT IS NOT PUBLISHED. The CLI's repository carries no licence, and its terms
# say nothing about passing the program on. So this repository ships the recipe
# only, and each host downloads the program from Google's own release. No release
# workflow may build this image (scripts/tests/test_antigravity_image.py).
#
# NO LOGIN. The build takes none as input, and nothing of one belongs in an image
# layer. The checks below look for agy's own state in the agent's home only.
#
# BASE. TOOLCHAIN_IMAGE has no default, as in toolchain/Dockerfile. It must be
# built from the same commit as this file, or the version manifest step fails.
# =============================================================================

# Bump deliberately, and move both SHA256 pins with it: they are the digests of
# the release's agy_cli_linux_*.tar.gz. Prefer a release that is a week old.
ARG AGY_CLI_VERSION=1.6.3
ARG TOOLCHAIN_IMAGE
# The base's digest. Empty for a base that was only built here and has none.
ARG TOOLCHAIN_DIGEST=""

FROM ${TOOLCHAIN_IMAGE}

USER root

# Checked BEFORE unpacking, as for `just` in omni-agent. The archive names the
# program `antigravity`; it is called as `agy`. Only that one file is taken.
#
# The program and its directory belong to root, so the agent cannot replace it
# and it cannot update itself away from the pin.
#
# /usr/local/bin/agy is a wrapper like those of claude and codex: no shell
# startup file an agent can write reaches what the CLI starts.
ARG AGY_CLI_VERSION
ARG TOOLCHAIN_IMAGE
ARG TOOLCHAIN_DIGEST
RUN set -eux; \
    arch="$(dpkg --print-architecture)"; \
    case "${arch}" in \
      amd64) agy_arch=x64; \
             agy_sha256=1896de6a1430d1d3d2441dacba76750fa1c525186acb7bdba4fd1a17d727417d ;; \
      arm64) agy_arch=arm64; \
             agy_sha256=5706f8bdf8214035790e93fd4c334a330c139fe1b1812ec56eb41c0d322e6fac ;; \
      *) echo "unsupported architecture for agy: ${arch}" >&2; exit 1 ;; \
    esac; \
    curl --fail --retry 3 -sSL -o /tmp/agy.tar.gz \
      "https://github.com/google-antigravity/antigravity-cli/releases/download/${AGY_CLI_VERSION}/agy_cli_linux_${agy_arch}.tar.gz"; \
    echo "${agy_sha256}  /tmp/agy.tar.gz" | sha256sum -c -; \
    mkdir /tmp/agy; \
    tar -xzf /tmp/agy.tar.gz -C /tmp/agy --no-same-owner antigravity; \
    test -f /tmp/agy/antigravity; test ! -L /tmp/agy/antigravity; \
    install -d -o root -g root -m 0755 /usr/local/lib/antigravity; \
    install -o root -g root -m 0755 /tmp/agy/antigravity /usr/local/lib/antigravity/antigravity; \
    rm -rf /tmp/agy /tmp/agy.tar.gz; \
    printf '%s\n' '#!/bin/sh' \
      '# Harness launch wrapper: no shell startup file reaches capture hooks.' \
      'unset BASH_ENV ENV' \
      'exec /usr/local/lib/antigravity/antigravity "$@"' > /usr/local/bin/agy; \
    chmod 0755 /usr/local/bin/agy

# Image version manifest (#93), as in toolchain/Dockerfile. It runs `agy
# --version` under a throwaway HOME and requires the exact pin.
ARG AGENTIC_PROVIDER
ARG AGENTIC_PROVIDER_VERSION
ARG AGENTIC_MANIFEST_DIGEST
ARG AGENTIC_BUILD_COMMIT
ARG AGENTIC_BUILT_AT
RUN --mount=type=bind,source=scripts/version_manifest.py,target=/tmp/version_manifest.py \
    /opt/venv/bin/python /tmp/version_manifest.py write \
      --inherit-from toolchain \
      --component "agy_cli=${AGY_CLI_VERSION}@agy"

# Nothing above may leave a root-owned path or any agy state in $HOME.
# See toolchain/Dockerfile for why this is proven and not assumed.
RUN set -eu; \
    bad=/tmp/home-violations; \
    find /home/agent ! -user agent -print > "$bad"; \
    find /home/agent -name .gemini -print >> "$bad"; \
    if [ -s "$bad" ]; then \
      echo "ERROR: unexpected paths under /home/agent:" >&2; cat "$bad" >&2; exit 1; \
    fi; \
    rm -f "$bad"

USER agent

# A published base carries toolchain's identity in its labels. This is another image.
LABEL agentic.agy_cli_version=${AGY_CLI_VERSION} \
      agentic.provider=${AGENTIC_PROVIDER} \
      agentic.provider.version=${AGENTIC_PROVIDER_VERSION} \
      agentic.image.channel=local \
      org.opencontainers.image.title=agentic-workspace-antigravity \
      org.opencontainers.image.description="toolchain plus the Antigravity CLI; built locally, never published" \
      org.opencontainers.image.version=${AGENTIC_PROVIDER_VERSION} \
      org.opencontainers.image.revision=${AGENTIC_BUILD_COMMIT} \
      org.opencontainers.image.base.name=${TOOLCHAIN_IMAGE} \
      org.opencontainers.image.base.digest=${TOOLCHAIN_DIGEST}
