"""Server-only Strimz Arc-testnet client and webhook verification.

The browser never receives a Strimz secret. Financial state is accepted only
from a fresh HMAC-signed webhook and is matched again by the support service.
"""

import hashlib
import hmac
import json
import re
import time
from dataclasses import dataclass
from typing import Any

import httpx
from fastapi import HTTPException, status

from harambeeone_api.config import Settings, get_settings

WEBHOOK_TOLERANCE_SECONDS = 300
EVM_ADDRESS = re.compile(r"^0x[0-9a-fA-F]{40}$")
EVM_TRANSACTION_HASH = re.compile(r"^0x[0-9a-fA-F]{64}$")
STRIMZ_ID = re.compile(r"^[A-Za-z0-9_-]{1,120}$")


@dataclass(frozen=True)
class StrimzPlan:
    id: str
    amount: str
    currency: str
    status: str
    checkout_url: str


class StrimzServiceError(RuntimeError):
    """A safe, non-secret Strimz service failure."""


def require_strimz(settings: Settings | None = None) -> Settings:
    configured = settings or get_settings()
    if not configured.strimz_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Recurring stablecoin sponsorship is not configured",
        )
    return configured


def _headers(settings: Settings, idempotency_key: str | None = None) -> dict[str, str]:
    assert settings.strimz_secret_key is not None
    headers = {
        "Authorization": f"Bearer {settings.strimz_secret_key.get_secret_value()}",
        "Accept": "application/json",
        "Content-Type": "application/json",
        "X-Strimz-Sdk": "harambeeone-python",
        "X-Strimz-Sdk-Version": "1.0",
    }
    if idempotency_key:
        headers["X-Strimz-Idempotency-Key"] = idempotency_key
    return headers


def _error_message(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return f"Strimz returned HTTP {response.status_code}"
    error = body.get("error", body) if isinstance(body, dict) else {}
    message = error.get("message") if isinstance(error, dict) else None
    return str(message)[:240] if message else f"Strimz returned HTTP {response.status_code}"


def _post(
    path: str,
    payload: dict[str, Any],
    *,
    idempotency_key: str,
    settings: Settings,
) -> dict[str, Any]:
    url = f"{str(settings.strimz_api_url).rstrip('/')}{path}"
    try:
        response = httpx.post(
            url,
            json=payload,
            headers=_headers(settings, idempotency_key),
            timeout=settings.strimz_timeout_seconds,
        )
    except httpx.HTTPError as error:
        raise StrimzServiceError("Strimz could not be reached") from error
    if not response.is_success:
        raise StrimzServiceError(_error_message(response))
    try:
        result = response.json()
    except ValueError as error:
        raise StrimzServiceError("Strimz returned an invalid response") from error
    if not isinstance(result, dict):
        raise StrimzServiceError("Strimz returned an invalid response")
    return result


def create_subscription_plan(
    *,
    name: str,
    description: str,
    amount_minor: int,
    success_url: str,
    cancel_url: str,
    metadata: dict[str, str],
    idempotency_key: str,
    settings: Settings | None = None,
) -> StrimzPlan:
    configured = require_strimz(settings)
    result = _post(
        "/v1/subscription-plans",
        {
            "name": name[:120],
            "description": description[:500],
            "amount": str(amount_minor),
            "currency": "USDC",
            "interval": "monthly",
            "intervalCount": 1,
            "successUrl": success_url,
            "cancelUrl": cancel_url,
            "metadata": metadata,
        },
        idempotency_key=idempotency_key,
        settings=configured,
    )
    plan_id = result.get("id")
    if (
        not isinstance(plan_id, str)
        or not STRIMZ_ID.fullmatch(plan_id)
        or result.get("amount") != str(amount_minor)
        or result.get("currency") != "USDC"
        or result.get("interval") != "monthly"
        or result.get("status") != "active"
    ):
        raise StrimzServiceError("Strimz returned a mismatched subscription plan")
    checkout = f"{str(configured.strimz_checkout_url).rstrip('/')}/sub/{plan_id}"
    return StrimzPlan(
        id=plan_id,
        amount=str(amount_minor),
        currency="USDC",
        status="active",
        checkout_url=checkout,
    )


def cancel_subscription(
    subscription_id: str,
    *,
    reason: str,
    idempotency_key: str,
    settings: Settings | None = None,
) -> dict[str, Any]:
    configured = require_strimz(settings)
    if not STRIMZ_ID.fullmatch(subscription_id):
        raise StrimzServiceError("Invalid Strimz subscription identifier")
    return _post(
        f"/v1/subscriptions/{subscription_id}/cancel",
        {"id": subscription_id, "reason": reason[:500]},
        idempotency_key=idempotency_key,
        settings=configured,
    )


def verify_webhook_signature(
    payload: bytes,
    signature_header: str,
    secret: str,
    *,
    now_seconds: int | None = None,
) -> None:
    timestamp: int | None = None
    signatures: list[str] = []
    for part in signature_header.split(",") if signature_header else ():
        key, separator, value = part.strip().partition("=")
        if not separator:
            raise HTTPException(status_code=400, detail="Malformed Strimz signature")
        if key == "t":
            try:
                timestamp = int(value)
            except ValueError as error:
                raise HTTPException(status_code=400, detail="Malformed Strimz signature") from error
        elif key == "v1":
            signatures.append(value)
    if timestamp is None or not signatures:
        raise HTTPException(status_code=400, detail="Malformed Strimz signature")
    now = int(time.time()) if now_seconds is None else now_seconds
    if abs(now - timestamp) > WEBHOOK_TOLERANCE_SECONDS:
        raise HTTPException(status_code=400, detail="Expired Strimz signature")
    signed = str(timestamp).encode() + b"." + payload
    expected = hmac.new(secret.encode(), signed, hashlib.sha256).hexdigest()
    if not any(hmac.compare_digest(expected, candidate) for candidate in signatures):
        raise HTTPException(status_code=401, detail="Invalid Strimz signature")


def parse_webhook_event(payload: bytes) -> dict[str, Any]:
    try:
        event = json.loads(payload)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise HTTPException(status_code=400, detail="Invalid Strimz webhook JSON") from error
    if not isinstance(event, dict):
        raise HTTPException(status_code=400, detail="Invalid Strimz webhook event")
    event_id = event.get("id")
    event_type = event.get("type")
    if not isinstance(event_id, str) or not STRIMZ_ID.fullmatch(event_id):
        raise HTTPException(status_code=400, detail="Invalid Strimz event identifier")
    if not isinstance(event_type, str) or not event_type.startswith("subscription."):
        raise HTTPException(status_code=400, detail="Unsupported Strimz event")
    if event.get("mode") != "test":
        raise HTTPException(status_code=400, detail="Only Strimz test events are accepted")
    if not isinstance(event.get("data"), dict):
        raise HTTPException(status_code=400, detail="Invalid Strimz event data")
    return event


def valid_evm_address(value: object) -> bool:
    return isinstance(value, str) and bool(EVM_ADDRESS.fullmatch(value))


def valid_evm_transaction_hash(value: object) -> bool:
    return isinstance(value, str) and bool(EVM_TRANSACTION_HASH.fullmatch(value))
