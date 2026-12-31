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

Every step ends as passed, failed or not run. A step passes only if it shows the
evidence written down for it here: the exact tests that passed, or its completion
lines. Exit 0 without that evidence, and a skipped test, count as not run.
Exit codes: 0 every step passed, 1 a step failed or did not run, 2 not checked
(something the steps need is missing, so none was started).

Someone who changes this machine, this script or the tests on purpose is out of
scope: this finds mistakes, not tampering.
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
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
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

# All that a step inherits. Not PYTEST_ADDOPTS, PYTHONPATH or AGENTIC_*, which
# could deselect a test or point it elsewhere.
INHERITED = (
    "PATH",
    "HOME",
    "TMPDIR",
    "LANG",
    "LC_ALL",
    "XDG_CACHE_HOME",
    "XDG_RUNTIME_DIR",
    "UV_CACHE_DIR",
    "DOCKER_HOST",
    "DOCKER_CONTEXT",
    "DOCKER_CONFIG",
    "DOCKER_CERT_PATH",
    "DOCKER_TLS_VERIFY",
)

# Printed at the end of every run. Nothing here is checked by any step.
OPEN = (
    "`onFailure: block` stopping a call when the hook breaks",
    "the presented credential when the upstream answers with a redirect, an error or a cut stream",
    "a child whose rollout says multi_agent_version v3",
    "a start with a read-only $CODEX_HOME",
)


# --- evidence ----------------------------------------------------------------
#
# scripts/tests/test_check_built_image.py compares these lists with the test
# files, so a renamed, new or removed test has to be written down here.


@dataclass(frozen=True)
class Pinned:
    """A pinned suite: its tests, and the lines its own runner prints when done.

    Without lines it runs under unittest, whose summary must count the tests.
    """

    tests: tuple[str, ...]
    lines: tuple[str, ...] = ()


_DEPTH_THREE = (
    "test_claude_codex_claude",
    "test_codex_claude_codex",
    "test_claude_claude_inherits_the_parent_grant",
    "test_claude_claude_without_a_readable_credential_is_refused",
    "test_journal_denied_nested_launch_is_recorded",
)

PINNED_SUITES = {
    "codex_hooks": Pinned(("test_only_installed_capture_handlers_are_trusted",)),
    "codex_child": Pinned(
        ("test_native_v2_spawn_registers_before_binding", "test_native_codex_shell_context"),
        ("Pinned Codex child capture and shell context passed",),
    ),
    "claude_child": Pinned(
        ("test_native_claude_depth_three", "test_native_claude_shell_context"),
        ("Pinned Claude depth-three capture and shell context passed",),
    ),
    "cross_harness": Pinned(
        ("test_real_cross_harness_depth_three",), ("Pinned Claude -> Codex -> Claude passed",)
    ),
    "fail_closed": Pinned(
        (
            "test_claude_denies_unrecordable_launch",
            "test_claude_rejected_spawn_is_a_distinct_failed_launch",
            "test_codex_denies_unrecordable_launch",
        )
    ),
    "degraded_launch": Pinned(
        ("test_claude_child_launches_after_degrade", "test_codex_child_launches_after_degrade")
    ),
    "shell_startup": Pinned(
        (
            "test_agent_writable_bash_env_is_the_hazard_and_is_rejected",
            "test_codex_hooks_read_no_startup_file",
            "test_claude_hooks_read_no_startup_file",
            "test_wrapper_clears_bash_env_so_the_spawn_is_recorded",
        )
    ),
    "codex_sandbox_mode": Pinned(
        (
            "test_option_like_prompt_and_hostile_config_keep_workspace_write",
            "test_read_only_request_is_honoured_over_config",
        ),
        ("Pinned Codex sandbox mode held for every prompt and config",),
    ),
    "depth_three": Pinned(_DEPTH_THREE, tuple(f"PASSED {name}" for name in _DEPTH_THREE)),
}

