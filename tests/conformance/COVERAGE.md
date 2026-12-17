# Workspace Conformance Coverage

MUST ids are the `W-*` clause ids from the provider operation contract plan
(syntropic137 `docs/plans/20261013_provider-operation-contract.md`, section 3.2),
which number the MUST clauses of the EXP-V1-0006 spec.

Local and Docker are the Rust implementations. Python Docker is
`agentic_isolation.providers.docker.WorkspaceDockerProvider` and Python Local is
`agentic_isolation.providers.local.WorkspaceLocalProvider`; PENDING there means
no Python test claims the row yet.

| EXP-V1-0006 area | MUST ids | Level | Local | Docker | Python Docker | Python Local | Python E2B |
|---|---|---|---:|---:|---:|---:|---:|
| Strict manifest round trip | W-2-a | MUST | PASS | PASS | N/A | PENDING | PENDING |
| Explicit security profile | W-3.2-d | MUST | PASS | PASS | PENDING | PENDING | PENDING |
| Production rejects Local | W-3.2-e, W-6.2-a..d | MUST | PASS | N/A | N/A | PARTIAL | N/A |
| Provision and working directory | W-3.2-a, W-5-b1 | MUST | PASS | PASS | PENDING | PENDING | PARTIAL |
| File hydration and traversal rejection | W-3.2-b, W-3.3-c, W-3.3-d, W-5-b2 | MUST | PARTIAL | PARTIAL | PENDING | PENDING | PENDING |
| Process execution and timeout | W-3.8-b, W-5-b3 | MUST | PASS | PASS | PARTIAL | PENDING | PARTIAL |
| Artifact boundary and collection | W-3.8-a, W-5-b7 | MUST | PASS | PASS | PENDING | PENDING | PARTIAL |
| Idempotent teardown | W-4-b, W-5-b8 | MUST | PASS | PASS | PASS | PENDING | PARTIAL |
| Repository hydration | W-3.3-a, W-3.3-b | MUST | PENDING | PENDING | PENDING | PENDING | PENDING |
| Skill digest verification | W-3.5-a, W-3.5-b, W-3.5-c | MUST | PENDING | PENDING | PENDING | PENDING | PENDING |
| Tool-policy enforcement or refusal | W-3.6-a, W-3.6-b | MUST | PENDING | PENDING | PENDING | PENDING | PENDING |
| APS-V1-0004 transcript envelope | W-3.7-a, W-3.7-b | MUST | PENDING | PENDING | PENDING | PENDING | PENDING |
| Filesystem, process, network isolation | W-3.2-f, W-6.3-a | MUST for isolated | N/A | PASS | PENDING | PENDING | PENDING |
| Credential and resource enforcement | W-3.8-c, W-3.8-d, W-6.3-a | MUST for isolated | N/A | PARTIAL | PARTIAL | PENDING | PARTIAL |
| Operation start, idempotency and conflict | W-5-b3 | MUST | PENDING | PASS | PASS | PASS | PARTIAL |
| Operation status from a trusted channel | W-5-b5 | MUST | PENDING | PASS | PASS | PASS | PARTIAL |
| Operation observation pages, gaps and cursors | W-5-b6 | MUST | PENDING | PASS | PASS | PASS | PARTIAL |
| Operation cancellation of the process tree | W-5-b4, W-4-a | MUST | PENDING | PARTIAL | PARTIAL | PARTIAL | PARTIAL |

No implementation claims full conformance while a MUST row is pending.

## Python E2B live evidence

