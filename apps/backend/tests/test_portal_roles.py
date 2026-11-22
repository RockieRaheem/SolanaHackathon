import hashlib
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from security_helpers import privileged_user
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from harambeeone_api.auth import AuthenticatedUser, get_current_user
from harambeeone_api.database import Base, get_session
from harambeeone_api.main import app
from harambeeone_api.models import (
    AcademicPeriod,
    AcademicYear,
    DonorProfile,
    GuardianAccessRevocation,
    GuardianAccountLink,
    GuardianInvitation,
    GuardianLink,
    LearnerAnonymisation,
    LearnerLegalHold,
    Person,
    School,
    SchoolMembership,
    SchoolRetentionPolicy,
    Student,
    SupportCase,
    SupportNotification,
    SupportNotificationOutbox,
)


@pytest.fixture
def portal_workspace():
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    staff_id = uuid.uuid4()
    guardian_user_id = uuid.uuid4()
    current_user = {
        "value": AuthenticatedUser(id=staff_id, email="bursar@school.test")
    }
    with Session(engine) as session:
        school = School(name="Portal School")
        other_school = School(name="Other School")
        session.add_all([school, other_school])
        session.flush()
        session.add(SchoolMembership(school_id=school.id, auth_user_id=staff_id, role="owner"))
        learner_person = Person(first_name="Private", last_name="Learner")
        guardian_person = Person(
            first_name="Grace",
            last_name="Guardian",
            email="guardian@example.com",
            phone="+256700000001",
        )
        other_learner_person = Person(first_name="Other", last_name="Learner")
        other_guardian_person = Person(
            first_name="Other",
            last_name="Guardian",
            email="other@example.com",
            phone="+256700000002",
        )
        session.add_all(
            [learner_person, guardian_person, other_learner_person, other_guardian_person]
        )
        session.flush()
        learner = Student(
            school_id=school.id,
            person_id=learner_person.id,
            admission_no="PS-001",
            gender="female",
        )
        other_learner = Student(
            school_id=other_school.id,
            person_id=other_learner_person.id,
            admission_no="OS-001",
            gender="male",
        )
        session.add_all([learner, other_learner])
        session.flush()
        guardian = GuardianLink(
            student_id=learner.id,
            person_id=guardian_person.id,
            relationship="mother",
            is_primary=True,
        )
        other_guardian = GuardianLink(
            student_id=other_learner.id,
            person_id=other_guardian_person.id,
            relationship="father",
            is_primary=True,
        )
        session.add_all([guardian, other_guardian])
        session.commit()
        values = {
            "school_id": school.id,
            "guardian_id": guardian.id,
            "other_guardian_id": other_guardian.id,
            "learner_id": learner.id,
            "staff_id": staff_id,
            "guardian_user_id": guardian_user_id,
        }

    def session_override():
        with Session(engine, expire_on_commit=False) as session:
            yield session

    def user_override():
        return current_user["value"]

    app.dependency_overrides[get_session] = session_override
    app.dependency_overrides[get_current_user] = user_override
    try:
        yield engine, current_user, values
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
        engine.dispose()


def _invite(client: TestClient, values: dict) -> dict:
    response = client.post(
        "/api/v1/support/guardian-invitations",
        json={
            "school_id": str(values["school_id"]),
            "guardian_link_id": str(values["guardian_id"]),
        },
    )
    assert response.status_code == 201
    return response.json()


