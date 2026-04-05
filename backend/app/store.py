from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from typing import Any

from app.models import (
    DiscoveryStatus,
    JobStatus,
    OneCConnection,
    TrainingJob,
    TrainingStatus,
    UserAccount,
    VoiceScenario,
)


def utc_now_iso() -> str:
    return datetime.now(tz=timezone.utc).isoformat()


class StateStore:
    def __init__(self, state_path: Path) -> None:
        self._state_path = state_path
        self._lock = Lock()
        self._state_path.parent.mkdir(parents=True, exist_ok=True)
        if not self._state_path.exists() or self._state_path.stat().st_size == 0:
            self._write_state(self._default_state())

    def create_connection(self, connection: OneCConnection) -> OneCConnection:
        with self._lock:
            state = self._read_state()
            state["connections"].append(connection.model_dump(mode="json"))
            self._write_state(state)
        return connection

    def create_user(self, user: UserAccount) -> UserAccount:
        with self._lock:
            state = self._read_state()
            state["users"].append(user.model_dump(mode="json"))
            self._write_state(state)
        return user

    def list_users(self, tenant_id: str) -> list[UserAccount]:
        with self._lock:
            state = self._read_state()
        scoped = self._filter_by_tenant(state.get("users", []), tenant_id)
        return [UserAccount.model_validate(item) for item in scoped]

    def get_user_by_email(self, tenant_id: str, email: str) -> UserAccount | None:
        normalized = (email or "").strip().lower()
        for user in self.list_users(tenant_id):
            if user.email.strip().lower() == normalized:
                return user
        return None

    def get_user_by_id(self, tenant_id: str, user_id: str) -> UserAccount | None:
        for user in self.list_users(tenant_id):
            if user.id == user_id:
                return user
        return None

    def list_connections(self, tenant_id: str) -> list[OneCConnection]:
        with self._lock:
            state = self._read_state()
        scoped = self._filter_by_tenant(state.get("connections", []), tenant_id)
        return [OneCConnection.model_validate(item) for item in scoped]

    def get_connection(self, tenant_id: str, connection_id: str) -> OneCConnection | None:
        for connection in self.list_connections(tenant_id):
            if connection.id == connection_id:
                return connection
        return None

    def update_connection(self, connection: OneCConnection) -> None:
        with self._lock:
            state = self._read_state()
            updated: list[dict[str, Any]] = []
            for raw in state.get("connections", []):
                if raw.get("id") == connection.id and raw.get("tenant_id") == connection.tenant_id:
                    updated.append(connection.model_dump(mode="json"))
                else:
                    updated.append(raw)
            state["connections"] = updated
            self._write_state(state)

    def create_training_job(self, job: TrainingJob) -> TrainingJob:
        with self._lock:
            state = self._read_state()
            state["training_jobs"].append(job.model_dump(mode="json"))
            self._write_state(state)
        return job

    def update_training_job(self, job: TrainingJob) -> None:
        with self._lock:
            state = self._read_state()
            updated: list[dict[str, Any]] = []
            for raw in state.get("training_jobs", []):
                if raw.get("id") == job.id:
                    updated.append(job.model_dump(mode="json"))
                else:
                    updated.append(raw)
            state["training_jobs"] = updated
            self._write_state(state)

    def get_training_job(self, tenant_id: str, job_id: str) -> TrainingJob | None:
        with self._lock:
            state = self._read_state()
        scoped = self._filter_by_tenant(state.get("training_jobs", []), tenant_id)
        for raw in scoped:
            if raw.get("id") == job_id:
                return TrainingJob.model_validate(raw)
        return None

    def list_training_jobs(self, tenant_id: str, connection_id: str | None = None) -> list[TrainingJob]:
        with self._lock:
            state = self._read_state()
        scoped = self._filter_by_tenant(state.get("training_jobs", []), tenant_id)
        jobs = [TrainingJob.model_validate(item) for item in scoped]
        if connection_id:
            jobs = [job for job in jobs if job.connection_id == connection_id]
        return sorted(jobs, key=lambda j: j.created_at, reverse=True)

    def mark_connection_training(
        self,
        tenant_id: str,
        connection_id: str,
        training_status: TrainingStatus,
        training_summary: str = "",
        learned_skills: list[str] | None = None,
    ) -> None:
        connection = self.get_connection(tenant_id, connection_id)
        if connection is None:
            return
        connection.training_status = training_status
        connection.training_summary = training_summary
        if learned_skills is not None:
            connection.learned_skills = learned_skills
        connection.updated_at = utc_now_iso()
        self.update_connection(connection)

    def mark_connection_discovery(
        self,
        tenant_id: str,
        connection_id: str,
        discovery_status: DiscoveryStatus,
        discovery_summary: str = "",
        discovery_report: dict[str, Any] | None = None,
        standard_voice_scenarios: list[VoiceScenario] | None = None,
        update_timestamp: bool = True,
    ) -> None:
        connection = self.get_connection(tenant_id, connection_id)
        if connection is None:
            return
        connection.discovery_status = discovery_status
        connection.discovery_summary = discovery_summary
        if discovery_report is not None:
            connection.discovery_report = discovery_report
        if standard_voice_scenarios is not None:
            connection.standard_voice_scenarios = standard_voice_scenarios
            connection.learned_skills = [item.name for item in standard_voice_scenarios if item.availability.value != "unavailable"]
        if update_timestamp:
            connection.last_discovery_at = utc_now_iso()
        connection.updated_at = utc_now_iso()
        self.update_connection(connection)

    def mark_job_state(
        self,
        tenant_id: str,
        job_id: str,
        status: JobStatus,
        progress: int,
        stage: str,
        log_line: str | None = None,
    ) -> TrainingJob | None:
        job = self.get_training_job(tenant_id, job_id)
        if job is None:
            return None
        job.status = status
        job.progress = max(0, min(100, progress))
        job.stage = stage
        if log_line:
            job.logs.append(log_line)
        job.updated_at = utc_now_iso()
        self.update_training_job(job)
        return job

    def _read_state(self) -> dict[str, Any]:
        default_state = self._default_state()
        try:
            with self._state_path.open("r", encoding="utf-8") as handle:
                payload = json.load(handle)
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            self._write_state(default_state)
            return default_state
        if not isinstance(payload, dict):
            self._write_state(default_state)
            return default_state
        if "connections" not in payload or not isinstance(payload.get("connections"), list):
            payload["connections"] = []
        if "training_jobs" not in payload or not isinstance(payload.get("training_jobs"), list):
            payload["training_jobs"] = []
        if "users" not in payload or not isinstance(payload.get("users"), list):
            payload["users"] = []
        return payload

    def _write_state(self, payload: dict[str, Any]) -> None:
        with self._state_path.open("w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)

    @staticmethod
    def _default_state() -> dict[str, list[Any]]:
        return {"connections": [], "training_jobs": [], "users": []}

    @staticmethod
    def _filter_by_tenant(items: list[Any], tenant_id: str) -> list[dict[str, Any]]:
        scoped: list[dict[str, Any]] = []
        for raw in items:
            if isinstance(raw, dict) and raw.get("tenant_id") == tenant_id:
                scoped.append(raw)
        return scoped
