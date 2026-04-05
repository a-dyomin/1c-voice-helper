from __future__ import annotations

import os
import re
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Query, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from app.auth import AuthService, to_public_user
from app.models import (
    AuthSession,
    ConnectionCreateRequest,
    LoginRequest,
    OneCConnection,
    RegisterRequest,
    UserAccount,
    UserPublic,
    UserRole,
    VoiceCommandRequest,
)
from app.onec_client import OneCClient
from app.store import StateStore, utc_now_iso
from app.training import TrainingManager
from app.voice import VoiceEngine

BASE_DIR = Path(__file__).resolve().parents[2]
DATA_PATH = BASE_DIR / "backend" / "data" / "state.json"
FRONTEND_DIR = BASE_DIR / "frontend"

TENANT_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{3,64}$")
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

store = StateStore(DATA_PATH)
auth_service = AuthService()
training_manager = TrainingManager(store)
voice_engine = VoiceEngine(store, OneCClient())

app = FastAPI(title="1C AI Control Hub", version="0.2.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

if FRONTEND_DIR.exists():
    app.mount("/frontend", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")


@app.on_event("startup")
def bootstrap_default_user() -> None:
    tenant_id = _normalize_tenant_id(os.getenv("DEFAULT_TENANT_ID", "demo"))
    email = _normalize_email(os.getenv("DEFAULT_ADMIN_EMAIL", "admin@onec.local"))
    password = os.getenv("DEFAULT_ADMIN_PASSWORD", "admin123")
    full_name = (os.getenv("DEFAULT_ADMIN_NAME", "Default Admin") or "").strip()
    existing = store.get_user_by_email(tenant_id, email)
    if existing is not None:
        return
    password_hash = auth_service.hash_password(password)
    user = UserAccount(
        tenant_id=tenant_id,
        email=email,
        full_name=full_name,
        role=UserRole.OWNER,
        password_hash=password_hash,
        is_active=True,
        created_at=utc_now_iso(),
        updated_at=utc_now_iso(),
    )
    store.create_user(user)


@app.get("/")
def root() -> RedirectResponse:
    if FRONTEND_DIR.exists():
        return RedirectResponse(url="/frontend/")
    return RedirectResponse(url="/docs")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


def _normalize_tenant_id(raw: str) -> str:
    value = (raw or "").strip()
    if not TENANT_ID_PATTERN.fullmatch(value):
        raise HTTPException(
            status_code=422,
            detail="tenant_id must match [A-Za-z0-9._-]{3,64}.",
        )
    return value


def _normalize_email(raw: str) -> str:
    value = (raw or "").strip().lower()
    if not EMAIL_PATTERN.fullmatch(value):
        raise HTTPException(status_code=422, detail="Invalid email format.")
    return value


def _extract_bearer_token(authorization: str | None) -> str:
    if not authorization:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authorization header is required.",
        )
    prefix = "bearer "
    value = authorization.strip()
    if value.lower().startswith(prefix):
        token = value[len(prefix) :].strip()
    else:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authorization header must be Bearer token.",
        )
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Bearer token is empty.",
        )
    return token


