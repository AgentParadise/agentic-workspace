"""Tests for scripts/check-built-image.py, with stand-ins for `docker` and `uv`.

What matters: the script never says success after a step that failed, did not run
or did not show what it did. No Docker and no real CLI is used here, so nothing
below shows that a check passes on a real image. The `.git` file probe runs for
real on this host, with a stand-in for `codex sandbox`.
"""

from __future__ import annotations

import ast
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "check-built-image.py"
spec = importlib.util.spec_from_file_location("check_built_image", SCRIPT)
assert spec and spec.loader
check = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = check
spec.loader.exec_module(check)

OMNI, CLAUDE = "sha256:" + "a" * 64, "sha256:" + "b" * 64
ARGS = ["--omni-image", "omni:new", "--claude-image", "claude:new"]
ARGS += ["--claude-version", "2.0.0", "--codex-version", "1.0.0"]
POLICY = [f"--security-opt=seccomp={check.SECCOMP}", f"--security-opt=apparmor={check.PROFILE}"]

# One program plays both tools. It answers with the last rule whose text is in the
# command line, and logs the command with its environment.
TOOL = """\
#!{python}
import json, os, sys
from xml.sax.saxutils import quoteattr
here = os.path.dirname(os.path.abspath(sys.argv[0]))
name, line = os.path.basename(sys.argv[0]), " ".join(sys.argv[1:])
with open(os.path.join(here, "log"), "a") as log:
    log.write(json.dumps([name, line, dict(os.environ)]) + "\\n")
code, out, err, cases = 0, "", "", None
for text, answer in json.load(open(os.path.join(here, "rules"))):
    if text in name + " " + line:
        code, out, err, cases = answer
sys.stdout.write(out)
sys.stderr.write(err)
report = [a.split("=", 1)[1] for a in sys.argv if a.startswith("--junitxml=")]
if report and cases is not None:
    with open(report[0], "w") as xml:
        xml.write("<testsuite>")
        for test, inner in cases:
            cls, _, title = test.rpartition("::")
            xml.write("<testcase classname=%s name=%s>%s</testcase>"
                      % (quoteattr(cls), quoteattr(title), inner))
        xml.write("</testsuite>")
sys.exit(code)
"""

Answer = tuple[int, str, str, list[tuple[str, str]] | None]
SILENT: Answer = (0, "", "", None)


def _junit(file: str, names: tuple[str, ...]) -> Answer:
    module = file.removesuffix(".py").replace("/", ".")
    names = tuple(n.replace("{omni}", OMNI).replace("{codex}", "1.0.0") for n in names)
    return 0, "", "", [(f"{module}{'.' if '::' in n else '::'}{n}", "") for n in names]


def _suite(module: str) -> Answer:
    suite = check.PINNED_SUITES[module]
    if suite.lines:
        return 0, "".join(f"{line}\n" for line in suite.lines), "", None
    return 0, "", f"Ran {len(suite.tests)} tests in 1.0s\n\nOK\n", None


ROLLOUT_ROW = json.dumps({"type": "session_meta", "payload": {"cli_version": "1.0.0"}}) + "\n"
EXEC_ROW = json.dumps({"_recording": {"cli_version": "1.0.0"}}) + "\n"
HELP = "Usage: codex exec [OPTIONS]\n\nOptions:\n      --no-subagents\n"
PROBE = "".join(f"{line}\n" for line in check.GIT_FILE_LINES)