SANDBOX_FILE = "tests/integration/test_codex_sandbox_seccomp.py"
CREDENTIAL_FILE = "tests/integration/test_candidate_credential_presentation.py"
ROLLOUT_FILE = "tests/test_conversation_preview.py"
EXEC_FILE = "tests/test_codex.py"

# Test identities as the JUnit report has them, below their file.
# {omni} is the image ID, {codex} the version under test.
SANDBOX_TESTS = (
    "TestWithCodexSandboxProfile::test_hardening_flags_survive_the_opt_in",
    "TestWithCodexSandboxProfile::test_probe_reports_available",
    "TestWithCodexSandboxProfile::test_read_only_mode_denies_workspace_writes",
    "TestWithCodexSandboxProfile::test_workspace_write_allowed_outside_denied",
    "TestWithCodexSandboxProfile::test_workspace_write_keeps_aws_protected",
    "TestWithCodexSandboxProfile::test_syn_delegate_passes_the_sandbox_gate",
    "TestWithoutCodexSandboxProfile::test_probe_reports_unavailable",
    "TestWithoutCodexSandboxProfile::test_syn_delegate_refuses_and_records_launch_failed",
    "TestImageDerivedPolicy::test_plain_image_gets_docker_defaults",
    "TestImageDerivedPolicy::test_mismatch_is_rejected_before_launch[python:3.12-slim-True]",
    "TestImageDerivedPolicy::test_mismatch_is_rejected_before_launch[{omni}-False]",
)
CREDENTIAL_TESTS = (
    "test_candidate_cli_sends_only_the_wire_capability[claude-api-key]",
    "test_candidate_cli_sends_only_the_wire_capability[codex-api-key]",
    "test_candidate_codex_asks_an_https_upstream_for_nothing_but_the_turn",
)
# Only these tests of the two files read a real recording and hold for a new one.
ROLLOUT_TESTS = ("test_real_codex_rollout_shows_only_the_human_turns[codex_rollout_{codex}]",)
EXEC_TESTS = (
    "test_the_capture_is_what_the_consumer_reads_before_replay",
    "test_a_codex_phase_is_observed_as_the_profile_declares",
)


