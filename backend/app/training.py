from __future__ import annotations

import threading

from app.discovery import OneCDiscoveryService
from app.models import DiscoveryStatus
from app.models import JobStatus, TrainingJob, TrainingStatus
from app.store import StateStore, utc_now_iso


class TrainingManager:
    def __init__(self, store: StateStore) -> None:
        self._store = store
        self._discovery = OneCDiscoveryService()

    def start_training(self, tenant_id: str, connection_id: str) -> TrainingJob:
        job = TrainingJob(
            tenant_id=tenant_id,
            connection_id=connection_id,
            created_at=utc_now_iso(),
            updated_at=utc_now_iso(),
        )
        self._store.create_training_job(job)
        self._store.mark_connection_training(
            tenant_id,
            connection_id,
            TrainingStatus.QUEUED,
            "Задача обучения поставлена в очередь.",
        )

        worker = threading.Thread(
            target=self._run_training,
            args=(tenant_id, job.id, connection_id),
            daemon=True,
        )
        worker.start()
        return job

    def _run_training(self, tenant_id: str, job_id: str, connection_id: str) -> None:
        self._store.mark_connection_training(
            tenant_id,
            connection_id,
            TrainingStatus.RUNNING,
            "Идет обучение по подключенной базе.",
        )
        self._store.mark_connection_discovery(
            tenant_id,
            connection_id,
            DiscoveryStatus.RUNNING,
            "Запущено автоматическое исследование доступных объектов 1С.",
            discovery_report={"stage": "startup"},
            standard_voice_scenarios=[],
            update_timestamp=False,
        )
        self._store.mark_job_state(
            tenant_id,
            job_id,
            JobStatus.RUNNING,
            10,
            "startup",
            "Запуск фонового обучения и исследования базы.",
        )

        try:
            connection = self._store.get_connection(tenant_id, connection_id)
            if connection is None:
                raise RuntimeError("Подключение не найдено.")

            self._store.mark_job_state(
                tenant_id,
                job_id,
                JobStatus.RUNNING,
                25,
                "connectivity",
                "Проверка каналов доступа к 1С.",
            )
            discovery_result = self._discovery.inspect_connection(connection)

            self._store.mark_job_state(
                tenant_id,
                job_id,
                JobStatus.RUNNING,
                70,
                "metadata_analysis",
                "Метаданные и доступные внутренности базы обработаны.",
            )
            for line in discovery_result.logs:
                self._store.mark_job_state(
                    tenant_id,
                    job_id,
                    JobStatus.RUNNING,
                    72,
                    "metadata_analysis",
                    line,
                )

            self._store.mark_connection_discovery(
                tenant_id,
                connection_id,
                discovery_result.status,
                discovery_result.summary,
                discovery_report=discovery_result.report,
                standard_voice_scenarios=discovery_result.scenarios,
            )

            training_status = TrainingStatus.READY
            final_job_status = JobStatus.COMPLETED
            final_job_message = "Обучение и исследование базы завершено."
            if discovery_result.status == DiscoveryStatus.FAILED:
                training_status = TrainingStatus.FAILED
                final_job_status = JobStatus.FAILED
                final_job_message = "Исследование базы завершилось с ошибкой."
            self._store.mark_job_state(
                tenant_id,
                job_id,
                final_job_status,
                100,
                "completed",
                final_job_message,
            )
            self._store.mark_connection_training(
                tenant_id,
                connection_id,
                training_status,
                discovery_result.summary,
                learned_skills=[
                    item.name
                    for item in discovery_result.scenarios
                    if item.availability.value in {"ready", "partial"}
                ],
            )
        except Exception as exc:
            self._store.mark_job_state(
                tenant_id,
                job_id,
                JobStatus.FAILED,
                100,
                "failed",
                f"Ошибка обучения: {exc}",
            )
            self._store.mark_connection_discovery(
                tenant_id,
                connection_id,
                DiscoveryStatus.FAILED,
                "Не удалось завершить автоматическое исследование базы.",
                discovery_report={"error": str(exc)},
                standard_voice_scenarios=[],
            )
            self._store.mark_connection_training(
                tenant_id,
                connection_id,
                TrainingStatus.FAILED,
                "Обучение завершилось с ошибкой. Проверьте лог задачи.",
            )
