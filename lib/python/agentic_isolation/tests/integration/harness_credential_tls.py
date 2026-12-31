"""A throwaway certificate for the fake HTTPS upstream (ADR-042).

Made by the host's `openssl` for each run, so no private key is committed and the
test needs no new dependency.
"""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

# Not a CA: a TLS client may refuse a CA certificate as a server's own.
_CONFIG = """\
[req]
distinguished_name = name
x509_extensions = server
prompt = no
[name]
CN = credential-probe
[server]
basicConstraints = critical, CA:FALSE
subjectAltName = IP:127.0.0.1
"""


def self_signed(scratch: Path) -> dict[str, str]:
    """PEM `cert` and `key` for 127.0.0.1. Nothing stays in `scratch`."""
    with tempfile.TemporaryDirectory(dir=scratch) as made:
        work = Path(made)
        (work / "req.cnf").write_text(_CONFIG)
        argv = ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2"]
        argv += ["-config", "req.cnf", "-keyout", "key.pem", "-out", "cert.pem"]
        subprocess.run(argv, cwd=work, check=True, capture_output=True)
        return {
            "cert": (work / "cert.pem").read_text(),
            "key": (work / "key.pem").read_text(),
        }
