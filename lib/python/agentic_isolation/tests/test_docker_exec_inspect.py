"""Parsing the daemon's exec inspect reply (syntropic137#2430).

Settlement trusts these answers over the exec client's exit code, so every
malformed shape must raise rather than read as `Running: false, ExitCode: 0`.
"""

from __future__ import annotations

import json

import pytest

from agentic_isolation.providers.docker_exec_inspect import (
    ExecInspectError,
    ExecState,
    exec_carries,
    exec_request,
    parse_exec_ids,
    parse_exec_state,
    parse_http_response,
    valid_exec_id,
)

ID = "a" * 64


def _reply(body: bytes, *, status: str = "200 OK", headers: str | None = None) -> bytes:
    head = headers if headers is not None else f"Content-Length: {len(body)}\r\n"
    return f"HTTP/1.1 {status}\r\nContent-Type: application/json\r\n{head}\r\n".encode() + body


def test_exec_request_is_one_get_for_a_valid_id() -> None:
    assert exec_request(ID) == (
        f"GET /exec/{ID}/json HTTP/1.1\r\nHost: docker\r\nConnection: close\r\n\r\n".encode()
    )


@pytest.mark.parametrize(
    "bad",
    ["", "A" * 64, "a" * 63, "a" * 65, "g" * 64, f"{'a' * 60}/../", f"{'a' * 62}\r\n"],
)
def test_exec_request_refuses_anything_but_a_hex_id(bad: str) -> None:
    assert not valid_exec_id(bad)
    with pytest.raises(ExecInspectError):
        exec_request(bad)


def test_exec_ids_null_is_none_and_invalid_ids_are_dropped() -> None:
    assert parse_exec_ids("null\n") == []
    assert parse_exec_ids(json.dumps([ID, "nope", "b" * 64])) == [ID, "b" * 64]


@pytest.mark.parametrize("out", ["running\n", "", '{"a": 1}', "[1, 2]"])
def test_exec_ids_that_are_not_a_list_of_strings_raise(out: str) -> None:
    with pytest.raises(ExecInspectError):
        parse_exec_ids(out)


def test_content_length_body_is_cut_to_its_length() -> None:
    assert parse_http_response(_reply(b'{"x":1}') + b"trailing") == (200, b'{"x":1}')


def test_a_body_shorter_than_its_content_length_raises() -> None:
    with pytest.raises(ExecInspectError, match="Content-Length"):
        parse_http_response(_reply(b"{}", headers="Content-Length: 10\r\n"))


def test_chunked_body_is_reassembled() -> None:
    raw = _reply(
        b'3\r\n{"x\r\n4;ext=1\r\n":1}\r\n0\r\n\r\n', headers="Transfer-Encoding: chunked\r\n"
    )
    assert parse_http_response(raw) == (200, b'{"x":1}')


@pytest.mark.parametrize(
    "body",
    [b'3\r\n{"x', b"zz\r\nabc\r\n0\r\n\r\n", b"3\r\nabcd\r\n0\r\n\r\n", b""],
)
def test_a_truncated_or_malformed_chunked_body_raises(body: bytes) -> None:
    with pytest.raises(ExecInspectError):
        parse_http_response(_reply(body, headers="Transfer-Encoding: chunked\r\n"))


def test_close_delimited_body_is_read_to_the_end() -> None:
    assert parse_http_response(_reply(b'{"x":1}', headers="")) == (200, b'{"x":1}')


def test_status_code_is_returned() -> None:
    assert parse_http_response(_reply(b"{}", status="404 Not Found"))[0] == 404


@pytest.mark.parametrize(
    "raw", [b"", b"not http", b"HTTP/1.1 200 OK\r\n", b"SSH-2.0\r\n\r\n", b"HTTP/1.1 OK\r\n\r\n"]
)
def test_a_reply_that_is_not_http_raises(raw: bytes) -> None:
    with pytest.raises(ExecInspectError):
        parse_http_response(raw)


@pytest.mark.parametrize(
    ("body", "state"),
    [
        ({"Running": False, "ExitCode": 0}, ExecState(running=False, exit_code=0)),
        ({"Running": False, "ExitCode": 7}, ExecState(running=False, exit_code=7)),
        ({"Running": True, "ExitCode": 0}, ExecState(running=True, exit_code=0)),
        ({"Running": False, "ExitCode": None}, ExecState(running=False, exit_code=None)),
    ],
)
def test_exec_state_reads_running_and_exit_code(body: dict[str, object], state: ExecState) -> None:
    assert parse_exec_state(json.dumps(body).encode()) == state


@pytest.mark.parametrize(
    "body",
    [
        b"not json",
        b"\xff\xfe",
        b"[]",
        b'{"ExitCode": 0}',
        b'{"Running": "false", "ExitCode": 0}',
        b'{"Running": 0, "ExitCode": 0}',
        b'{"Running": false, "ExitCode": "0"}',
        b'{"Running": false, "ExitCode": false}',
        b'{"Running": false, "ExitCode": 1.5}',
    ],
)
def test_a_malformed_exec_state_raises(body: bytes) -> None:
    with pytest.raises(ExecInspectError):
        parse_exec_state(body)


def test_exec_carries_matches_a_whole_argument_only() -> None:
    body = json.dumps(
        {"ProcessConfig": {"entrypoint": "sh", "arguments": ["-c", "x", "aw-operation-ab"]}}
    ).encode()
    assert exec_carries(body, "aw-operation-ab")
    assert not exec_carries(body, "aw-operation-a")
    assert not exec_carries(body, "sh")
    assert not exec_carries(b'{"ProcessConfig": null}', "aw-operation-ab")
    assert not exec_carries(
        b'{"ProcessConfig": {"arguments": "aw-operation-ab"}}', "aw-operation-ab"
    )


@pytest.mark.parametrize(
    "raw",
    [
        b"HTTP/1.1 20\xb2 OK\r\n\r\n{}",
        b"HTTP/1.1 200 OK\r\nContent-Length: \xb2\r\n\r\n{}",
        b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n",
    ],
)
def test_non_ascii_http_numbers_and_unterminated_chunks_raise_inspect_error(raw: bytes) -> None:
    with pytest.raises(ExecInspectError):
        parse_http_response(raw)
