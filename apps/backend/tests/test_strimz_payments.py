import hashlib
import hmac
import json

import httpx
import pytest
from fastapi import HTTPException
from pydantic import SecretStr

from harambeeone_api import strimz_payments
from harambeeone_api.config import get_settings


def configure_strimz(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "strimz_secret_key", SecretStr("sk_test_example"))
    monkeypatch.setattr(settings, "strimz_webhook_secret", SecretStr("whsec_example"))
    monkeypatch.setattr(settings, "strimz_merchant_wallet", "0x" + "a" * 40)
    return settings


def test_webhook_signature_accepts_exact_body_and_rejects_replay() -> None:
    payload = b'{"id":"evt_test"}'
    timestamp = 1_800_000_000
    digest = hmac.new(
        b"whsec_example",
        str(timestamp).encode() + b"." + payload,
        hashlib.sha256,
    ).hexdigest()
    strimz_payments.verify_webhook_signature(
        payload,
        f"t={timestamp},v1={digest}",
        "whsec_example",
        now_seconds=timestamp + 299,
    )
    with pytest.raises(HTTPException, match="Expired"):
        strimz_payments.verify_webhook_signature(
            payload,
            f"t={timestamp},v1={digest}",
            "whsec_example",
            now_seconds=timestamp + 301,
        )
    with pytest.raises(HTTPException, match="Invalid"):
        strimz_payments.verify_webhook_signature(
            payload + b" ",
            f"t={timestamp},v1={digest}",
            "whsec_example",
            now_seconds=timestamp,
        )


def test_create_plan_uses_test_api_and_exact_smallest_units(monkeypatch) -> None:
    settings = configure_strimz(monkeypatch)
    captured = {}

    def fake_post(url, *, json, headers, timeout):
        captured.update(url=url, json=json, headers=headers, timeout=timeout)
        return httpx.Response(
            201,
            json={
                "id": "plan_test_123",
                "amount": "2500000",
                "currency": "USDC",
                "interval": "monthly",
                "status": "active",
            },
        )

    monkeypatch.setattr(strimz_payments.httpx, "post", fake_post)
    plan = strimz_payments.create_subscription_plan(
        name="Monthly support",
        description="Verified school support",
        amount_minor=2_500_000,
        success_url="https://example.com/success",
        cancel_url="https://example.com/cancel",
        metadata={"harambeeoneReference": "HSS-123"},
        idempotency_key="h1-plan-test-1234",
        settings=settings,
    )
    assert captured["url"] == "https://api-test.strimz.finance/v1/subscription-plans"
    assert captured["json"]["amount"] == "2500000"
    assert captured["json"]["interval"] == "monthly"
    assert captured["headers"]["Authorization"].startswith("Bearer sk_test_")
    assert captured["headers"]["X-Strimz-Idempotency-Key"] == "h1-plan-test-1234"
    assert plan.checkout_url == "https://checkout.strimz.finance/sub/plan_test_123"


def test_webhook_parser_rejects_live_mode() -> None:
    payload = json.dumps(
        {
            "id": "evt_live_1",
            "type": "subscription.created",
            "mode": "live",
            "data": {},
        }
    ).encode()
    with pytest.raises(HTTPException, match="test events"):
        strimz_payments.parse_webhook_event(payload)