def require_current_user(
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> UserAccount:
    token = _extract_bearer_token(authorization)
    try:
        claims = auth_service.parse_token(token)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
        ) from exc
    tenant_id = _normalize_tenant_id(str(claims.get("tenant_id") or ""))
    user_id = str(claims.get("sub") or "").strip()
    if not user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token subject is missing.")
    user = store.get_user_by_id(tenant_id, user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found or inactive.")
    return user


@app.post("/api/v1/auth/register", response_model=AuthSession)
def register(payload: RegisterRequest) -> AuthSession:
    tenant_id = _normalize_tenant_id(payload.tenant_id)
    email = _normalize_email(payload.email)
    if store.get_user_by_email(tenant_id, email) is not None:
        raise HTTPException(status_code=409, detail="User already exists in this tenant.")
    try:
        password_hash = auth_service.hash_password(payload.password)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    user = UserAccount(
        tenant_id=tenant_id,
        email=email,
        full_name=payload.full_name.strip(),
        role=UserRole.OWNER,
        password_hash=password_hash,
        is_active=True,
        created_at=utc_now_iso(),
        updated_at=utc_now_iso(),
    )
    store.create_user(user)
    return auth_service.issue_session(user)


@app.post("/api/v1/auth/login", response_model=AuthSession)
def login(payload: LoginRequest) -> AuthSession:
    tenant_id = _normalize_tenant_id(payload.tenant_id)
    email = _normalize_email(payload.email)
    user = store.get_user_by_email(tenant_id, email)
    if user is None or not user.is_active:
        raise HTTPException(status_code=401, detail="Invalid credentials.")
    if not auth_service.verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid credentials.")
    return auth_service.issue_session(user)


@app.get("/api/v1/auth/me", response_model=UserPublic)
def me(current_user: UserAccount = Depends(require_current_user)) -> UserPublic:
    return to_public_user(current_user)


@app.get("/api/v1/connections")
def list_connections(current_user: UserAccount = Depends(require_current_user)) -> list[OneCConnection]:
    return store.list_connections(current_user.tenant_id)


@app.post("/api/v1/connections")
def create_connection(
    payload: ConnectionCreateRequest,
    current_user: UserAccount = Depends(require_current_user),
) -> OneCConnection:
    connection = OneCConnection(
        tenant_id=current_user.tenant_id,
        name=payload.name.strip(),
        base_url=payload.base_url.strip(),
        infobase_name=payload.infobase_name.strip(),
        channel=payload.channel,
        service_path=payload.service_path.strip(),
        username=payload.username.strip(),
        password=payload.password,
        api_token=payload.api_token.strip(),
        agent_endpoint=payload.agent_endpoint.strip(),
        created_at=utc_now_iso(),
        updated_at=utc_now_iso(),
    )
    created = store.create_connection(connection)
    training_manager.start_training(current_user.tenant_id, created.id)
    refreshed = store.get_connection(current_user.tenant_id, created.id)
    return refreshed or created


@app.get("/api/v1/connections/{connection_id}")
def get_connection(
    connection_id: str,
    current_user: UserAccount = Depends(require_current_user),
) -> OneCConnection:
    connection = store.get_connection(current_user.tenant_id, connection_id)
    if connection is None:
        raise HTTPException(status_code=404, detail="Connection not found")
    return connection


@app.get("/api/v1/connections/{connection_id}/scenarios")
def get_connection_scenarios(
    connection_id: str,
    current_user: UserAccount = Depends(require_current_user),
) -> list:
    connection = store.get_connection(current_user.tenant_id, connection_id)
    if connection is None:
        raise HTTPException(status_code=404, detail="Connection not found")
    return connection.standard_voice_scenarios


@app.get("/api/v1/connections/{connection_id}/discovery")
def get_connection_discovery(
    connection_id: str,
    current_user: UserAccount = Depends(require_current_user),
) -> dict:
    connection = store.get_connection(current_user.tenant_id, connection_id)
    if connection is None:
        raise HTTPException(status_code=404, detail="Connection not found")
    return {
        "status": connection.discovery_status,
        "summary": connection.discovery_summary,
        "last_discovery_at": connection.last_discovery_at,
        "report": connection.discovery_report,
    }


@app.post("/api/v1/connections/{connection_id}/train")
def start_training(
    connection_id: str,
    current_user: UserAccount = Depends(require_current_user),
) -> dict[str, str]:
    connection = store.get_connection(current_user.tenant_id, connection_id)
    if connection is None:
        raise HTTPException(status_code=404, detail="Connection not found")

    job = training_manager.start_training(current_user.tenant_id, connection_id)
    return {"job_id": job.id, "status": job.status.value}


@app.get("/api/v1/training-jobs")
def list_training_jobs(
    connection_id: str | None = Query(default=None),
    current_user: UserAccount = Depends(require_current_user),
) -> list:
    return store.list_training_jobs(current_user.tenant_id, connection_id=connection_id)


@app.get("/api/v1/training-jobs/{job_id}")
def get_training_job(
    job_id: str,
    current_user: UserAccount = Depends(require_current_user),
):
    job = store.get_training_job(current_user.tenant_id, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Training job not found")
    return job


@app.post("/api/v1/voice/commands")
def handle_voice_command(
    payload: VoiceCommandRequest,
    current_user: UserAccount = Depends(require_current_user),
):
    response = voice_engine.handle_command(
        tenant_id=current_user.tenant_id,
        connection_id=payload.connection_id,
        command_text=payload.command_text,
        confirm_action_id=payload.confirm_action_id,
    )
    return response


@app.get("/api/v1/voice/pending")
def pending_actions(
    connection_id: str | None = Query(default=None),
    current_user: UserAccount = Depends(require_current_user),
):
    return voice_engine.list_pending(
        tenant_id=current_user.tenant_id,
        connection_id=connection_id,
    )
