# OneC AI Control Hub

Отдельный проект в `C:\prj\onec-ai-control-hub` для универсального AI-помощника по любым 1С.

## Что уже реализовано

- Простой фронт для настройки подключений к 1С:
  - URL базы
  - канал интеграции (`/hs`, `OData`, `COM`)
  - учетные данные
  - endpoint AI-агента
- Автономный фоновый процесс обучения после подключения.
- Автоматическое исследование подключенной базы сразу после сохранения:
  - probe доступности каналов
  - попытка чтения OData metadata
  - сбор доступных сущностей/внутренних объектов
  - сохранение отчета в профиль подключения
- Автоматическая генерация стандартных голосовых сценариев под изученную базу:
  - проведение зарплаты
  - оформление отпуска
  - банковские операции
  - для каждого сценария: `ready/partial/unavailable` + причина + примеры фраз
- Голосовой/текстовый блок команд с подтверждением рискованных действий.

## Стек

- Backend: `FastAPI`
- Frontend: `HTML + CSS + vanilla JS`
- Хранилище состояния: `backend/data/state.json`

## Запуск

```powershell
Set-Location C:\prj\onec-ai-control-hub
python -m pip install -e .
python -m uvicorn app.main:app --host 0.0.0.0 --port 8200 --app-dir backend
```

Открыть UI:

```text
http://127.0.0.1:8200/frontend/
```

## API

- `GET /api/v1/connections`
- `POST /api/v1/connections`
- `GET /api/v1/connections/{connection_id}`
- `GET /api/v1/connections/{connection_id}/discovery`
- `GET /api/v1/connections/{connection_id}/scenarios`
- `POST /api/v1/connections/{connection_id}/train`
- `GET /api/v1/training-jobs`
- `GET /api/v1/training-jobs/{job_id}`
- `POST /api/v1/voice/commands`
- `GET /api/v1/voice/pending`

## Что добавить следующим шагом

1. Реальный исполнитель бизнес-действий в 1С (`/hs` + OData + COM) вместо заглушки `OneCClient`.
2. NLU/LLM-пайплайн для расширенного разбора команд и параметров документов.
3. RBAC, аудит, журнал подтверждений и подписание критичных операций.
4. Полноценный orchestration слой из нескольких AI-агентов.