# For each step: what in the command line belongs to it only, and a good answer.
GOOD: dict[str, tuple[str, Answer]] = {
    **{f"pinned suite {m}": (f" _ {m}", _suite(m)) for m in check.PINNED_SUITES},
    "Codex sandbox suite": (check.SANDBOX_FILE, _junit(check.SANDBOX_FILE, check.SANDBOX_TESTS)),
    "sandbox with a .git file": ("--separate-git-dir", (0, PROBE, "", None)),
    "credential round trip": (
        check.CREDENTIAL_FILE,
        _junit(check.CREDENTIAL_FILE, check.CREDENTIAL_TESTS),
    ),
    "codex exec help lists --no-subagents": ("exec --help", (0, HELP, "", None)),
    "record a rollout": (check.ROLLOUT, (0, ROLLOUT_ROW, "rc 0 \n", None)),
    "read the new rollout": (
        check.ROLLOUT_FILE,
        _junit(check.ROLLOUT_FILE, check.ROLLOUT_TESTS),
    ),
    "record exec events": (check.EXEC, (0, EXEC_ROW, "rc 0\n", None)),
    "read the new exec events": (check.EXEC_FILE, _junit(check.EXEC_FILE, check.EXEC_TESTS)),
}
HOST_RULES: list[tuple[str, Answer]] = [
    ("docker info", (0, '["name=apparmor","name=seccomp,profile=builtin"]\n', "", None)),
    ("image inspect --format {{.Id}} omni:new", (0, OMNI + "\n", "", None)),
    ("image inspect --format {{.Id}} claude:new", (0, CLAUDE + "\n", "", None)),
    ("--entrypoint claude", (0, "2.0.0 (Claude Code)\n", "", None)),
    ("--entrypoint codex", (0, "codex-cli 1.0.0\n", "", None)),
    ("attr/current", (0, "agentic-codex-sandbox (enforce)\n", "", None)),
    ("to_docker_run_args", (0, json.dumps(POLICY), "", None)),
]


class Host:
    """PATH holds only the stand-ins, so the real tools cannot be reached."""

    def __init__(self, tmp_path: Path) -> None:
        self.bin = tmp_path / "bin"
        self.bin.mkdir()
        self.recordings = tmp_path / "recordings"
        self.recordings.mkdir()
        self.rules()
        for tool in ("docker", "uv"):
            (self.bin / tool).write_text(TOOL.format(python=sys.executable))
            (self.bin / tool).chmod(0o755)

    def rules(self, *special: tuple[str, Answer]) -> None:
        rules = [*HOST_RULES, *GOOD.values(), *special]
        (self.bin / "rules").write_text(json.dumps(rules))

    def check(
        self, *special: tuple[str, Answer], env: dict[str, str] | None = None
    ) -> tuple[int, str]:
        self.rules(*special)
        done = subprocess.run(
            [sys.executable, str(SCRIPT), *ARGS, "--recordings", str(self.recordings)],
            env={**(env or {}), "PATH": str(self.bin)},
            capture_output=True,
            text=True,
            check=False,
        )
        assert "Traceback" not in done.stderr, done.stderr
        return done.returncode, done.stdout

    def commands(self) -> list[tuple[str, str, dict[str, str]]]:
        return [tuple(json.loads(line)) for line in (self.bin / "log").read_text().splitlines()]


@pytest.fixture
def host(tmp_path: Path) -> Host:
    return Host(tmp_path)


def _states(output: str) -> dict[str, str]:
    return {line[9:]: line[:8].strip() for line in output.splitlines() if line[9:] in check.STEPS}


# --- the lists in the script against the test files --------------------------


def _tests_in(path: Path) -> dict[str, bool]:
    """Every test of a file as `Class::name` or `name`, and whether it has parameters."""
    found = {}

    def visit(body: list[ast.stmt], prefix: str) -> None:
        for node in body:
            if isinstance(node, ast.ClassDef):
                visit(node.body, f"{node.name}::")
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and (
                node.name.startswith("test_")
            ):
                decorators = [ast.unparse(d) for d in node.decorator_list]
                found[prefix + node.name] = any("parametrize" in d for d in decorators)

    visit(ast.parse(path.read_text()).body, "")
    return found


def _named(names: tuple[str, ...]) -> dict[str, bool]:
    return {name.split("[")[0]: "[" in name for name in names}


