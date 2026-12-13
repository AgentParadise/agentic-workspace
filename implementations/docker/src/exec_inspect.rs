//! The daemon's own word on how a `docker exec` ended (syntropic137#2430).
//!
//! `docker exec` exits with the code from `GET /exec/{id}/json` once its
//! stream ends, and that endpoint answers `ExitCode: 0` while the exec is
//! still `Running`. A stream cut short (a proxy's idle timeout) therefore
//! makes the client exit 0 while the workload runs on. Settlement asks the
//! daemon instead, through `docker system dial-stdio`, which reaches it as
//! the CLI does. Pure helpers, the same rules as the Python provider's
//! `docker_exec_inspect`; the IO lives in `operations`.

use serde_json::Value;

/// `Running` and `ExitCode` of one exec, as the daemon reports them.
#[derive(Debug, PartialEq, Eq)]
pub(crate) struct ExecState {
    pub running: bool,
    pub exit_code: Option<i64>,
}

/// Exec ids are 64 lowercase hex digits; nothing else reaches a request line.
pub(crate) fn valid_exec_id(id: &str) -> bool {
    id.len() == 64 && id.bytes().all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f'))
}

pub(crate) fn exec_request(id: &str) -> Result<String, String> {
    if !valid_exec_id(id) {
        return Err(format!("not an exec id: {id:?}"));
    }
    Ok(format!(
        "GET /exec/{id}/json HTTP/1.1\r\nHost: docker\r\nConnection: close\r\n\r\n"
    ))
}

/// `docker container inspect -f '{{json .ExecIDs}}'`: `null` or a list of ids.
pub(crate) fn parse_exec_ids(out: &str) -> Result<Vec<String>, String> {
    match serde_json::from_str::<Value>(out.trim()) {
        Ok(Value::Null) => Ok(Vec::new()),
        Ok(Value::Array(ids)) if ids.iter().all(Value::is_string) => Ok(ids
            .iter()
            .filter_map(Value::as_str)
            .filter(|id| valid_exec_id(id))
            .map(str::to_owned)
            .collect()),
        _ => Err(format!(
            "exec ids are not a list of strings: {:?}",
            out.trim()
        )),
    }
}

fn dechunk(mut body: &[u8]) -> Result<Vec<u8>, String> {
    let mut out = Vec::new();
    loop {
        let end = find(body, b"\r\n").ok_or("chunked body ended before its last chunk")?;
        let size = String::from_utf8_lossy(&body[..end]);
        let size = size.split(';').next().unwrap_or("").trim();
        let size =
            usize::from_str_radix(size, 16).map_err(|_| format!("bad chunk size {size:?}"))?;
        let rest = &body[end + 2..];
        if size == 0 {
            if rest.starts_with(b"\r\n") || find(rest, b"\r\n\r\n").is_some() {
                return Ok(out);
            }
            return Err("chunked body missing trailer terminator".into());
        }
        let end_chunk = size
            .checked_add(2)
            .ok_or_else(|| format!("chunk size overflow: {size}"))?;
        if rest.len() < end_chunk || &rest[size..end_chunk] != b"\r\n" {
            return Err("chunked body is truncated".into());
        }
        out.extend_from_slice(&rest[..size]);
        body = &rest[end_chunk..];
    }
}

fn find(haystack: &[u8], needle: &[u8]) -> Option<usize> {
    haystack.windows(needle.len()).position(|w| w == needle)
}

/// (status, body) of one HTTP/1.x response: Content-Length, chunked or close-delimited.
pub(crate) fn parse_http_response(raw: &[u8]) -> Result<(u16, Vec<u8>), String> {
    let split = find(raw, b"\r\n\r\n").ok_or("no complete HTTP response")?;
    let head = String::from_utf8_lossy(&raw[..split]);
    let body = &raw[split + 4..];
    let mut lines = head.split("\r\n");
    let status_line = lines.next().unwrap_or("");
    let mut parts = status_line.splitn(3, ' ');
    let status = match (parts.next(), parts.next()) {
        (Some(v), Some(code)) if v.starts_with("HTTP/1.") => code.parse::<u16>().ok(),
        _ => None,
    }
    .ok_or_else(|| format!("not an HTTP status line: {status_line:?}"))?;
    let header = |name: &str| {
        head.split("\r\n").skip(1).find_map(|line| {
            let (key, value) = line.split_once(':')?;
            key.trim()
                .eq_ignore_ascii_case(name)
                .then(|| value.trim().to_owned())
        })
    };
    let body = if header("transfer-encoding")
        .is_some_and(|v| v.to_ascii_lowercase().contains("chunked"))
    {
        dechunk(body)?
    } else if let Some(length) = header("content-length") {
        match length.parse::<usize>() {
            Ok(n) if body.len() >= n => body[..n].to_vec(),
            _ => return Err(format!("body shorter than Content-Length {length}")),
        }
    } else {
        body.to_vec()
    };
    Ok((status, body))
}

fn object(body: &[u8]) -> Result<serde_json::Map<String, Value>, String> {
    match serde_json::from_slice::<Value>(body) {
        Ok(Value::Object(map)) => Ok(map),
        _ => Err("exec inspect is not a JSON object".into()),
    }
}

/// `Running` and `ExitCode` from an exec inspect body; anything malformed is an error.
pub(crate) fn parse_exec_state(body: &[u8]) -> Result<ExecState, String> {
    let map = object(body)?;
    let running = map
        .get("Running")
        .and_then(Value::as_bool)
        .ok_or("exec inspect has no boolean Running")?;
    let exit_code = match map.get("ExitCode") {
        None | Some(Value::Null) => None,
        Some(code) => Some(
            code.as_i64()
                .ok_or("exec inspect has a non-integer ExitCode")?,
        ),
    };
    Ok(ExecState { running, exit_code })
}

