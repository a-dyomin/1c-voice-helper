from __future__ import annotations

from typing import Any

from app.models import (
    CommandStatus,
    PendingAction,
    SupportedIntent,
    TrainingStatus,
    VoiceCommandResponse,
)
from app.onec_client import OneCClient
from app.store import StateStore, utc_now_iso


class VoiceEngine:
    def __init__(self, store: StateStore, onec_client: OneCClient) -> None:
        self._store = store
        self._onec_client = onec_client
        self._pending_actions: dict[str, PendingAction] = {}

    def list_pending(self, tenant_id: str, connection_id: str | None = None) -> list[PendingAction]:
        actions = [item for item in self._pending_actions.values() if item.tenant_id == tenant_id]
        if connection_id:
            actions = [action for action in actions if action.connection_id == connection_id]
        return sorted(actions, key=lambda a: a.created_at, reverse=True)

    def handle_command(
        self,
        tenant_id: str,
        connection_id: str,
        command_text: str,
        confirm_action_id: str | None = None,
    ) -> VoiceCommandResponse:
        connection = self._store.get_connection(tenant_id, connection_id)
        if connection is None:
            return VoiceCommandResponse(
                status=CommandStatus.REJECTED,
                intent=SupportedIntent.UNKNOWN,
                message="Подключение не найдено в вашем контуре.",
            )

        if confirm_action_id:
            return self._confirm_action(tenant_id, connection_id, confirm_action_id, connection)

        intent = detect_intent(command_text)
        if intent == SupportedIntent.UNKNOWN:
            scenario_hints = _scenario_hints(connection.standard_voice_scenarios)
            return VoiceCommandResponse(
                status=CommandStatus.REJECTED,
                intent=intent,
                message="Команда не распознана. " + scenario_hints,
            )

        if connection.training_status != TrainingStatus.READY:
            return VoiceCommandResponse(
                status=CommandStatus.ACCEPTED,
                intent=intent,
                message=(
                    "Подключение еще не обучено. Запустите обучение и дождитесь статуса READY, "
                    "после этого голосовые операции будут выполняться в 1С."
                ),
            )

        payload = extract_payload(command_text, intent)
        requires_confirmation = intent in {
            SupportedIntent.POST_PAYROLL,
            SupportedIntent.EXECUTE_BANK_OPERATION,
        }

        if requires_confirmation:
            pending = PendingAction(
                tenant_id=tenant_id,
                connection_id=connection_id,
                intent=intent,
                command_text=command_text,
                payload=payload,
                created_at=utc_now_iso(),
            )
            self._pending_actions[pending.id] = pending
            return VoiceCommandResponse(
                status=CommandStatus.CONFIRMATION_REQUIRED,
                intent=intent,
                action_id=pending.id,
                message=(
                    f"Нужно подтверждение для операции '{intent.value}'. "
                    f"Повторите запрос с confirm_action_id={pending.id}."
                ),
            )

        onec_result = self._onec_client.execute_action(connection, intent, command_text)
        return VoiceCommandResponse(
            status=CommandStatus.EXECUTED,
            intent=intent,
            message="Операция выполнена и отправлена в подключенную 1С.",
            onec_result=onec_result,
        )

    def _confirm_action(
        self,
        tenant_id: str,
        connection_id: str,
        action_id: str,
        connection,
    ) -> VoiceCommandResponse:
        action = self._pending_actions.get(action_id)
        if action is None or action.connection_id != connection_id or action.tenant_id != tenant_id:
            return VoiceCommandResponse(
                status=CommandStatus.REJECTED,
                intent=SupportedIntent.UNKNOWN,
                message="Ожидаемое действие для подтверждения не найдено.",
            )

        onec_result = self._onec_client.execute_action(connection, action.intent, action.command_text)
        self._pending_actions.pop(action_id, None)
        return VoiceCommandResponse(
            status=CommandStatus.EXECUTED,
            intent=action.intent,
            message="Подтверждено. Операция отправлена в 1С.",
            onec_result=onec_result,
        )


def detect_intent(command_text: str) -> SupportedIntent:
    text = command_text.lower().strip()
    if not text:
        return SupportedIntent.UNKNOWN
    if "зарплат" in text or "ведомост" in text:
        return SupportedIntent.POST_PAYROLL
    if "отпуск" in text:
        return SupportedIntent.CREATE_VACATION
    if "банк" in text or "платеж" in text or "платежк" in text:
        return SupportedIntent.EXECUTE_BANK_OPERATION
    return SupportedIntent.UNKNOWN


def extract_payload(command_text: str, intent: SupportedIntent) -> dict[str, Any]:
    return {
        "raw_text": command_text,
        "intent": intent.value,
    }


def _scenario_hints(scenarios) -> str:
    if not scenarios:
        return (
            "Примеры: 'проведи зарплату', 'оформи отпуск', "
            "'проведи банковскую операцию'."
        )
    examples: list[str] = []
    for scenario in scenarios:
        if getattr(scenario, "availability", None) and scenario.availability.value == "unavailable":
            continue
        for sample in getattr(scenario, "sample_commands", [])[:1]:
            examples.append(sample)
        if len(examples) >= 3:
            break
    if not examples:
        return "Сценарии пока недоступны. Дождитесь завершения исследования базы."
    return "Попробуйте: " + " | ".join(examples)
