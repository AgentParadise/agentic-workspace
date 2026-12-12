"""Live regression for syntropic137#2430: a proxy cuts a silent exec's stream.

In production a Docker socket proxy (haproxy) closed an exec stream that had
been silent for its idle timeout. The `docker exec` client then read
`ExitCode: 0` from an exec that was still `Running` and exited 0, and the
operation settled `succeeded` while its workload ran on. These tests put a
real idle-cutting TCP proxy in front of the real daemon, point DOCKER_HOST at
it, and check the provider now settles from the daemon's exec inspect.

They skip without Docker or with a daemon that is not on a unix socket, so a
green run without Docker proves nothing: read the pass and skip counts.
"""

from __future__ import annotations

import asyncio
import contextlib
import subprocess
from collections.abc import AsyncIterator

import pytest

from agentic_isolation import SecurityConfig, WorkspaceConfig, WorkspaceDockerProvider
from agentic_isolation.contract import OperationSpec, OperationStatus
from agentic_isolation.providers.base import Workspace, drain_operation

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not WorkspaceDockerProvider.is_available(), reason="Docker not available"),
]

IMAGE = "python:3.12-slim"
# Shorter than the workloads' silences, like haproxy's 600 s against a
# 10 minute queue wait in the incident.
IDLE_CUT_SECONDS = 2.0


def _daemon_socket() -> str | None:
    out = subprocess.run(
        ["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"],
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip()
    return out.removeprefix("unix://") if out.startswith("unix://") else None


class _IdleCutProxy:
    """TCP to the daemon's unix socket; closes any connection idle for `idle` seconds."""

    def __init__(self, socket_path: str, idle: float) -> None:
        self._socket = socket_path
        self._idle = idle
        self._tasks: set[asyncio.Task[None]] = set()
        self.cuts = 0
        self.server: asyncio.Server | None = None

    async def __aenter__(self) -> str:
        self.server = await asyncio.start_server(self._serve, "127.0.0.1", 0)
        port = self.server.sockets[0].getsockname()[1]
        return f"tcp://127.0.0.1:{port}"

    async def __aexit__(self, *exc: object) -> None:
        assert self.server is not None
        self.server.close()
        for task in list(self._tasks):
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)

    async def _serve(self, client_r: asyncio.StreamReader, client_w: asyncio.StreamWriter) -> None:
        task = asyncio.current_task()
        assert task is not None
        self._tasks.add(task)
        try:
            up_r, up_w = await asyncio.open_unix_connection(self._socket)
            loop = asyncio.get_running_loop()
            last = [loop.time()]

            async def pump(src: asyncio.StreamReader, dst: asyncio.StreamWriter) -> None:
                while data := await src.read(65536):
                    last[0] = loop.time()
                    dst.write(data)
                    await dst.drain()
                if dst.can_write_eof():
                    dst.write_eof()

            pumps = [
                asyncio.create_task(pump(client_r, up_w)),
                asyncio.create_task(pump(up_r, client_w)),
            ]
            try:
                while not pumps[1].done():
                    await asyncio.wait(pumps, timeout=0.1)
                    if not pumps[1].done() and loop.time() - last[0] > self._idle:
                        self.cuts += 1
                        break
            finally:
                for p in pumps:
                    p.cancel()
                await asyncio.gather(*pumps, return_exceptions=True)
                for w in (client_w, up_w):
                    w.close()
                    with contextlib.suppress(Exception):
                        await w.wait_closed()
        finally:
            self._tasks.discard(task)


@pytest.fixture
async def live() -> AsyncIterator[tuple[WorkspaceDockerProvider, Workspace]]:
    provider = WorkspaceDockerProvider(default_image=IMAGE, security=SecurityConfig.development())
    workspace = await provider.create(WorkspaceConfig(provider="docker", image=IMAGE))
    try:
        yield provider, workspace
    finally:
        await provider.destroy(workspace)


def _spec(script: str) -> OperationSpec:
    return OperationSpec.model_validate(
        {
            "execution_id": "exec-2430",
            "operation_key": "k2430",
            "argv": ("sh", "-c", script),
            "working_directory": ".",
            "environment": {},
            "credential_bindings": (),
            "timeout_seconds": 120,
            "metadata": {},
        }
    )


async def _through_cutting_proxy(
    provider: WorkspaceDockerProvider,
    workspace: Workspace,
    script: str,
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[OperationStatus, int]:
    socket_path = _daemon_socket()
    if socket_path is None:
        pytest.skip("the daemon is not on a unix socket")
    proxy = _IdleCutProxy(socket_path, IDLE_CUT_SECONDS)
    async with proxy as docker_host:
        with monkeypatch.context() as env:
            env.setenv("DOCKER_HOST", docker_host)
            env.delenv("DOCKER_CONTEXT", raising=False)
            ref = await provider.start(workspace, _spec(script))
            status, _ = await asyncio.wait_for(drain_operation(provider, ref), timeout=90)
    return status, proxy.cuts


def _processes_matching(container: str, needle: str) -> int:
    script = (
        'for p in /proc/[0-9]*/cmdline; do tr "\\0" " " < "$p" 2>/dev/null; echo; done '
        f"| grep -c '{needle}' || true"
    )
    out = subprocess.run(
        ["docker", "exec", container, "sh", "-c", script],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return int(out.strip() or "0")


async def test_2430_live_cut_stream_of_a_running_exec_fails_closed_and_stops_it(
    live: tuple[WorkspaceDockerProvider, Workspace], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Pre-fix: `succeeded`, exit 0, `sleep 600` still running in the container."""
    provider, workspace = live
    status, cuts = await _through_cutting_proxy(
        provider, workspace, "echo started; exec sleep 600", monkeypatch
    )
    assert cuts >= 1, "the proxy never cut the stream; the test proved nothing"
    assert status.state == "failed", status
    assert status.exit_code is None, status
    assert "still running" in status.metadata["exec_verification"], status.metadata
    assert "client exit 0" in status.metadata["exec_verification"], status.metadata
    assert _processes_matching(str(workspace._handle), "sleep 60[0]") == 0


async def test_2430_live_cut_stream_settles_on_the_daemons_exit_code(
    live: tuple[WorkspaceDockerProvider, Workspace], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The exec ends inside the settle window after the cut. Pre-fix: `succeeded`, exit 0."""
    provider, workspace = live
    status, cuts = await _through_cutting_proxy(provider, workspace, "sleep 4; exit 7", monkeypatch)
    assert cuts >= 1, "the proxy never cut the stream; the test proved nothing"
    assert status.state == "failed", status
    assert status.exit_code == 7, status


@pytest.mark.parametrize(
    ("script", "state", "code"), [("true", "succeeded", 0), ("exit 3", "failed", 3)]
)
async def test_2430_live_uncut_exits_are_verified_by_the_daemon(
    live: tuple[WorkspaceDockerProvider, Workspace], script: str, state: str, code: int
) -> None:
    provider, workspace = live
    ref = await provider.start(workspace, _spec(script))
    status, _ = await asyncio.wait_for(drain_operation(provider, ref), timeout=60)
    assert status.state == state, status
    assert status.exit_code == code, status
    assert "exec_verification" not in status.metadata, status.metadata
