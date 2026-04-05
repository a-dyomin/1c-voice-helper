from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import uuid4
from xml.etree import ElementTree

import httpx

from app.models import DiscoveryStatus, OneCConnection, ScenarioAvailability, SupportedIntent, VoiceScenario


@dataclass
class DiscoveryResult:
    status: DiscoveryStatus
    summary: str
    report: dict[str, Any]
    scenarios: list[VoiceScenario]
    logs: list[str]


class OneCDiscoveryService:
    def __init__(self, timeout_seconds: float = 12.0) -> None:
        self._timeout_seconds = timeout_seconds

    def inspect_connection(self, connection: OneCConnection) -> DiscoveryResult:
        logs: list[str] = []
        report: dict[str, Any] = {
            "base_url": connection.base_url,
            "channel": connection.channel.value,
            "probes": {},
            "odata": {
                "metadata_found": False,
                "metadata_url": "",
                "entity_set_count": 0,
                "entity_sets": [],
                "entity_type_count": 0,
                "entity_types": [],
                "function_import_count": 0,
                "function_imports": [],
            },
            "errors": [],
        }

        base_url = (connection.base_url or "").strip().rstrip("/")
        if not base_url:
            return DiscoveryResult(
                status=DiscoveryStatus.FAILED,
                summary="Не указан base_url для подключения.",
                report=report,
                scenarios=self._default_scenarios([]),
                logs=["Base URL пустой."],
            )

        auth = self._build_auth(connection)
        headers = self._build_headers(connection)
        verify_tls = True

        metadata_text = ""
        metadata_url = ""

        try:
            with httpx.Client(
                timeout=self._timeout_seconds,
                follow_redirects=True,
                verify=verify_tls,
            ) as client:
                self._probe_base(client, base_url, auth, headers, logs, report)
                metadata_url, metadata_text = self._fetch_metadata(client, base_url, auth, headers, logs, report)
                self._probe_http_service(client, connection, base_url, auth, headers, logs, report)
        except Exception as exc:
            report["errors"].append(f"probe_error: {exc}")
            logs.append(f"Ошибка при исследовании подключения: {exc}")

        searchable_names: list[str] = []
        if metadata_text:
            parsed = _parse_odata_metadata(metadata_text)
            report["odata"]["metadata_found"] = True
            report["odata"]["metadata_url"] = metadata_url
            report["odata"]["entity_set_count"] = len(parsed["entity_sets"])
            report["odata"]["entity_sets"] = parsed["entity_sets"]
            report["odata"]["entity_type_count"] = len(parsed["entity_types"])
            report["odata"]["entity_types"] = parsed["entity_types"]
            report["odata"]["function_import_count"] = len(parsed["function_imports"])
            report["odata"]["function_imports"] = parsed["function_imports"]
            searchable_names.extend(parsed["entity_sets"])
            searchable_names.extend(parsed["entity_types"])
            searchable_names.extend(parsed["function_imports"])
            logs.append(
                "Метаданные OData получены: "
                f"entity_sets={len(parsed['entity_sets'])}, entity_types={len(parsed['entity_types'])}."
            )
        else:
            logs.append("Метаданные OData не найдены или недоступны.")

        scenarios = self._build_scenarios(searchable_names)
        ready_count = len([s for s in scenarios if s.availability == ScenarioAvailability.READY])
        partial_count = len([s for s in scenarios if s.availability == ScenarioAvailability.PARTIAL])

        discovery_status = self._choose_status(report)
        summary = self._make_summary(discovery_status, report, ready_count, partial_count)

        return DiscoveryResult(
            status=discovery_status,
            summary=summary,
            report=report,
            scenarios=scenarios,
            logs=logs,
        )

    @staticmethod
    def _build_auth(connection: OneCConnection) -> tuple[str, str] | None:
        if connection.username and connection.password:
            return (connection.username, connection.password)
        return None

    @staticmethod
    def _build_headers(connection: OneCConnection) -> dict[str, str]:
        headers = {"Accept": "application/json, application/xml;q=0.9, */*;q=0.1"}
        if connection.api_token:
            headers["Authorization"] = f"Bearer {connection.api_token}"
            headers["X-API-Token"] = connection.api_token
        return headers

    def _probe_base(
        self,
        client: httpx.Client,
        base_url: str,
        auth: tuple[str, str] | None,
        headers: dict[str, str],
        logs: list[str],
        report: dict[str, Any],
    ) -> None:
        try:
            response = client.get(base_url, auth=auth, headers=headers)
            report["probes"]["base"] = {
                "url": base_url,
                "status_code": response.status_code,
                "ok": response.status_code < 500,
            }
            logs.append(f"Проверка base_url: HTTP {response.status_code}.")
        except Exception as exc:
            report["probes"]["base"] = {
                "url": base_url,
                "status_code": None,
                "ok": False,
                "error": str(exc),
            }
            report["errors"].append(f"base_probe_error: {exc}")
            logs.append(f"Проверка base_url завершилась ошибкой: {exc}")

    def _fetch_metadata(
        self,
        client: httpx.Client,
        base_url: str,
        auth: tuple[str, str] | None,
        headers: dict[str, str],
        logs: list[str],
        report: dict[str, Any],
    ) -> tuple[str, str]:
        candidates = [
            f"{base_url}/odata/standard.odata/$metadata",
            f"{base_url}/odata/standard.odata",
            f"{base_url}/odata/standard.odata/?$format=xml",
        ]
        for candidate in candidates:
            try:
                response = client.get(candidate, auth=auth, headers=headers)
            except Exception as exc:
                report["errors"].append(f"metadata_probe_error({candidate}): {exc}")
                logs.append(f"Metadata probe error {candidate}: {exc}")
                continue

            content_type = (response.headers.get("content-type") or "").lower()
            body = response.text or ""
            looks_like_metadata = "<edmx:edmx" in body.lower() or "entitycontainer" in body.lower()
            if response.status_code == 200 and (looks_like_metadata or "application/xml" in content_type):
                logs.append(f"Metadata endpoint найден: {candidate} (HTTP 200).")
                return candidate, body
            logs.append(f"Metadata endpoint {candidate} -> HTTP {response.status_code}.")

        return "", ""

    def _probe_http_service(
        self,
        client: httpx.Client,
        connection: OneCConnection,
        base_url: str,
        auth: tuple[str, str] | None,
        headers: dict[str, str],
        logs: list[str],
        report: dict[str, Any],
    ) -> None:
        service_path = (connection.service_path or "").strip()
        if not service_path:
            return
        url = service_path if service_path.startswith("http") else f"{base_url}/{service_path.lstrip('/')}"

        body = {
            "operation": "capabilities_probe",
            "commandId": f"probe-{uuid4()}",
            "traceId": str(uuid4()),
            "payload": {"source": "onec-ai-control-hub"},
        }
        try:
            response = client.post(url, auth=auth, headers={**headers, "Content-Type": "application/json"}, json=body)
            parsed_message = ""
            try:
                payload = response.json()
                if isinstance(payload, dict):
                    parsed_message = str(payload.get("message") or "")
            except ValueError:
                parsed_message = ""
            report["probes"]["http_service"] = {
                "url": url,
                "status_code": response.status_code,
                "ok": response.status_code < 500,
                "message": parsed_message,
            }
            logs.append(f"HTTP service probe: {url} -> HTTP {response.status_code}.")
        except Exception as exc:
            report["probes"]["http_service"] = {
                "url": url,
                "status_code": None,
                "ok": False,
                "error": str(exc),
            }
            report["errors"].append(f"http_service_probe_error: {exc}")
            logs.append(f"HTTP service probe ошибка: {exc}")

    @staticmethod
    def _choose_status(report: dict[str, Any]) -> DiscoveryStatus:
        odata = report.get("odata", {})
        metadata_found = bool(odata.get("metadata_found"))
        entity_set_count = int(odata.get("entity_set_count") or 0)
        probes = report.get("probes", {})
        has_base = bool((probes.get("base") or {}).get("ok"))
        has_hs = bool((probes.get("http_service") or {}).get("ok"))

        if metadata_found and entity_set_count > 0:
            return DiscoveryStatus.READY
        if metadata_found or has_base or has_hs:
            return DiscoveryStatus.PARTIAL
        return DiscoveryStatus.FAILED

    @staticmethod
    def _make_summary(
        status: DiscoveryStatus,
        report: dict[str, Any],
        ready_count: int,
        partial_count: int,
    ) -> str:
        entity_set_count = int(report.get("odata", {}).get("entity_set_count") or 0)
        if status == DiscoveryStatus.READY:
            return (
                f"База изучена: найдено {entity_set_count} OData-сущностей. "
                f"Готовых голосовых сценариев: {ready_count}, частичных: {partial_count}."
            )
        if status == DiscoveryStatus.PARTIAL:
            return (
                "Доступ к базе подтвержден частично. "
                f"Найдено сущностей: {entity_set_count}. "
                f"Готовых сценариев: {ready_count}, частичных: {partial_count}."
            )
        return (
            "Не удалось изучить внутренности базы автоматически. "
            "Проверьте URL, канал, учетные данные и публикацию OData/HTTP сервисов."
        )

    def _build_scenarios(self, discovered_objects: list[str]) -> list[VoiceScenario]:
        if not discovered_objects:
            return self._default_scenarios([])

        normalized = [value.lower() for value in discovered_objects]

        templates = [
            {
                "id": "payroll_posting",
                "name": "Проведение зарплаты",
                "description": "Подготовка и проведение начисления/ведомости зарплаты по периоду.",
                "intent": SupportedIntent.POST_PAYROLL,
                "keywords": ["зарп", "ведом", "начисл", "salary", "payroll"],
                "commands": [
                    "Проведи зарплату за март 2026",
                    "Сформируй и проведи ведомость на выплату",
                ],
            },
            {
                "id": "vacation_management",
                "name": "Оформление отпуска",
                "description": "Создание и проведение кадрового документа отпуска сотрудника.",
                "intent": SupportedIntent.CREATE_VACATION,
                "keywords": ["отпуск", "кадр", "сотрудник", "vacation", "hr"],
                "commands": [
                    "Оформи отпуск Иванову с 10 апреля на 14 дней",
                    "Создай заявление на отпуск сотрудника",
                ],
            },
            {
                "id": "bank_operations",
                "name": "Банковские операции",
                "description": "Проведение платежного поручения и банковских выписок.",
                "intent": SupportedIntent.EXECUTE_BANK_OPERATION,
                "keywords": ["банк", "платеж", "счет", "касс", "bank", "payment"],
                "commands": [
                    "Проведи платеж поставщику на 150000 рублей",
                    "Загрузи и проведи банковскую выписку",
                ],
            },
        ]

        scenarios: list[VoiceScenario] = []
        for template in templates:
            matched = _match_keywords(normalized, template["keywords"])
            if len(matched) >= 2:
                availability = ScenarioAvailability.READY
                reason = "В метаданных базы найдены ключевые объекты для сценария."
            elif len(matched) == 1:
                availability = ScenarioAvailability.PARTIAL
                reason = "Найдена часть нужных объектов, может потребоваться донастройка."
            else:
                availability = ScenarioAvailability.UNAVAILABLE
                reason = "Ключевые объекты сценария в доступных метаданных не обнаружены."

            scenarios.append(
                VoiceScenario(
                    id=template["id"],
                    name=template["name"],
                    description=template["description"],
                    intent=template["intent"],
                    availability=availability,
                    reason=reason,
                    sample_commands=template["commands"],
                    matched_objects=matched[:8],
                )
            )

        return scenarios

    def _default_scenarios(self, discovered_objects: list[str]) -> list[VoiceScenario]:
        return self._build_scenarios(discovered_objects + ["бухгалтерия", "кадры", "банк"])


