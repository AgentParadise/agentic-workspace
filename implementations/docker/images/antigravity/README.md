# Antigravity workspace image

The `toolchain` image plus Google's Antigravity CLI, `agy`, at a pinned version
and checksum. **Each host builds it for itself. Do not push it to a registry.**
We found no licence that allows passing the CLI on, so this repository holds the
recipe and not the program.

## Build on a host

On top of a published toolchain image, from the commit that image was built from
(its `org.opencontainers.image.revision` label):

```bash
base=ghcr.io/agentparadise/agentic-workspace-toolchain@sha256:<digest>
docker pull "$base"
git checkout "$(docker image inspect "$base" \
  --format '{{index .Config.Labels "org.opencontainers.image.revision"}}')"
uv run scripts/build-provider.py antigravity --build-arg TOOLCHAIN_IMAGE="$base"
implementations/docker/images/antigravity/smoke/run.sh agentic-workspace-antigravity:latest
```

Another commit fails the build: `version.json` would name the wrong versions.
The first toolchain release that contains this directory is the first usable base.

Without a published base, build `omni-agent`, `toolchain` and `antigravity` in
this order with `scripts/build-provider.py`.

## Before a real login is used

- The image holds no login. The official CLI keeps its own, and Google's terms do
  not allow using it directly inside third-party software.
- With "Enable Telemetry" on, Google may use what the CLI sees, code included, to
  improve its products. Turn it off in `/config`. It is a setting of the account,
  so this image cannot enforce it.

## New version

Change `AGY_CLI_VERSION` and both checksums in the Dockerfile. Prefer a release
that is at least a week old.