/// Whether the exec's process arguments include `tag` as a whole argument.
pub(crate) fn exec_carries(body: &[u8], tag: &str) -> bool {
    object(body).is_ok_and(|map| {
        map.get("ProcessConfig")
            .and_then(|c| c.get("arguments"))
            .and_then(Value::as_array)
            .is_some_and(|args| args.iter().any(|a| a.as_str() == Some(tag)))
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn reply(body: &str, headers: &str) -> Vec<u8> {
        format!("HTTP/1.1 200 OK\r\n{headers}\r\n{body}").into_bytes()
    }

    #[test]
    fn requests_only_a_hex_exec_id() {
        let id = "a".repeat(64);
        assert!(
            exec_request(&id)
                .unwrap()
                .starts_with(&format!("GET /exec/{id}/json HTTP/1.1\r\n"))
        );
        for bad in [
            "",
            &"A".repeat(64),
            &"a".repeat(63),
            &"g".repeat(64),
            &format!("{}\r\n", "a".repeat(62)),
        ] {
            assert!(exec_request(bad).is_err(), "{bad:?}");
        }
    }

    #[test]
    fn exec_ids_are_null_or_strings() {
        let id = "b".repeat(64);
        assert_eq!(parse_exec_ids("null\n").unwrap(), Vec::<String>::new());
        assert_eq!(
            parse_exec_ids(&format!("[\"{id}\",\"nope\"]")).unwrap(),
            vec![id]
        );
        for bad in ["running", "", "{}", "[1]"] {
            assert!(parse_exec_ids(bad).is_err(), "{bad:?}");
        }
    }

    #[test]
    fn bodies_are_framed_by_length_chunks_or_close() {
        assert_eq!(
            parse_http_response(&reply("{}xx", "Content-Length: 2\r\n")).unwrap(),
            (200, b"{}".to_vec())
        );
        assert!(parse_http_response(&reply("{}", "Content-Length: 9\r\n")).is_err());
        let chunked = "Transfer-Encoding: chunked\r\n";
        assert_eq!(
            parse_http_response(&reply("3\r\nabc\r\n2;x=1\r\nde\r\n0\r\n\r\n", chunked))
                .unwrap()
                .1,
            b"abcde"
        );
        assert_eq!(
            parse_http_response(&reply("2\r\nok\r\n0\r\nX-Trailer: 1\r\n\r\n", chunked))
                .unwrap()
                .1,
            b"ok"
        );
        // UTF-8 multi-byte sequence ("é" = 0xC3 0xA9) split across two chunks.
        let mut split_utf8 = format!("HTTP/1.1 200 OK\r\n{chunked}\r\n1\r\n").into_bytes();
        split_utf8.push(0xc3);
        split_utf8.extend_from_slice(b"\r\n1\r\n");
        split_utf8.push(0xa9);
        split_utf8.extend_from_slice(b"\r\n0\r\n\r\n");
        assert_eq!(parse_http_response(&split_utf8).unwrap().1, "é".as_bytes());
        let max_hex = format!("{:x}\r\n", usize::MAX);
        for bad in [
            "3\r\nab",
            "zz\r\nabc\r\n",
            "3\r\nabcd\r\n0\r\n\r\n",
            "0\r\n",
            "0\r\nX-Trailer: 1\r\n",
            max_hex.as_str(),
            "",
        ] {
            assert!(
                parse_http_response(&reply(bad, chunked)).is_err(),
                "{bad:?}"
            );
        }
        assert_eq!(parse_http_response(&reply("{}", "")).unwrap().1, b"{}");
        assert_eq!(
            parse_http_response(b"HTTP/1.1 404 Not Found\r\n\r\n")
                .unwrap()
                .0,
            404
        );
        for bad in [
            &b""[..],
            b"not http",
            b"HTTP/1.1 200 OK\r\n",
            b"SSH-2.0\r\n\r\n",
            b"HTTP/1.1 OK\r\n\r\n",
        ] {
            assert!(parse_http_response(bad).is_err());
        }
    }

    #[test]
    fn exec_state_is_read_strictly() {
        let state = |s: &str| parse_exec_state(s.as_bytes());
        assert_eq!(
            state(r#"{"Running":false,"ExitCode":7}"#).unwrap(),
            ExecState {
                running: false,
                exit_code: Some(7)
            }
        );
        assert_eq!(
            state(r#"{"Running":true,"ExitCode":0}"#).unwrap(),
            ExecState {
                running: true,
                exit_code: Some(0)
            }
        );
        assert_eq!(
            state(r#"{"Running":false,"ExitCode":null}"#)
                .unwrap()
                .exit_code,
            None
        );
        for bad in [
            "x",
            "[]",
            r#"{"ExitCode":0}"#,
            r#"{"Running":"false"}"#,
            r#"{"Running":0}"#,
            r#"{"Running":false,"ExitCode":"0"}"#,
            r#"{"Running":false,"ExitCode":false}"#,
            r#"{"Running":false,"ExitCode":1.5}"#,
        ] {
            assert!(state(bad).is_err(), "{bad}");
        }
    }

    #[test]
    fn only_a_whole_tag_argument_matches() {
        let body = br#"{"ProcessConfig":{"arguments":["-c","x","aw-operation-ab"]}}"#;
        assert!(exec_carries(body, "aw-operation-ab"));
        assert!(!exec_carries(body, "aw-operation-a"));
        assert!(!exec_carries(
            br#"{"ProcessConfig":null}"#,
            "aw-operation-ab"
        ));
        assert!(!exec_carries(
            br#"{"ProcessConfig":{"arguments":"aw-operation-ab"}}"#,
            "aw-operation-ab"
        ));
    }
}