def test_guardian_invitation_is_hashed_scoped_and_single_use(portal_workspace) -> None:
    engine, current_user, values = portal_workspace
    client = TestClient(app)
    invitation = _invite(client, values)
    token = invitation["claim_token"]
    with Session(engine) as session:
        stored = session.scalar(select(GuardianInvitation))
        assert stored is not None
        assert stored.token_hash == hashlib.sha256(token.encode()).hexdigest()
        assert token not in stored.token_hash
        notification = session.scalar(select(SupportNotification))
        outbox = session.scalar(select(SupportNotificationOutbox))
        assert notification is not None and outbox is not None
        assert token not in notification.href
        assert token not in outbox.payload_json

    current_user["value"] = AuthenticatedUser(
        id=values["guardian_user_id"], email="wrong@example.com"
    )
    wrong_account = client.post(
        "/api/v1/guardian/invitations/accept", json={"token": token}
    )
    assert wrong_account.status_code == 403

    current_user["value"] = AuthenticatedUser(
        id=values["guardian_user_id"], email="guardian@example.com"
    )
    accepted = client.post("/api/v1/guardian/invitations/accept", json={"token": token})
    replay = client.post("/api/v1/guardian/invitations/accept", json={"token": token})
    learners = client.get("/api/v1/guardian/learners")

    assert accepted.status_code == 200
    assert accepted.json()["href"] == "/guardian"
    assert replay.status_code == 409
    assert learners.status_code == 200
    assert learners.json() == [
        {
            "student_id": str(values["learner_id"]),
            "school_id": str(values["school_id"]),
            "school_name": "Portal School",
            "learner_name": "Private Learner",
            "admission_no": "PS-001",
            "relationship": "mother",
            "is_primary": True,
            "verified_at": learners.json()[0]["verified_at"],
        }
    ]
    with Session(engine) as session:
        link = session.scalar(select(GuardianAccountLink))
        assert link is not None
        assert link.auth_user_id == values["guardian_user_id"]


def test_owner_revocation_immediately_removes_guardian_access(portal_workspace) -> None:
    engine, current_user, values = portal_workspace
    client = TestClient(app)
    invitation = _invite(client, values)
    current_user["value"] = AuthenticatedUser(
        id=values["guardian_user_id"], email="guardian@example.com"
    )
    accepted = client.post(
        "/api/v1/guardian/invitations/accept",
        json={"token": invitation["claim_token"]},
    )
    assert accepted.status_code == 200

    current_user["value"] = AuthenticatedUser(
        id=values["staff_id"], email="bursar@school.test"
    )
    without_mfa = client.post(
        f"/api/v1/students/{values['learner_id']}/guardians/"
        f"{values['guardian_id']}/access-revocations",
        json={
            "scope": "both",
            "reason": "The guardian requested immediate withdrawal of all digital access.",
        },
    )
    assert without_mfa.status_code == 403
    assert without_mfa.headers["X-HarambeeOne-Code"] == "MFA_REQUIRED"

    current_user["value"] = privileged_user(values["staff_id"], "bursar@school.test")
    revoked = client.post(
        f"/api/v1/students/{values['learner_id']}/guardians/"
        f"{values['guardian_id']}/access-revocations",
        json={
            "scope": "both",
            "reason": "The guardian requested immediate withdrawal of all digital access.",
        },
    )

    assert revoked.status_code == 200, revoked.text
    assert revoked.json()["portal_access_active"] is False
    assert revoked.json()["can_receive_statements"] is False
    with Session(engine) as session:
        assert session.scalar(select(GuardianAccountLink)) is None
        evidence = session.scalar(select(GuardianAccessRevocation))
        guardian = session.get(GuardianLink, values["guardian_id"])
        assert evidence is not None and evidence.scope == "both"
        assert guardian is not None and guardian.can_receive_statements is False

    current_user["value"] = AuthenticatedUser(
        id=values["guardian_user_id"], email="guardian@example.com"
    )
    assert client.get("/api/v1/guardian/learners").json() == []


