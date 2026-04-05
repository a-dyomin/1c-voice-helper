from __future__ import annotations

from uuid import uuid4

from app.models import OneCConnection, SupportedIntent


class OneCClient:
    """Adapter stub for future direct integration with 1C channels (/hs, OData, COM)."""

    def execute_action(
        self,
        connection: OneCConnection,
        intent: SupportedIntent,
        command_text: str,
    ) -> dict[str, str]:
        operation_id = f"1C-{uuid4().hex[:10].upper()}"
        return {
            "operation_id": operation_id,
            "channel": connection.channel.value,
            "intent": intent.value,
            "base_url": connection.base_url,
            "message": f"Команда '{command_text}' передана в 1С ({connection.channel.value}).",
        }

