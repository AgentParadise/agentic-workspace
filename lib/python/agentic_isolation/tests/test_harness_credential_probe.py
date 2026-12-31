"""The credential probe over HTTPS, with a stand-in for the CLI (ADR-042).

No Docker and no real CLI: the stand-in is a Python script that trusts the
certificate the probe hands it, as Codex does with CODEX_CA_CERTIFICATE. This
shows that the probe can see a catalogue request, not that a CLI sends none.
"""

from __future__ import annotations

import json
import shutil
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from tests.integration.harness_credential_tls import self_signed

PROBE = Path(__file__).with_name("integration") / "harness_credential_probe.py"
STAND_IN = """\
import os, ssl, sys, urllib.error, urllib.request
trust = ssl.create_default_context(cafile=os.environ["CODEX_CA_CERTIFICATE"])
opener = urllib.request.build_opener(
    urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=trust)
)
for method, path in (pair.split(" ") for pair in sys.argv[2:]):
    body = b"{}" if method == "POST" else None
    try:
        opener.open(urllib.request.Request(sys.argv[1] + path, body, method=method)).read()
    except urllib.error.HTTPError as e:
        assert e.code == 404, e
"""


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@pytest.mark.skipif(shutil.which("openssl") is None, reason="needs openssl")
def test_the_probe_records_every_request_of_an_https_upstream(tmp_path: Path) -> None:
    port = _free_port()
    calls = ["GET /openai/v1/models", "POST /openai/v1/responses"]
    spec = {
        "argv": [sys.executable, "-c", STAND_IN, f"https://127.0.0.1:{port}", *calls],
        "env": {},
        "files": [],
        "workspace_env": {"CODEX_CA_CERTIFICATE": "{CA}"},
        "port": port,
        "tls": self_signed(tmp_path),
    }
    run = subprocess.run(
        [sys.executable, str(PROBE)],
        input=json.dumps(spec),
        env={"TMPDIR": str(tmp_path), "PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert run.returncode == 0, run.stderr
    report = json.loads(run.stdout)
    assert report["returncode"] == 0, report["stderr"]
    assert [f"{r['method']} {r['path']}" for r in report["requests"]] == calls
    # The upstream's private key does not stay where the CLI runs.
    written = [p.read_text() for p in tmp_path.rglob("*") if p.is_file()]
    assert written and not [text for text in written if "PRIVATE KEY" in text]
