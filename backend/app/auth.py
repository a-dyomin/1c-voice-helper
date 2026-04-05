from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
from datetime import datetime, timedelta, timezone

from app.models import AuthSession, UserAccount, UserPublic


def utc_now() -> datetime:
    return datetime.now(tz=timezone.utc)


def to_public_user(user: UserAccount) -> UserPublic:
    return UserPublic(
        id=user.id,
        tenant_id=user.tenant_id,
        email=user.email,
        full_name=user.full_name,
        role=user.role,
        is_active=user.is_active,
        created_at=user.created_at,
        updated_at=user.updated_at,
    )


def _b64url_encode(payload: bytes) -> str:
    return base64.urlsafe_b64encode(payload).rstrip(b"=").decode("ascii")


def _b64url_decode(encoded: str) -> bytes:
    padding = "=" * (-len(encoded) % 4)
    return base64.urlsafe_b64decode((encoded + padding).encode("ascii"))


class AuthService:
    def __init__(self) -> None:
        self._secret = os.getenv("AUTH_SECRET_KEY", "change-me-auth-secret")
        self._ttl_minutes = int(os.getenv("ACCESS_TOKEN_TTL_MIN", "720"))
        self._password_iterations = int(os.getenv("PASSWORD_HASH_ITERATIONS", "210000"))

    def hash_password(self, password: str) -> str:
        raw = (password or "").strip()
        if len(raw) < 8:
            raise ValueError("Password must be at least 8 characters.")
        salt = secrets.token_hex(16)
        derived = hashlib.pbkdf2_hmac(
            "sha256",
            raw.encode("utf-8"),
            salt.encode("utf-8"),
            self._password_iterations,
        )
        digest = base64.b64encode(derived).decode("ascii")
        return f"pbkdf2_sha256${self._password_iterations}${salt}${digest}"

    def verify_password(self, password: str, password_hash: str) -> bool:
        try:
            algorithm, iterations_raw, salt, digest = password_hash.split("$", 3)
            if algorithm != "pbkdf2_sha256":
                return False
            iterations = int(iterations_raw)
        except ValueError:
            return False
        candidate = hashlib.pbkdf2_hmac(
            "sha256",
            (password or "").encode("utf-8"),
            salt.encode("utf-8"),
            iterations,
        )
        expected = base64.b64decode(digest.encode("ascii"))
        return hmac.compare_digest(candidate, expected)

    def issue_session(self, user: UserAccount) -> AuthSession:
        now = utc_now()
        expires = now + timedelta(minutes=self._ttl_minutes)
        payload = {
            "sub": user.id,
            "tenant_id": user.tenant_id,
            "email": user.email,
            "role": user.role.value,
            "iat": int(now.timestamp()),
            "exp": int(expires.timestamp()),
        }
        access_token = self._sign(payload)
        return AuthSession(
            access_token=access_token,
            token_type="bearer",
            expires_at=expires.isoformat(),
            user=to_public_user(user),
        )

    def parse_token(self, token: str) -> dict[str, str | int]:
        if not token:
            raise ValueError("Token is empty.")
        parts = token.split(".")
        if len(parts) != 3:
            raise ValueError("Invalid token format.")
        encoded_header, encoded_payload, encoded_signature = parts
        signing_input = f"{encoded_header}.{encoded_payload}".encode("ascii")
        expected_signature = hmac.new(
            self._secret.encode("utf-8"),
            signing_input,
            hashlib.sha256,
        ).digest()
        actual_signature = _b64url_decode(encoded_signature)
        if not hmac.compare_digest(actual_signature, expected_signature):
            raise ValueError("Invalid token signature.")
        try:
            payload = json.loads(_b64url_decode(encoded_payload))
        except (ValueError, json.JSONDecodeError) as exc:
            raise ValueError("Invalid token payload.") from exc
        if not isinstance(payload, dict):
            raise ValueError("Token payload must be object.")
        exp_raw = payload.get("exp")
        if not isinstance(exp_raw, int):
            raise ValueError("Token expiry is invalid.")
        if utc_now().timestamp() > exp_raw:
            raise ValueError("Token has expired.")
        return payload

    def _sign(self, payload: dict[str, str | int]) -> str:
        header = {"alg": "HS256", "typ": "JWT"}
        encoded_header = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
        encoded_payload = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
        signing_input = f"{encoded_header}.{encoded_payload}".encode("ascii")
        signature = hmac.new(self._secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
        encoded_signature = _b64url_encode(signature)
        return f"{encoded_header}.{encoded_payload}.{encoded_signature}"
