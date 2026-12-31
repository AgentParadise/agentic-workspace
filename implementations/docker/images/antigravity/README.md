# Antigravity workspace image

The `toolchain` image plus Google's Antigravity CLI, `agy`, at a pinned version
and checksum. **Each host builds it for itself. Do not push it to a registry.**
We found no licence that allows passing the CLI on, so this repository holds the
recipe and not the program.

## Build on a host

Take the digest of a published toolchain image, and check out the commit it was
built from (its `org.opencontainers.image.revision` label). Then:

```bash
implementations/docker/images/antigravity/build-on-host.sh \
  ghcr.io/agentparadise/agentic-workspace-toolchain@sha256:DIGEST
```

It refuses another commit and a checkout with changes, builds
`agentic-workspace-antigravity:latest`, runs the smoke test and stops at the first
failure. The first toolchain release that contains this directory is the first
usable base. To check the signature of the base, see
[`docs/RELEASE.md`](../../../../docs/RELEASE.md).

Without a published base, build `omni-agent`, `toolchain` and `antigravity` in
this order with `scripts/build-provider.py`.

## Before a real login is used

- The build puts no login into the image. The official CLI keeps its own, and Google's terms do
  not allow using it directly inside third-party software.
- With "Enable Telemetry" on, Google may use what the CLI sees, code included, to
  improve its products. Turn it off in `/config`. It is a setting of the account,
  so this image cannot enforce it.

## New version

Change `AGY_CLI_VERSION` and both checksums in the Dockerfile. Prefer a release
that is at least a week old.
