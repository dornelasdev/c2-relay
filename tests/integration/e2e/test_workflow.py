import json
from datetime import UTC, datetime
from pathlib import Path
from threading import Event
from unittest.mock import MagicMock, patch
from uuid import UUID

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from pydantic import SecretStr
from starlette.exceptions import StarletteDeprecationWarning

from c2_relay import __version__
from c2_relay.agent.actions import ActionRegistry
from c2_relay.agent.client import RelayClient
from c2_relay.agent.identity import IdentityStore
from c2_relay.agent.results import PendingResultStore
from c2_relay.agent.runtime import AgentRuntime
from c2_relay.api import create_app
from c2_relay.cli.client import OperatorClient
from c2_relay.cli.operators import main as operator_main
from c2_relay.core.config import Settings
from c2_relay.db.schema import Base
from c2_relay.db.session import create_database_engine, create_session_factory
from c2_relay.db.uow import UnitOfWork
from c2_relay.models import AgentMetadata, TaskId, TaskStatus
from c2_relay.services.operators import OperatorService

NOW = datetime(2026, 1, 2, 12, tzinfo=UTC)
OPERATOR_UUID = UUID("30000000-0000-4000-8000-000000000001")
OPERATOR_CREDENTIAL = f"c2o.{OPERATOR_UUID}.{'o' * 32}"


