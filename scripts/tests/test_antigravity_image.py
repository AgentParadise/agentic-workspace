"""The Antigravity image is a recipe each host builds. It is never published."""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import version_manifest as vm

DOCKERFILE = ROOT / "implementations/docker/images/antigravity/Dockerfile"
WORKFLOWS = sorted((ROOT / ".github").rglob("*.y*ml"))
CAN_PUSH = re.compile(
    r"packages:\s*write|write-all|docker/login-action|docker\s+(image\s+)?push|--push|push:\s*true"
)


def test_the_release_workflow_counts_as_one_that_can_push() -> None:
    release = [path for path in WORKFLOWS if path.name == "release-images.yml"]
    assert len(release) == 1
    assert CAN_PUSH.search(release[0].read_text())


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda path: path.name)
def test_no_workflow_that_can_push_an_image_names_it(path: Path) -> None:
    text = path.read_text()
    assert "antigravity" not in text.lower() or not CAN_PUSH.search(text)


def test_the_archive_is_checked_before_it_is_unpacked() -> None:
    text = DOCKERFILE.read_text()
    assert len(set(re.findall(r"agy_sha256=([0-9a-f]{64})\b", text))) == 2
    assert text.index("sha256sum -c -") < text.index("tar -xzf")


def test_its_version_manifest_names_all_three_harnesses() -> None:
    needed = vm.REQUIRED_COMPONENTS["antigravity"]
    assert needed == vm.REQUIRED_COMPONENTS["toolchain"] | {"agy_cli"}
