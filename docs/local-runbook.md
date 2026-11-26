# Local verification runbook

This runbook verifies the v0.3.0 workflow on an authorized local machine.

## Prepare

Create `.env` from `.env.example`. Keep the default localhost server and SQLite database
settings. Leave legacy bootstrap enrollment disabled; new agents use one-time enrollment grants.

Install dependencies and create the database schema:

```bash
uv sync
uv run alembic upgrade head
uv run c2-relay-operator create --name "Local Operator"
```

Store the displayed operator credential securely. It is shown only once and is required to
create tasks.

The default task claim lease is 30 seconds. It can be changed with
`C2_RELAY_TASK_LEASE_SECONDS`; keep it longer than the expected action and result-submission time.
Agent completion times allow five minutes of clock skew by default, configurable through
`C2_RELAY_RESULT_CLOCK_SKEW_SECONDS`.

Authentication throttling permits 10 failed attempts per direct peer in a rolling 60-second
window by default. Configure it with `C2_RELAY_AUTH_FAILURE_LIMIT` and
`C2_RELAY_AUTH_FAILURE_WINDOW_SECONDS`. A blocked request receives `429 Too Many Requests` and a
`Retry-After` header; restarting this single-process server clears the in-memory history.

## Start the server

In the first terminal:

```bash
uv run c2-relay-server
```

Confirm the health endpoint responds and review the generated API documentation:

```text
http://127.0.0.1:8000/api/v1/health
http://127.0.0.1:8000/docs
http://127.0.0.1:8000/openapi.json
```

## Enrollment grants from the operator CLI

With the server running, issue a grant from the request terminal:

```bash
uv run c2-relay-operator grants issue
```

The CLI prompts for the operator's `c2o.` credential with hidden input. Its JSON output contains
the non-secret `grant` record and the one-time `token`. Treat that output as secret: it is the
same enrollment token returned by Swagger. Copy the token into the agent's
`C2_RELAY_AGENT_ENROLLMENT_TOKEN` setting before starting a new identity.

The default grant lifetime is 900 seconds. To request a different lifetime within the supported
60-to-86400-second range, or to revoke a grant that has not been redeemed:

```bash
uv run c2-relay-operator grants issue --expires-in 300
uv run c2-relay-operator grants revoke <grant_id>
```

Replace `<grant_id>` with the UUID in `grant.id`, not the full token. Revocation returns the
updated grant record without a token. Repeating revocation is safe; revoking a redeemed grant
returns HTTP `409`, while a missing grant returns HTTP `404`.

### Grant inventory (Unreleased)

On the development branch after v0.3.0, inspect existing grants without displaying their tokens:

```bash
uv run c2-relay-operator grants list
uv run c2-relay-operator grants list --status pending
uv run c2-relay-operator grants list --status revoked --issued-by <operator_id>
uv run c2-relay-operator grants list --limit 10 --offset 10
```

These commands use operator authentication and `GET /api/v1/enrollment-grants`, not direct
database access. By default, active operators can inspect grants from all issuers, consistent
with the existing operator inventory permissions. `--issued-by` filters the issuing operator,
not the revoking operator; it maps to the API's `issued_by_operator_id` query parameter. Filters
are combined, and do not change local agent/task context.

| Status | Meaning |
| --- | --- |
| `pending` | Unredeemed, unrevoked, and not yet expired at the evaluation time. |
| `redeemed` | Already used to enroll an agent. |
| `revoked` | Explicitly revoked by an operator. |
| `expired` | Unredeemed and unrevoked, with expiry reached or passed. |

Redemption or revocation takes precedence over expiry: a redeemed grant stays `redeemed` after
its expiry time passes, and a revoked grant stays `revoked`. An unused grant is expired at the
exact `expires_at` boundary. Status is derived from the record and server clock, not a stored
database status column or the CLI clock. The response adds `evaluated_at`, the UTC timestamp
used for both filtering and status calculation. This is current inventory, not a historical
status query or proof that the caller possesses a valid token.

Output contains `items`, `total`, `limit`, `offset`, and `evaluated_at`. Each item contains the
non-secret grant fields plus `status`. Lists default to 50 items, allow limits from 1 through
100 and offsets from 0 through 1000000, and return one page per invocation. Ordering is newest
creation first, with descending grant UUID as a tie-breaker. `total` counts all matching records,
not just the returned page. Empty results are successful; invalid filters or bounds fail locally
in the CLI or return HTTP 422 from the API.

Listing does not issue, revoke, redeem, or refresh grants, and creates no lifecycle audit events.
It never returns tokens or digests. If the one-time issuance output was lost, identify and revoke
the unused grant, then issue a new one; inventory cannot recover its token. Existing issuance and
revocation response shapes are unchanged. No migration is needed for inventory.

