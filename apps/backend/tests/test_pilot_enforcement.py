import uuid
from datetime import date
from unittest.mock import Mock

import pytest
from fastapi import HTTPException

from harambeeone_api.accounts import learner_statement_csv
from harambeeone_api.auth import AuthenticatedUser, SchoolContext
from harambeeone_api.finance import arrears_worklist_csv
from harambeeone_api.integrations import _deliver, integration_overview
from harambeeone_api.models import (
    IntegrationDelivery,
    SupportCase,
    SupportNotification,
    SupportNotificationOutbox,
)
from harambeeone_api.reports import export_report_centre
from harambeeone_api.support import _public_campaign, publish_support_case, review_support_case
from harambeeone_api.support_notifications import emit_support_notification


def school_context() -> SchoolContext:
    return SchoolContext(
        user=AuthenticatedUser(id=uuid.uuid4(), email="owner@example.test"),
        school_id=uuid.uuid4(),
        role="owner",
    )


def block_feature(*_args, **_kwargs) -> None:
    raise HTTPException(status_code=403, detail="restricted")


def test_restricted_exports_stop_before_loading_private_data(monkeypatch) -> None:
    context = school_context()
    session = Mock()
    monkeypatch.setattr("harambeeone_api.accounts.require_pilot_feature", block_feature)
    monkeypatch.setattr("harambeeone_api.finance.require_pilot_feature", block_feature)
    monkeypatch.setattr("harambeeone_api.reports.require_pilot_feature", block_feature)

    with pytest.raises(HTTPException, match="403"):
        learner_statement_csv(uuid.uuid4(), uuid.uuid4(), session, context)
    with pytest.raises(HTTPException, match="403"):
        arrears_worklist_csv(
            school_id=context.school_id,
            session=session,
            context=context,
        )
    with pytest.raises(HTTPException, match="403"):
        export_report_centre(
            report_type="collections",
            school_id=context.school_id,
            period_id=uuid.uuid4(),
            start_date=date(2026, 1, 1),
            end_date=date(2026, 1, 31),
            session=session,
            context=context,
        )
    session.execute.assert_not_called()


def test_restricted_management_stops_ai_publication_and_integrations(monkeypatch) -> None:
    context = school_context()
    session = Mock()
    monkeypatch.setattr("harambeeone_api.support.require_pilot_feature", block_feature)
    monkeypatch.setattr("harambeeone_api.integrations.require_pilot_feature", block_feature)

    with pytest.raises(HTTPException, match="403"):
        publish_support_case(uuid.uuid4(), session, context)
    with pytest.raises(HTTPException, match="403"):
        review_support_case(uuid.uuid4(), Mock(), session, context)
    with pytest.raises(HTTPException, match="403"):
        integration_overview(session, context)
    session.execute.assert_not_called()


def test_restricted_public_campaign_is_indistinguishable_from_missing(monkeypatch) -> None:
    support_case = SupportCase(school_id=uuid.uuid4(), public_code="HSP-TEST")
    session = Mock()
    session.scalar.return_value = support_case
    monkeypatch.setattr(
        "harambeeone_api.support.is_restricted_pilot_school", lambda _school_id: True
    )

    with pytest.raises(HTTPException) as hidden:
        _public_campaign(session, "HSP-TEST")

    assert hidden.value.status_code == 404
    assert hidden.value.detail == "Campaign not found"


def test_restricted_notification_remains_in_app_without_provider_job(monkeypatch) -> None:
    session = Mock()
    session.scalar.return_value = None
    added: list[object] = []
    session.add.side_effect = added.append
    monkeypatch.setattr(
        "harambeeone_api.support_notifications.is_restricted_pilot_school",
        lambda _school_id: True,
    )

    notification = emit_support_notification(
        session,
        school_id=uuid.uuid4(),
        recipient_type="school",
        event_type="test",
        title="Private update",
        body="Review this update in HarambeeOne.",
        href="/dashboard",
        related_type="test",
        related_id=uuid.uuid4(),
        dedup_key=f"pilot-test-{uuid.uuid4()}",
    )

    assert isinstance(notification, SupportNotification)
    assert any(isinstance(item, SupportNotification) for item in added)
    assert not any(isinstance(item, SupportNotificationOutbox) for item in added)


def test_restricted_queued_webhook_is_abandoned_without_network(monkeypatch) -> None:
    session = Mock()
    delivery = IntegrationDelivery(
        school_id=uuid.uuid4(),
        subscription_id=uuid.uuid4(),
        event_id=uuid.uuid4(),
        status="pending",
        attempt_count=0,
    )
    post_webhook = Mock()
    monkeypatch.setattr(
        "harambeeone_api.integrations.is_restricted_pilot_school",
        lambda _school_id: True,
    )
    monkeypatch.setattr("harambeeone_api.integrations._post_webhook", post_webhook)

    result = _deliver(session, delivery)

    assert result.status == "abandoned"
    assert result.last_error == "External delivery is disabled in restricted pilot mode"
    assert result.last_attempt_at is not None
    session.commit.assert_called_once()
    post_webhook.assert_not_called()
