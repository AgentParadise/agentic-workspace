# Known Conformance Divergences

## DISC-001: Local repository hydration

- Reference: EXP-V1-0006 section 3.3
- Implementation: Local requires a pre-hydrated directory and rejects repository entries.
- Impact: Local cannot yet execute a manifest containing repositories.
- Resolution: WILL-FIX
- Tests affected: Local hydration conformance
- Review date: 2026-10-22

## DISC-003: Docker repository, skill, capability, and transcript materialization

- Reference: EXP-V1-0006 sections 3.3, 3.5, 3.6, and 3.7
- Implementation: Docker rejects unsupported declarations instead of silently accepting them.
- Impact: The Rust Docker adapter does not yet claim full functional conformance.
- Resolution: WILL-FIX
- Tests affected: Docker hydration and capture conformance
- Review date: 2026-10-22

## DISC-004: Portable Docker disk limits

- Reference: EXP-V1-0006 section 3.8
- Implementation: Docker enforces requested memory and CPU limits but rejects disk limits.
- Impact: A manifest with `disk_mb` cannot launch through Docker.
- Resolution: DOCUMENTED-PLATFORM-LIMITATION
- Tests affected: Docker resource conformance
- Review date: 2026-10-22

## DISC-002: Local skill and transcript materialization

- Reference: EXP-V1-0006 sections 3.5 and 3.7
- Implementation: Local core types preserve these declarations but the adapter does not materialize skills or emit an APS-V1-0004 envelope yet.
- Impact: End-to-end Local launches cannot claim conformance.
- Resolution: WILL-FIX
- Tests affected: Local skill and capture conformance
- Review date: 2026-10-22

## DISC-005: Python operation spool completes on the page carrying the last bytes

- Reference: APSS 3bdbc33 behaviour fixture `late-read-drains-then-complete`; plan exit test PR 3 (j), "drains the rest, and only then `complete`"
- Implementation: The Rust spool (`crates/workspace-core/src/operations/spool.rs`) marks only the empty end page of a terminal operation `complete`, as the fixture expects. The Python spool (`providers/operation_spool.py`) marks the page that reaches the end complete, so a reader sees `complete` one page earlier.
- Impact: Both readers collect the same bytes. A Python caller never receives the fixture's empty complete page.
- Resolution: WILL-FIX in the Python provider, out of scope for the Rust PR, which does not change Python providers
- Tests affected: Python observation conformance
- Review date: 2026-10-22

## DISC-006: E2B list visibility after create and kill

The E2B list may omit a newly created workspace or return a killed one,
including after an intervening read omitted it. An empty list alone cannot
confirm teardown. The provider uses a per-ID lookup for attach and removal.
For a matching workspace it knows about, `list_owned` waits up to its listing
bound, then returns the last list it actually received. Callers should use the
workspace ID to check an individual workspace. See the [live run and repeated list observations](https://github.com/AgentParadise/agentic-workspace/pull/87).

## DISC-007: E2B workspace and spool ownership depends on the image and run user

The initial provider investigation reported root-owned `/workspace` and
`/spool`; ownership is a property of the template. The pinned workspace image
expects commands as `agent`, whereas E2B's default command user is `user`.
The provider selects the run user for commands and file transfers, and checks
both directories are writable at creation. In a fresh sandbox from the
`claude-cli.release-pin` image at `549a8d9`, both directories were owned by
`agent:agent` with mode 0755, and the default E2B command user was `user`. The live writability test does not
establish that every template uses the same UID, owner or mount type.
See [the original coverage request](https://github.com/AgentParadise/agentic-workspace/issues/88)
and [the measured default UID](https://github.com/AgentParadise/agentic-workspace/issues/94).

## DISC-008: E2B image version manifest

The published Claude image tested in October lacked `/opt/agentic/version.json`.
The inspection covered the image layers and a running sandbox. A second
inspection using the integration suite’s pinned image at `549a8d9` also
found no file at that path. The all-zero
placeholder used in that experiment does not verify a manifest hash.
The private-registry build and manifest test therefore has no passing result
in that report. This concerns the contents of that image; the workspace launch
manifest is a separate artifact.
See the [image digest and inspection results](https://github.com/syntropic137/syntropic137/pull/2068#issuecomment-6336727761).
