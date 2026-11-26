"""Operator task workflows over the authenticated API."""

import argparse
from time import monotonic, sleep

from c2_relay.api.schemas import TaskCreateRequest
from c2_relay.cli.client import OperatorClient
from c2_relay.cli.context import OperatorContextError, OperatorContextStore
from c2_relay.models import AgentId, DomainModel, OperatorId, Task, TaskId, TaskStatus

_TERMINAL_STATUSES = frozenset(
    {TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.EXPIRED, TaskStatus.CANCELLED}
)


class OperatorTaskError(RuntimeError):
    """A task command could not complete safely."""


def _check_task_id(received: TaskId, expected: TaskId) -> None:
    if received != expected:
        raise OperatorTaskError("API returned a different task. Operator context was not changed.")


def _wait_for_task(
    client: OperatorClient,
    task_id: TaskId,
    *,
    timeout: int,
    poll_interval: int,
    request_timeout: float,
) -> Task:
    deadline = monotonic() + timeout
    while True:
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise OperatorTaskError(
                "Timed out waiting for task. No cancellation was requested; inspect its status."
            )
        task = client.get_task(task_id=task_id, timeout=min(request_timeout, remaining))
        _check_task_id(task.id, task_id)
        if task.status in _TERMINAL_STATUSES:
            return task
        sleep(min(poll_interval, max(0, deadline - monotonic())))


def run_task_command(
    arguments: argparse.Namespace,
    client: OperatorClient,
    store: OperatorContextStore,
    server_url: str,
    operator_id: OperatorId,
    *,
    request_timeout: float,
) -> DomainModel:
    if arguments.task_command == "list":
        agent_id = None
        if arguments.agent_id is not None:
            agent_id = AgentId(arguments.agent_id)
        elif not arguments.all_agents:
            agent_id = store.load(server_url, operator_id).selected_agent_id
        return client.list_tasks(
            agent_id=agent_id,
            status=arguments.status,
            limit=arguments.limit,
            offset=arguments.offset,
        )

    context = store.load(server_url, operator_id)
    response: DomainModel
    task_id: TaskId | None
    if arguments.task_command == "create":
        agent_id = (
            AgentId(arguments.agent_id)
            if arguments.agent_id is not None
            else context.selected_agent_id
        )
        if agent_id is None:
            raise OperatorTaskError(
                "No selected agent for this server/operator. Use agents use or supply --agent-id."
            )
        request = TaskCreateRequest.model_validate(
            {"agent_id": agent_id, "action": {"kind": arguments.action}}
        )
        task = client.create_task(request, idempotency_key=arguments.idempotency_key)
        if task.agent_id != request.agent_id or task.action != request.action:
            raise OperatorTaskError(
                "API returned a different target or action. Context was not changed; "
                "inspect task inventory before retrying creation."
            )
        task_id = task.id
        response = task
    else:
        task_id = (
            TaskId(arguments.task_id) if arguments.task_id is not None else context.last_task_id
        )
        if task_id is None:
            raise OperatorTaskError(
                "No last task for this server/operator. Supply a task UUID first."
            )
        if arguments.task_command == "result":
            stored = client.get_task_result(task_id=task_id)
            _check_task_id(stored.item.result.task_id, task_id)
            response = stored
        else:
            if arguments.task_command == "cancel":
                task = client.cancel_task(task_id=task_id)
                if task.status is not TaskStatus.CANCELLED:
                    raise OperatorTaskError(
                        "API did not confirm cancellation. Inspect task status before retrying."
                    )
            elif arguments.task_command == "wait":
                task = _wait_for_task(
                    client,
                    task_id,
                    timeout=arguments.timeout,
                    poll_interval=arguments.poll_interval,
                    request_timeout=request_timeout,
                )
            else:
                task = client.get_task(task_id=task_id)
            _check_task_id(task.id, task_id)
            response = task

    try:
        store.save(context.model_copy(update={"last_task_id": task_id}))
    except OperatorContextError:
        # A local write failure must not hide a task already created or cancelled on the server.
        print(response.model_dump_json(indent=2))
        raise OperatorTaskError(
            "API request succeeded, but local context could not be saved. "
            "Use the task ID in the JSON output; do not assume the request failed."
        ) from None
    return response
