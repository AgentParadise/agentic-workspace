"""The credential round trip of ADR-042 against an image that is not released yet.

The release test (`test_harness_credential_presentation.py`) runs the image in
`claude-cli.release-pin` and the versions measured there. This one runs the same
checks on a candidate. Codex also gets an HTTPS upstream, because from 0.179.0 it
asks only an `https` provider for its model catalogue.

Skipped, and shown as not run, unless a candidate is named:

    uv run scripts/build-provider.py claude-cli
    cd lib/python/agentic_isolation
    AGENTIC_CANDIDATE_IMAGE=agentic-workspace-claude-cli:latest \\
    AGENTIC_CANDIDATE_CLAUDE_VERSION=2.1.358 \\
    AGENTIC_CANDIDATE_CODEX_VERSION=0.179.0 \\
    uv run --extra dev pytest tests/integration/test_candidate_credential_presentation.py -v

Needs `openssl` on the host for the HTTPS case, and Docker on a host with AppArmor
and the agentic-codex-sandbox profile loaded: the containers run under the seccomp
and AppArmor profiles of production, and Docker refuses one it does not know. Not
covered: what the CLI does when the upstream answers with a redirect, an error or
a cut stream.
"""

from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path

import pytest

from agentic_isolation import CODEX_SANDBOX_APPARMOR_PROFILE, codex_sandbox_seccomp_profile
from tests.integration.harness_credential_tls import self_signed
from tests.integration.release_image import OVERRIDE_ENV, ReleaseImageError, release_image
from tests.integration.test_harness_credential_presentation import (
    CLASSES,
    HTTPS_BASE_URL,
    HarnessClass,
    round_trip,
)

pytestmark = pytest.mark.integration

POLICY = (
    f"--security-opt=seccomp={codex_sandbox_seccomp_profile()}",
    f"--security-opt=apparmor={CODEX_SANDBOX_APPARMOR_PROFILE}",
)


@pytest.fixture(scope="module")
def image() -> str:
    candidate = os.environ.get("AGENTIC_CANDIDATE_IMAGE")
    if not candidate:
        pytest.skip("AGENTIC_CANDIDATE_IMAGE names no candidate image")
    try:
        return release_image({OVERRIDE_ENV: candidate})
    except ReleaseImageError as e:
        pytest.fail(str(e), pytrace=False)


def _candidate(name: str) -> HarnessClass:
    if name == "claude-api-key":
        version = os.environ.get("AGENTIC_CANDIDATE_CLAUDE_VERSION")
        shown = f"{version} (Claude Code)"
    else:
        version = os.environ.get("AGENTIC_CANDIDATE_CODEX_VERSION")
        shown = f"codex-cli {version}"
    assert version, f"set the expected CLI version of the candidate for {name}"
    return replace(CLASSES[name], version=shown)


@pytest.mark.parametrize("name", sorted(CLASSES))
def test_candidate_cli_sends_only_the_wire_capability(
    name: str, image: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    round_trip(_candidate(name), image, tmp_path, monkeypatch, policy=POLICY)


def test_candidate_codex_asks_an_https_upstream_for_nothing_but_the_turn(
    image: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    codex = _candidate("codex-api-key")
    trusting = {**codex.workspace_env, "CODEX_CA_CERTIFICATE": "{CA}"}
    round_trip(
        replace(codex, workspace_env=trusting),
        image,
        tmp_path,
        monkeypatch,
        base_url=HTTPS_BASE_URL,
        tls=self_signed(tmp_path),
        policy=POLICY,
    )
