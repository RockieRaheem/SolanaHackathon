import time
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import HTTPException

from harambeeone_api import auth

ISSUER = "https://project.supabase.co/auth/v1"


def _token(
    private_key,
    user_id: uuid.UUID,
    *,
    expires_at: float,
    issuer: str = ISSUER,
    extra_claims: dict | None = None,
) -> str:
    now = int(time.time())
    claims = {
        "aud": "authenticated",
        "email": "bursar@example.test",
        "exp": int(expires_at),
        "iat": now,
        "iss": issuer,
        "sub": str(user_id),
    }
    claims.update(extra_claims or {})
    return jwt.encode(
        claims,
        private_key,
        algorithm="ES256",
        headers={"kid": "test-key"},
    )


def _configure(monkeypatch, public_key):
    monkeypatch.setattr(
        auth,
        "get_settings",
        lambda: SimpleNamespace(supabase_url="https://project.supabase.co"),
    )
    monkeypatch.setattr(
        auth,
        "_jwks_client",
        lambda: SimpleNamespace(
            get_signing_key_from_jwt=lambda _token: SimpleNamespace(key=public_key)
        ),
    )


def test_verifies_supabase_es256_access_token_locally(monkeypatch):
    private_key = ec.generate_private_key(ec.SECP256R1())
    _configure(monkeypatch, private_key.public_key())
    user_id = uuid.uuid4()

    user = auth.get_current_user(
        f"Bearer {_token(private_key, user_id, expires_at=time.time() + 300)}"
    )

    assert user.id == user_id
    assert user.email == "bursar@example.test"
    assert user.assurance_level == "aal1"
    assert user.authentication_methods == ()


def test_parses_supabase_assurance_and_authentication_methods(monkeypatch):
    private_key = ec.generate_private_key(ec.SECP256R1())
    _configure(monkeypatch, private_key.public_key())
    user_id = uuid.uuid4()
    authenticated_at = int(time.time()) - 30

    user = auth.get_current_user(
        "Bearer "
        + _token(
            private_key,
            user_id,
            expires_at=time.time() + 300,
            extra_claims={
                "aal": "aal2",
                "amr": [
                    {"method": "totp", "timestamp": authenticated_at},
                    {"method": "token_refresh", "timestamp": authenticated_at + 10},
                    {"method": "invalid"},
                ],
            },
        )
    )

    assert user.assurance_level == "aal2"
    assert [item.method for item in user.authentication_methods] == [
        "totp",
        "token_refresh",
    ]
    assert user.last_interactive_auth_at == datetime.fromtimestamp(authenticated_at, tz=UTC)


def test_privileged_session_requires_mfa_and_recent_interactive_authentication():
    context = auth.SchoolContext(
        user=auth.AuthenticatedUser(id=uuid.uuid4(), email="owner@example.test"),
        school_id=uuid.uuid4(),
        role="owner",
    )

    with pytest.raises(HTTPException) as mfa_required:
        auth.require_privileged_session(context)
    assert mfa_required.value.status_code == 403
    assert mfa_required.value.headers["X-HarambeeOne-Code"] == "MFA_REQUIRED"

    now = datetime.now(UTC)
    stale_context = auth.SchoolContext(
        user=auth.AuthenticatedUser(
            id=context.user.id,
            email=context.user.email,
            assurance_level="aal2",
            authentication_methods=(
                auth.AuthenticationMethod(
                    method="totp",
                    authenticated_at=now - timedelta(minutes=16),
                ),
            ),
        ),
        school_id=context.school_id,
        role="owner",
    )
    with pytest.raises(HTTPException) as recent_required:
        auth.require_privileged_session(stale_context, now=now)
    assert recent_required.value.headers["X-HarambeeOne-Code"] == "RECENT_AUTH_REQUIRED"

    fresh_context = auth.SchoolContext(
        user=auth.AuthenticatedUser(
            id=context.user.id,
            email=context.user.email,
            assurance_level="aal2",
            authentication_methods=(
                auth.AuthenticationMethod(
                    method="password",
                    authenticated_at=now - timedelta(minutes=2),
                ),
            ),
        ),
        school_id=context.school_id,
        role="owner",
    )
    auth.require_privileged_session(fresh_context, now=now)


def test_reports_expired_session_clearly(monkeypatch):
    private_key = ec.generate_private_key(ec.SECP256R1())
    _configure(monkeypatch, private_key.public_key())

    with pytest.raises(HTTPException) as caught:
        auth.get_current_user(
            f"Bearer {_token(private_key, uuid.uuid4(), expires_at=time.time() - 60)}"
        )

    assert caught.value.status_code == 401
    assert caught.value.detail == "Your session has expired. Please sign in again."


def test_rejects_token_from_another_issuer(monkeypatch):
    private_key = ec.generate_private_key(ec.SECP256R1())
    _configure(monkeypatch, private_key.public_key())

    with pytest.raises(HTTPException) as caught:
        auth.get_current_user(
            "Bearer "
            + _token(
                private_key,
                uuid.uuid4(),
                expires_at=time.time() + 300,
                issuer="https://attacker.example/auth/v1",
            )
        )

    assert caught.value.status_code == 401
    assert caught.value.detail == "We could not verify your session. Please sign in again."