def test_assembled_agent_server_workflow(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'workflow.db'}"
    migration_config = Config("alembic.ini")
    migration_config.attributes["database_url"] = database_url
    command.upgrade(migration_config, "head")

    engine = create_database_engine(database_url)
    factory = create_session_factory(engine)
    OperatorService(
        factory,
        clock=lambda: NOW,
        id_factory=lambda: OPERATOR_UUID,
        credential_factory=lambda operator_id: SecretStr(OPERATOR_CREDENTIAL),
    ).provision("Workflow Operator")
    settings = Settings(
        database_url=database_url,
        bootstrap_token=None,
        operator_context_path=tmp_path / "operator-context.json",
    )
    app = create_app(
        settings,
        factory,
        clock=lambda: NOW,
    )
    identity_store = IdentityStore(tmp_path / "agent-state.json")

    with TestClient(app) as operator_client:
        grant_response = operator_client.post(
            "/api/v1/enrollment-grants",
            headers={"Authorization": f"Bearer {OPERATOR_CREDENTIAL}"},
            json={},
        )
        assert grant_response.status_code == 201
        relay_client = RelayClient("http://testserver", timeout=1, client=operator_client)
        runtime = AgentRuntime(
            relay_client,
            identity_store,
            PendingResultStore(tmp_path / "pending-result.json"),
            ActionRegistry(),
            enrollment_token=SecretStr(grant_response.json()["token"]),
            poll_interval=1,
            max_backoff=2,
            metadata_factory=lambda: AgentMetadata(
                hostname="relay-host",
                operating_system="Linux",
                username="operator",
                agent_version="0.2.0",
            ),
            clock=lambda: NOW,
        )

        stopped = MagicMock(spec=Event)
        stopped.is_set.side_effect = [False, True]
        runtime.run(stopped)
        identity = identity_store.load()
        assert identity is not None
        replay = operator_client.post(
            "/api/v1/agents/enroll",
            headers={"X-Enrollment-Token": grant_response.json()["token"]},
            json={
                "hostname": "second-host",
                "operating_system": "Linux",
                "username": "operator",
                "agent_version": "0.2.1",
            },
        )
        assert replay.status_code == 401

        task_response = operator_client.post(
            "/api/v1/tasks",
            headers={"Authorization": f"Bearer {OPERATOR_CREDENTIAL}"},
            json={"agent_id": str(identity.agent_id), "action": {"kind": "host.hostname"}},
        )
        assert task_response.status_code == 201
        task_id = TaskId(UUID(task_response.json()["id"]))

        runtime.run_once(identity)

        cli_settings = settings.model_copy(
            update={"operator_credential": SecretStr(OPERATOR_CREDENTIAL)}
        )
        audit_before = operator_client.get(
            "/api/v1/audit-events", headers={"Authorization": f"Bearer {OPERATOR_CREDENTIAL}"}
        ).json()["total"]

        def connected_client(
            server_url: str, credential: SecretStr, *, timeout: float
        ) -> OperatorClient:
            return OperatorClient(server_url, credential, timeout=timeout, client=operator_client)

        with (
            patch("c2_relay.cli.operators.get_settings", return_value=cli_settings),
            patch("c2_relay.cli.operators.OperatorClient", side_effect=connected_client),
            patch("c2_relay.cli.operators.create_database_engine") as local_database,
        ):
            operator_main(["agents", "list", "--status", "active"])
            agents = json.loads(capsys.readouterr().out)
            assert agents["total"] == 1
            assert agents["items"][0]["id"] == str(identity.agent_id)
            assert "credential" not in agents["items"][0]

            operator_main(["agents", "use", str(identity.agent_id)])
            context = json.loads(capsys.readouterr().out)
            assert context["selected_agent_id"] == str(identity.agent_id)
            assert context["last_task_id"] is None

            operator_main(
                [
                    "tasks",
                    "list",
                    "--status",
                    "completed",
                    "--limit",
                    "1",
                ]
            )
            tasks = json.loads(capsys.readouterr().out)
            assert tasks["total"] == tasks["limit"] == 1
            assert tasks["items"][0]["id"] == str(task_id)

            operator_main(["tasks", "show", str(task_id)])
            task = json.loads(capsys.readouterr().out)
            assert task["id"] == str(task_id)
            assert task["status"] == "completed"

            operator_main(["tasks", "result"])
            result = json.loads(capsys.readouterr().out)["item"]
            assert result["result"]["task_id"] == str(task_id)
            assert result["result"]["output"]["kind"] == "host.hostname"
            assert result["received_at"]

            operator_main(["context", "show"])
            assert json.loads(capsys.readouterr().out)["last_task_id"] == str(task_id)
            operator_main(["tasks", "show"])
            assert json.loads(capsys.readouterr().out)["id"] == str(task_id)
            operator_main(["context", "clear"])
            cleared = json.loads(capsys.readouterr().out)
            assert cleared["selected_agent_id"] is cleared["last_task_id"] is None

            operator_main(
                ["audit", "list", "--task-id", str(task_id), "--event-type", "task.completed"]
            )
            audit = json.loads(capsys.readouterr().out)
            assert audit["total"] == 1
            assert audit["items"][0]["task_id"] == str(task_id)

            operator_main(
                ["audit", "list", "--enrollment-grant-id", grant_response.json()["grant"]["id"]]
            )
            assert json.loads(capsys.readouterr().out)["total"] == 2

            wrong_credential = SecretStr(f"c2o.{OPERATOR_UUID}.{'z' * 32}")
            with (
                patch(
                    "c2_relay.cli.operators.get_settings",
                    return_value=cli_settings.model_copy(
                        update={"operator_credential": wrong_credential}
                    ),
                ),
                pytest.raises(SystemExit) as error,
            ):
                operator_main(["agents", "list"])
            assert error.value.code == 1
            rejected = capsys.readouterr()
            assert "HTTP 401" in rejected.err
            assert wrong_credential.get_secret_value() not in rejected.err + rejected.out
            local_database.assert_not_called()

        audit_after = operator_client.get(
            "/api/v1/audit-events", headers={"Authorization": f"Bearer {OPERATOR_CREDENTIAL}"}
        ).json()["total"]
        assert audit_after == audit_before

        with (
            patch("c2_relay.cli.operators.get_settings", return_value=cli_settings),
            patch("c2_relay.cli.operators.OperatorClient", side_effect=connected_client),
            patch("c2_relay.cli.operators.create_database_engine") as local_database,
        ):
            operator_main(["agents", "use", str(identity.agent_id)])
            capsys.readouterr()
            create_arguments = [
                "tasks",
                "create",
                "host.hostname",
                "--idempotency-key",
                "workflow-task-12345",
            ]
            operator_main(create_arguments)
            created = json.loads(capsys.readouterr().out)
            assert created["status"] == "queued"
            assert created["agent_id"] == str(identity.agent_id)
            operator_main(create_arguments)
            assert json.loads(capsys.readouterr().out)["id"] == created["id"]
            with pytest.raises(SystemExit) as error:
                operator_main(
                    [
                        "tasks",
                        "create",
                        "host.current_user",
                        "--idempotency-key",
                        "workflow-task-12345",
                    ]
                )
            assert error.value.code == 1
            assert "HTTP 409" in capsys.readouterr().err

            runtime.run_once(identity)
            # The in-process transport cannot enforce network timeouts; those are tested separately.
            with pytest.warns(StarletteDeprecationWarning, match="timeout.*TestClient"):
                operator_main(["tasks", "wait"])
            finished = json.loads(capsys.readouterr().out)
            assert finished["id"] == created["id"]
            assert finished["status"] == "completed"
            operator_main(["tasks", "result"])
            assert json.loads(capsys.readouterr().out)["item"]["result"]["task_id"] == created["id"]
            operator_main(
                ["audit", "list", "--task-id", created["id"], "--event-type", "task.created"]
            )
            assert json.loads(capsys.readouterr().out)["total"] == 1

            operator_main(["tasks", "create", "host.current_user"])
            cancelled_id = json.loads(capsys.readouterr().out)["id"]
            for _ in range(2):
                operator_main(["tasks", "cancel"])
                cancelled = json.loads(capsys.readouterr().out)
                assert cancelled["id"] == cancelled_id
                assert cancelled["status"] == "cancelled"
            operator_main(
                ["audit", "list", "--task-id", cancelled_id, "--event-type", "task.cancelled"]
            )
            assert json.loads(capsys.readouterr().out)["total"] == 1
            assert relay_client.next_task(identity.agent_id, identity.credential) is None
            local_database.assert_not_called()

    with UnitOfWork(factory) as uow:
        persisted_task = uow.tasks.get(task_id)
        persisted_result = uow.results.get(task_id)

    assert persisted_task is not None
    assert persisted_task.status is TaskStatus.COMPLETED
    assert persisted_result is not None
    assert persisted_result.status == "completed"
    assert not (tmp_path / "pending-result.json").exists()
    engine.dispose()


