# Mutations for syntropic137#2430 (exec inspect before `succeeded`)

Each patch re-introduces one way the fix could be wrong. Delete this directory
before merge (`mutations-not-merged`). Named tests (repo-relative):

- `lib/python/agentic_isolation/tests/test_docker_operations.py` (the `test_2430_*` tests)
- `lib/python/agentic_isolation/tests/test_docker_exec_inspect.py`

| Patch | Bug | Killed by |
|---|---|---|
| 01-client-exit-code-trusted | settle from the client's exit code again (the incident) | `test_2430_a_cut_stream_with_the_exec_still_running_fails_closed`, `..._the_daemon_exit_code_overrides_the_client` |
| 02-cut-stream-reports-client-code | a still-running exec settles with the client's 0 | `test_2430_a_cut_stream_with_the_exec_still_running_fails_closed` |
| 03-unverifiable-zero-trusted | inspect unavailable falls back to client 0 | `test_2430_an_exit_the_daemon_cannot_vouch_for_never_succeeds` |
| 04-first-exec-id-trusted | trust any exec in ExecIDs, not ours by tag | `test_2430_only_the_exec_carrying_this_operations_tag_is_trusted` |
| 05-running-ignored | `Running: true` read as ended | `test_2430_a_cut_stream_with_the_exec_still_running_fails_closed` |
| 06-cut-exec-not-terminated | the orphaned workload is left running | `test_2430_a_cut_stream_with_the_exec_still_running_fails_closed` |
| 07-wrapper-does-not-hold | wrapper exits before the exec is identified | `test_2430_the_wrapper_exits_only_once_its_stdin_closes` |
| 08-no-settle-window | a daemon slow to record the exit fails a good run | `test_2430_a_daemon_slow_to_record_the_exit_is_waited_for` |
| 09-null-exit-code-as-zero | `ExitCode: null` read as 0 | `test_2430_an_exit_the_daemon_cannot_vouch_for_never_succeeds[INSPECT-nullcode-...]` |
| 10-running-not-bool-accepted | non-boolean `Running` accepted | `test_a_malformed_exec_state_raises` |
| 11-chunked-not-decoded | chunked reply not reassembled | `test_chunked_body_is_reassembled`, `test_2430_a_chunked_inspect_reply_is_read` |
| 12-content-length-ignored | bytes past Content-Length parsed | `test_content_length_body_is_cut_to_its_length` |
| 13-exec-id-unvalidated | an unvalidated id reaches the request line | `test_exec_request_refuses_anything_but_a_hex_id` |

Local run (Linux container, 2026-12-11): see the commit message that adds
this directory. The GitHub `mutation-evidence.yml` run needs a PR number;
dispatch it once a PR exists.
