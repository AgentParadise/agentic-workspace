#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""
Check Built Workspace Images

Runs, against locally built images, the checks a move of a pinned CLI needs before
a release: the pinned-binary suites, the Codex sandbox under seccomp and AppArmor,
the credential round trip, and new recordings read by our parsers. No model
provider is contacted and no real credential is used.

Usage:
    uv run scripts/build-provider.py omni-agent
    uv run scripts/build-provider.py claude-cli
    uv run scripts/check-built-image.py \\
        --omni-image omni-agent-workspace:latest \\
        --claude-image agentic-workspace-claude-cli:latest \\
        --claude-version 2.1.358 --codex-version 0.179.0

Needs a Linux Docker host with AppArmor and the agentic-codex-sandbox profile
loaded. This script does not load it, because that needs root; it prints the
command.

Every step ends as passed, failed or not run. A skipped test counts as not run.
Exit codes: 0 every step passed, 1 a step failed or did not run, 2 not checked
(something the steps need is missing, so none was started).
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ISOLATION = ROOT / "lib/python/agentic_isolation"
SCRIPTED_AGENT = ROOT / "lib/python/scripted_agent"
SESSION_STORE = ROOT / "lib/python/agentic_session_store"
SECCOMP = ISOLATION / "agentic_isolation/seccomp/codex-sandbox.json"
PROFILE = "agentic-codex-sandbox"
PROFILE_FILE = ISOLATION / "agentic_isolation/apparmor" / PROFILE

PASSED, FAILED, NOT_RUN = "passed", "failed", "not run"
STEP_TIMEOUT = 1800

PINNED_MODULES = (
    "codex_hooks",
    "codex_child",
    "claude_child",
    "cross_harness",
    "fail_closed",
    "degraded_launch",
    "shell_startup",
    "codex_sandbox_mode",
    "depth_three",
)

# Printed at the end of every run. Nothing here is checked by any step.
OPEN = (
    "`onFailure: block` stopping a call when the hook breaks",
    "the presented credential when the upstream answers with a redirect, an error or a cut stream",
    "a child whose rollout says multi_agent_version v3",
    "a start with a read-only $CODEX_HOME",
)

# The profile admits writable roots only below /workspace, so the suites' temporary
# directories go there. depth_three has its own layout and refuses such a TMPDIR.
PINNED = """\
set -eu
export CLAUDE_NATIVE_TEST_BINARY="$(command -v claude)"
export CODEX_NATIVE_TEST_BINARY="$(command -v codex)"
if [ "$1" = depth_three ]; then
  cd /home/agent
  export AGENTIC_PINNED_ROOT=/home/agent/pinned
  export AGENTIC_PINNED_WORKSPACE=/workspace AGENTIC_PINNED_SPOOL=/spool
  exec python3 /src/tests/test_pinned_depth_three.py
fi
mkdir -p /workspace/tmp
export TMPDIR=/workspace/tmp
cd /src
exec python3 -m "tests.test_pinned_$1"
"""

# `.git` is a file whose target lies in the same writable root. Codex 0.179.0 pins
# the parents of such a target by descriptor (linux-sandbox/src/bwrap.rs). The last
# line is printed only if every line before it did what it should.
GIT_FILE_DONE = "git-file probe: denied inside, writable outside"
GIT_FILE = f"""\
set -eu
cd /workspace
mkdir -p meta/deep
git init -q --separate-git-dir /workspace/meta/deep/git /workspace
test -f .git
touch meta/deep/git/probe
rm meta/deep/git/probe
codex sandbox -c 'sandbox_mode="workspace-write"' -- sh -c \\
  'touch inside meta/inside && if touch meta/deep/git/probe; then exit 3; fi'
test -f inside
test -f meta/inside
test ! -e meta/deep/git/probe
echo '{GIT_FILE_DONE}'
"""