# --- what runs in the containers ---------------------------------------------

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
# the parents of such a target by descriptor (linux-sandbox/src/bwrap.rs). Each line
# is printed only if every command before it did what it should. Inside the
# sandbox the target can be read and its neighbour written; only it is refused.
GIT_FILE_LINES = (
    "before: .git is a file and its target is writable",
    "inside: target readable, neighbours writable, target refused",
    "after: neighbours written, target unchanged",
)
GIT_FILE = f"""\
set -eu
cd /workspace
mkdir -p meta/deep
git init -q --separate-git-dir /workspace/meta/deep/git /workspace
test -f .git
touch meta/deep/git/probe
rm meta/deep/git/probe
echo '{GIT_FILE_LINES[0]}'
codex sandbox -c 'sandbox_mode="workspace-write"' -- sh -c '
  set -eu
  ls meta/deep/git > /dev/null
  cat meta/deep/git/HEAD > /dev/null
  touch inside meta/inside meta/deep/inside
  if touch meta/deep/git/probe; then exit 3; fi
  echo "{GIT_FILE_LINES[1]}"
'
test -f inside
test -f meta/inside
test -f meta/deep/inside
test ! -e meta/deep/git/probe
echo '{GIT_FILE_LINES[2]}'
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
    inherited = {name: os.environ[name] for name in INHERITED if name in os.environ}
    return subprocess.run(
        argv,
        cwd=cwd,
        env={**inherited, **(env or {})},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        errors="replace",
        timeout=STEP_TIMEOUT,
        check=False,
    )


def tail(done: subprocess.CompletedProcess[str]) -> str:
    return f"exit {done.returncode}\n{done.stdout[-3000:]}{done.stderr[-3000:]}".rstrip()


CODEX_POLICY = ("--security-opt", f"seccomp={SECCOMP}", "--security-opt", f"apparmor={PROFILE}")


def require_policy(args: Iterable[str]) -> None:
    """Exactly our seccomp and our AppArmor profile, once each, and nothing wider."""
    # Both spellings of the option. A path may hold spaces, so nothing is split at them.
    flag, words = "--security-opt", []
    for arg in args:
        words += [flag, arg[len(flag) + 1 :]] if arg.startswith(f"{flag}=") else [arg]
    options = [value for word, value in zip(words, words[1:]) if word == flag]
    for kind, wanted in (("seccomp", str(SECCOMP)), ("apparmor", PROFILE)):
        given = [o for o in options if o.startswith(kind)]
        if given != [f"{kind}={wanted}"]:
            raise ValueError(f"container policy: expected {kind}={wanted}, got {given}")
    if any(word.startswith("--privileged") for word in words):
        raise ValueError("container policy: --privileged")


def in_image(
    image: str, policy: Iterable[str], script: str, *args: str, options: Iterable[str] = ()
) -> subprocess.CompletedProcess[str]:
    """Run a bash script in a throwaway container without network."""
    policy = [*policy]
    require_policy(policy)
    name = f"check-built-image-{uuid.uuid4().hex[:12]}"
    argv = ["docker", "run", "--rm", "--name", name, "--network", "none", *policy, *options]
    argv += ["--entrypoint", "bash", image, "-c", script, "_", *args]
    try:
        return run(argv)
    except subprocess.TimeoutExpired:
        # Only the client was killed; the container would go on.
        run(["docker", "rm", "-f", name])
        raise


def shown(done: subprocess.CompletedProcess[str], lines: Iterable[str]) -> Result:
    """Passed only with exit 0 and every completion line."""
    if done.returncode != 0:
        return Result(FAILED, tail(done))
    absent = [line for line in lines if line not in done.stdout.splitlines()]
    if absent:
        return Result(NOT_RUN, f"exit 0 without {absent}\n{tail(done)}")
    return Result(PASSED)


# --- preflight ---------------------------------------------------------------


def preflight(target: Target) -> tuple[Target, list[str]]:
    """The target with image IDs for references, and what is missing.

    Every later step uses the IDs, so a tag that moves meanwhile changes nothing.
    """
    missing = [f"`{tool}` is not on PATH" for tool in ("docker", "uv") if not shutil.which(tool)]
    if missing:
        return target, missing
    info = run(["docker", "info", "--format", "{{json .SecurityOptions}}"])
    if info.returncode != 0:
        return target, [f"Docker does not answer: {tail(info)}"]
    ids = {}
    for role, reference in (("omni", target.omni), ("claude", target.claude)):
        found = run(["docker", "image", "inspect", "--format", "{{.Id}}", reference])
        if found.returncode != 0:
            missing.append(f"image {reference} is not on this Docker host")
        elif not re.fullmatch(r"sha256:[0-9a-f]{64}", found.stdout.strip()):
            missing.append(f"image {reference} has no readable ID: {tail(found)}")
        else:
            ids[role] = found.stdout.strip()
            print(f"{reference} is {ids[role]}")
    if len(ids) == 2 and ids["omni"] == ids["claude"]:
        missing.append("both references name the same image")
    if missing:
        return target, missing
    target = replace(target, **ids)
    for image in (target.omni, target.claude):
        for cli, expected in (
            ("claude", f"{target.claude_version} (Claude Code)"),
            ("codex", f"codex-cli {target.codex_version}"),
        ):
            version = run(
                ["docker", "run", "--rm", "--network", "none", "--entrypoint", cli]
                + [image, "--version"]
            )
            if version.returncode != 0 or version.stdout.strip() != expected:
                missing.append(f"{image}: expected {expected!r}, got {tail(version)}")
    if "name=apparmor" not in info.stdout:
        missing.append("this Docker host does not use AppArmor")
    else:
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
    return target, missing


# --- steps -------------------------------------------------------------------


def pinned(module: str) -> Callable[[Target], Result]:
    suite = PINNED_SUITES[module]

    def step(target: Target) -> Result:
        done = in_image(
            target.omni,
            CODEX_POLICY,
            PINNED,
            module,
            options=["-v", f"{SESSION_STORE}:/src:ro"]
            + ["-e", "PYTHONPATH=/src", "-e", "PYTHONDONTWRITEBYTECODE=1"],
        )
        if done.returncode != 0 and "unittest.case.SkipTest" in done.stderr:
            return Result(NOT_RUN, tail(done))
        if done.returncode != 0 or suite.lines:
            return shown(done, suite.lines)
        ran = re.findall(r"^Ran (\d+) tests? in ", done.stderr, re.MULTILINE)
        # A skip makes the last line "OK (skipped=1)".
        if ran != [str(len(suite.tests))] or not re.search(r"^OK$", done.stderr, re.MULTILINE):
            return Result(NOT_RUN, f"expected {len(suite.tests)} tests and OK\n{tail(done)}")
        return Result(PASSED)

    return step


def pytest(
    package: Path, file: str, names: Iterable[str], env: dict[str, str], *, select: bool = False
) -> Result:
    """Passed only if exactly the named tests of the file ran and passed."""
    names = [*names]
    prefix = file.removesuffix(".py").replace("/", ".")
    expected = {f"{prefix}.{n}" if "::" in n else f"{prefix}::{n}" for n in names}
    chosen = [f"{file}::{name.split('[')[0]}" for name in names] if select else [file]
    with tempfile.TemporaryDirectory() as scratch:
        report = Path(scratch) / "report.xml"
        done = run(
            ["uv", "run", "--frozen", "--all-extras", "python", "-m", "pytest", "-q", "-rs"]
            + ["-p", "no:cacheprovider", f"--junitxml={report}", *chosen],
            cwd=package,
            env=env,
        )
        # 5 is pytest's "no tests collected".
        if done.returncode not in (0, 5):
            return Result(FAILED, tail(done))
        cases = [*ET.parse(report).iter("testcase")] if report.is_file() else []
    passed = {
        f"{case.get('classname')}::{case.get('name')}"
        for case in cases
        if not any(case.find(kind) is not None for kind in ("skipped", "failure", "error"))
    }
    if done.returncode != 0 or passed != expected or len(cases) != len(expected):
        absent, extra = sorted(expected - passed), sorted(passed - expected)
        return Result(NOT_RUN, f"did not pass: {absent}, not expected: {extra}\n{tail(done)}")
    return Result(PASSED)


def sandbox_suite(target: Target) -> Result:
    names = [name.replace("{omni}", target.omni) for name in SANDBOX_TESTS]
    return pytest(ISOLATION, SANDBOX_FILE, names, {"AGENTIC_OMNI_AGENT_IMAGE": target.omni})


def git_file(target: Target) -> Result:
    policy = run(
        ["uv", "run", "--frozen", "--all-extras", "python", "-c", PRODUCTION_ARGS], cwd=ISOLATION
    )
    if policy.returncode != 0:
        return Result(FAILED, f"production policy: {tail(policy)}")
    if not policy.stdout.strip():
        return Result(NOT_RUN, "exit 0 without a production policy")
    # An anonymous volume, so /workspace is writable under the read-only root.
    done = in_image(target.omni, json.loads(policy.stdout), GIT_FILE, options=["-v", "/workspace"])
    return shown(done, GIT_FILE_LINES)


def credentials(target: Target) -> Result:
    return pytest(
        ISOLATION,
        CREDENTIAL_FILE,
        CREDENTIAL_TESTS,
        {
            "AGENTIC_CANDIDATE_IMAGE": target.claude,
            "AGENTIC_CANDIDATE_CLAUDE_VERSION": target.claude_version,
            "AGENTIC_CANDIDATE_CODEX_VERSION": target.codex_version,
        },
    )


def no_subagents(target: Target) -> Result:
    done = in_image(target.omni, CODEX_POLICY, "codex exec --help")
    if done.returncode != 0:
        return Result(FAILED, tail(done))
    if not re.search(r"^Usage: codex exec\b", done.stdout, re.MULTILINE):
        return Result(NOT_RUN, f"exit 0 without the help text\n{tail(done)}")
    if not re.search(r"^\s*--no-subagents\b", done.stdout, re.MULTILINE):
        return Result(FAILED, f"the help does not list the flag\n{tail(done)}")
    return Result(PASSED)


def recorded_version(rows: list[object], *keys: str) -> object:
    """The CLI version in the first row of a recording."""
    value = rows[0] if rows else None
    for key in keys:
        value = value.get(key) if isinstance(value, dict) else None
    return value


def record(target: Target, recorder: str, out: Path, *keys: str) -> Result:
    out.unlink(missing_ok=True)  # never compare an older run's recording
    done = in_image(target.omni, CODEX_POLICY, RECORD, recorder, options=["-v", f"{ROOT}:/repo:ro"])
    if done.returncode != 0:
        return Result(FAILED, tail(done))
    # The recorders print Codex's own return code, here on stderr.
    if re.findall(r"^rc (-?\d+)\b", done.stderr, re.MULTILINE) != ["0"]:
        return Result(NOT_RUN, f"Codex's return code 0 was not shown\n{tail(done)}")
    if not done.stdout.strip():
        return Result(NOT_RUN, f"exit 0 without a recording\n{tail(done)}")
    version = recorded_version([json.loads(line) for line in done.stdout.splitlines()], *keys)
    if version != target.codex_version:
        return Result(FAILED, f"recorded by {version!r}, expected {target.codex_version!r}")
    out.write_text(done.stdout)
    return Result(PASSED, str(out))


def record_rollout(target: Target) -> Result:
    return record(target, ROLLOUT, target.rollout, "payload", "cli_version")


def record_exec(target: Target) -> Result:
    return record(target, EXEC, target.exec_events, "_recording", "cli_version")


def read_rollout(target: Target) -> Result:
    if not target.rollout.is_file():
        return Result(NOT_RUN, "there is no new rollout to read")
    names = [name.replace("{codex}", target.codex_version) for name in ROLLOUT_TESTS]
    env = {"AGENTIC_CODEX_ROLLOUT": str(target.rollout)}
    return pytest(ISOLATION, ROLLOUT_FILE, names, env, select=True)


def read_exec(target: Target) -> Result:
    if not target.exec_events.is_file():
        return Result(NOT_RUN, "there is no new exec recording to read")
    env = {
        "AGENTIC_CODEX_EXEC_RECORDING": str(target.exec_events),
        "AGENTIC_CODEX_EXEC_VERSION": target.codex_version,
    }
    return pytest(SCRIPTED_AGENT, EXEC_FILE, EXEC_TESTS, env, select=True)


STEPS: dict[str, Callable[[Target], Result]] = {
    **{f"pinned suite {module}": pinned(module) for module in PINNED_SUITES},
    "Codex sandbox suite": sandbox_suite,
    "sandbox with a .git file": git_file,
    "credential round trip": credentials,
    "codex exec help lists --no-subagents": no_subagents,
    "record a rollout": record_rollout,
    "read the new rollout": read_rollout,
    "record exec events": record_exec,
    "read the new exec events": read_exec,
}


def attempt(step: Callable[[Target], Result], target: Target) -> Result:
    try:
        return step(target)
    except Exception as e:  # noqa: BLE001  (a broken step fails; the others still run)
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
    print("AppArmor profile, if it is not loaded or has changed:")
    print(f"  sudo apparmor_parser -r {PROFILE_FILE}")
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
        target, missing = preflight(target)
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
