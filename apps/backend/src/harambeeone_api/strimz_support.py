"""Recurring Strimz sponsorship checkout and signed settlement webhooks."""

import hashlib
import uuid
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from harambeeone_api.auth import AuthenticatedUser, SchoolContext
from harambeeone_api.config import get_settings
from harambeeone_api.database import get_session
from harambeeone_api.models import (
    AuditEvent,
    StrimzChargeEvidence,
    StrimzSponsorship,
    StrimzWebhookEvent,
    SupportCase,
    SupportPaymentDestination,
    SupportPledge,
)
from harambeeone_api.pilot import require_pilot_feature
from harambeeone_api.schemas import StrimzSponsorshipCreate, SupportPledgeVerify
from harambeeone_api.strimz_payments import (
    STRIMZ_ID,
    StrimzServiceError,
    cancel_subscription,
    create_subscription_plan,
    parse_webhook_event,
    require_strimz,
    valid_evm_address,
    valid_evm_transaction_hash,
    verify_webhook_signature,
)
from harambeeone_api.support import (
    _money_total,
    _refresh_case_target,
    verify_support_pledge,
)

router = APIRouter(prefix="/api/v1/support", tags=["Strimz sponsorships"])


def _payload(sponsorship: StrimzSponsorship) -> dict[str, Any]:
    settings = get_settings()
    return {
        "public_reference": sponsorship.public_reference,
        "status": sponsorship.status,
        "monthly_amount_ugx": sponsorship.ugx_per_charge,
        "amount_minor": sponsorship.amount_minor,
        "amount_usdc": Decimal(sponsorship.amount_minor) / Decimal(1_000_000),
        "currency": sponsorship.currency,
        "quote_ugx_per_usdc": sponsorship.quote_ugx_per_usdc,
        "mode": sponsorship.mode,
        "checkout_url": (
            f"{str(settings.strimz_checkout_url).rstrip('/')}/sub/"
            f"{quote(sponsorship.strimz_plan_id, safe='')}"
            if sponsorship.strimz_plan_id and sponsorship.status in {"ready", "active", "at_risk"}
            else None
        ),
    }


