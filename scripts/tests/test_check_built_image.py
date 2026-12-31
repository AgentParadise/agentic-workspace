"""Tests for scripts/check-built-image.py, with stand-ins for `docker` and `uv`.

What matters: the script never says success after a step that failed or did not
run. No Docker and no real CLI is used here, so nothing below shows that a check
passes on a real image. The `.git` file probe runs for real on this host, with a
stand-in for `codex sandbox`.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "check-built-image.py"
spec = importlib.util.spec_from_file_location("check_built_image", SCRIPT)
assert spec and spec.loader
check = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = check
spec.loader.exec_module(check)

ARGS = ["--omni-image", "omni:new", "--claude-image", "claude:new"]
ARGS += ["--claude-version", "2.0.0", "--codex-version", "1.0.0"]

# One program plays both tools. STAND_IN maps a text in the command line to what
# happens then: a number is the exit code, "skip" a skipped test, anything else the
# output.
TOOL = """\
#!{python}
import json, os, sys
name, line = os.path.basename(sys.argv[0]), " ".join(sys.argv[1:])
with open(os.environ["STAND_IN_LOG"], "a") as log:
    log.write(json.dumps([name, line]) + "\\n")
special = None
for text, action in json.loads(os.environ["STAND_IN"]).items():
    if text in name + " " + line:
        special = action
if isinstance(special, int):
    print("stand-in failure", file=sys.stderr)
    sys.exit(special)
if special not in (None, "skip"):
    print(special)
elif name == "docker":
    if sys.argv[1] == "info":
        print('["name=apparmor","name=seccomp,profile=builtin"]')
    elif "--entrypoint claude" in line:
        print("2.0.0 (Claude Code)")
    elif "--entrypoint codex" in line:
        print("codex-cli 1.0.0")
    elif "attr/current" in line:
        print("agentic-codex-sandbox (enforce)")
    elif "--separate-git-dir" in line:
        print({done!r})
    elif "exec --help" in line:
        print("      --no-subagents")
    elif "/repo/" in line:
        print("{{}}")
    elif special == "skip":
        print("Ran 2 tests in 1s\\n\\nOK (skipped=1)", file=sys.stderr)
    else:
        print("Ran 2 tests in 1s\\n\\nOK", file=sys.stderr)
else:
    report = [a.split("=", 1)[1] for a in sys.argv if a.startswith("--junitxml=")]
    if report:
        inner = "<skipped/>" if special == "skip" else ""
        with open(report[0], "w") as out:
            out.write('<testsuite><testcase name="a"/><testcase name="b">' + inner
                      + "</testcase></testsuite>")
    else:
        print('["--read-only", "--security-opt=apparmor=agentic-codex-sandbox"]')