def test_openapi_describes_versioned_routes_and_separate_bearer_authentication(
    tmp_path: Path,
) -> None:
    settings = Settings(database_url=f"sqlite+pysqlite:///{tmp_path / 'openapi.db'}")

    with TestClient(create_app(settings)) as client:
        schema = client.get("/openapi.json").json()

    assert schema["info"]["version"] == __version__
    assert "/api/v1/agents/{agent_id}/tasks/next" in schema["paths"]
    schemes = schema["components"]["securitySchemes"]
    assert set(schemes) == {"OperatorBearer", "AgentBearer"}
    for scheme in schemes.values():
        assert scheme["type"] == "http"
        assert scheme["scheme"] == "bearer"
        assert scheme["description"]
    operator_routes = (
        ("/api/v1/agents", "get"),
        ("/api/v1/agents/{agent_id}", "get"),
        ("/api/v1/agents/{agent_id}/disable", "post"),
        ("/api/v1/tasks", "get"),
        ("/api/v1/tasks", "post"),
        ("/api/v1/tasks/{task_id}", "get"),
        ("/api/v1/tasks/{task_id}/result", "get"),
        ("/api/v1/tasks/{task_id}/cancel", "post"),
        ("/api/v1/enrollment-grants", "post"),
        ("/api/v1/enrollment-grants", "get"),
        ("/api/v1/enrollment-grants/{grant_id}/revoke", "post"),
        ("/api/v1/audit-events", "get"),
    )
    agent_routes = (
        ("/api/v1/agents/{agent_id}/check-ins", "post"),
        ("/api/v1/agents/{agent_id}/tasks/next", "get"),
        ("/api/v1/agents/{agent_id}/results", "post"),
    )
    public_routes = (("/api/v1/health", "get"), ("/api/v1/agents/enroll", "post"))
    for path, method in operator_routes:
        assert schema["paths"][path][method]["security"] == [{"OperatorBearer": []}]
    for path, method in agent_routes:
        assert schema["paths"][path][method]["security"] == [{"AgentBearer": []}]
    for path, method in public_routes:
        assert not schema["paths"][path][method].get("security")
    task_operation = schema["paths"]["/api/v1/tasks"]["post"]
    assert task_operation["security"] == [{"OperatorBearer": []}]
    [idempotency_parameter] = task_operation["parameters"]
    assert idempotency_parameter["name"] == "Idempotency-Key"
    assert idempotency_parameter["in"] == "header"
    assert idempotency_parameter["required"] is False
    key_schema = idempotency_parameter["schema"]["anyOf"][0]
    assert key_schema["minLength"] == 16
    assert key_schema["maxLength"] == 128
    assert key_schema["pattern"] == r"^[A-Za-z0-9._:-]+$"


