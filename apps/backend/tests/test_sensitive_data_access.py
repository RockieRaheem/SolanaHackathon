import json
import uuid
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from harambeeone_api.auth import AuthenticatedUser, get_current_user
from harambeeone_api.database import Base, get_session
from harambeeone_api.main import app
from harambeeone_api.models import (
    GuardianLink,
    Person,
    School,
    SchoolMembership,
    SchoolOrganization,
    SensitiveDataAccessEvent,
    Student,
)


@pytest.fixture
def sensitive_profile_workspace():
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    user_id = uuid.uuid4()
    with Session(engine) as session:
        organization = SchoolOrganization(name="Privacy Test School")
        school = School(
            organization=organization,
            name="Privacy Test School",
            unit_name="Primary",
            unit_type="primary",
        )
        learner = Person(
            first_name="Amina",
            middle_name="Grace",
            last_name="Nabirye",
            date_of_birth=date(2013, 5, 2),
        )
        guardian = Person(
            first_name="Sarah",
            last_name="Nabirye",
            phone="+256700123456",
            email="sarah.private@example.test",
        )
        session.add_all([school, learner, guardian])
        session.flush()
        membership = SchoolMembership(
            school_id=school.id,
            auth_user_id=user_id,
            role="owner",
        )
        student = Student(
            school_id=school.id,
            person_id=learner.id,
            admission_no="PRIVATE-001",
            learner_identification_number="LIN-PRIVATE-7788",
            gender="female",
            boarding_status="day",
            nationality="Ugandan",
            previous_school="Confidential Primary School",
            special_needs="Requires protected medical support",
        )
        session.add_all([membership, student])
        session.flush()
        session.add(
            GuardianLink(
                student_id=student.id,
                person_id=guardian.id,
                relationship="mother",
                is_primary=True,
                can_receive_statements=True,
            )
        )
        session.commit()
        ids = {"school": school.id, "student": student.id, "membership": membership.id}

    def session_override():
        with Session(engine, expire_on_commit=False) as session:
            yield session

    app.dependency_overrides[get_session] = session_override
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
        id=user_id,
        email="privacy.officer@example.test",
    )
    try:
        yield engine, user_id, ids, TestClient(app)
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
        engine.dispose()


def set_role(engine, membership_id: uuid.UUID, role: str) -> None:
    with Session(engine) as session:
        membership = session.get(SchoolMembership, membership_id)
        assert membership is not None
        membership.role = role
        session.commit()


def test_owner_receives_full_profile_and_value_free_access_evidence(
    sensitive_profile_workspace,
) -> None:
    engine, user_id, ids, client = sensitive_profile_workspace

    response = client.get(f"/api/v1/students/{ids['student']}")

    assert response.status_code == 200, response.text
    profile = response.json()
    assert profile["access"]["level"] == "full"
    assert profile["access"]["can_manage_learner"] is True
    assert profile["date_of_birth"] == "2013-05-02"
    assert profile["special_needs"] == "Requires protected medical support"
    assert profile["guardians"][0]["phone"] == "+256700123456"
    assert profile["guardians"][0]["email"] == "sarah.private@example.test"
    assert len(profile["sensitive_access_events"]) == 1

    with Session(engine) as session:
        event = session.scalar(select(SensitiveDataAccessEvent))
        assert event is not None
        assert event.actor_user_id == user_id
        assert event.actor_role == "owner"
        assert event.access_level == "full"
        fields = json.loads(event.disclosed_fields_json)
        assert "special_needs" in fields
        serialized = event.disclosed_fields_json
        assert "Requires protected medical support" not in serialized
        assert "sarah.private@example.test" not in serialized
        assert "+256700123456" not in serialized


def test_cashier_receives_only_payment_identification_context(
    sensitive_profile_workspace,
) -> None:
    engine, _user_id, ids, client = sensitive_profile_workspace
    set_role(engine, ids["membership"], "cashier")

    response = client.get(f"/api/v1/students/{ids['student']}")

    assert response.status_code == 200, response.text
    profile = response.json()
    assert profile["access"]["level"] == "cashier_minimum"
    assert profile["access"]["can_manage_learner"] is False
    assert profile["learner_identification_number"] is None
    assert profile["date_of_birth"] is None
    assert profile["gender"] is None
    assert profile["nationality"] is None
    assert profile["previous_school"] is None
    assert profile["special_needs"] is None
    assert profile["guardians"][0]["name"] == "Sarah Nabirye"
    assert profile["guardians"][0]["phone"] == "•••• 3456"
    assert profile["guardians"][0]["email"] is None
    assert profile["guardians"][0]["portal_access_active"] is None
    assert profile["sensitive_access_events"] == []

    with Session(engine) as session:
        event = session.scalar(select(SensitiveDataAccessEvent))
        assert event is not None
        assert event.access_level == "cashier_minimum"
        assert "guardian_phone_masked" in json.loads(event.disclosed_fields_json)


def test_auditor_receives_financial_context_without_family_identity(
    sensitive_profile_workspace,
) -> None:
    engine, _user_id, ids, client = sensitive_profile_workspace
    set_role(engine, ids["membership"], "auditor")

    response = client.get(f"/api/v1/students/{ids['student']}")

    assert response.status_code == 200, response.text
    profile = response.json()
    assert profile["access"]["level"] == "audit_minimum"
    assert profile["guardians"][0]["name"] == "Primary guardian"
    assert profile["guardians"][0]["first_name"] is None
    assert profile["guardians"][0]["last_name"] is None
    assert profile["guardians"][0]["phone"] is None
    assert profile["guardians"][0]["email"] is None
    assert len(profile["sensitive_access_events"]) == 1
    assert "guardian_name" not in profile["sensitive_access_events"][0]["disclosed_fields"]