ROLLOUT = "lib/python/agentic_isolation/tests/fixtures/generate_codex_rollout.py"
EXEC = "lib/python/scripted_agent/tests/fixtures/record_codex_exec.py"
RECORD = 'set -eu; python3 "/repo/$1" "$(command -v codex)" /tmp/out.jsonl >&2; cat /tmp/out.jsonl'

PRODUCTION_ARGS = """\
import json
from agentic_isolation import SecurityConfig, WorkspaceRuntime
security = SecurityConfig.production(codex_sandbox=True)
security.runtime = WorkspaceRuntime.RUNC
print(json.dumps(security.to_docker_run_args()))
"""


@dataclass(frozen=True)
class Target:
    omni: str
    claude: str
    claude_version: str
    codex_version: str
    recordings: Path

    @property
    def rollout(self) -> Path:
        return self.recordings / f"codex_rollout_{self.codex_version}.jsonl"

    @property
    def exec_events(self) -> Path:
        return self.recordings / f"v{self.codex_version}_codex_exec_two-commands.jsonl"


@dataclass(frozen=True)
class Result:
    state: str
    detail: str = ""


def run(
    argv: list[str], *, cwd: Path = ROOT, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        argv,
        cwd=cwd,
        env={**os.environ, **(env or {})},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        errors="replace",
        timeout=STEP_TIMEOUT,
        check=False,
    )


def tail(done: subprocess.CompletedProcess[str]) -> str:
    return f"exit {done.returncode}\n{done.stdout[-3000:]}{done.stderr[-3000:]}".rstrip()


def in_image(
    image: str, policy: list[str], script: str, *args: str
) -> subprocess.CompletedProcess[str]:
    """Run a bash script in a throwaway container without network."""
    name = f"check-built-image-{uuid.uuid4().hex[:12]}"
    argv = ["docker", "run", "--rm", "--name", name, "--network", "none", *policy]
    argv += ["--entrypoint", "bash", image, "-c", script, "_", *args]
    try:
        return run(argv)
    except subprocess.TimeoutExpired:
        # Only the client was killed; the container would go on.
        run(["docker", "rm", "-f", name])
        raise


def codex_policy() -> list[str]:
    return ["--security-opt", f"seccomp={SECCOMP}", "--security-opt", f"apparmor={PROFILE}"]


# --- preflight ---------------------------------------------------------------


def preflight(target: Target) -> list[str]:
    """What is missing. Empty means that every step can start."""
    missing = [f"`{tool}` is not on PATH" for tool in ("docker", "uv") if not shutil.which(tool)]
    if missing:
        return missing
    info = run(["docker", "info", "--format", "{{json .SecurityOptions}}"])
    if info.returncode != 0:
        return [f"Docker does not answer: {tail(info)}"]
    present = []
    for image in dict.fromkeys((target.omni, target.claude)):
        if run(["docker", "image", "inspect", image]).returncode == 0:
            present.append(image)
        else:
            missing.append(f"image {image} is not on this Docker host")
    for image in present:
        for cli, expected in (
            ("claude", f"{target.claude_version} (Claude Code)"),
            ("codex", f"codex-cli {target.codex_version}"),
        ):
            shown = run(
                ["docker", "run", "--rm", "--network", "none", "--entrypoint", cli]
                + [image, "--version"]
            )
            if shown.returncode != 0 or shown.stdout.strip() != expected:
                missing.append(f"{image}: expected {expected!r}, got {tail(shown)}")
    if "name=apparmor" not in info.stdout:
        missing.append("this Docker host does not use AppArmor")
    elif target.omni in present:
        # Asked from inside a container: reading the host's list needs root.
        label = run(
            ["docker", "run", "--rm", "--network", "none", "--security-opt"]
            + [f"apparmor={PROFILE}", "--entrypoint", "cat", target.omni]
            + ["/proc/self/attr/current"]
        )
        if label.returncode != 0 or label.stdout.strip(" \n\0") != f"{PROFILE} (enforce)":
            missing.append(
                f"AppArmor profile {PROFILE} is not loaded in enforce mode: {tail(label)}"
            )
    return missing


