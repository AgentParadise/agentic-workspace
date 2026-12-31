"""The workspace images and the pinned-binary tests agree on one Codex CLI.

The Codex counterpart of ``test_claude_cli_pin.py``: the ``test_pinned_*``
suites only run with ``CODEX_NATIVE_TEST_BINARY`` set, so a pin bump that
forgets them is invisible offline. This compares declarations only. It says
nothing about how the pinned CLI behaves.
"""

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
IMAGES = REPO_ROOT / "implementations/docker/images"
# interactive-tmux drives the TUI against its own pin, so it moves separately.
WORKSPACE_IMAGES = ("omni-agent", "claude-cli")
# The first version whose source was read for a hook's `onFailure` and for
# `codex exec --no-subagents`; 0.160.1 has neither.
MINIMUM = (0, 179, 0)


def _pin(image: str) -> str:
    text = (IMAGES / image / "Dockerfile").read_text()
    return re.search(r"^ARG CODEX_CLI_VERSION=(\S+)$", text, re.MULTILINE).group(1)


def test_workspace_images_share_one_codex_pin():
    pins = {image: _pin(image) for image in WORKSPACE_IMAGES}
    assert len(set(pins.values())) == 1, pins


def test_codex_pin_is_at_least_the_minimum_version():
    version = tuple(int(part) for part in _pin("omni-agent").split("."))
    assert version >= MINIMUM


def test_pinned_suites_expect_the_image_pin():
    expected = f"codex-cli {_pin('omni-agent')}"
    found = [
        (path.name, version)
        for path in Path(__file__).parent.glob("test_pinned_*.py")
        for version in re.findall(r'"(codex-cli \S+)"', path.read_text())
    ]
    assert found, "no pinned suite asserts a Codex version"
    assert {version for _, version in found} == {expected}, found