def test_owner_places_and_releases_one_active_legal_hold(portal_workspace) -> None:
    engine, current_user, values = portal_workspace
    client = TestClient(app)
    payload = {
        "category": "financial_dispute",
        "reference": "CASE-2026-14",
        "reason": "The learner account is part of a documented fee dispute.",
    }
    without_mfa = client.post(
        f"/api/v1/data-governance/learners/{values['learner_id']}/legal-holds",
        json=payload,
    )
    assert without_mfa.status_code == 403
    assert without_mfa.headers["X-HarambeeOne-Code"] == "MFA_REQUIRED"

    current_user["value"] = privileged_user(values["staff_id"], "bursar@school.test")
    placed = client.post(
        f"/api/v1/data-governance/learners/{values['learner_id']}/legal-holds",
        json=payload,
    )
    assert placed.status_code == 201, placed.text
    assert placed.json()["status"] == "active"
    duplicate = client.post(
        f"/api/v1/data-governance/learners/{values['learner_id']}/legal-holds",
        json=payload,
    )
    assert duplicate.status_code == 409

    released = client.post(
        f"/api/v1/data-governance/legal-holds/{placed.json()['id']}/release",
        json={"reason": "The documented dispute was resolved and signed off."},
    )
    assert released.status_code == 200, released.text
    assert released.json()["status"] == "released"
    with Session(engine) as session:
        hold = session.scalar(select(LearnerLegalHold))
        assert hold is not None and hold.released_at is not None

    replacement = client.post(
        f"/api/v1/data-governance/learners/{values['learner_id']}/legal-holds",
        json={**payload, "reference": "CASE-2026-15"},
    )
    assert replacement.status_code == 201


def test_retention_policy_versions_and_review_fail_closed(portal_workspace) -> None:
    engine, current_user, values = portal_workspace
    client = TestClient(app)
    payload = {
        "inactive_learner_months": 12,
        "policy_reference": "BOARD-MINUTE-2026-11",
        "lawful_basis": "The school board approved this documented inactive-record review period.",
    }
    without_mfa = client.put("/api/v1/data-governance/retention-policy", json=payload)
    assert without_mfa.status_code == 403
    assert without_mfa.headers["X-HarambeeOne-Code"] == "MFA_REQUIRED"

    current_user["value"] = privileged_user(values["staff_id"], "bursar@school.test")
    first = client.put("/api/v1/data-governance/retention-policy", json=payload)
    assert first.status_code == 200, first.text
    assert first.json()["version"] == 1
    second = client.put(
        "/api/v1/data-governance/retention-policy",
        json={**payload, "inactive_learner_months": 18},
    )
    assert second.status_code == 200, second.text
    assert second.json()["version"] == 2

    active_review = client.get(
        f"/api/v1/data-governance/learners/{values['learner_id']}/retention-review"
    )
    assert active_review.status_code == 200
    assert active_review.json()["eligible_for_anonymisation_review"] is False
    assert "The learner is active" in active_review.json()["blockers"]

    with Session(engine) as session:
        student = session.get(Student, values["learner_id"])
        assert student is not None
        student.status = "archived"
        student.status_changed_at = datetime.now(UTC) - timedelta(days=600)
        session.commit()
        policies = session.scalars(
            select(SchoolRetentionPolicy).order_by(SchoolRetentionPolicy.version)
        ).all()
        assert [policy.is_active for policy in policies] == [False, True]

    eligible = client.get(
        f"/api/v1/data-governance/learners/{values['learner_id']}/retention-review"
    )
    assert eligible.status_code == 200, eligible.text
    assert eligible.json()["eligible_for_anonymisation_review"] is True
    assert eligible.json()["automatic_action"] is False

    hold = client.post(
        f"/api/v1/data-governance/learners/{values['learner_id']}/legal-holds",
        json={
            "category": "regulatory",
            "reference": "REG-2026-4",
            "reason": "A regulator requested preservation while its review remains open.",
        },
    )
    assert hold.status_code == 201
    blocked = client.get(
        f"/api/v1/data-governance/learners/{values['learner_id']}/retention-review"
    )
    assert "An active legal hold blocks lifecycle action" in blocked.json()["blockers"]


