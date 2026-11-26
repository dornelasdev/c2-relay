from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock
from uuid import UUID

import httpx2
import pytest

from c2_relay.cli.client import OperatorClient
from c2_relay.cli.tasks import OperatorTaskError, _wait_for_task
from c2_relay.models import AgentId, HostnameAction, Task, TaskId, TaskStatus

NOW = datetime(2026, 11, 26, tzinfo=UTC)
TASK_ID = TaskId(UUID(int=1))
TASK = Task(
    id=TASK_ID,
    agent_id=AgentId(UUID(int=2)),
    action=HostnameAction(),
    created_at=NOW,
    updated_at=NOW,
)


class Clock:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    clock = Clock()
    monkeypatch.setattr("c2_relay.cli.tasks.monotonic", clock.monotonic)
    monkeypatch.setattr("c2_relay.cli.tasks.sleep", clock.sleep)
    return clock


@pytest.mark.parametrize(
    "terminal", [TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.EXPIRED, TaskStatus.CANCELLED]
)
def test_wait_polls_until_any_terminal_status_without_mutating_the_task(
    clock: Clock, terminal: TaskStatus
) -> None:
    client = MagicMock(spec=OperatorClient)
    claimed = TASK.model_copy(
        update={"status": TaskStatus.CLAIMED, "lease_expires_at": NOW + timedelta(seconds=30)}
    )
    finished = TASK.model_copy(update={"status": terminal})
    client.get_task.side_effect = [
        TASK,
        claimed,
        TASK.model_copy(update={"status": TaskStatus.RUNNING}),
        finished,
    ]
    assert (
        _wait_for_task(client, TASK_ID, timeout=10, poll_interval=2, request_timeout=10) == finished
    )
    assert clock.sleeps == [2, 2, 2]
    assert [call.kwargs["timeout"] for call in client.get_task.call_args_list] == [10, 8, 6, 4]
    client.create_task.assert_not_called()
    client.cancel_task.assert_not_called()


def test_wait_timeout_bounds_sleep_and_leaves_the_task_untouched(clock: Clock) -> None:
    client = MagicMock(spec=OperatorClient)
    client.get_task.return_value = TASK
    with pytest.raises(OperatorTaskError, match="Timed out.*No cancellation"):
        _wait_for_task(client, TASK_ID, timeout=3, poll_interval=2, request_timeout=1)
    assert clock.sleeps == [2, 1]
    assert clock.now == 3
    assert client.get_task.call_count == 2
    assert all(call.kwargs["timeout"] == 1 for call in client.get_task.call_args_list)
    client.cancel_task.assert_not_called()


def test_slow_poll_does_not_add_a_full_sleep_after_the_deadline(clock: Clock) -> None:
    client = MagicMock(spec=OperatorClient)

    def get_task(**kwargs: object) -> Task:
        clock.now += 4
        return TASK

    client.get_task.side_effect = get_task
    with pytest.raises(OperatorTaskError, match="Timed out"):
        _wait_for_task(client, TASK_ID, timeout=3, poll_interval=2, request_timeout=10)
    assert clock.sleeps == [0]
    client.get_task.assert_called_once_with(task_id=TASK_ID, timeout=3)


def test_wait_rejects_a_response_for_another_task(clock: Clock) -> None:
    client = MagicMock(spec=OperatorClient)
    client.get_task.return_value = TASK.model_copy(update={"id": TaskId(UUID(int=42))})
    with pytest.raises(OperatorTaskError, match="different task"):
        _wait_for_task(client, TASK_ID, timeout=3, poll_interval=2, request_timeout=10)
    assert clock.sleeps == []


def test_wait_does_not_retry_a_connection_failure(clock: Clock) -> None:
    client = MagicMock(spec=OperatorClient)
    client.get_task.side_effect = httpx2.ConnectError("private-secret")
    with pytest.raises(httpx2.ConnectError):
        _wait_for_task(client, TASK_ID, timeout=3, poll_interval=2, request_timeout=10)
    assert client.get_task.call_count == 1
    assert clock.sleeps == []