The E2B column covers the Python provider. PENDING means this column cites no live assertion for the requirement.
PARTIAL identifies the assertion and the remaining scope.
The [public-template run at `ebb2128`](https://github.com/AgentParadise/agentic-workspace/pull/87#issuecomment-6245705733)
passed 20 tests and reported the private-image test as NOT RUN. Test names below
refer to `lib/python/agentic_isolation/tests/integration/`.

On revision `549a8d9`, seven of nine selected cases passed on self-hosted E2B
with SDK 2.52.0 and the Claude image pinned in `claude-cli.release-pin`.
Both binary transfer cases failed at the listing step on that deployment. The
sandbox command exited before the provider could write its empty stdin. The
results below distinguish this run from the earlier public-template report.

| Row | What was checked on real E2B | Remaining scope |
|---|---|---|
| Provision and working directory | `test_e2b_live.py::test_q5_workspace_and_spool_are_writable_by_the_command_user` provisions a workspace and checks writes to its roots. | Validation and resolution of the manifest working directory relative to the workspace root. |
| Process execution and timeout | `test_remote_capabilities_conformance.py::test_stream_merges_stdout_and_stderr_in_write_order` and `::test_stream_timeout_stops_the_sandbox_process` check actual output and termination. | Exactly-once primary harness execution and manifest timeout validation. |
| Artifact boundary and collection | `test_remote_capabilities_conformance.py::test_read_files_round_trips_binary` passed on the historical template. The historical suite expected both names of a hard link to be returned. On `549a8d9`, binary reads failed for both `/workspace` and `/spool` before any bytes were collected. | Current hard-link refusal behavior and end-to-end manifest collection (the collection contract changed in [#101](https://github.com/AgentParadise/agentic-workspace/pull/101)). |
| Idempotent teardown | `test_e2b_live.py::test_a_killed_sandbox_is_gone_by_id_within_the_removal_bound` verifies disappearance by ID. `::test_negative_control_noop_kill_leaves_a_sandbox_and_fails_cleanup` detects an ineffective kill. | Repeating the full finalize/destroy lifecycle and preserving its primary failure. |
| Credential and resource enforcement | `test_e2b_live.py::test_live_operation_scrubs_a_binding_and_reports_the_real_exit_code` checks that the step receives a dummy binding and its value is redacted from observed output. | Enforcement or refusal of requested CPU, memory and disk limits. |
| Operation start, idempotency and conflict | `test_e2b_live.py::test_retried_operation_runs_once_and_drains_across_pages` starts the same specification concurrently, checks that the refs match and the workload records exactly one launch, and checks that reusing the key with different arguments raises a typed conflict. | Prompt return while a long-running operation continues and rejection of an unknown reference. |
| Operation observation pages, gaps and cursors | The same test reads multiple bounded pages using the returned cursors, verifies exact output from the first byte to the last, and checks the terminal state. | Retention gaps and cursors from another operation generation. |
| Operation status from a trusted channel | `test_e2b_live.py::test_live_operation_scrubs_a_binding_and_reports_the_real_exit_code` reads exit code 7 even though the workload wrote a file claiming 0. `test_e2b_live.py::test_a_fresh_provider_reattaches_cancels_and_pause_resume_keeps_the_sandbox` verifies running and cancelled state through a fresh provider. | Lost workspaces, unavailable providers and the remaining terminal outcomes. |
| Operation cancellation of the process tree | `test_e2b_live.py::test_live_cancel_stops_the_whole_group_in_the_sandbox` verifies that the three recorded processes are gone after cancellation. | Finalization and destruction following a cancelled primary request. |

The public-template run predates the `SupportsOperations` implementation.
The later live tests exercise start retries, observation, status and cancellation.
Manifest round-tripping is separate from the image's
version manifest discussed in [DISC-008](DISCREPANCIES.md#disc-008-e2b-image-version-manifest).

## Rust evidence

Rust Docker operation rows are claimed by
`agentic_workspace_docker::operations::DockerOperations`, the
`SupportsOperations` implementation, through these tests in
`implementations/docker/`. `tests/operations.rs` drives it through a stand-in
`docker` whose `exec` runs as host processes (run by `rust-test`);
`tests/conformance.rs` runs it against a real container (run by
`docker-conformance`). The APSS 0.2.0 valid and invalid documents, and the
documents behaviour fixtures expect, are parsed against the Rust models by
`crates/workspace-conformance/tests/apss_fixtures.rs`; that is schema
evidence, not behaviour evidence.

`agentic_workspace_conformance::behaviour::drive` executes a behaviour
fixture from its file against any `SupportsOperations` behind a
`BehaviourHarness`, which supplies the fixture's `argv[0]` workload and a
launch count. Each step runs with the fixture's own spec (credential binding
and launch marker included, resolved by an injected `CredentialResolver`) and
checks the issued ref, error `kind`, status `state` and `exit_code`, each
page's bytes at the fixture's offset, exact `gap`, cursor progression, page
state and `complete`, a result's derived `success` (and rejection of the
opposite claim), and the launch count after each step. Docker runs all seven
fixtures through `tests/operations.rs::behaviour_fixture_*` (`rust-test`,
Linux leg). Three readings are made explicit, with their provenance:

- Fixture offsets count the workload's output. The launch marker line the
  contract requires first on the stream (plan section 4.2) is read and
  checked before the fixture's `g1:0`.
- A page's length is the provider's: base64 pads 10 bytes to the width of
  12, so a provider filling its bound may return more than a fixture page.
  The driver checks the fixture's bytes, then that any more are the
  workload's next bytes, and refuses to reuse a fixture cursor the provider
  skipped past.
- A result is assembled by the orchestrator from the provider's terminal
  status; `WorkspaceResult::success_of` is the one derivation of `success`.

The Rust spool follows `late-read-drains-then-complete`: only the empty page
at the end of a terminal operation is `complete`. The Python spool marks the
page carrying the last bytes complete; see DISC-005.

| Row | Test ids |
|---|---|
| Operation start, idempotency and conflict | `tests/operations.rs::start_same_key_one_launch_under_50_concurrent_tasks`, `::same_key_different_spec_is_conflict_and_launches_nothing`, `::unknown_ref_is_a_typed_unknown_operation`, `::credential_bindings_reach_the_workload_env_but_never_the_client_argv`, `::credential_bindings_without_a_resolver_are_rejected_policy`, `::behaviour_fixture_start_same_key_one_launch`, `::behaviour_fixture_same_key_different_spec_conflict`, `::behaviour_fixture_unknown_ref_typed_error` |
| Operation status from a trusted channel | `tests/operations.rs::timeout_settles_as_timed_out_with_the_final_output`, `::cancel_kills_leader_grandchild_and_term_trapper_and_is_idempotent`, `::a_workload_whose_container_is_removed_is_lost`, `::an_unreachable_daemon_is_provider_unavailable_and_a_real_failure_stays_failed`, `::behaviour_fixture_cancel_twice_terminal_once`; `src/operations.rs::tests::signalled_exits_are_named`, `::container_inspect_answers_are_classified` |
| Operation observation pages, gaps and cursors | `tests/operations.rs::behaviour_fixture_cursor_after_retention_gap`, `::behaviour_fixture_late_read_drains_then_complete`, `::behaviour_fixture_required_capture_unknown_success_false`, `::cursor_after_retention_reports_the_exact_gap_then_drains`, `::late_read_drains_bounded_pages_then_completes`, `::a_complete_page_stays_the_end_when_a_descendant_writes_late`; `src/operations.rs::tests::a_stream_error_stops_collection_and_is_reported_not_taken_for_eof`, `::a_clean_eof_reports_no_output_failure`, `::a_stdout_error_before_the_leader_line_is_reported_and_stops_reading`; core `operations::spool::tests::*` |
| Operation cancellation of the process tree | `tests/operations.rs::cancel_kills_leader_grandchild_and_term_trapper_and_is_idempotent`, `::finalize_ends_running_operations_and_forgets_them`, `::failed_cleanup_stays_resolvable_and_a_retry_cleans_up`; `src/operations.rs::tests::*` (process table, escapees, reused leaders, init and own-group refusal); `tests/conformance.rs::operations_cancel_the_whole_tree_in_a_real_container` |

Rust Docker cancellation is PARTIAL until
`operations_cancel_the_whole_tree_in_a_real_container` has passed in CI with
Docker present, and because the finalize-on-cancel half of W-4-a belongs to
PR 6. Credential bindings with `env` delivery are resolved by an injected
`CredentialResolver` (`DockerOperations::with_credentials`); without one they
are `rejected_policy`, and the descriptor publishes `credential_env` only when
one is injected. Rust Local has no
`SupportsOperations` yet; its rows stay PENDING.

## Python evidence

Python rows are claimed by these tests in `lib/python/agentic_isolation/tests/`:

| Row | Test ids |
|---|---|
| Idempotent teardown | `test_staged_teardown.py` |
| Process execution and timeout | `test_docker_operations.py::test_regression_execute_runs_through_the_operation_contract`, `::test_run_to_completion_returns_terminal_status_and_bytes` |
| Credential and resource enforcement | `test_docker_operations.py::test_d_binding_reaches_env_but_never_argv_or_pages` |
| Operation start, idempotency and conflict | `test_docker_operations.py::test_a_*`, `::test_b_*`, `::test_c_*`, `::test_unknown_ref_is_unknown_operation`, `::test_local_unlaunchable_spec_is_a_typed_rejection` |
| Operation status from a trusted channel | `test_docker_operations.py::test_l_*`, `::test_m_*` |
| Operation observation pages, gaps and cursors | `test_docker_operations.py::test_e_*`, `::test_f_*`, `::test_g_*`, `::test_h_*`, `::test_i_*`, `::test_j_*`; `test_contract_schemas.py::test_behaviour_document_accepted_by_schema_and_model` |
| Operation cancellation of the process tree | `test_docker_operations.py::test_k_*` |

Python Local rows are claimed by `test_operations_conformance.py`, whose
protocol-level tests run parametrised for both Docker and Local:

| Row | Test ids (Local parameter, `[local]`) |
|---|---|
| Production rejects Local | `::test_local_without_an_explicit_insecure_opt_in_raises`, `::test_agentic_workspace_cannot_reach_local_implicitly` |
| Operation start, idempotency and conflict | `::test_a_*`, `::test_b_*`, `::test_c_*`, `::test_unknown_ref_is_unknown_operation`, `::test_local_unlaunchable_spec_is_a_typed_rejection` |
| Operation status from a trusted channel | `::test_m_*`, `::test_a_signalled_workload_reports_its_signal`, `::test_timeout_settles_as_timed_out_with_the_final_output` |
| Operation observation pages, gaps and cursors | `::test_e_*`, `::test_f_*`, `::test_g_*`, `::test_h_*`, `::test_i_*`, `::test_j_*`, `::test_local_describe_matches_the_published_local_descriptor`, `::test_local_marker_comes_from_a_named_launcher_the_workload_replaces` |
| Operation cancellation of the process tree | `::test_k_*`, `::test_local_cancel_kills_a_descendant_that_left_the_group`, `::test_cancel_never_signals_a_refused_group`, `::test_unsafe_group_*`, `::test_local_cancel_kills_an_orphan_that_detached_before_cancel`, `::test_local_cancel_after_the_leader_exited_fails_closed`, `::test_local_never_signals_a_reused_leader_or_tracked_pid`, `::test_local_never_signals_a_pid_reused_between_term_and_kill` |

Python Local publishes `integrity: continuity_detected`, not `exact`: its
workload runs as the caller's uid in the caller's pid namespace, so the spool
is outside the workload's mounts but not beyond its reach. "Production
rejects Local" is PARTIAL because only the explicit opt-in (construction
raises without `allow_insecure=True`) is implemented; Python has no
production-mode check yet. Cancellation is PARTIAL because the
finalize-on-cancel half of W-4-a belongs to PR 6.

`test_docker_operations.py` drives the real provider code through a stand-in
`docker` executable that runs `exec` as host processes. It proves the
provider's logic, not daemon behaviour (namespaces, `-e NAME` delivery across
the daemon), so PARTIAL rows stay PARTIAL until the Docker-backed run in
`tests/integration/test_docker_operations_live.py` has passed in CI with
Docker present. Cancellation is PARTIAL for the same reason, and because the
finalize-on-cancel half of W-4-a belongs to PR 6.

