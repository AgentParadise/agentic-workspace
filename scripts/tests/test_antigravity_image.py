"""The Antigravity image is a recipe each host builds. It is never published."""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import version_manifest as vm

DOCKERFILE = ROOT / "implementations/docker/images/antigravity/Dockerfile"
RELEASE = ROOT / ".github/workflows/release-images.yml"

#: Everything that may be published, by provider and by package.
PUBLISHED = {
    "claude-cli": "agentic-workspace-claude",
    "omni-agent": "agentic-workspace-omni-agent",
    "toolchain": "agentic-workspace-toolchain",
    "scripted-agent": "agentic-workspace-scripted-agent",
}


def test_only_the_release_workflow_may_write_packages() -> None:
    """GitHub's registry refuses a push from a job without this permission."""
    may_write = {
        path
        for path in (ROOT / ".github").rglob("*.y*ml")
        if re.search(r"packages:\s*write|write-all", path.read_text())
    }
    assert may_write == {RELEASE}


def test_the_release_workflow_publishes_the_listed_images_and_no_other() -> None:
    text = RELEASE.read_text()
    jobs = re.findall(
        r"^ +PROVIDER: (.+)\n +IMAGE: ghcr\.io/agentparadise/(.+)$", text, re.M
    )
    assert dict(jobs) == PUBLISHED
    # One job, one permission, one push. None takes its provider from elsewhere.
    pushes = re.findall(
        r"outputs: type=image,name=\$\{\{ env\.IMAGE \}\},.*push=true", text
    )
    assert (
        len(jobs)
        == len(pushes)
        == text.count("push=true")
        == text.count("packages: write")
        == len(re.findall(r"^ +PROVIDER:", text, re.M))
    )


def test_every_image_with_a_version_manifest_is_published_except_this_one() -> None:
    assert set(vm.REQUIRED_COMPONENTS) - set(PUBLISHED) == {"antigravity"}


def test_the_archive_is_checked_before_it_is_unpacked() -> None:
    text = DOCKERFILE.read_text()
    assert len(set(re.findall(r"agy_sha256=([0-9a-f]{64})\b", text))) == 2
    assert text.index("sha256sum -c -") < text.index("tar -xzf")


def test_its_version_manifest_names_all_three_harnesses() -> None:
    needed = vm.REQUIRED_COMPONENTS["antigravity"]
    assert needed == vm.REQUIRED_COMPONENTS["toolchain"] | {"agy_cli"}
