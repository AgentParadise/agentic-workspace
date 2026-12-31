# Docker Workspace Images

Pre-configured Docker images for running AI agents in isolated environments.

## Available Images

| Image | Description | OTel Support |
|----------|-------------|--------------|
| `claude-cli` | Claude CLI with native OpenTelemetry (drives `claude -p` from the orchestrator) | ✅ Native |
| `interactive-tmux` | Claude + Codex + Gemini interactive CLIs in one tmux session, driven from host via `docker exec tmux send-keys`/`capture-pane`. Built for Max-plan subscription billing where `-p` is unavailable. See [provider README](./interactive-tmux/README.md) and `EXP-05-interactive-tmux-provider.md` in the private `AgentParadise/experiments` archive, under `agentic-primitives/2026-06-15--tmux-workspace--lab-reports/`. | ❌ (interactive TUIs do not emit the stream-json events `-p` mode produces; see provider README for the planned event-capture arc) |
| `omni-agent` | Claude and Codex on the shared capability runtime | ✅ |
| `toolchain` | `omni-agent` plus a native toolchain: build-essential, pkg-config, unzip, rustup (no toolchain; the repo's `rust-toolchain.toml` installs one on first use), pnpm via corepack, bun, Vulkan loader + Mesa lavapipe (software Vulkan, no GPU) + vulkan-tools. Tool homes live under `/workspace/.tools`, cargo jobs follow the CPU quota. Built FROM an omni digest; compile smoke in [`toolchain/smoke/`](./toolchain/smoke/run.sh). | ✅ (inherited) |
| `antigravity` | `toolchain` plus Google's Antigravity CLI (`agy`). **Built by each host, never published**: see its [README](./antigravity/README.md). | Inherited; not measured for `agy` |
| `base` | Minimal secure base (no agent) | N/A |
| `scripted-agent` | Load tests only: `claude-cli` with `claude`/`codex` replaced by the token-free [scripted-agent replayer](../../../lib/python/scripted_agent/README.md). Writes each phase's native Claude/Codex transcript and ships the pinned `apss-session-exporter`, so session-store captures it like a real run. Built FROM a claude-cli digest; replay smoke in [`scripted-agent/smoke/`](./scripted-agent/smoke/run.sh); never a production image. | ✅ (inherited; every model reported as `syn-scripted-agent`) |

## Browser QA

`claude-cli`, `omni-agent` and `toolchain` (inherited) ship a headless browser
so an agent can check a UI change with a real screenshot. The agent runs
without root, so it cannot install these itself:

- Playwright CLI `1.63.0`, exact-pinned, on `PATH`
- Chromium's system libraries (Playwright's debian12 chromium list, no xvfb)
- Chromium headless shell in `PLAYWRIGHT_BROWSERS_PATH=/opt/ms-playwright`,
  root-owned, fetched from a pinned URL and checked against a per-architecture
  sha256 before unpacking (the `PLAYWRIGHT_*_SHA256_*` build args)

```bash
npx playwright screenshot --browser chromium http://localhost:5173 out.png
```

This works offline. A repository that depends on a different `playwright` or
`@playwright/test` version expects a different browser revision and will not
find it here, so pin `1.63.0` to reuse the baked browser. There is no headed
Chromium, Firefox or WebKit. Proven in the built image, as the agent user with
`--network none`, by
[`tests/integration/test_browser_qa.py`](../../../tests/integration/test_browser_qa.py).

## Published Images

Release builds are published only from the protected `release` branch, signed
with cosign, and never tagged `latest`. See [`docs/RELEASE.md`](../../../docs/RELEASE.md).

| Image | GHCR package |
|---|---|
| `claude-cli` | `ghcr.io/agentparadise/agentic-workspace-claude` |
| `omni-agent` | `ghcr.io/agentparadise/agentic-workspace-omni-agent` |
| `toolchain` | `ghcr.io/agentparadise/agentic-workspace-toolchain` |
| `scripted-agent` | `ghcr.io/agentparadise/agentic-workspace-scripted-agent` (load tests only) |

`interactive-tmux`, `base` and `antigravity` are not published. `scripted-agent` is built FROM
the claude-cli digest of the same run and passes the replay smoke in
[`scripted-agent/smoke/`](./scripted-agent/smoke/run.sh) on both architectures
before it is signed.

## Version Manifest

Every published image carries `/opt/agentic/version.json`: provider, provider
version, source commit and its time, the sha256 of its `manifest.yaml`, and the
verified versions of the harness CLIs and pinned tools it ships. Deterministic
per commit. Schema and checks: [`docs/RELEASE.md`](../../../docs/RELEASE.md#version-manifest-optagenticversionjson).

## Building Images

Use the build script to create workspace images:

```bash
# Build Claude CLI workspace
uv run scripts/build-provider.py claude-cli

# With custom tag
uv run scripts/build-provider.py claude-cli --tag myregistry/workspace:v1.0

# Without Docker cache
uv run scripts/build-provider.py claude-cli --no-cache

# Stage files only (for debugging)
uv run scripts/build-provider.py claude-cli --stage-only
```

## How It Works

The build process:

1. **Reads manifest** - `implementations/docker/images/<image>/manifest.yaml`
2. **Stages build context** - Creates `build/<provider>/` with:
   - Dockerfile
   - Plugins (from `plugins/`, per manifest `plugins.include`)
   - Python wheels (agentic_events)
   - `scripts/version_manifest.py` (bind-mounted for one RUN, never shipped),
     plus the `AGENTIC_*` build args it computes
3. **Builds Docker image** - Self-contained, reproducible

```
implementations/docker/images/claude-cli/
├── Dockerfile          # Image definition
└── manifest.yaml       # Build configuration

        │
        ▼ build-provider.py

build/claude-cli/       # Staged context
├── Dockerfile
├── plugins/
│   ├── sdlc/           # Self-contained plugin
│   └── workspace/      # Self-contained plugin
└── packages/
    └── *.whl
```

## Manifest Schema

```yaml
name: claude-cli
version: "1.0.0"
description: Claude CLI with native OTel

image:
  dockerfile: ./Dockerfile
  tag: agentic-workspace-claude-cli

plugins:
  include:
    - sdlc
    - workspace

defaults:
  allowed_tools: [Read, Write, Bash]
  otel_enabled: true

security:
  non_root: true
  no_setuid: true
```

## Adding a New Image

1. Create directory: `implementations/docker/images/<name>/`
2. Add `Dockerfile` with your agent runtime
3. Add `manifest.yaml` with configuration
4. Build: `uv run scripts/build-provider.py <name>`

## Security

All workspace images include:

- **Non-root user** (`agent:1000`)
- **No setuid/setgid binaries**
- **Read-only plugins directory**
- **Health checks**

See [ADR-027: Provider-Based Workspace Images](../../../docs/adrs/027-provider-workspace-images.md)

## Modern Tooling

Images use:

- **bun** - Fast Node.js runtime + package manager
- **uv** - Fast Python package manager
