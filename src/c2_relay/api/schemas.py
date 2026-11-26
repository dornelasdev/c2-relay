"""Transport-specific request and response contracts."""

from typing import Annotated

from pydantic import ConfigDict, Field

from c2_relay.models import (
    ActionFailure,
    ActionRequest,
    ActionSuccess,
    AgentId,
    AgentMetadata,
    AuditEvent,
    DomainModel,
    EnrollmentGrant,
    EnrollmentGrantStatus,
    RegisteredAgent,
    StoredActionResult,
    Task,
    UtcDateTime,
)


class TransportModel(DomainModel):
    """JSON-facing model that parses wire primitives into strict domain types."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=False, str_strip_whitespace=True)


class EnrollmentRequest(AgentMetadata):
    model_config = TransportModel.model_config


class EnrollmentResponse(DomainModel):
    agent_id: AgentId
    credential: Annotated[str, Field(min_length=32, max_length=128)]


class EnrollmentGrantCreateRequest(TransportModel):
    expires_in_seconds: Annotated[int, Field(ge=60, le=86_400)] = 900


class EnrollmentGrantIssueResponse(DomainModel):
    grant: EnrollmentGrant
    token: Annotated[str, Field(min_length=72, max_length=172)]


class EnrollmentGrantSummary(EnrollmentGrant):
    status: EnrollmentGrantStatus


class EnrollmentGrantListResponse(DomainModel):
    items: tuple[EnrollmentGrantSummary, ...]
    total: int
    limit: int
    offset: int
    evaluated_at: UtcDateTime


class CheckInRequest(AgentMetadata):
    model_config = TransportModel.model_config


class CheckInResponse(DomainModel):
    agent_id: AgentId
    accepted: bool = True


class TaskCreateRequest(TransportModel):
    agent_id: AgentId
    action: ActionRequest


class TaskResponse(DomainModel):
    task: Task | None


class AgentListResponse(DomainModel):
    items: tuple[RegisteredAgent, ...]
    total: int
    limit: int
    offset: int


class AuditEventListResponse(DomainModel):
    items: tuple[AuditEvent, ...]
    total: int
    limit: int
    offset: int


class TaskListResponse(DomainModel):
    items: tuple[Task, ...]
    total: int
    limit: int
    offset: int


class StoredResultResponse(DomainModel):
    item: StoredActionResult


class HealthResponse(DomainModel):
    status: str = "ok"


class ActionSuccessSubmission(ActionSuccess):
    model_config = TransportModel.model_config


class ActionFailureSubmission(ActionFailure):
    model_config = TransportModel.model_config


ActionResultSubmission = Annotated[
    ActionSuccessSubmission | ActionFailureSubmission,
    Field(discriminator="status"),
]