def test_owner_anonymises_only_an_eligible_learner(portal_workspace) -> None:
    engine, current_user, values = portal_workspace
    client = TestClient(app)
    current_user["value"] = privileged_user(values["staff_id"], "bursar@school.test")
    policy = client.put(
        "/api/v1/data-governance/retention-policy",
        json={
            "inactive_learner_months": 12,
            "policy_reference": "BOARD-MINUTE-2026-12",
            "lawful_basis": (
                "The board approved pseudonymisation after the documented inactive period."
            ),
        },
    )
    assert policy.status_code == 200
    with Session(engine) as session:
        student = session.get(Student, values["learner_id"])
        assert student is not None
        student.status = "archived"
        student.status_changed_at = datetime.now(UTC) - timedelta(days=400)
        session.commit()

    current_user["value"] = AuthenticatedUser(
        id=values["staff_id"], email="bursar@school.test"
    )
    without_mfa = client.post(
        f"/api/v1/data-governance/learners/{values['learner_id']}/anonymise",
        json={
            "reason": "The approved retention review found no remaining operational need.",
            "confirmation_admission_no": "PS-001",
            "confirmation_phrase": "ANONYMISE",
        },
    )
    assert without_mfa.status_code == 403
    assert without_mfa.headers["X-HarambeeOne-Code"] == "MFA_REQUIRED"

    current_user["value"] = privileged_user(values["staff_id"], "bursar@school.test")
    mismatch = client.post(
        f"/api/v1/data-governance/learners/{values['learner_id']}/anonymise",
        json={
            "reason": "The approved retention review found no remaining operational need.",
            "confirmation_admission_no": "WRONG",
            "confirmation_phrase": "ANONYMISE",
        },
    )
    assert mismatch.status_code == 422
    completed = client.post(
        f"/api/v1/data-governance/learners/{values['learner_id']}/anonymise",
        json={
            "reason": "The approved retention review found no remaining operational need.",
            "confirmation_admission_no": "PS-001",
            "confirmation_phrase": "ANONYMISE",
        },
    )
    assert completed.status_code == 200, completed.text
    assert completed.json()["financial_evidence_preserved"] is True
    assert completed.json()["admission_no"].startswith("ANON-")
    with Session(engine) as session:
        student = session.get(Student, values["learner_id"])
        evidence = session.scalar(select(LearnerAnonymisation))
        guardian = session.get(GuardianLink, values["guardian_id"])
        assert student is not None and student.anonymized_at is not None
        assert student.person.first_name == "Former"
        assert student.person.date_of_birth is None
        assert student.learner_identification_number is None
        assert evidence is not None and len(evidence.original_identity_hash) == 64
        assert guardian is not None and guardian.person.first_name == "Former"
        assert guardian.person.email is None and guardian.can_receive_statements is False

    replay = client.post(
        f"/api/v1/data-governance/learners/{values['learner_id']}/anonymise",
        json={
            "reason": "This replay must not alter the already sealed learner identity.",
            "confirmation_admission_no": completed.json()["admission_no"],
            "confirmation_phrase": "ANONYMISE",
        },
    )
    assert replay.status_code == 409


