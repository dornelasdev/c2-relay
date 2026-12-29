# Changelog

All notable changes to c2-relay are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this
project follows [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.6.0] - 2026-12-18

### Added

- Added a standalone, standard-library viewer for a bundled fictional JSON scenario. It validates
  the schema, unique record IDs, UTC timestamps, and record order before displaying anything.
- Added a chronological timeline and a manual step view. An optional exact-ID filter preserves
  the original timestamp and elapsed time. The views distinguish supplied observations from
  unobserved intervals and do not execute or replay any activity.
- Added a [sample walkthrough](offline/README.md#static-sample-walkthrough) for all three modes.

### Upgrade Notes

- No dependency or database migration changes from v0.5.0. The viewer runs from the checkout
  independently of the installed Relay package.

## [0.5.0] - 2026-12-18

### Added

- Added an offline audit review command for saved JSON records. It prints a UTC timeline with
  original record positions, flags repeated IDs, and separates observations from evidence limits.
- Added comparison of two saved audit exports in text or Markdown. Reports count unchanged IDs
  and identify changed and one-sided observations by original record position. Repeated IDs are
  ambiguous; malformed or incomplete input is marked as insufficient evidence. Comparison
  Markdown omits raw field values and event IDs.
- Added a synthetic-credential regression for authentication warning logs.

### Fixed

- Preserve existing application loggers when Alembic configures logging, so migration setup does
  not suppress subsequent security warnings in the same process.

### Upgrade Notes

- No database migration or dependency changes are required when upgrading from v0.4.0.
- The audit review command reads only explicitly supplied saved files. Its comparison is not
  tamper evidence; a one-sided observation does not establish deletion or absence.

## [0.4.0] - 2026-12-15

### Added

- Added read-only operator CLI commands for agent inventory, task lists/details, stored results,
  and audit history. Commands use the existing API, preserve JSON response shapes, validate UUIDs
  and bounded filters locally, and reuse operator authentication and redacted error handling.
- Added server/operator-scoped local CLI context with `agents use`, `context show`, and
  `context clear`. Task reads remember the last task; task listing can use the selected agent.
  Context contains only references, uses owner-only atomic storage, and never stores credentials.
- Added operator-authenticated `GET /api/v1/agents/{agent_id}` for individual agent inspection
  and validated CLI selection, without exposing agent credentials.
- Added `tasks create`, `tasks wait`, and `tasks cancel` operator CLI commands using the existing
  task API and allowlisted actions. Creation supports explicit idempotency keys; waiting uses
  bounded polling without cancelling on timeout. Successful task commands remember their ID,
  and local context write failures preserve the returned task JSON with a clear warning.
- Added operator-authenticated enrollment-grant inventory through `GET /api/v1/enrollment-grants`
  and `grants list`, with status/issuer filters, bounded pagination, and server evaluation time.
  Pending, redeemed, revoked, and expired statuses are derived without a schema change; inventory
  returns no tokens or digests and does not create lifecycle audit events.

### Fixed

- Report permanent agent enrollment and authentication rejections (`401`/`403`) with a
  credential-free CLI error and exit status 1. Saved identities and pending results are preserved.

### Upgrade Notes

- No database migration or dependency changes are required when upgrading from v0.3.0.
- The CLI keeps one local server/operator context, not a collection of profiles. Existing
  agent identities, enrollment grants, and tasks are unaffected by the upgrade.

## [0.3.0] - 2026-11-06

### Added

- Added enrollment-grant domain records and migration `20261001_0009`, with issuer attribution,
  expiry, mutually exclusive redemption/revocation records, and unique token-digest storage.
- Added authenticated operator endpoints to issue bounded enrollment grants and revoke them
  idempotently. Tokens are returned once, while only their SHA-256 secret digests are stored.
- Added filterable audit events for enrollment-grant issuance and revocation through migration
  `20261002_0010`.
- Added atomic single-use grant redemption during agent enrollment, including redemption audit
  events, expiry/revocation checks, and rollback of agent creation after failed redemption.
- Added agent configuration for one-time enrollment tokens. Existing identities continue to
  work without enrollment credentials.
- Added separate operator and agent bearer schemes in OpenAPI and Swagger UI so manual
  workflows can keep both credentials authorized without repeatedly switching the shared field.
- Added API-backed `c2-relay-operator grants issue` and `grants revoke` commands with validated
  JSON responses, hidden credential input, optional operator-side settings, and redacted errors.

### Changed

- Agent enrollment now requires a grant by default. Legacy shared-bootstrap enrollment requires
  explicit opt-in through `C2_RELAY_ALLOW_LEGACY_BOOTSTRAP_ENROLLMENT` and a configured bootstrap
  token. Invalid or conflicting enrollment headers do not fall back to another credential.

### Known Limitations

- Grant redemption is single use, including retries after a successful commit. If the enrollment
  response is lost or the agent cannot save its identity, the consumed grant cannot recover its
  credential. Disable the orphaned agent and issue a new grant.
- The operator CLI currently covers local provisioning and API-backed grant issuance/revocation.
  Agent inventory, task management, and audit inspection remain API/Swagger workflows.
- Localhost HTTP, SQLite, process-local authentication throttling, POSIX credential-file handling,
  and self-reported metadata retain the deployment and trust limitations documented for v0.2.0.
  TLS remains required for communication across machines, and audit history is not cryptographic
  tamper evidence.

## [0.2.1] - 2026-09-26

### Fixed

- Requeue pre-lease `claimed` tasks during database upgrade so existing v0.1 tasks remain
  readable and recoverable after upgrading to v0.2.1.
- Serialize agent disabling with task polling so a revoked agent cannot claim a task after
  its credentials have been checked.
- Record agent result completion time after the action handler finishes, including failures.
- Reject existing agent identity and pending-result files that are symlinks, not regular files,
  not owned by the current user, or not mode `0600`.
- Treat an empty bootstrap token as disabled enrollment while retaining validation for nonempty
  tokens shorter than 32 characters.

## [0.2.0] - 2026-09-10

### Added

- Added persistent operator identities, one-time `c2o.` credentials, and the
  `c2-relay-operator` provisioning command.
- Added active and disabled agent lifecycle states, authenticated metadata refresh, and an
  idempotent operator endpoint for disabling agents.
- Added bounded operator endpoints for listing agents and tasks, inspecting individual tasks
  and results, cancelling work, and filtering audit history.
- Added configurable task leases, automatic expired-claim recovery, and late-result rejection.
- Added operator-scoped task-creation idempotency. Only the SHA-256 digest of each key is
  persisted, and conflicting reuse returns `409 Conflict`.
- Added append-only audit events for successful operator and agent state transitions.
- Added an independent server-side `received_at` timestamp and configurable validation of
  agent-reported completion times.
- Added an owner-only pending-result outbox. The agent delivers saved results before resuming
  check-ins and polling after a restart.
- Added configuration for task leases, result clock skew, authentication throttling, result
  storage, request timeouts, polling, and capped retry backoff.

### Changed

- Restricted the bootstrap token to agent enrollment. Operator credentials now authorize agent
  inventory, task management, result inspection, and audit-history access.
- Changed task polling to use an atomic conditional claim compatible with SQLite concurrency.
- Changed cancellation into an idempotent state transition for queued and claimed tasks, with
  protection against concurrent result submission.
- Changed agent startup and transient transport handling to use capped exponential backoff with
  jitter. Authentication rejection stops the runtime instead of retrying a revoked credential.
- Changed identity and pending-result persistence to use a shared atomic JSON writer with unique
  temporary files and replacement semantics.
- Extended the database from migration `20260711_0001` through `20260902_0007` for operators,
  agent lifecycle state, task leases, result receipt times, audit events, and task idempotency.
- Updated Alembic and the API to resolve the same configured database URL.

### Fixed

- Corrected streamed request-size enforcement so oversized bodies return
  `413 Content Too Large` before FastAPI route parsing instead of becoming a generic
  `400 Bad Request`.

### Security

- Enforced the 64 KiB request-body limit against the consumed ASGI stream when
  `Content-Length` is absent, malformed, or dishonest.
- Added bounded, process-local throttling for repeated authentication failures from one direct
  peer, including `429 Too Many Requests` and `Retry-After` responses.
- Added security logging for authentication failures and initial throttle events without
  recording credentials, request bodies, or credential digests.
- Prevented operator APIs and audit events from exposing credentials, digests, result payloads,
  or other unbounded free-form content.
- Preserved owner-only `0600` permissions for agent identity and pending-result files on
  supported POSIX platforms.

### Known Limitations

- The development server uses localhost HTTP. TLS termination and secure network deployment are
  external responsibilities.
- SQLite is the development datastore, and audit history is not cryptographic tamper evidence
  against a database administrator.
- Authentication throttling is process-local, resets on restart, is not shared across workers,
  and deliberately ignores forwarded-client headers without a trusted proxy policy.
- Agent metadata is authenticated self-reporting, not host attestation; the server cannot prove
  that reported host facts are truthful.
- Lease recovery provides at-least-once execution. Future mutating actions will require
  execution-level replay protection.
- Cancelling a claimed task prevents server-side completion but cannot interrupt an action that
  has already started on the agent host.
- Secure local credential-file handling currently depends on POSIX permissions. Windows is not
  supported until equivalent ACL or operating-system credential-store protection is available.

## [0.1.0] - 2026-07-11

### Added

- Added strict, immutable Pydantic contracts for agent metadata, tasks, allowlisted actions, and
  structured results.
- Added a FastAPI service with versioned health, enrollment, check-in, task-polling, and result
  endpoints.
- Added SQLAlchemy persistence, SQLite foreign-key enforcement, an explicit unit of work, and
  the initial Alembic migration.
- Added high-entropy agent credentials with SHA-256 digest storage and bootstrap-authorized
  enrollment.
- Added an agent runtime with persistent owner-only identity storage, bounded HTTP timeouts,
  retry backoff, and signal-driven shutdown.
- Added three read-only host-information actions: hostname, current user, and operating system.
  The runtime does not provide shell or arbitrary-command execution.
- Added reproducible `uv` dependency management, strict Ruff and mypy checks, pytest coverage
  enforcement, packaging, CI, architecture documentation, and a local runbook.

[Unreleased]: https://github.com/dornelasdev/c2-relay/compare/v0.6.0...HEAD
[0.6.0]: https://github.com/dornelasdev/c2-relay/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/dornelasdev/c2-relay/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/dornelasdev/c2-relay/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/dornelasdev/c2-relay/compare/v0.2.1...v0.3.0
[0.2.1]: https://github.com/dornelasdev/c2-relay/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/dornelasdev/c2-relay/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/dornelasdev/c2-relay/releases/tag/v0.1.0
