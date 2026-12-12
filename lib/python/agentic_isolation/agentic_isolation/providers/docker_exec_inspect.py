"""The daemon's own word on how a `docker exec` ended (syntropic137#2430).

`docker exec` exits with the code from `GET /exec/{id}/json` once its stream
ends, and that endpoint answers `ExitCode: 0` while the exec is still
`Running`. So a stream cut short (a proxy's idle timeout, a dropped
connection) makes the client exit 0 while the workload runs on, and a status
read from the client would be `succeeded`. `DockerOperations` therefore asks
the daemon itself before it settles. The docker CLI has no exec-inspect
command, so the request is sent through `docker system dial-stdio`, which
reaches the daemon exactly as the CLI does (DOCKER_HOST, contexts, TLS, ssh).

Pure helpers only; the IO lives in `DockerOperations`.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

# Exec ids are 64 lowercase hex digits; anything else never reaches a request
# line, so a reply the daemon did not send cannot steer the next request.
_EXEC_ID = re.compile(r"[0-9a-f]{64}")


class ExecInspectError(ValueError):
    """The daemon's answer could not be read as an exec's state."""


@dataclass(frozen=True)
class ExecState:
    """`Running` and `ExitCode` of one exec, as the daemon reports them."""

    running: bool
    exit_code: int | None


def valid_exec_id(exec_id: str) -> bool:
    return _EXEC_ID.fullmatch(exec_id) is not None


def exec_request(exec_id: str) -> bytes:
    """The raw HTTP request for `GET /exec/{id}/json`; unversioned, as the CLI falls back to."""
    if not valid_exec_id(exec_id):
        raise ExecInspectError(f"not an exec id: {exec_id!r}")
    return (
        f"GET /exec/{exec_id}/json HTTP/1.1\r\nHost: docker\r\nConnection: close\r\n\r\n"
    ).encode()


def parse_exec_ids(out: str) -> list[str]:
    """`docker container inspect -f '{{json .ExecIDs}}'` output: `null` or a list of ids."""
    try:
        value = json.loads(out)
    except json.JSONDecodeError as e:
        raise ExecInspectError(f"exec ids are not JSON: {out.strip()[:200]!r}") from e
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ExecInspectError(f"exec ids are not a list of strings: {out.strip()[:200]!r}")
    return [v for v in value if valid_exec_id(v)]


def _dechunk(body: bytes) -> bytes:
    out = bytearray()
    while True:
        size_line, sep, rest = body.partition(b"\r\n")
        if not sep:
            raise ExecInspectError("chunked body ended before its last chunk")
        try:
            size = int(size_line.split(b";", 1)[0].strip(), 16)
        except ValueError as e:
            raise ExecInspectError(f"bad chunk size {size_line[:20]!r}") from e
        if size == 0:
            if not (rest.startswith(b"\r\n") or b"\r\n\r\n" in rest):
                raise ExecInspectError("chunked body missing terminating trailer")
            return bytes(out)
        if len(rest) < size + 2 or rest[size : size + 2] != b"\r\n":
            raise ExecInspectError("chunked body is truncated")
        out.extend(rest[:size])
        body = rest[size + 2 :]


def parse_http_response(raw: bytes) -> tuple[int, bytes]:
    """(status, body) of one HTTP/1.x response: Content-Length, chunked or close-delimited."""
    head, sep, body = raw.partition(b"\r\n\r\n")
    if not sep:
        raise ExecInspectError(f"no complete HTTP response: {raw[:200]!r}")
    lines = head.decode("latin-1").split("\r\n")
    parts = lines[0].split(" ", 2)
    if (
        len(parts) < 2
        or not parts[0].startswith("HTTP/1.")
        or not parts[1].isascii()
        or not parts[1].isdigit()
    ):
        raise ExecInspectError(f"not an HTTP status line: {lines[0][:200]!r}")
    headers: dict[str, str] = {}
    for line in lines[1:]:
        name, colon, value = line.partition(":")
        if colon:
            headers[name.strip().lower()] = value.strip()
    if "chunked" in headers.get("transfer-encoding", "").lower():
        body = _dechunk(body)
    elif (length := headers.get("content-length")) is not None:
        if not length.isascii() or not length.isdigit() or len(body) < int(length):
            raise ExecInspectError(f"body shorter than Content-Length {length}")
        body = body[: int(length)]
    return int(parts[1]), body


def _inspect_body(body: bytes) -> dict[str, object]:
    try:
        value = json.loads(body)
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise ExecInspectError(f"exec inspect is not JSON: {body[:200]!r}") from e
    if not isinstance(value, dict):
        raise ExecInspectError("exec inspect is not a JSON object")
    return value


def parse_exec_state(body: bytes) -> ExecState:
    """`Running` and `ExitCode` from an exec inspect body; anything malformed raises."""
    value = _inspect_body(body)
    running = value.get("Running")
    code = value.get("ExitCode")
    if not isinstance(running, bool):
        raise ExecInspectError(f"exec inspect has no boolean Running: {running!r}")
    if code is not None and (isinstance(code, bool) or not isinstance(code, int)):
        raise ExecInspectError(f"exec inspect has a non-integer ExitCode: {code!r}")
    return ExecState(running=running, exit_code=code)


def exec_carries(body: bytes, tag: str) -> bool:
    """Whether the exec's process arguments include `tag` as a whole argument."""
    config = _inspect_body(body).get("ProcessConfig")
    if not isinstance(config, dict):
        return False
    arguments = config.get("arguments")
    return isinstance(arguments, list) and tag in arguments