Grant commands call the running API; only `c2-relay-operator create` provisions an operator
directly through the local database. The CLI does not automatically retry grant issuance,
because a lost response may still correspond to a committed grant.

`C2_RELAY_OPERATOR_SERVER_URL` selects the API origin, and `C2_RELAY_OPERATOR_REQUEST_TIMEOUT`
sets the timeout in seconds. Each grant command accepts `--server-url` to override that origin.
Use an HTTP(S) origin without embedded credentials, a path prefix, query parameters, or a
fragment. Use certificate-validated HTTPS for communication across machines; the CLI does not
follow redirects or disable certificate verification.

For repeated commands, an optional `C2_RELAY_OPERATOR_CREDENTIAL` setting avoids the prompt.
Keep it in the operator's local environment or ignored local configuration; never include it
in an agent deployment's configuration. Leave it blank to use hidden interactive input.
When hidden input is unavailable, the CLI exits rather than falling back to visible input.
API errors produce a nonzero exit status and an HTTP status code without printing response
bodies or credentials.

## Read-only operator CLI (Unreleased)

These commands are available on the development branch after v0.3.0. With the API running, use
the same operator-side server URL and credential configuration as the grant commands:

```bash
uv run c2-relay-operator agents list
uv run c2-relay-operator agents list --status active --limit 10
uv run c2-relay-operator tasks list --agent-id <agent_id> --status completed
uv run c2-relay-operator tasks show <task_id>
uv run c2-relay-operator tasks result <task_id>
uv run c2-relay-operator audit list --task-id <task_id>
uv run c2-relay-operator audit list --event-type enrollment_grant.redeemed --enrollment-grant-id <grant_id>
```

Replace the placeholders with the corresponding UUIDs. Task listing accepts `--agent-id` and
`--status`. Audit listing accepts `--event-type`, `--operator-id`, `--agent-id`, `--task-id`, and
`--enrollment-grant-id`; supplied filters are combined. All API commands accept `--server-url`.

List commands default to `--limit 50 --offset 0`, with a maximum limit of 100 and offsets from
0 through 1000000. Each invocation requests one page, and `total` counts all matching records,
not just the returned `items`. Increase the offset explicitly to inspect later pages. UUID,
enum, and pagination errors exit with status 2 before prompting for a credential.

The output is JSON with the API's existing shape: lists contain `items`, `total`, `limit`, and
`offset`; task detail is the task object; a stored result remains under `item`, with nested
`result` and server-owned `received_at`. An empty page is a successful response. A task without
a stored result returns HTTP 404, which the CLI reports with a nonzero exit status.

These commands perform GET requests using operator credentials. They preserve the same timeout,
redirect refusal, response validation, and error redaction as the grant commands.

### Local agent and task context

Select an active agent once, then inspect its tasks and reuse a task ID:

```bash
uv run c2-relay-operator agents use <agent_id>
uv run c2-relay-operator tasks list --status completed
uv run c2-relay-operator tasks show <task_id>
uv run c2-relay-operator tasks result
uv run c2-relay-operator tasks show
uv run c2-relay-operator context show
uv run c2-relay-operator context clear
```

`agents use` verifies the agent through the operator-authenticated
`GET /api/v1/agents/{agent_id}` endpoint before saving it. Unknown or disabled agents do not
replace the current selection. Selecting a different agent clears the last task; reselecting
the same agent preserves it. A selection is a convenience, not an authorization grant: the
server still authenticates every API request and checks its current state.

`tasks list` defaults to the selected agent, or all agents if none is selected. An explicit
`--agent-id` overrides the selection; `--all-agents` bypasses it. These flags are mutually
exclusive. Neither flag changes the saved selection. `tasks show` and `tasks result` accept an
explicit task UUID or fall back to the last remembered task. Successful task creation, inspection,
waiting, and cancellation update that reference, but never change the selected agent, even when
the task belongs to a different agent. Failed reads preserve the previous context. Without a
last task, omitting the UUID fails locally.

The context file defaults to `.local/operator-context.json`, ignored by Git. Override its path
with `C2_RELAY_OPERATOR_CONTEXT_PATH` in operator-side settings. It contains only the normalized
server origin, operator UUID, selected agent UUID, and last task UUID, never credentials or
results. It uses atomic replacement and mode `0600`, with the same POSIX platform requirements
as agent state. Keep it separate from the agent identity and pending-result files.