# --- steps -------------------------------------------------------------------


def pinned(module: str) -> Callable[[Target], Result]:
    def step(target: Target) -> Result:
        done = in_image(
            target.omni,
            [*codex_policy(), "-v", f"{SESSION_STORE}:/src:ro"]
            + ["-e", "PYTHONPATH=/src", "-e", "PYTHONDONTWRITEBYTECODE=1"],
            PINNED,
            module,
        )
        if done.returncode != 0:
            return Result(FAILED, tail(done))
        # unittest exits 0 for a skipped test.
        if re.search(r"skipped=\d+|^Ran 0 tests", done.stdout + done.stderr, re.MULTILINE):
            return Result(NOT_RUN, tail(done))
        return Result(PASSED)

    return step


def pytest(package: Path, extra: list[str], tests: list[str], env: dict[str, str]) -> Result:
    """Passed only if at least one test ran and none was skipped."""
    with tempfile.TemporaryDirectory() as scratch:
        report = Path(scratch) / "report.xml"
        done = run(
            ["uv", "run", "--frozen", *extra, "python", "-m", "pytest", "-q", "-rs"]
            + ["-p", "no:cacheprovider", f"--junitxml={report}", *tests],
            cwd=package,
            env=env,
        )
        if done.returncode == 5:
            return Result(NOT_RUN, tail(done))
        if done.returncode != 0:
            return Result(FAILED, tail(done))
        cases = list(ET.parse(report).iter("testcase")) if report.is_file() else []
    skipped = [case.get("name") for case in cases if case.find("skipped") is not None]
    if not cases or skipped:
        return Result(NOT_RUN, f"{len(cases)} tests, skipped: {skipped}\n{tail(done)}")
    return Result(PASSED)


def sandbox_suite(target: Target) -> Result:
    return pytest(
        ISOLATION,
        ["--all-extras"],
        ["tests/integration/test_codex_sandbox_seccomp.py"],
        {"AGENTIC_OMNI_AGENT_IMAGE": target.omni},
    )


def git_file(target: Target) -> Result:
    policy = run(
        ["uv", "run", "--frozen", "--all-extras", "python", "-c", PRODUCTION_ARGS], cwd=ISOLATION
    )
    if policy.returncode != 0:
        return Result(FAILED, f"production policy: {tail(policy)}")
    args = json.loads(policy.stdout)
    if f"apparmor={PROFILE}" not in " ".join(args):
        return Result(FAILED, f"the production policy has no {PROFILE}: {args}")
    # An anonymous volume, so /workspace is writable under the read-only root.
    done = in_image(target.omni, [*args, "-v", "/workspace"], GIT_FILE)
    if done.returncode != 0 or done.stdout.splitlines()[-1:] != [GIT_FILE_DONE]:
        return Result(FAILED, tail(done))
    return Result(PASSED)


def credentials(target: Target) -> Result:
    return pytest(
        ISOLATION,
        ["--all-extras"],
        ["tests/integration/test_candidate_credential_presentation.py"],
        {
            "AGENTIC_CANDIDATE_IMAGE": target.claude,
            "AGENTIC_CANDIDATE_CLAUDE_VERSION": target.claude_version,
            "AGENTIC_CANDIDATE_CODEX_VERSION": target.codex_version,
        },
    )


def no_subagents(target: Target) -> Result:
    done = in_image(target.omni, [], "codex exec --help")
    if done.returncode != 0 or "--no-subagents" not in done.stdout:
        return Result(FAILED, tail(done))
    return Result(PASSED)


def record(target: Target, recorder: str, out: Path) -> Result:
    out.unlink(missing_ok=True)  # never compare an older run's recording
    done = in_image(target.omni, ["-v", f"{ROOT}:/repo:ro"], RECORD, recorder)
    if done.returncode != 0 or not done.stdout.strip():
        return Result(FAILED, tail(done))
    out.write_text(done.stdout)
    return Result(PASSED, str(out))