def test_every_pinned_suite_is_listed() -> None:
    files = (check.SESSION_STORE / "tests").glob("test_pinned_*.py")
    assert {f.stem.removeprefix("test_pinned_") for f in files} == check.PINNED_SUITES.keys()


@pytest.mark.parametrize("module", check.PINNED_SUITES)
def test_the_listed_pinned_tests_are_the_ones_in_the_file(module: str) -> None:
    suite = check.PINNED_SUITES[module]
    path = check.SESSION_STORE / f"tests/test_pinned_{module}.py"
    assert sorted(suite.tests) == sorted(name.split("::")[-1] for name in _tests_in(path))
    runner = ast.unparse(
        next(n for n in ast.parse(path.read_text()).body if "'__main__'" in ast.unparse(n)[:40])
    )
    if not suite.lines:
        assert "unittest.main()" in runner
        return
    assert "unittest.main()" not in runner
    for name in suite.tests:
        assert name in runner
    if module == "depth_three":
        assert "print('PASSED', test.__name__" in runner
        assert suite.lines == tuple(f"PASSED {name}" for name in suite.tests)
    else:
        assert [f"print({line!r})" in runner for line in suite.lines] == [True]
        assert runner.count("print(") == 1


@pytest.mark.parametrize(
    ("file", "names"),
    [
        (check.SANDBOX_FILE, check.SANDBOX_TESTS),
        (check.CREDENTIAL_FILE, check.CREDENTIAL_TESTS),
    ],
)
def test_the_listed_pytest_tests_are_the_ones_in_the_file(
    file: str, names: tuple[str, ...]
) -> None:
    assert _named(names) == _tests_in(check.ISOLATION / file)


@pytest.mark.parametrize(
    ("package", "file", "names", "variable"),
    [
        (check.ISOLATION, check.ROLLOUT_FILE, check.ROLLOUT_TESTS, "AGENTIC_CODEX_ROLLOUT"),
        (check.SCRIPTED_AGENT, check.EXEC_FILE, check.EXEC_TESTS, "AGENTIC_CODEX_EXEC_RECORDING"),
    ],
)
def test_the_listed_readers_exist(
    package: Path, file: str, names: tuple[str, ...], variable: str
) -> None:
    assert _named(names).items() <= _tests_in(package / file).items()
    assert variable in (package / file).read_text()


# --- a whole run -------------------------------------------------------------


def test_all_steps_passing_is_the_only_success(host: Host) -> None:
    code, output = host.check()
    assert _states(output) == dict.fromkeys(check.STEPS, "passed"), output
    assert code == 0
    # The uncovered points are open, never counted as passed.
    for point in check.OPEN:
        assert f"- {point}\n" in output
    assert len(check.OPEN) == 4
    assert output.rstrip().endswith(f"{len(check.STEPS)} passed, 0 failed, 0 not run, 4 open")


def test_every_step_has_a_case() -> None:
    assert GOOD.keys() == check.STEPS.keys()


@pytest.mark.parametrize("name", GOOD)
def test_a_failing_step_fails_the_run_and_the_others_still_run(host: Host, name: str) -> None:
    text, (_, out, err, cases) = GOOD[name]
    # The evidence is all there; the exit code alone must fail the step.
    code, output = host.check((text, (1, out, err, cases)))
    states = _states(output)
    assert code == 1
    assert states.pop(name) == "failed", output
    # A reader has nothing to read when its recording failed.
    if name.startswith("record "):
        reader = {"record a rollout": "read the new rollout"}.get(name, "read the new exec events")
        assert states.pop(reader) == "not run"
    assert states == dict.fromkeys(states, "passed")
    assert len(states) >= len(check.STEPS) - 2