"""

# What in the command line belongs to each step only.
STEP_TEXT = {
    **{f"pinned suite {m}": f" _ {m}" for m in check.PINNED_MODULES},
    "Codex sandbox suite": "test_codex_sandbox_seccomp.py",
    "sandbox with a .git file": "--separate-git-dir",
    "credential round trip": "test_candidate_credential_presentation.py",
    "codex exec --no-subagents": "exec --help",
    "record a rollout": "generate_codex_rollout.py",
    "read the new rollout": "test_conversation_preview.py",
    "record exec events": "record_codex_exec.py",
    "read the new exec events": "tests/test_codex.py",
}
SKIPPABLE = [name for name, text in STEP_TEXT.items() if name.startswith("pinned") or ".py" in text]
SKIPPABLE = [name for name in SKIPPABLE if not name.startswith("record ")]


class Host:
    """PATH holds only the stand-ins, so the real tools cannot be reached."""

    def __init__(self, tmp_path: Path) -> None:
        self.bin = tmp_path / "bin"
        self.bin.mkdir()
        self.log = tmp_path / "log"
        self.recordings = tmp_path / "recordings"
        text = TOOL.format(python=sys.executable, done=check.GIT_FILE_DONE)
        for tool in ("docker", "uv"):
            (self.bin / tool).write_text(text)
            (self.bin / tool).chmod(0o755)

    def check(self, special: dict[str, object] | None = None) -> tuple[int, str]:
        done = subprocess.run(
            [sys.executable, str(SCRIPT), *ARGS, "--recordings", str(self.recordings)],
            env={
                "PATH": str(self.bin),
                "STAND_IN": json.dumps(special or {}),
                "STAND_IN_LOG": str(self.log),
            },
            capture_output=True,
            text=True,
            check=False,
        )
        assert "Traceback" not in done.stderr, done.stderr
        return done.returncode, done.stdout

    def commands(self) -> list[tuple[str, str]]:
        return [tuple(json.loads(line)) for line in self.log.read_text().splitlines()]


@pytest.fixture
def host(tmp_path: Path) -> Host:
    return Host(tmp_path)


def _states(output: str) -> dict[str, str]:
    return {line[9:]: line[:8].strip() for line in output.splitlines() if line[9:] in check.STEPS}


def test_all_steps_passing_is_the_only_success(host: Host) -> None:
    code, output = host.check()
    assert _states(output) == dict.fromkeys(check.STEPS, "passed"), output
    assert code == 0
    # The uncovered points are open, never counted as passed.
    for point in check.OPEN:
        assert f"- {point}\n" in output
    assert len(check.OPEN) == 4
    assert output.rstrip().endswith(f"{len(check.STEPS)} passed, 0 failed, 0 not run, 4 open")


def test_every_step_has_a_failure_case() -> None:
    assert STEP_TEXT.keys() == check.STEPS.keys()


@pytest.mark.parametrize("name", STEP_TEXT)
def test_a_failing_step_fails_the_run_and_the_others_still_run(host: Host, name: str) -> None:
    code, output = host.check({STEP_TEXT[name]: 1})
    states = _states(output)
    assert code == 1
    assert states.pop(name) == "failed", output
    # A reader has nothing to read when its recording failed.
    if name.startswith("record "):
        reader = {"record a rollout": "read the new rollout"}.get(name, "read the new exec events")
        assert states.pop(reader) == "not run"
    assert states == dict.fromkeys(states, "passed")
    assert len(states) >= len(check.STEPS) - 2


@pytest.mark.parametrize("name", SKIPPABLE)
def test_a_skipped_test_is_not_run_and_fails_the_run(host: Host, name: str) -> None:
    code, output = host.check({STEP_TEXT[name]: "skip"})
    assert code == 1
    assert _states(output)[name] == "not run", output


@pytest.mark.parametrize(
    ("name", "special"),
    [
        ("sandbox with a .git file", {"--separate-git-dir": "something else"}),
        ("sandbox with a .git file", {"to_docker_run_args": '["--read-only"]'}),
        ("sandbox with a .git file", {"to_docker_run_args": "not json"}),
        ("codex exec --no-subagents", {"exec --help": "Usage: codex exec"}),
        ("record a rollout", {"generate_codex_rollout.py": ""}),
    ],
)
def test_exit_zero_without_the_expected_output_is_a_failure(
    host: Host, name: str, special: dict[str, object]
) -> None:
    code, output = host.check(special)
    assert code == 1
    assert _states(output)[name] == "failed", output


def test_an_older_recording_is_not_read_when_recording_fails(host: Host) -> None:
    assert host.check()[0] == 0
    code, output = host.check({"generate_codex_rollout.py": 1})
    assert code == 1
    assert _states(output)["read the new rollout"] == "not run"


@pytest.mark.parametrize(
    "special",
    [
        {"docker info": 1},
        {"docker info": '["name=seccomp,profile=builtin"]'},
        {"image inspect omni:new": 1},
        {"image inspect claude:new": 1},
        {"--entrypoint claude omni:new": "1.9.9 (Claude Code)"},
        {"--entrypoint codex omni:new": "codex-cli 0.9.9"},
        {"--entrypoint claude claude:new": "1.9.9 (Claude Code)"},
        {"--entrypoint codex claude:new": 1},
        {"attr/current": 125},
        {"attr/current": "agentic-codex-sandbox (complain)"},
        {"attr/current": "docker-default (enforce)"},
    ],
    ids=str,
)
def test_a_missing_requirement_ends_as_not_checked(host: Host, special: dict[str, object]) -> None:
    code, output = host.check(special)
    assert code == 2
    assert "not checked" in output
    assert _states(output) == {}
    assert "sudo apparmor_parser -r " in output
    assert not [line for _, line in host.commands() if "pytest" in line or "bash" in line]


@pytest.mark.parametrize("tool", ["docker", "uv"])
def test_a_missing_tool_ends_as_not_checked(host: Host, tool: str) -> None:
    (host.bin / tool).unlink()
    code, output = host.check()
    assert code == 2
    assert f"`{tool}` is not on PATH" in output


def test_every_codex_container_gets_both_profiles_and_no_network(host: Host) -> None:
    host.check()
    runs = [line for name, line in host.commands() if name == "docker" and line.startswith("run ")]
    assert runs and all("--network none" in line for line in runs)
    suites = [line for line in runs if "/src:ro" in line]
    assert len(suites) == len(check.PINNED_MODULES)
    for line in suites:
        assert "seccomp=" in line and "apparmor=agentic-codex-sandbox" in line


def _probe(tmp_path: Path, codex: str, git: str | None = None) -> subprocess.CompletedProcess[str]:
    """The real probe script on this host, below tmp_path instead of /workspace."""
    tools = tmp_path / "bin"
    tools.mkdir()
    (tmp_path / "workspace").mkdir()
    for name, body in {"codex": codex, "git": git}.items():
        if body is not None:
            (tools / name).write_text(f"#!/bin/sh\n{body}\n")
            (tools / name).chmod(0o755)
    return subprocess.run(
        ["bash", "-c", check.GIT_FILE.replace("/workspace", str(tmp_path / "workspace"))],
        env={**os.environ, "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        check=False,
    )


# `codex sandbox -c <mode> -- sh -c <script>`: drop five words, run the rest.
UNPROTECTED = 'shift 4; exec "$@"'
PROTECTED = 'shift 4; chmod a-w meta/deep/git; "$@"; code=$?; chmod u+w meta/deep/git; exit "$code"'


@pytest.mark.skipif(os.geteuid() == 0, reason="root writes to a read-only directory")
def test_the_git_file_probe_accepts_a_sandbox_that_protects_the_target(tmp_path: Path) -> None:
    done = _probe(tmp_path, PROTECTED)
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines()[-1] == check.GIT_FILE_DONE


@pytest.mark.parametrize(
    ("codex", "git"),
    [
        (UNPROTECTED, None),
        ("exit 1", None),
        ("exit 0", None),
        (PROTECTED, "exit 1"),
        (PROTECTED, "exit 0"),
        (PROTECTED, "mkdir -p .git meta/deep/git"),
    ],
    ids=["unprotected", "no-sandbox", "ran-nothing", "init-fails", "init-does-nothing", "git-dir"],
)
def test_the_git_file_probe_refuses(tmp_path: Path, codex: str, git: str | None) -> None:
    done = _probe(tmp_path, codex, git)
    assert done.returncode != 0
    assert check.GIT_FILE_DONE not in done.stdout