def _create_sponsorship(
    session: Session,
    *,
    public_code: str,
    payload: StrimzSponsorshipCreate,
    donor_user_id: uuid.UUID | None,
) -> StrimzSponsorship:
    settings = require_strimz()
    support_case = session.scalar(
        select(SupportCase)
        .where(SupportCase.public_code == public_code.upper(), SupportCase.status == "published")
        .with_for_update()
    )
    if support_case is None:
        raise HTTPException(status_code=404, detail="Open campaign not found")
    require_pilot_feature(support_case.school_id, "public_campaign")
    destination = session.scalar(
        select(SupportPaymentDestination).where(
            SupportPaymentDestination.id == payload.payment_destination_id,
            SupportPaymentDestination.school_id == support_case.school_id,
            SupportPaymentDestination.channel == "strimz",
            SupportPaymentDestination.verification_status == "verified",
        )
    )
    if destination is None:
        raise HTTPException(status_code=422, detail="Choose a verified Strimz payment method")
    if destination.account_reference.casefold() != (
        settings.strimz_merchant_wallet or ""
    ).casefold():
        raise HTTPException(status_code=409, detail="The Strimz payout wallet is not verified")
    key = payload.idempotency_key.strip()
    existing = session.scalar(
        select(StrimzSponsorship).where(
            StrimzSponsorship.case_id == support_case.id,
            StrimzSponsorship.idempotency_key == key,
        )
    )
    amount_ugx = Decimal(payload.monthly_amount_ugx).quantize(Decimal("0.01"))
    amount_minor = int(
        ((amount_ugx / settings.strimz_ugx_per_usdc) * Decimal(1_000_000)).quantize(
            Decimal("1"), rounding=ROUND_HALF_UP
        )
    )
    if amount_minor < 1_000_000:
        raise HTTPException(
            status_code=422,
            detail=(
                "Strimz plans must be at least 1 USDC "
                f"(approximately UGX {settings.strimz_ugx_per_usdc:,.0f})"
            ),
        )
    if existing:
        if (
            existing.payment_destination_id != destination.id
            or existing.donor_auth_user_id != donor_user_id
            or existing.ugx_per_charge != amount_ugx
            or existing.amount_minor != amount_minor
        ):
            raise HTTPException(status_code=409, detail="This checkout key was already used")
        sponsorship = existing
    else:
        _refresh_case_target(session, support_case, "system:strimz-checkout")
        remaining = max(
            support_case.target_amount - _money_total(session, support_case.id, "verified"),
            Decimal("0"),
        )
        if support_case.status != "published" or amount_ugx > remaining:
            raise HTTPException(
                status_code=422,
                detail=f"Monthly sponsorship exceeds the remaining UGX {remaining:,.0f}",
            )
        sponsorship = StrimzSponsorship(
            case_id=support_case.id,
            school_id=support_case.school_id,
            payment_destination_id=destination.id,
            donor_auth_user_id=donor_user_id,
            idempotency_key=key,
            public_reference=f"HSS-{uuid.uuid4().hex[:16].upper()}",
            donor_display_name=(payload.donor_display_name or "").strip() or None,
            amount_minor=amount_minor,
            quote_ugx_per_usdc=settings.strimz_ugx_per_usdc,
            ugx_per_charge=amount_ugx,
        )
        session.add(sponsorship)
        session.flush()
        session.add(
            AuditEvent(
                school_id=sponsorship.school_id,
                entity_type="strimz_sponsorship",
                entity_id=sponsorship.id,
                action="checkout_created",
                actor=str(donor_user_id) if donor_user_id else "public:donor",
                summary=f"Created Strimz test checkout {sponsorship.public_reference}",
            )
        )
        try:
            session.commit()
        except IntegrityError as error:
            session.rollback()
            raise HTTPException(status_code=409, detail="This checkout already exists") from error
    if sponsorship.status in {"ready", "active", "at_risk"} and sponsorship.strimz_plan_id:
        return sponsorship
    web_base = str(settings.public_web_url).rstrip("/")
    campaign_url = f"{web_base}/support/{quote(support_case.public_code, safe='')}"
    try:
        plan = create_subscription_plan(
            name=f"SomaFund monthly support {support_case.public_code}",
            description=(
                "Monthly stablecoin support for a school-verified learner obligation. "
                "Private learner records stay in HarambeeOne."
            ),
            amount_minor=sponsorship.amount_minor,
            success_url=f"{campaign_url}?strimz=success",
            cancel_url=f"{campaign_url}?strimz=cancelled",
            metadata={
                "harambeeoneReference": sponsorship.public_reference,
                "campaignCode": support_case.public_code,
            },
            idempotency_key=f"h1-plan-{sponsorship.id.hex}",
            settings=settings,
        )
    except StrimzServiceError as error:
        sponsorship.status = "failed"
        sponsorship.failure_reason = str(error)[:240]
        session.add(
            AuditEvent(
                school_id=sponsorship.school_id,
                entity_type="strimz_sponsorship",
                entity_id=sponsorship.id,
                action="checkout_failed",
                actor="system:strimz-checkout",
                summary="Strimz test checkout creation failed",
            )
        )
        session.commit()
        raise HTTPException(status_code=502, detail=str(error)) from error
    sponsorship.strimz_plan_id = plan.id
    sponsorship.status = "ready"
    sponsorship.failure_reason = None
    session.commit()
    session.refresh(sponsorship)
    return sponsorship


@router.post(
    "/public/campaigns/{public_code}/strimz-sponsorships",
    status_code=status.HTTP_201_CREATED,
)
def create_public_strimz_sponsorship(
    public_code: str,
    payload: StrimzSponsorshipCreate,
    session: Session = Depends(get_session),
):
    return _payload(
        _create_sponsorship(
            session,
            public_code=public_code,
            payload=payload,
            donor_user_id=None,
        )
    )