## Lifecycle hazards (EXP-V1-0006 0.2.1, APSS ee926c6)

One row per `behaviour/hazard-*.json` fixture per provider, from
`lib/python/agentic_isolation/tests/test_behaviour_hazards.py`, run as
`setsid -w uv run --extra dev pytest -q -rsx tests/test_behaviour_hazards.py`.
Each step's `given` is established for real, `descendant_alive` and
`launches` are measured (`/proc` and launch logs), and every
`settles_within_seconds` bound is enforced. FAIL rows are provider findings,
each pinned to its first miss as (step, call, outcome fields): Python's
`FINDINGS` (and `DOCKER_DAEMON_LH7`) xfail only on exactly that miss, and a
pass or any other miss fails; Rust's `hazards::expect` asserts the same
string as the table. This change does not alter provider behaviour. Python Docker
runs through a stand-in `docker` that models a container (its `stop` kills
exactly the run's processes; `removing` is sticky), not a daemon.

Liveness fails closed (#68): a process that could be a workload (started
after the harness, not a zombie, not gone) whose `/proc/<pid>/environ`
cannot be read makes `descendant_alive` unmeasurable, and the cell is NOT
RUN, never judged alive=false. Liveness is measured only for a step whose
alternatives judge `descendant_alive` (LH-1, LH-2 and LH-3), so it cannot
stop LH-4 through LH-7, and their pins carry no `alive` field. A `given` the harness cannot establish is
NOT RUN too, in both harnesses. A PASS records the alternative each step
matched; where the outcome is deterministic it is asserted (Python
`CONFIRMED`, Rust `pass [..]`), so a provider that starts answering a
looser alternative goes red.

Baseline measured at `34a4872` plus this harness change, on Linux as a
non-root user with no Docker daemon. First miss per cell:

| Hazard | Fixture | Python Docker | Python Local | Rust Docker |
|---|---|---|---|---|
| LH-1 | `hazard-double-fork-orphan` | PASS, step 1 matched `cancelled` (alternative 0) | PASS, or XFAIL APSS#146 (fixture gap, below) | PASS `[0, 0, 0]` |
| LH-2 | `hazard-interrupted-cancel` | PASS, step 3 matched `cancelled` (0) | PASS, step 3 matched `cancelled` (0) | FAIL step 3 `cancel`: `kind=provider_unavailable ref=true alive=true` (unattributed) |
| LH-3 | `hazard-cancel-before-launch-header` | FAIL step 1 `cancel`: not settled within 30 s | NOT RUN: `given launch_header_not_seen` cannot be set up | PASS `[0, 0, 0]` (was FAIL step 1 `cancel`, a stand-in artefact; below) |
| LH-4 | `hazard-destroy-during-start` | FAIL step 0 `start`: returned an operation ref | PASS | FAIL step 0 `start`: returned a ref (`operation_key` the fixture's) |
| LH-5 | `hazard-stuck-removal-timeout-settles` | PASS, step 1 matched `provider_unavailable` (1) | NOT RUN: `given backend_stuck_removing` cannot be set up | FAIL step 1 `observe`: not settled within 120 s |
| LH-6 | `hazard-drain-with-gap-reports-loss` | PASS | PASS | PASS `[0, 0, 0, 0]` (was FAIL step 2 `observe`, no `loss_detected`; below) |
| LH-7 | `hazard-fifo-in-workspace` | NOT RUN here (no daemon); pinned FAIL step 2 `file_exists`: `exists=false` (real daemon, CI) | PASS | FAIL step 2 `file_exists`: not settled within 10 s |

Python LH-4 drives each provider's public `destroy` (for Docker, only the
container boundary `_measure_usage`/`_stop`/`_remove` is a logged stand-in),
and the harness asserts that destroy reached operation teardown before the
credential resolver was released, so the race measured is the race claimed.

Rust Docker rows come from `agentic_workspace_conformance::hazard::drive_hazard`
over `DockerOperations` behind the stand-in `docker` of
`implementations/docker/tests/operations.rs` (module `hazards`, Linux
`rust-test` job), with the test process as the container's init
(subreaper). The stand-in's `late-exec` file holds an operation's `exec`
back 3 s (LH-3), its `removing` file keeps `container inspect` at
`removing` (LH-5); LH-4 gates the credential resolver and, once `start` is
inside it, marks the container gone and races the trait's `finalize`
before releasing it; LH-7's file calls go through the Rust provider's file
surface, `DockerProvider::collect`, on a thread of its own. Operation
records are counted through public `status`, and
`hazards::operation_records_counts_a_started_operation` shows the count
moves 0 to 1 on a start. Each case asserts its measured verdict, so a change in either
direction fails until this table changes with it.

Findings (each left to a follow-up):

- Docker LH-3: `cancel` waits `_LEADER_SECONDS` (30 s) for the launch header
  before stopping the container, so it cannot settle within the 30 s bound.
- Docker LH-4: a `start` blocked in credential resolution, raced by
  the public `destroy`, still returns a ref (step 0 matched neither
  `resource_lost` nor `cancelled`).
- Rust Docker LH-3 is no longer a finding. It was recorded as
  `provider_unavailable` after about 9 s with the late workload measured
  alive. That workload was the stand-in's: its held-back `exec` slept before
  it was marked as the container's, so `stop` missed it, and nothing refused
  an `exec` into a stopped container. The stand-in now marks every `exec`
  first, marks the container stopped before its KILLs, and refuses an `exec`
  into a stopped container with 137 (as the Python stand-in does). Measured
  again, the cancel confirms `cancelled` and the cell passes, matching
  alternative 0 at every step. `hazards::a_late_exec_into_a_stopped_container_is_refused`
  pins the stand-in behaviour.
- Rust Docker LH-6 is no longer a finding. The Rust spool now carries a
  crossed gap in its cursors (the `:lossy` suffix the Python spool uses), so
  the gap page and every later page carry `loss_detected`.
- Rust Docker LH-4: `start` blocked in credential resolution, while the
  container is lost and `finalize` runs, returns a ref and launches once
  (fixture: `resource_lost` or `cancelled`, 0 launches).
- Rust Docker LH-5: with the container stuck `removing`, the timed-out
  operation's `observe` (repeated until complete) does not complete within
  the 120 s bound. Measured with no `status` call before that observe: a
  recording decorator asserts the call order, and the record probe runs
  only on steps that count records.
- Rust Docker LH-7: `collect` opens the writer-less FIFO and blocks; the
  `file_exists` step does not settle within 10 s. The harness frees the
  blocked open by opening the FIFO's write end on teardown.
- Rust Docker LH-2: the retried `cancel` returns `provider_unavailable`
  after 7 s with the TERM-ignoring workload still measured alive. Not yet
  attributed: it may be the stand-in's `stop` rather than the provider.
- Python Docker LH-7 (real daemon, CI run 38593606789, pre-merge evidence):
  `file_exists` on the FIFO returns `exists: false, regular_file: false`; the
  fixture needs `exists: true, regular_file: false` or `rejected_policy`.
  `test_docker_daemon_meets_lh7_fifo` expects exactly that miss
  (`DOCKER_DAEMON_LH7`: step 2 `file_exists`, `exists: false`); a timeout or
  a miss elsewhere fails it. Not measured in this change's workspace, which
  has no Docker daemon.
- Local LH-1 is a fixture limitation, not a provider finding. When a foreign
  subreaper adopts the detached descendant (host-dependent: CI runs
  38593606789 and 38603430148; passes locally), `cancel` fails closed:
  `state: failed`, `cancel_signal_failure` "orphaned to a reaper ... cannot
  be confirmed unrelated, so they were not signalled", `descendant_alive`
  measured false. That is correct provider behaviour; the 0.2.1 fixture's
  accepted set lacks the explicit unconfirmed outcome, which
  AgentParadise/agent-paradise-standards-system#146 adds for APSS 0.2.2.
  Until then `FIXTURE_GAPS` classifies exactly that outcome (hazard LH-1,
  step 1, `failed`, that note, no live descendant) as
  `UnconfirmedOrphanCancel`; every other mismatch fails, which
  `test_any_other_local_lh1_mismatch_still_fails` pins.
  `test_local_lh1_unconfirmed_orphan_is_the_apss146_gap` makes the condition
  deterministic (an unrelated orphan is adopted by a reaper just before
  cancel) and is `xfail(strict=True, raises=UnconfirmedOrphanCancel)`: any
  other miss fails it, and a pass is an XPASS(strict) failure, which is how
  APSS 0.2.2 will announce itself. The matrix case
  `test_provider_meets_lifecycle_hazard[local-LH-1]` stays unmarked, because
  the adoption does not reproduce on every host; there the same classifier
  turns only that outcome into a runtime xfail. Remove all of it at 0.2.2.
NOT RUN, and why (each ends its run as `NotRun`, never a pass):

- Python Local LH-3 and LH-5 (#68): their `given` cannot be set up. Local
  learns its leader at spawn, so LH-3's `launch_header_not_seen` cannot
  arise; Local has no backend, so LH-5's `backend_stuck_removing` cannot
  arise. Run without it, each passed vacuously. `_unestablished` now reports
  any `given` the harness cannot make true for a subject, at the step that
  needs it, instead of a fixed list of cells.
- Any cell whose `descendant_alive` is unmeasurable on the host (see above).
  `test_an_unreadable_environ_is_not_run_not_dead` and
  `hazard::tests::an_unreadable_environ_is_unmeasurable_not_absent` pin it.

- Python Docker LH-7 through the stand-in: the probes read the host workspace
  mount, which a stand-in container lacks.
  `test_docker_daemon_meets_lh7_fifo` runs it against a real container
  instead; it skips without Docker and its CI result is the row's evidence.

No vacuous pass: `test_lh1_fails_a_cancel_confirmed_while_a_descendant_lives`
replaces each Python provider's cancel confirmation with one that kills only
the leader's group and reports confirmed. It asserts that the mutation ran and
that LH-1 then fails on the cancel step, where `cancelled` comes back while a
descendant is measured alive. For Rust Docker,
`hazards::lh1_fails_a_cancel_confirmed_while_a_descendant_lives` wraps the
provider in a decorator whose `cancel` terminates nothing and reports
`cancelled`, counts that it ran, and asserts LH-1 fails on step 1 `cancel`
with the descendant measured alive.

Per-case bound, Rust: each `hazards::lh*` test runs its case (setup,
every step, measurement, cleanup) in a child process that leads its own
session under `setsid -w`, and a plain thread kills that session at 180 s
(`CASE_BOUND`, above LH-5's 120 s observe). Tokio timeouts inside a case
cannot interrupt a blocked thread or synchronous code; this can.
`hazards::a_synchronously_blocked_case_fails_within_its_bound_and_the_next_runs`
proves it with a case that blocks synchronously in `StandIn` setup. Python's
per-test bound is `_outer_deadline` (faulthandler, 300 s).

CI: the workflow edits these jobs need (APSS pin grep to 0.2.1, every Python
invocation under `setsid -w` with an outer `timeout`, the hazard file named
in its own step) cannot be pushed from the agent workspace; they ship as a
patch in the PR thread for a maintainer to apply.