def test_operator_cli_issues_and_revokes_grants_through_api(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    url = f"sqlite+pysqlite:///{tmp_path / 'operator-cli.db'}"
    engine = create_database_engine(url)
    try:
        Base.metadata.create_all(engine)
        factory = create_session_factory(engine)
        OperatorService(
            factory,
            clock=lambda: NOW,
            id_factory=lambda: OPERATOR_UUID,
            credential_factory=lambda operator_id: SecretStr(OPERATOR_CREDENTIAL),
        ).provision("CLI Operator")
        settings = Settings(
            database_url=url,
            operator_credential=SecretStr(OPERATOR_CREDENTIAL),
        )
        with TestClient(create_app(settings, factory, clock=lambda: NOW)) as api:

            def connected_client(
                server_url: str, credential: SecretStr, *, timeout: float
            ) -> OperatorClient:
                return OperatorClient(server_url, credential, timeout=timeout, client=api)

            with (
                patch("c2_relay.cli.operators.get_settings", return_value=settings),
                patch("c2_relay.cli.operators.OperatorClient", side_effect=connected_client),
                patch("c2_relay.cli.operators.create_database_engine") as local_database,
            ):
                operator_main(["grants", "issue", "--expires-in", "120"])
                issued_output = capsys.readouterr().out
                issued = json.loads(issued_output)
                grant_id = issued["grant"]["id"]
                assert issued["token"].startswith(f"c2g.{grant_id}.")
                assert OPERATOR_CREDENTIAL not in issued_output

                operator_main(
                    ["grants", "list", "--status", "pending", "--issued-by", str(OPERATOR_UUID)]
                )
                inventory_output = capsys.readouterr().out
                inventory = json.loads(inventory_output)
                assert inventory["total"] == 1
                assert inventory["items"][0]["id"] == grant_id
                assert inventory["items"][0]["status"] == "pending"
                assert "token" not in inventory_output
                assert "digest" not in inventory_output

                operator_main(["grants", "revoke", grant_id])
                revoked = json.loads(capsys.readouterr().out)
                assert revoked["id"] == grant_id
                assert revoked["revoked_by_operator_id"] == str(OPERATOR_UUID)
                assert revoked["revoked_at"] is not None
                operator_main(["grants", "revoke", grant_id])
                assert json.loads(capsys.readouterr().out) == revoked
                operator_main(["grants", "list", "--status", "revoked"])
                inventory = json.loads(capsys.readouterr().out)
                assert inventory["total"] == 1
                assert inventory["items"][0]["id"] == grant_id
                assert inventory["evaluated_at"] == NOW.isoformat().replace("+00:00", "Z")
                local_database.assert_not_called()

            audit = api.get(
                "/api/v1/audit-events",
                headers={"Authorization": f"Bearer {OPERATOR_CREDENTIAL}"},
                params={"enrollment_grant_id": grant_id},
            )
            assert audit.json()["total"] == 2
            assert sorted(event["event_type"] for event in audit.json()["items"]) == [
                "enrollment_grant.issued",
                "enrollment_grant.revoked",
            ]
            assert issued["token"] not in audit.text
    finally:
        engine.dispose()