def record_rollout(target: Target) -> Result:
    return record(target, ROLLOUT, target.rollout)


def record_exec(target: Target) -> Result:
    return record(target, EXEC, target.exec_events)


def read_rollout(target: Target) -> Result:
    if not target.rollout.is_file():
        return Result(NOT_RUN, "there is no new rollout to read")
    return pytest(
        ISOLATION,
        ["--all-extras"],
        ["tests/test_conversation_preview.py", "-k", "real_codex_rollout"],
        {"AGENTIC_CODEX_ROLLOUT": str(target.rollout)},
    )


def read_exec(target: Target) -> Result:
    if not target.exec_events.is_file():
        return Result(NOT_RUN, "there is no new exec recording to read")
    # The timing tests hold the committed recording's own offsets.
    return pytest(
        SCRIPTED_AGENT,
        ["--all-extras"],
        ["tests/test_codex.py", "-k", "capture_is_what or observed_as_the_profile"],
        {
            "AGENTIC_CODEX_EXEC_RECORDING": str(target.exec_events),
            "AGENTIC_CODEX_EXEC_VERSION": target.codex_version,
        },
    )


STEPS: dict[str, Callable[[Target], Result]] = {
    **{f"pinned suite {module}": pinned(module) for module in PINNED_MODULES},
    "Codex sandbox suite": sandbox_suite,
    "sandbox with a .git file": git_file,
    "credential round trip": credentials,
    "codex exec --no-subagents": no_subagents,
    "record a rollout": record_rollout,
    "read the new rollout": read_rollout,
    "record exec events": record_exec,
    "read the new exec events": read_exec,
}


def attempt(step: Callable[[Target], Result], target: Target) -> Result:
    try:
        return step(target)
    except (OSError, ValueError, ET.ParseError, subprocess.TimeoutExpired) as e:
        return Result(FAILED, f"{type(e).__name__}: {e}")


def show(name: str, result: Result) -> None:
    print(f"{result.state:<8} {name}", flush=True)
    if result.detail:
        print("".join(f"           {line}\n" for line in result.detail.splitlines()), end="")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check built workspace images before a release")
    parser.add_argument("--omni-image", required=True)
    parser.add_argument("--claude-image", required=True)
    parser.add_argument("--claude-version", required=True, help="for example 2.1.358")
    parser.add_argument("--codex-version", required=True, help="for example 0.179.0")
    parser.add_argument(
        "--recordings", type=Path, help="directory for new recordings (default: a new one)"
    )
    args = parser.parse_args(argv)
    print(
        f"AppArmor profile, if it is not loaded or has changed:\n  sudo apparmor_parser -r {PROFILE_FILE}"
    )
    recordings = args.recordings or Path(tempfile.mkdtemp(prefix="codex-recordings-"))
    recordings.mkdir(parents=True, exist_ok=True)
    target = Target(
        omni=args.omni_image,
        claude=args.claude_image,
        claude_version=args.claude_version,
        codex_version=args.codex_version,
        recordings=recordings.resolve(),
    )
    try:
        missing = preflight(target)
    except (OSError, subprocess.TimeoutExpired) as e:
        missing = [f"{type(e).__name__}: {e}"]
    if missing:
        print("not checked, no step was started:")
        for reason in missing:
            print(f"- {reason}")
        return 2
    print(f"New recordings go to {target.recordings}\n")
    states = []
    for name, step in STEPS.items():
        result = attempt(step, target)
        states.append(result.state)
        show(name, result)
    print("\nOpen, covered by no step:")
    for point in OPEN:
        print(f"- {point}")
    counts = ", ".join(f"{states.count(s)} {s}" for s in (PASSED, FAILED, NOT_RUN))
    print(f"\n{counts}, {len(OPEN)} open")
    return 0 if all(state == PASSED for state in states) else 1


if __name__ == "__main__":
    sys.exit(main())