@pytest.mark.parametrize("state", [check.FAILED, check.NOT_RUN])
def test_one_step_that_did_not_pass_fails_the_run(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, state: str
) -> None:
    monkeypatch.setattr(check, "preflight", lambda target: (target, []))
    good, bad = (lambda _: check.Result(check.PASSED)), (lambda _: check.Result(state))
    arguments = [*ARGS, "--recordings", str(tmp_path)]
    monkeypatch.setattr(check, "STEPS", {"a": good, "b": good})
    assert check.main(arguments) == 0
    monkeypatch.setattr(check, "STEPS", {"a": bad, "b": good})
    assert check.main(arguments) == 1


# --- each step without its evidence ------------------------------------------


def _attempt(
    host: Host, monkeypatch: pytest.MonkeyPatch, name: str, *special: tuple[str, Answer]
) -> str:
    host.rules(*special)
    monkeypatch.setenv("PATH", str(host.bin))
    target = check.Target(OMNI, CLAUDE, "2.0.0", "1.0.0", host.recordings)
    if name.startswith("read "):
        target.rollout.write_text(ROLLOUT_ROW)
        target.exec_events.write_text(EXEC_ROW)
    return check.attempt(check.STEPS[name], target).state


@pytest.mark.parametrize("name", GOOD)
def test_exit_zero_without_output_is_not_run(
    host: Host, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    assert _attempt(host, monkeypatch, name) == "passed"
    assert _attempt(host, monkeypatch, name, (GOOD[name][0], SILENT)) == "not run"


def _partial() -> list[tuple[str, str, Answer, str]]:
    """Per step, every answer that lacks one part of its evidence."""
    out = []
    for name, (text, (_, stdout, stderr, cases)) in GOOD.items():
        if cases is not None:
            for i, (test, _inner) in enumerate(cases):
                rest = [case for j, case in enumerate(cases) if j != i]
                out.append((name, text, (0, "", "", rest), "not run"))
                for inner in ("<skipped/>", "<failure/>"):
                    changed = [*rest, (test, inner)]
                    out.append((name, text, (0, "", "", changed), "not run"))
            extra = [*cases, ("tests.other::test_more", "")]
            out.append((name, text, (0, "", "", extra), "not run"))
        elif name.startswith("pinned") and stderr:
            count = int(stderr.split()[1])
            for summary in (
                f"Ran {count - 1} tests in 1.0s\n\nOK\n",
                f"Ran {count} tests in 1.0s\n",
                f"Ran {count} tests in 1.0s\n\nOK (skipped=1)\n",
                "OK\n",
            ):
                out.append((name, text, (0, "", summary, None), "not run"))
        elif name.startswith("pinned") or "git" in name:
            lines = stdout.splitlines(keepends=True)
            for i, line in enumerate(lines):
                without = "".join(lines[:i] + lines[i + 1 :])
                out.append((name, text, (0, without, "", None), "not run"))
                # A line that only contains the evidence is not the evidence.
                out.append((name, text, (0, without + "not " + line, "", None), "not run"))
    return out


@pytest.mark.parametrize(
    ("name", "text", "answer", "state"),
    [pytest.param(*case, id=f"{case[0]}-{i}") for i, case in enumerate(_partial())],
)
def test_partial_evidence_is_not_run(
    host: Host, monkeypatch: pytest.MonkeyPatch, name: str, text: str, answer: Answer, state: str
) -> None:
    assert _attempt(host, monkeypatch, name, (text, answer)) == state


@pytest.mark.parametrize("name", [n for n in GOOD if n.startswith("pinned")])
def test_a_skip_outside_unittest_is_not_run(
    host: Host, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    trace = "Traceback (most recent call last):\nunittest.case.SkipTest: Set the binary\n"
    assert _attempt(host, monkeypatch, name, (GOOD[name][0], (1, "", trace, None))) == "not run"


HELP_STEP = "codex exec help lists --no-subagents"


@pytest.mark.parametrize(
    ("name", "answer", "state"),
    [
        (HELP_STEP, (0, "Usage: codex exec [OPTIONS]\n", "", None), "failed"),
        (HELP_STEP, (0, HELP.replace("--no-", "see --no-"), "", None), "failed"),
        (HELP_STEP, (0, "      --no-subagents\n", "", None), "not run"),
        ("record a rollout", (0, ROLLOUT_ROW, "", None), "not run"),
        ("record a rollout", (0, ROLLOUT_ROW, "rc 1 stream error\n", None), "not run"),
        ("record a rollout", (0, "", "rc 0\n", None), "not run"),
        ("record a rollout", (0, ROLLOUT_ROW.replace("1.0.0", "0.9"), "rc 0\n", None), "failed"),
        ("record a rollout", (0, "{}\n", "rc 0\n", None), "failed"),
        ("record a rollout", (0, "[]\n", "rc 0\n", None), "failed"),
        ("record a rollout", (0, "cut {\n", "rc 0\n", None), "failed"),
        ("record exec events", (0, EXEC_ROW, "", None), "not run"),
        ("record exec events", (0, "", "rc 0\n", None), "not run"),
        ("record exec events", (0, EXEC_ROW.replace("1.0.0", "0.9"), "rc 0\n", None), "failed"),
    ],
)
def test_incomplete_help_and_recordings_do_not_pass(
    host: Host, monkeypatch: pytest.MonkeyPatch, name: str, answer: Answer, state: str
) -> None:
    assert _attempt(host, monkeypatch, name, (GOOD[name][0], answer)) == state
    assert list(host.recordings.iterdir()) == []


def test_an_older_recording_is_not_read_when_recording_fails(host: Host) -> None:
    assert host.check()[0] == 0
    code, output = host.check((check.ROLLOUT, (1, "", "", None)))
    assert code == 1
    assert _states(output)["read the new rollout"] == "not run"


# --- the files the recording steps rely on -----------------------------------


@pytest.mark.parametrize("code", [0, 1])
def test_the_rollout_recorder_writes_nothing_when_codex_fails(tmp_path: Path, code: int) -> None:
    codex, out = tmp_path / "codex", tmp_path / "out.jsonl"
    codex.write_text(
        '#!/bin/sh\nmkdir -p "$CODEX_HOME/sessions/a"\n'
        f'echo "{{}}" > "$CODEX_HOME/sessions/a/rollout-1.jsonl"\nexit {code}\n'
    )
    codex.chmod(0o755)
    done = subprocess.run(
        [sys.executable, str(check.ROOT / check.ROLLOUT), str(codex), str(out)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert f"rc {code} " in done.stdout, done.stderr
    assert (done.returncode == 0) == out.exists() == (code == 0)


def test_a_version_without_a_recording_does_not_relabel_the_committed_one() -> None:
    """Runs only the reader's two settings: its other imports need its package."""
    source = check.SCRIPTED_AGENT / check.EXEC_FILE
    settings = [
        node
        for node in ast.parse(source.read_text()).body
        if isinstance(node, (ast.Assign, ast.If))
        and ast.unparse(node).startswith(("CODEX_RECORDING =", "CODEX_VERSION =", "if (_NEW :="))
    ]
    code = compile(ast.Module(settings, []), str(source), "exec")

    def values(environ: dict[str, str]) -> tuple[str, str]:
        names = {
            "os": SimpleNamespace(environ=environ),
            "Path": Path,
            "RECORDING": Path("committed/x"),
        }
        exec(code, names)
        return names["CODEX_RECORDING"].name, names["CODEX_VERSION"]

    committed = ("v0.160.1_codex_exec_two-commands.jsonl", "0.160.1")
    version = {"AGENTIC_CODEX_EXEC_VERSION": "1.0.0"}
    recording = {"AGENTIC_CODEX_EXEC_RECORDING": "/new.jsonl"}
    assert values({}) == values(version) == committed
    assert values(recording | version) == ("new.jsonl", "1.0.0")
    with pytest.raises(KeyError):
        values(recording)


# --- policy, environment, images ---------------------------------------------


@pytest.mark.parametrize("joined", [True, False])
def test_the_policy_may_name_a_path_with_spaces(
    monkeypatch: pytest.MonkeyPatch, joined: bool
) -> None:
    monkeypatch.setattr(check, "SECCOMP", Path("/work/my repo/codex-sandbox.json"))
    args: list[str] = []
    for value in (f"seccomp={check.SECCOMP}", f"apparmor={check.PROFILE}"):
        args += [f"--security-opt={value}"] if joined else ["--security-opt", value]
    check.require_policy(args)
    with pytest.raises(ValueError, match="seccomp"):
        check.require_policy([a.replace("my repo", "my other repo") for a in args])


@pytest.mark.parametrize(
    "policy",
    [
        [],
        POLICY[:1],
        POLICY[1:],
        ["--security-opt=seccomp=unconfined", POLICY[1]],
        ["--security-opt=seccomp=/other/codex-sandbox.json", POLICY[1]],
        [POLICY[0], "--security-opt=apparmor=unconfined"],
        [POLICY[0], "--security-opt=apparmor=agentic-codex-sandbox-old"],
        [*POLICY, "--security-opt=seccomp=unconfined"],
        [*POLICY, "--security-opt", "apparmor=unconfined"],
        [*POLICY, "--security-opt", "apparmor:unconfined"],
        [*POLICY, "--privileged"],
    ],
    ids=str,
)
def test_the_git_file_probe_needs_exactly_our_two_profiles(
    host: Host, monkeypatch: pytest.MonkeyPatch, policy: list[str]
) -> None:
    rule = ("to_docker_run_args", (0, json.dumps(policy), "", None))
    assert _attempt(host, monkeypatch, "sandbox with a .git file", rule) == "failed"
    assert not [line for name, line, _ in host.commands() if name == "docker"]


def test_every_step_container_gets_both_profiles_no_network_and_the_image_id(host: Host) -> None:
    host.check()
    commands = [(name, line) for name, line, _ in host.commands()]
    steps = [line for name, line in commands if name == "docker" and "--entrypoint bash" in line]
    assert len(steps) == len(check.PINNED_SUITES) + 4  # .git file, help, two recordings
    for line in steps:
        # The log is one line per command, and the path of the checkout may hold spaces.
        words = line.split(" --entrypoint ")[0].replace(str(check.SECCOMP), "SECCOMP").split()
        check.require_policy([w.replace("SECCOMP", str(check.SECCOMP)) for w in words])
        assert "--network none" in line
        assert f"--entrypoint bash {OMNI} -c" in line
    # After the lookup nothing uses a reference that could move.
    after = [line for _, line in commands if "image inspect" not in line]
    assert not [line for line in after if "omni:new" in line or "claude:new" in line]


def test_steps_get_a_clean_environment_and_image_ids(host: Host) -> None:
    hostile = {
        "PYTEST_ADDOPTS": "--deselect=x",
        "PYTEST_PLUGINS": "x",
        "PYTHONPATH": "/x",
        "AGENTIC_CODEX_EXEC_VERSION": "0",
        "DOCKER_HOST": "unix:///x",
    }
    assert host.check(env=hostile)[0] == 0
    own = {"AGENTIC_OMNI_AGENT_IMAGE": OMNI, "AGENTIC_CANDIDATE_IMAGE": CLAUDE}
    seen = set()
    for _, line, env in host.commands():
        env.pop("__CF_USER_TEXT_ENCODING", None)  # macOS adds it to every process
        env.pop("LC_CTYPE", None)  # Python's own locale coercion
        extra = env.keys() - set(check.INHERITED)
        assert extra == set() or "--junitxml=" in line, extra
        assert all(name.startswith("AGENTIC_") for name in extra), extra
        assert env["DOCKER_HOST"] == "unix:///x"
        for name in own.keys() & env.keys():
            assert env[name] == own[name]
            seen.add(name)
        assert env.get("AGENTIC_CODEX_EXEC_VERSION") in (None, "1.0.0")
    assert seen == own.keys()


IDS = "image inspect --format {{.Id}} "


@pytest.mark.parametrize(
    "special",
    [
        ("docker info", (1, "", "", None)),
        ("docker info", (0, '["name=seccomp,profile=builtin"]', "", None)),
        (IDS + "omni:new", (1, "", "", None)),
        (IDS + "claude:new", (1, "", "", None)),
        (IDS + "claude:new", SILENT),
        (IDS + "claude:new", (0, "claude:new\n", "", None)),
        (IDS + "claude:new", (0, OMNI + "\n", "", None)),
        (f"--entrypoint claude {OMNI}", (0, "1.9.9 (Claude Code)\n", "", None)),
        (f"--entrypoint codex {OMNI}", (0, "codex-cli 0.9.9\n", "", None)),
        (f"--entrypoint claude {CLAUDE}", SILENT),
        (f"--entrypoint codex {CLAUDE}", (1, "codex-cli 1.0.0\n", "", None)),
        ("attr/current", (125, "", "", None)),
        ("attr/current", SILENT),
        ("attr/current", (0, "agentic-codex-sandbox (complain)\n", "", None)),
        ("attr/current", (0, "docker-default (enforce)\n", "", None)),
    ],
    ids=str,
)
def test_a_missing_requirement_ends_as_not_checked(host: Host, special: tuple[str, Answer]) -> None:
    code, output = host.check(special)
    assert code == 2
    assert "not checked" in output
    assert _states(output) == {}
    assert "sudo apparmor_parser -r " in output
    assert not [line for _, line, _ in host.commands() if "pytest" in line or "bash" in line]


@pytest.mark.parametrize("tool", ["docker", "uv"])
def test_a_missing_tool_ends_as_not_checked(host: Host, tool: str) -> None:
    (host.bin / tool).unlink()
    code, output = host.check()
    assert code == 2
    assert f"`{tool}` is not on PATH" in output


# --- the .git file probe, run for real ---------------------------------------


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


def _sandbox(mode: str, path: str) -> str:
    """A stand-in sandbox that changes the mode of one directory while it runs.

    `codex sandbox -c <mode> -- sh -c <script>`: drop four words, run the rest.
    """
    return f'shift 4; chmod {mode} {path}; "$@"; code=$?; chmod u+rwx {path}; exit "$code"'


UNPROTECTED = 'shift 4; exec "$@"'
PROTECTED = _sandbox("a-w", "meta/deep/git")
needs_modes = pytest.mark.skipif(os.geteuid() == 0, reason="root ignores directory modes")


@needs_modes
def test_the_git_file_probe_accepts_a_sandbox_that_protects_the_target(tmp_path: Path) -> None:
    done = _probe(tmp_path, PROTECTED)
    assert done.returncode == 0, done.stderr
    assert tuple(done.stdout.splitlines()) == check.GIT_FILE_LINES


@pytest.mark.parametrize(
    ("codex", "git"),
    [
        pytest.param(UNPROTECTED, None, id="unprotected"),
        pytest.param("exit 1", None, id="no-sandbox"),
        pytest.param("exit 0", None, id="ran-nothing"),
        pytest.param(_sandbox("a-w", "meta/deep"), None, id="parent-too", marks=needs_modes),
        pytest.param(_sandbox("a-rwx", "meta/deep/git"), None, id="hidden", marks=needs_modes),
        pytest.param(PROTECTED, "exit 1", id="init-fails"),
        pytest.param(PROTECTED, "exit 0", id="init-does-nothing"),
        pytest.param(PROTECTED, "mkdir -p .git meta/deep/git", id="git-dir"),
    ],
)
def test_the_git_file_probe_refuses(tmp_path: Path, codex: str, git: str | None) -> None:
    done = _probe(tmp_path, codex, git)
    assert check.shown(done, check.GIT_FILE_LINES).state != check.PASSED