There is one saved server/operator scope, not a profile collection. Changing the server origin
or operator UUID makes previous selections unavailable; the next context write replaces the
saved scope. Equivalent origins normalize hostname case, trailing slashes, and default ports;
different schemes, hosts, and nondefault ports remain separate. Local `context show` and
`context clear` use the UUID parsed from the credential without contacting the server, so their
success does not prove that the credential is valid or the operator is active.

Malformed, insecure, or symlinked context files are rejected with a sanitized error instead of
being overwritten. Inspect the configured path and permissions; if necessary, remove only the
non-secret context file and select the agent again. Inventory, audit, and grant commands do not
read this file; explicit-agent and all-agent task listings can also bypass it. Concurrent CLI
sessions share this file, with the last successful write winning.

## Task workflows from the CLI (Unreleased)

With the API and enrolled agent running, select the agent and queue one of the existing actions:

```bash
uv run c2-relay-operator agents use <agent_id>
uv run c2-relay-operator tasks create host.hostname --idempotency-key hostname-check-0001
uv run c2-relay-operator tasks wait --timeout 60 --poll-interval 2
uv run c2-relay-operator tasks result
```

`tasks create` accepts only `host.hostname`, `host.current_user`, and `host.operating_system`.
It uses the selected agent unless `--agent-id <agent_id>` is supplied. An explicit target does
not change the selected agent. The API still validates the target's existence and active status;
a saved selection does not bypass these checks. The output is the task object, and its ID becomes
the last task in the current server/operator context. There is no arbitrary command input.

The optional `--idempotency-key` accepts 16-128 ASCII letters, digits, or `.`, `_`, `:`, and `-`,
matching the API's header rules. Reuse the same key, operator, agent, and action when deliberately
retrying the same creation: the API returns the original task, even if it has since completed.
Reusing a key with a different target or action returns HTTP 409. Choose a new key for a new task.
Omitting a key creates a separate task for each successful request. The CLI does not generate,
save, or automatically retry keys. After a lost response, inspect task inventory before retrying;
if the first request used a key, reuse it rather than risk a duplicate.

`tasks wait [task_id]` polls task detail with GET requests until `completed`, `failed`, `expired`,
or `cancelled`. It defaults to the last task, a 60-second polling deadline, and a 2-second interval.
`--timeout` accepts integer seconds from 1 through 3600; `--poll-interval` accepts 1 through 60.
Each poll caps its HTTP timeout to the smaller of the configured request timeout and remaining
wait budget, and sleeps never extend beyond that budget. HTTP timeouts apply to network phases,
not a strict total wall-clock deadline. Connection and HTTP errors stop the command without retries.

Waiting prints the final task object and exits successfully when any terminal status is observed;
this does not imply the action succeeded. Check `status`, then use `tasks result` when a result
exists. Polling timeout or Ctrl-C exits with status 1 and does not cancel the server-side task or
replace the saved last task. Inspect with `tasks show <task_id>` or wait again. Waiting does not
start the agent, renew its lease, or claim work on its behalf.

For a queued cancellation example, stop the agent first so it cannot complete the task immediately:

```bash
uv run c2-relay-operator tasks create host.current_user
uv run c2-relay-operator tasks cancel
uv run c2-relay-operator tasks show
```

`tasks cancel [task_id]` defaults to the last task and calls the existing cancellation endpoint.
Repeated cancellation returns the same cancelled task without duplicate audit events. Completed,
failed, or expired tasks cannot be cancelled (HTTP 409); unknown IDs return HTTP 404. Cancellation
changes server task state, not the running process: it does not guarantee interruption of an action
already executing. Resume the agent when the queued-cancellation check is finished.

Creation and cancellation use POST requests with the operator credential, never agent credentials
or direct database access. Malformed local context prevents these requests. If the API succeeds
but saving context fails, the CLI still prints the task JSON and exits with status 1 with a local
storage warning. Use the returned ID, correct the context path/permissions, and do not interpret
that warning as a failed server request or blindly create another task.

## Enroll and run the agent

For a new identity, open Swagger UI's **Authorize** dialog, enter the operator credential in
**OperatorBearer**, and call
`POST /api/v1/enrollment-grants` with `{}` for the default 15-minute lifetime. Save the returned
`token` as `C2_RELAY_AGENT_ENROLLMENT_TOKEN` in `.env`, then start the agent before it expires.
The CLI commands above are an alternative to these Swagger requests; issuing through both
interfaces creates separate grants. The `c2g.` token is shown once and can enroll only one agent.
The operator can revoke an unused
grant with `POST /api/v1/enrollment-grants/{grant_id}/revoke`.

