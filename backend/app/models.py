from __future__ import annotations

from enum import Enum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field


class IntegrationChannel(str, Enum):
    HTTP_SERVICE = "http_service"
    ODATA = "odata"
    COM = "com"


class TrainingStatus(str, Enum):
    IDLE = "idle"
    QUEUED = "queued"
    RUNNING = "running"
    READY = "ready"
    FAILED = "failed"


class DiscoveryStatus(str, Enum):
    IDLE = "idle"
    RUNNING = "running"
    READY = "ready"
    PARTIAL = "partial"
    FAILED = "failed"


class JobStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class CommandStatus(str, Enum):
    ACCEPTED = "accepted"
    CONFIRMATION_REQUIRED = "confirmation_required"
    EXECUTED = "executed"
    REJECTED = "rejected"


class SupportedIntent(str, Enum):
    POST_PAYROLL = "post_payroll"
    CREATE_VACATION = "create_vacation"
    EXECUTE_BANK_OPERATION = "execute_bank_operation"
    UNKNOWN = "unknown"


class ScenarioAvailability(str, Enum):
    READY = "ready"
    PARTIAL = "partial"
    UNAVAILABLE = "unavailable"


class VoiceScenario(BaseModel):
    id: str
    name: str
    description: str
    intent: SupportedIntent
    availability: ScenarioAvailability
    reason: str = ""
    sample_commands: list[str] = Field(default_factory=list)
    matched_objects: list[str] = Field(default_factory=list)


class UserRole(str, Enum):
    OWNER = "owner"
    MEMBER = "member"


class RegisterRequest(BaseModel):
    tenant_id: str
    email: str
    password: str
    full_name: str = ""


class LoginRequest(BaseModel):
    tenant_id: str
    email: str
    password: str


class UserAccount(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    tenant_id: str
    email: str
    full_name: str = ""
    role: UserRole = UserRole.OWNER
    password_hash: str
    is_active: bool = True
    created_at: str
    updated_at: str


class UserPublic(BaseModel):
    id: str
    tenant_id: str
    email: str
    full_name: str = ""
    role: UserRole
    is_active: bool = True
    created_at: str
    updated_at: str


class AuthSession(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_at: str
    user: UserPublic


class ConnectionCreateRequest(BaseModel):
    name: str
    base_url: str
    infobase_name: str = ""
    channel: IntegrationChannel
    service_path: str = "/hs/voice_assistant/command"
    username: str = ""
    password: str = ""
    api_token: str = ""
    agent_endpoint: str = ""


class OneCConnection(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    tenant_id: str = "legacy"
    name: str
    base_url: str
    infobase_name: str = ""
    channel: IntegrationChannel
    service_path: str = "/hs/voice_assistant/command"
    username: str = ""
    password: str = ""
    api_token: str = ""
    agent_endpoint: str = ""
    created_at: str
    updated_at: str
    training_status: TrainingStatus = TrainingStatus.IDLE
    training_summary: str = ""
    learned_skills: list[str] = Field(default_factory=list)
    discovery_status: DiscoveryStatus = DiscoveryStatus.IDLE
    discovery_summary: str = ""
    discovery_report: dict[str, Any] = Field(default_factory=dict)
    standard_voice_scenarios: list[VoiceScenario] = Field(default_factory=list)
    last_discovery_at: str | None = None


class TrainingJob(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    tenant_id: str = "legacy"
    connection_id: str
    status: JobStatus = JobStatus.QUEUED
    progress: int = 0
    stage: str = "queued"
    logs: list[str] = Field(default_factory=list)
    created_at: str
    updated_at: str


class VoiceCommandRequest(BaseModel):
    connection_id: str
    command_text: str = ""
    confirm_action_id: str | None = None


class PendingAction(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    tenant_id: str = "legacy"
    connection_id: str
    intent: SupportedIntent
    command_text: str
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: str


class VoiceCommandResponse(BaseModel):
    status: CommandStatus
    intent: SupportedIntent
    message: str
    action_id: str | None = None
    onec_result: dict[str, Any] | None = None
