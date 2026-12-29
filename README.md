# c2-relay

A security-focused Python framework for authenticated agent coordination, task management,
and operational telemetry in authorized environments.

> [!IMPORTANT]
> c2-relay is under active development and is not ready for operational use. Use it only on
> systems you own or are explicitly authorized to test.

## Development

Requirements:

- Python 3.12 through 3.14
- [uv](https://docs.astral.sh/uv/)

Install the project and its development dependencies:

```bash
uv sync
```

Run the local quality checks:

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest
```

Apply database migrations before starting the API:

```bash
uv run alembic upgrade head
uv run c2-relay-server
```

The server binds to `127.0.0.1:8000` by default. Copy `.env.example` to `.env`. Provision an operator with
`uv run c2-relay-operator create --name "Local Operator"`; its one-time credential authorizes
agent and task management plus bounded audit-history inspection. The API must be placed behind
TLS before use across a network.

Task creation accepts an optional `Idempotency-Key` header so an operator can safely retry the
same request without queuing duplicate work. See the local runbook for the expected workflow.
Repeated authentication failures from one direct peer are temporarily rate limited and recorded
without credential material in the server's security log.

For a new agent, use the operator-authenticated `POST /api/v1/enrollment-grants` endpoint and set
`C2_RELAY_AGENT_ENROLLMENT_TOKEN` in `.env` to the returned `c2g.` token. It expires after 15
minutes by default and can enroll only one agent. Existing agents reuse their saved identity.
Alternatively, run `uv run c2-relay-operator grants issue` against the running API; the command
prompts for the operator credential without echoing it and returns the grant and token as JSON.
Use `uv run c2-relay-operator grants revoke <grant_id>` to revoke an unused grant.
Legacy bootstrap enrollment requires `C2_RELAY_ALLOW_LEGACY_BOOTSTRAP_ENROLLMENT=true` and a
configured bootstrap token; it is disabled by default.

Start the agent in a separate terminal:

```bash
uv run c2-relay-agent
```

The agent persists its issued identity and any result awaiting delivery in owner-only local JSON
files. Its runtime supports only the three documented read-only host actions; it does not invoke
a shell.

## Operator CLI

The operator CLI supports task workflows and inspection of agents, enrollment grants, results,
and audit events:

```bash
uv run c2-relay-operator agents list --status active
uv run c2-relay-operator grants list --status pending
uv run c2-relay-operator agents use <agent_id>
uv run c2-relay-operator tasks create host.hostname --idempotency-key hostname-check-0001
uv run c2-relay-operator tasks wait --timeout 60
uv run c2-relay-operator tasks result
uv run c2-relay-operator tasks list --status completed
uv run c2-relay-operator tasks show <task_id>
uv run c2-relay-operator context show
uv run c2-relay-operator audit list --event-type task.completed
```

Replace the placeholders with their UUIDs. `agents use` remembers an active agent for task
listing and creation. Creating or inspecting a task remembers its ID for `show`, `result`,
`wait`, or `cancel`. Waiting observes a terminal status without cancelling on timeout; inspect
the returned status to distinguish completion from failure, expiry, or cancellation.
`tasks cancel [task_id]` uses the existing server-side cancellation rules. Task creation is never
retried automatically; reuse an explicit idempotency key for an intentional retry of the same task.
Use `tasks list --all-agents` to bypass the selected agent and `context clear` to reset selections.
The ignored `.local/operator-context.json` file stores only references, scoped to the server URL
and operator ID, not credentials. Commands use the operator credential through the existing
hidden prompt or operator-side configuration and print validated JSON. Lists return one bounded
page; use `--limit` and `--offset` for pagination. See the local runbook for filters and examples.
Grant inventory shows lifecycle status and server evaluation time without returning enrollment
tokens or their digests. It cannot recover a lost token.

## Offline audit review

`c2-relay-audit-review` reads explicitly supplied saved audit JSON files without contacting the
server. It supports a single-file Markdown handoff and a two-file comparison in text or Markdown.
See the [offline audit review guide](docs/offline-audit-review.md) for supported input and
evidence limits.

## Offline fictional scenario viewer

The standalone viewer validates and displays the bundled fictional records as a timeline or one
row at a time. It runs from the checkout using only Python's standard library. See the
[sample walkthrough](offline/README.md#static-sample-walkthrough) for all three modes.

## Upgrading to v0.6.0

Back up the existing database and keep its matching agent identity files before upgrading.
Synchronize the environment with `uv sync --locked --dev`. There is no new migration from
v0.5.0; a database already at `20261002_0010` is current.

For an older database, apply migrations using the same database configuration as the server:

```bash
uv run alembic upgrade head
```

Existing enrolled agents retain their identities. Since v0.3.0, new agents use single-use
enrollment grants by default; a configured bootstrap token alone does not enable legacy enrollment.

## Platform support

Version `0.6.0` supports Linux and macOS. Host-information actions use cross-platform Python
APIs, but local credential protection currently relies on POSIX `0600` file permissions.

Windows is not considered securely supported yet. Equivalent Windows support requires native
ACL enforcement or integration with the operating system credential store.

See [`docs/local-runbook.md`](docs/local-runbook.md) for the complete local verification flow.
The [v0.3.0 verification walkthrough](docs/release-verification-v0.3.0.md) records the normal
workflow and focused enrollment-security PoCs.

## License

Licensed under the Apache License, Version 2.0. See [`LICENSE`](LICENSE).