def _parse_odata_metadata(metadata_text: str) -> dict[str, list[str]]:
    result = {
        "entity_sets": [],
        "entity_types": [],
        "function_imports": [],
    }
    try:
        root = ElementTree.fromstring(metadata_text)
    except ElementTree.ParseError:
        return result

    ns = {
        "edmx": "http://schemas.microsoft.com/ado/2007/06/edmx",
        "edm": "http://schemas.microsoft.com/ado/2009/11/edm",
        "edm_old": "http://schemas.microsoft.com/ado/2008/09/edm",
    }

    for tag in ("edm", "edm_old"):
        for entity_set in root.findall(f".//{tag}:EntitySet", ns):
            name = entity_set.attrib.get("Name", "").strip()
            if name:
                result["entity_sets"].append(name)

        for entity_type in root.findall(f".//{tag}:EntityType", ns):
            name = entity_type.attrib.get("Name", "").strip()
            if name:
                result["entity_types"].append(name)

        for function_import in root.findall(f".//{tag}:FunctionImport", ns):
            name = function_import.attrib.get("Name", "").strip()
            if name:
                result["function_imports"].append(name)

    result["entity_sets"] = sorted(set(result["entity_sets"]))
    result["entity_types"] = sorted(set(result["entity_types"]))
    result["function_imports"] = sorted(set(result["function_imports"]))
    return result


def _match_keywords(names: list[str], keywords: list[str]) -> list[str]:
    matched: list[str] = []
    for keyword in keywords:
        for candidate in names:
            if keyword in candidate:
                matched.append(candidate)
                break
    return sorted(set(matched))