def _as_identifier(value: object, field: str) -> str:
    if not isinstance(value, str) or not STRIMZ_ID.fullmatch(value):
        raise HTTPException(status_code=400, detail=f"Invalid Strimz {field}")
    return value


def _as_nonnegative_int(value: object, field: str) -> int:
    if isinstance(value, bool):
        raise HTTPException(status_code=400, detail=f"Invalid Strimz {field}")
    try:
        parsed = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError) as error:
        raise HTTPException(status_code=400, detail=f"Invalid Strimz {field}") from error
    if parsed < 0 or str(parsed) != str(value):
        raise HTTPException(status_code=400, detail=f"Invalid Strimz {field}")
    return parsed


def _timestamp(value: object) -> datetime:
    if not isinstance(value, str):
        raise HTTPException(status_code=400, detail="Invalid Strimz block timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise HTTPException(status_code=400, detail="Invalid Strimz block timestamp") from error
    if parsed.tzinfo is None:
        raise HTTPException(status_code=400, detail="Invalid Strimz block timestamp")
    return parsed.astimezone(UTC)


def _subscription_from_event(event: dict[str, Any]) -> dict[str, Any]:
    data = event["data"]
    subscription = data.get("subscription") if event["type"] in {
        "subscription.charged",
        "subscription.charge_failed",
        "subscription.recovery_attempt",
    } else data
    if not isinstance(subscription, dict):
        raise HTTPException(status_code=400, detail="Invalid Strimz subscription")
    return subscription


def _sponsorship_for_subscription(
    session: Session, subscription: dict[str, Any]
) -> StrimzSponsorship:
    plan_id = _as_identifier(subscription.get("planId"), "plan identifier")
    sponsorship = session.scalar(
        select(StrimzSponsorship)
        .where(StrimzSponsorship.strimz_plan_id == plan_id)
        .with_for_update()
    )
    if sponsorship is None:
        raise HTTPException(status_code=404, detail="Strimz plan is not linked to HarambeeOne")
    subscription_id = _as_identifier(subscription.get("id"), "subscription identifier")
    if (
        sponsorship.strimz_subscription_id
        and sponsorship.strimz_subscription_id != subscription_id
    ):
        raise HTTPException(status_code=409, detail="Strimz subscription does not match plan")
    if (
        subscription.get("currency") != "USDC"
        or subscription.get("amount") != str(sponsorship.amount_minor)
    ):
        raise HTTPException(status_code=409, detail="Strimz subscription terms do not match")
    payer = subscription.get("payerAddress")
    if not valid_evm_address(payer):
        raise HTTPException(status_code=400, detail="Invalid Strimz payer wallet")
    sponsorship.strimz_subscription_id = subscription_id
    sponsorship.payer_address = payer
    return sponsorship


def _process_charge(
    session: Session,
    event: dict[str, Any],
    event_record: StrimzWebhookEvent,
) -> dict[str, Any]:
    data = event["data"]
    subscription = _subscription_from_event(event)
    sponsorship = _sponsorship_for_subscription(session, subscription)
    charge = data.get("charge")
    transaction = data.get("transaction")
    if not isinstance(charge, dict) or not isinstance(transaction, dict):
        raise HTTPException(status_code=400, detail="Invalid Strimz charge evidence")
    charge_id = _as_identifier(charge.get("id"), "charge identifier")
    transaction_id = _as_identifier(transaction.get("id"), "transaction identifier")
    tx_hash = transaction.get("onchainTxHash")
    merchant = transaction.get("merchantAddress")
    payer = transaction.get("payerAddress")
    if not valid_evm_transaction_hash(tx_hash):
        raise HTTPException(status_code=400, detail="Invalid Strimz transaction hash")
    if not valid_evm_address(merchant) or not valid_evm_address(payer):
        raise HTTPException(status_code=400, detail="Invalid Strimz settlement wallet")
    destination = session.get(SupportPaymentDestination, sponsorship.payment_destination_id)
    settings = require_strimz()
    expected_wallet = (settings.strimz_merchant_wallet or "").casefold()
    subscription_id = sponsorship.strimz_subscription_id
    if (
        destination is None
        or destination.verification_status != "verified"
        or destination.channel != "strimz"
        or destination.account_reference.casefold() != expected_wallet
        or merchant.casefold() != expected_wallet
        or payer.casefold() != (sponsorship.payer_address or "").casefold()
        or charge.get("subscriptionId") != subscription_id
        or transaction.get("subscriptionId") != subscription_id
        or transaction.get("subscriptionChargeId") != charge_id
        or charge.get("status") != "succeeded"
        or charge.get("amount") != str(sponsorship.amount_minor)
        or charge.get("currency") != "USDC"
        or transaction.get("kind") != "subscription_charge"
        or transaction.get("status") != "confirmed"
        or transaction.get("amount") != str(sponsorship.amount_minor)
        or transaction.get("currency") != "USDC"
        or charge.get("onchainTxHash") != tx_hash
    ):
        raise HTTPException(status_code=409, detail="Strimz charge evidence does not match")
    duplicate = session.scalar(
        select(StrimzChargeEvidence).where(
            (StrimzChargeEvidence.charge_id == charge_id)
            | (StrimzChargeEvidence.onchain_tx_hash == tx_hash)
        )
    )
    if duplicate:
        event_record.status = "processed"
        event_record.processed_at = datetime.now(UTC)
        session.commit()
        return {"received": True, "duplicate": True}
    support_case = session.scalar(
        select(SupportCase).where(SupportCase.id == sponsorship.case_id).with_for_update()
    )
    if support_case is None:
        raise HTTPException(status_code=404, detail="Support campaign no longer exists")
    _refresh_case_target(session, support_case, "system:strimz-webhook")
    remaining = max(
        support_case.target_amount - _money_total(session, support_case.id, "verified"),
        Decimal("0"),
    )
    can_allocate = support_case.status == "published" and sponsorship.ugx_per_charge <= remaining
    evidence = StrimzChargeEvidence(
        sponsorship_id=sponsorship.id,
        event_id=event["id"],
        charge_id=charge_id,
        transaction_id=transaction_id,
        onchain_tx_hash=tx_hash,
        payer_address=payer,
        merchant_address=merchant,
        amount_minor=sponsorship.amount_minor,
        fee_amount_minor=_as_nonnegative_int(transaction.get("feeAmount"), "fee amount"),
        net_amount_minor=_as_nonnegative_int(transaction.get("netAmount"), "net amount"),
        block_number=_as_nonnegative_int(transaction.get("blockNumber"), "block number"),
        block_timestamp=_timestamp(transaction.get("blockTimestamp")),
        status="allocated" if can_allocate else "requires_review",
        review_reason=None if can_allocate else "Campaign is funded or live balance is smaller",
    )
    session.add(evidence)
    if not can_allocate:
        sponsorship.status = "cancel_pending"
        event_record.status = "processed"
        event_record.processed_at = datetime.now(UTC)
        session.add(
            AuditEvent(
                school_id=sponsorship.school_id,
                entity_type="strimz_charge_evidence",
                entity_id=evidence.id,
                action="requires_review",
                actor="system:strimz-webhook",
                summary="Confirmed Arc test charge requires school reconciliation",
            )
        )
        session.commit()
        return {"received": True, "allocated": False}
    pledge = SupportPledge(
        case_id=sponsorship.case_id,
        school_id=sponsorship.school_id,
        payment_destination_id=sponsorship.payment_destination_id,
        donor_auth_user_id=sponsorship.donor_auth_user_id,
        idempotency_key=f"strimz-charge-{charge_id}"[:80],
        public_reference=f"HSP-{uuid.uuid4().hex[:16].upper()}",
        external_reference=tx_hash,
        donor_display_name=sponsorship.donor_display_name,
        amount=sponsorship.ugx_per_charge,
        currency="UGX",
    )
    session.add(pledge)
    session.flush()
    evidence.pledge_id = pledge.id
    system_context = SchoolContext(
        user=AuthenticatedUser(id=uuid.UUID(int=0), email=f"strimz:{payer}"),
        school_id=sponsorship.school_id,
        role="owner",
    )
    try:
        result = verify_support_pledge(
            pledge.id,
            SupportPledgeVerify(action="verify"),
            session,
            system_context,
        )
    except HTTPException as error:
        evidence.status = "requires_review"
        evidence.review_reason = str(error.detail)[:240]
        sponsorship.status = "cancel_pending"
        event_record.status = "processed"
        event_record.processed_at = datetime.now(UTC)
        session.commit()
        return {"received": True, "allocated": False}
    sponsorship.status = "active"
    event_record.status = "processed"
    event_record.processed_at = datetime.now(UTC)
    session.commit()
    if result.get("campaign_status") == "funded" and sponsorship.strimz_subscription_id:
        try:
            cancel_subscription(
                sponsorship.strimz_subscription_id,
                reason="The verified HarambeeOne campaign target has been reached",
                idempotency_key=f"h1-cancel-{sponsorship.id.hex}",
                settings=settings,
            )
            sponsorship.status = "closed"
        except StrimzServiceError:
            sponsorship.status = "cancel_pending"
        session.commit()
    return {"received": True, "allocated": True, "receipt_no": result.get("receipt_no")}


@router.post("/integrations/strimz/webhook")
async def receive_strimz_webhook(
    request: Request,
    session: Session = Depends(get_session),
):
    settings = require_strimz()
    assert settings.strimz_webhook_secret is not None
    payload = await request.body()
    if len(payload) > 1_000_000:
        raise HTTPException(status_code=413, detail="Strimz webhook is too large")
    verify_webhook_signature(
        payload,
        request.headers.get("strimz-signature", ""),
        settings.strimz_webhook_secret.get_secret_value(),
    )
    event = parse_webhook_event(payload)
    payload_hash = hashlib.sha256(payload).hexdigest()
    existing = session.scalar(
        select(StrimzWebhookEvent).where(StrimzWebhookEvent.event_id == event["id"])
    )
    if existing:
        if existing.payload_hash != payload_hash:
            raise HTTPException(status_code=409, detail="Strimz event payload changed")
        return {"received": True, "duplicate": True}
    delivery_id = request.headers.get("x-strimz-delivery-id")
    if delivery_id and len(delivery_id) > 120:
        raise HTTPException(status_code=400, detail="Invalid Strimz delivery identifier")
    event_record = StrimzWebhookEvent(
        event_id=event["id"],
        delivery_id=delivery_id or None,
        event_type=event["type"],
        mode="test",
        payload_hash=payload_hash,
    )
    session.add(event_record)
    subscription = _subscription_from_event(event)
    sponsorship = _sponsorship_for_subscription(session, subscription)
    if event["type"] == "subscription.charged":
        return _process_charge(session, event, event_record)
    status_map = {
        "subscription.created": "active",
        "subscription.charge_failed": "at_risk",
        "subscription.recovery_attempt": "at_risk",
        "subscription.cancelled": "cancelled",
        "subscription.lapsed": "lapsed",
        "subscription.reactivated": "active",
    }
    next_status = status_map.get(event["type"])
    if next_status is None:
        event_record.status = "ignored"
    else:
        sponsorship.status = next_status
        event_record.status = "processed"
    event_record.processed_at = datetime.now(UTC)
    try:
        session.commit()
    except IntegrityError as error:
        session.rollback()
        duplicate = session.scalar(
            select(StrimzWebhookEvent).where(StrimzWebhookEvent.event_id == event["id"])
        )
        if duplicate and duplicate.payload_hash == payload_hash:
            return {"received": True, "duplicate": True}
        raise HTTPException(status_code=409, detail="Strimz event could not be replayed") from error
    return {"received": True}
