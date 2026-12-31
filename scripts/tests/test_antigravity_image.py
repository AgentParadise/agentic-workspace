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
    """Each publishing job builds the Dockerfile of its own provider, and pushes once."""
    text = RELEASE.read_text()
    assert "antigravity" not in text.lower()
    jobs = [
        job
        for job in re.split(r"^  (?=[a-z][a-z0-9-]*:$)", text, flags=re.M)
        if "packages: write" in job
    ]
    published = {}
    for job in jobs:
        (provider,) = re.findall(r"^ +PROVIDER: (.+)$", job, re.M)
        (package,) = re.findall(r"^ +IMAGE: ghcr\.io/agentparadise/(.+)$", job, re.M)
        published[provider] = package
        (dockerfile,) = re.findall(r"^ +file: (.+)$", job, re.M)
        assert dockerfile in {
            "build/${{ env.PROVIDER }}/Dockerfile",
            "implementations/docker/images/${{ env.PROVIDER }}/Dockerfile",
        }
        (context,) = re.findall(r"^ +context: (.+)$", job, re.M)
        assert context in {"build/${{ env.PROVIDER }}", "."}
        (output,) = re.findall(r"^ +outputs: (type=.+)$", job, re.M)
        assert output.startswith("type=image,name=${{ env.IMAGE }},")
        assert job.count("docker/build-push-action@") == 1
        assert not re.search(r"docker (image )?push|--push|push: true", job)
    assert published == PUBLISHED


def test_every_image_with_a_version_manifest_is_published_except_this_one() -> None:
    assert set(vm.REQUIRED_COMPONENTS) - set(PUBLISHED) == {"antigravity"}


def test_the_archive_is_checked_before_it_is_unpacked() -> None:
    text = DOCKERFILE.read_text()
    assert len(set(re.findall(r"agy_sha256=([0-9a-f]{64})\b", text))) == 2
    assert text.index("sha256sum -c -") < text.index("tar -xzf")


def test_its_version_manifest_names_all_three_harnesses() -> None:
    needed = vm.REQUIRED_COMPONENTS["antigravity"]
    assert needed == vm.REQUIRED_COMPONENTS["toolchain"] | {"agy_cli"}