An existing `agent-state.json` is reused without a grant. Do not remove a working identity just
to repeat enrollment. Once the new agent has saved its identity, clear the consumed enrollment
token from `.env`.

In a second terminal:

```bash
uv run c2-relay-agent
```

After enrollment, confirm that `agent-state.json` exists. On Linux or macOS, its mode must be
owner-only:

```bash
stat -f '%Sp' agent-state.json 2>/dev/null || stat -c '%A' agent-state.json
```

Use the operator-authenticated audit endpoint to confirm one `enrollment_grant.redeemed` event
for the grant and one `agent.enrolled` event for the new agent. Invalid, expired, revoked, or
already consumed grant tokens receive `401`; they do not create additional agents. If the
enrollment response is lost or identity saving fails after server commit, disable the orphaned
agent and issue a new grant rather than retrying the consumed token.

For temporary compatibility with old shared-token enrollment, both server and agent must use
`C2_RELAY_ALLOW_LEGACY_BOOTSTRAP_ENROLLMENT=true` and a high-entropy `C2_RELAY_BOOTSTRAP_TOKEN`
containing at least 32 characters. Leave the agent grant token blank when using that flow.
Prefer a separate one-time grant for each new agent.

Each authenticated check-in refreshes the hostname, operating system, username, agent version,
and architecture shown to operators. `last_seen_at` always comes from the server clock. These host
facts are self-reported inventory, not independently verified evidence.

If result submission is interrupted, the agent temporarily stores `pending-result.json` with the
same owner-only permissions. The file is removed after successful delivery or a permanent stale
result response.
On startup, the agent rejects either existing state file if it is a symlink, is not a regular file,
is owned by another user, or has a mode other than `0600`.

Swagger UI has separate **OperatorBearer** and **AgentBearer** authorization fields. The operator
field accepts the `c2o.` credential; the agent field accepts the credential from `agent-state.json`.
Both can be authorized at the same time, and each route uses only its declared scheme. Agent
authorization is useful for manual agent-request PoCs; normal operator work needs only the
operator field. Enrollment uses its own token header rather than either bearer scheme.
The generated curl examples contain plaintext credentials, so redact them before sharing.

Use **OperatorBearer** for agent inventory, task management, and audit history. Then use the agent
identifier displayed in `agent-state.json` to create one task for each allowlisted action:

```text
host.hostname
host.current_user
host.operating_system
```

For `POST /api/v1/tasks`, set the optional `Idempotency-Key` header to a fresh UUID or another
unique 16-to-128-character value. Retrying the same agent and action with the same key returns the
original task. Reusing that key with a different agent or action returns `409 Conflict`. The
server stores a SHA-256 digest of the key, not its plaintext value.

The running agent should claim and complete each task. Use the operator-authenticated agent and
task read endpoints in Swagger UI to inspect status and stored results. The list endpoints support
bounded `limit` and `offset` pagination plus status filters; tasks can also be filtered by agent.
Use `POST /api/v1/tasks/{task_id}/cancel` to withdraw a queued or claimed task. Repeating the
request is safe; completed, failed, or expired tasks return a conflict instead of being rewritten.

Use the operator-authenticated `GET /api/v1/audit-events` endpoint to inspect successful state
changes. It supports bounded pagination and filters for event type, operator, agent, and task IDs.
Routine check-ins with unchanged metadata do not add rows. Audit responses deliberately omit
credentials, host metadata, action output, and error details.

For a local persistence cross-check without printing credential digests:

```bash
sqlite3 c2-relay.db \
  "SELECT id, status, updated_at FROM tasks ORDER BY created_at;"
sqlite3 c2-relay.db \
  "SELECT task_id, status, completed_at FROM task_results ORDER BY completed_at;"
```

The operator-authenticated `POST /api/v1/agents/{agent_id}/disable` endpoint can revoke an agent.
Afterward, that agent's credential must receive `401` and task creation for it must receive `409`.

Stop the agent and server with `Ctrl-C`, restart both, and confirm the agent reuses its existing
identity rather than enrolling again.

If enrollment or an authenticated agent request receives `401` or `403`, the agent reports the
HTTP status with a credential-free error on stderr and exits with status 1. Enrollment errors
point to enrollment credentials and server configuration; later authentication errors point to
the saved identity and agent status. The message omits raw server responses and credentials.
The identity and any pending-result file are preserved for inspection or recovery. Normal
signal-driven shutdown still completes successfully; transient network/server failures retain
the existing backoff behavior.

## Release checks

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest
uv lock --check
uv build
```

Expected artifacts are a wheel and source distribution under `dist/`. Build artifacts, local
configuration, the database, and agent identity are excluded from Git.