def test_support_history_blocks_anonymisation(portal_workspace) -> None:
    engine, current_user, values = portal_workspace
    client = TestClient(app)
    current_user["value"] = privileged_user(values["staff_id"], "bursar@school.test")
    policy = client.put(
        "/api/v1/data-governance/retention-policy",
        json={
            "inactive_learner_months": 1,
            "policy_reference": "SAFEGUARDING-RETENTION-1",
            "lawful_basis": "The approved safeguarding policy requires separate campaign review.",
        },
    )
    assert policy.status_code == 200
    with Session(engine) as session:
        student = session.get(Student, values["learner_id"])
        assert student is not None
        student.status = "archived"
        student.status_changed_at = datetime.now(UTC) - timedelta(days=60)
        year = AcademicYear(
            school_id=values["school_id"],
            name="2026",
            year=2026,
            start_date=date(2026, 1, 1),
            end_date=date(2026, 12, 31),
            status="closed",
        )
        session.add(year)
        session.flush()
        period = AcademicPeriod(
            academic_year_id=year.id,
            school_id=values["school_id"],
            name="Term 1",
            sequence=1,
            opening_date=date(2026, 1, 1),
            due_date=date(2026, 2, 1),
            closing_date=date(2026, 4, 30),
            status="closed",
        )
        session.add(period)
        session.flush()
        session.add(
            SupportCase(
                school_id=values["school_id"],
                period_id=period.id,
                student_id=values["learner_id"],
                public_code="SAFE-HISTORY-1",
                title="Closed safeguarded case",
                public_summary="Historical safeguarding record retained for separate review.",
                need_category="school_fees",
                target_amount=Decimal("100"),
                status="closed",
                created_by="owner@school.test",
            )
        )
        session.commit()

    review = client.get(
        f"/api/v1/data-governance/learners/{values['learner_id']}/retention-review"
    )
    assert review.status_code == 200
    assert (
        "Support or campaign history requires a separate safeguarding review"
        in review.json()["blockers"]
    )
    blocked = client.post(
        f"/api/v1/data-governance/learners/{values['learner_id']}/anonymise",
        json={
            "reason": "This must remain blocked until separate safeguarding review.",
            "confirmation_admission_no": "PS-001",
            "confirmation_phrase": "ANONYMISE",
        },
    )
    assert blocked.status_code == 409


def test_invitation_rejects_cross_school_guardian(portal_workspace) -> None:
    _engine, _current_user, values = portal_workspace
    response = TestClient(app).post(
        "/api/v1/support/guardian-invitations",
        json={
            "school_id": str(values["school_id"]),
            "guardian_link_id": str(values["other_guardian_id"]),
        },
    )

    assert response.status_code == 404


def test_expired_invitation_cannot_be_accepted(portal_workspace) -> None:
    engine, current_user, values = portal_workspace
    client = TestClient(app)
    invitation = _invite(client, values)
    with Session(engine) as session:
        stored = session.scalar(select(GuardianInvitation))
        assert stored is not None
        stored.expires_at = datetime.now(UTC) - timedelta(minutes=1)
        session.commit()
    current_user["value"] = AuthenticatedUser(
        id=values["guardian_user_id"], email="guardian@example.com"
    )

    response = client.post(
        "/api/v1/guardian/invitations/accept",
        json={"token": invitation["claim_token"]},
    )

    assert response.status_code == 410


def test_donor_activation_does_not_grant_school_or_guardian_access(portal_workspace) -> None:
    engine, current_user, _values = portal_workspace
    donor_user_id = uuid.uuid4()
    current_user["value"] = AuthenticatedUser(
        id=donor_user_id, email="donor@example.com"
    )
    client = TestClient(app)

    before = client.get("/api/v1/me/portals")
    activated = client.post(
        "/api/v1/me/donor-profile",
        json={"display_name": "Community Donor", "show_public_name": False},
    )
    after = client.get("/api/v1/me/portals")
    guardian_learners = client.get("/api/v1/guardian/learners")
    school = client.get("/api/v1/schools")

    assert before.status_code == 200
    assert before.json()["portals"] == []
    assert activated.status_code == 201
    assert [item["type"] for item in after.json()["portals"]] == ["donor"]
    assert guardian_learners.status_code == 200
    assert guardian_learners.json() == []
    assert school.status_code == 403
    with Session(engine) as session:
        assert session.get(DonorProfile, donor_user_id) is not None


def test_portal_preference_requires_an_available_role(portal_workspace) -> None:
    _engine, current_user, _values = portal_workspace
    current_user["value"] = AuthenticatedUser(id=uuid.uuid4(), email="plain@example.com")

    response = TestClient(app).patch(
        "/api/v1/me/portal-preference", json={"preferred_workspace": "guardian"}
    )

    assert response.status_code == 403
