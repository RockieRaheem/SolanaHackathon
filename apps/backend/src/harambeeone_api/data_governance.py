import hashlib
import json
import uuid
from calendar import monthrange
from datetime import UTC, datetime
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from harambeeone_api.auth import SchoolContext, require_permission, require_privileged_session
from harambeeone_api.database import get_session
from harambeeone_api.models import (
    AuditEvent,
    GuardianAccountLink,
    GuardianInvitation,
    GuardianLink,
    LearnerAnonymisation,
    LearnerLegalHold,
    LedgerEntry,
    Person,
    SchoolRetentionPolicy,
    Student,
    SupportCase,
    SupportReferral,
)
from harambeeone_api.schemas import (
    LearnerAnonymisationCreate,
    LearnerLegalHoldCreate,
    LearnerLegalHoldRelease,
    RetentionPolicyActivate,
)

router = APIRouter(prefix="/api/v1/data-governance", tags=["data governance"])


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _add_months(value: datetime, months: int) -> datetime:
    month_index = value.month - 1 + months
    year = value.year + month_index // 12
    month = month_index % 12 + 1
    day = min(value.day, monthrange(year, month)[1])
    return value.replace(year=year, month=month, day=day)


def _policy_summary(policy: SchoolRetentionPolicy | None) -> dict:
    if policy is None:
        return {"configured": False}
    return {
        "configured": True,
        "id": policy.id,
        "version": policy.version,
        "inactive_learner_months": policy.inactive_learner_months,
        "policy_reference": policy.policy_reference,
        "lawful_basis": policy.lawful_basis,
        "approved_by": policy.approved_by,
        "approved_at": policy.approved_at,
    }


def _active_policy(session: Session, school_id: uuid.UUID) -> SchoolRetentionPolicy | None:
    return session.scalar(
        select(SchoolRetentionPolicy).where(
            SchoolRetentionPolicy.school_id == school_id,
            SchoolRetentionPolicy.is_active.is_(True),
        )
    )


@router.get("/retention-policy")
def get_retention_policy(
    session: Session = Depends(get_session),
    context: SchoolContext = Depends(require_permission("students:read")),
) -> dict:
    return _policy_summary(_active_policy(session, context.school_id))


@router.put("/retention-policy")
def activate_retention_policy(
    payload: RetentionPolicyActivate,
    session: Session = Depends(get_session),
    context: SchoolContext = Depends(require_permission("students:write")),
) -> dict:
    _owner(context)
    current = _active_policy(session, context.school_id)
    version = (current.version + 1) if current else 1
    now = datetime.now(UTC)
    if current is not None:
        current.is_active = False
        current.superseded_at = now
        session.flush()
    policy = SchoolRetentionPolicy(
        school_id=context.school_id,
        version=version,
        inactive_learner_months=payload.inactive_learner_months,
        policy_reference=payload.policy_reference.strip(),
        lawful_basis=payload.lawful_basis.strip(),
        approved_by=context.actor,
        approved_at=now,
    )
    session.add(policy)
    session.flush()
    session.add(
        AuditEvent(
            school_id=context.school_id,
            entity_type="retention_policy",
            entity_id=policy.id,
            action="activated",
            actor=context.actor,
            summary=(
                f"Activated retention policy version {version}; inactive learner review "
                f"after {policy.inactive_learner_months} months"
            ),
        )
    )
    session.commit()
    return _policy_summary(policy)


@router.get("/learners/{student_id}/retention-review")
def review_learner_retention(
    student_id: uuid.UUID,
    session: Session = Depends(get_session),
    context: SchoolContext = Depends(require_permission("students:read")),
) -> dict:
    student = _student(session, context, student_id)
    policy = _active_policy(session, context.school_id)
    active_hold = session.scalar(
        select(LearnerLegalHold.id).where(
            LearnerLegalHold.school_id == context.school_id,
            LearnerLegalHold.student_id == student_id,
            LearnerLegalHold.released_at.is_(None),
        )
    )
    balance = Decimal(
        session.scalar(
            select(func.coalesce(func.sum(LedgerEntry.amount), 0)).where(
                LedgerEntry.student_id == student_id
            )
        )
        or 0
    )
    portal_access = session.scalar(
        select(GuardianAccountLink.id)
        .join(GuardianLink, GuardianLink.id == GuardianAccountLink.guardian_link_id)
        .where(
            GuardianAccountLink.school_id == context.school_id,
            GuardianLink.student_id == student_id,
        )
        .limit(1)
    )
    support_history = session.scalar(
        select(SupportCase.id).where(
            SupportCase.school_id == context.school_id,
            SupportCase.student_id == student_id,
        ).limit(1)
    ) or session.scalar(
        select(SupportReferral.id).where(
            SupportReferral.school_id == context.school_id,
            SupportReferral.student_id == student_id,
        ).limit(1)
    )
    blockers: list[str] = []
    review_after = None
    if policy is None:
        blockers.append("No approved retention policy is active")
    else:
        review_after = _add_months(
            _utc(student.status_changed_at), policy.inactive_learner_months
        )
        if review_after > datetime.now(UTC):
            blockers.append("The approved inactive-retention period has not elapsed")
    if student.status == "active":
        blockers.append("The learner is active")
    if active_hold is not None:
        blockers.append("An active legal hold blocks lifecycle action")
    if balance != Decimal("0"):
        blockers.append("The learner account has a non-zero balance")
    if portal_access is not None:
        blockers.append("Verified guardian portal access is still active")
    if support_history is not None:
        blockers.append("Support or campaign history requires a separate safeguarding review")
    return {
        "student_id": student.id,
        "status": student.status,
        "status_changed_at": student.status_changed_at,
        "policy": _policy_summary(policy),
        "review_after": review_after,
        "account_balance": balance,
        "active_legal_hold": active_hold is not None,
        "guardian_portal_access": portal_access is not None,
        "support_history": support_history is not None,
        "eligible_for_anonymisation_review": not blockers,
        "blockers": blockers,
        "automatic_action": False,
    }


@router.post("/learners/{student_id}/anonymise")
def anonymise_learner(
    student_id: uuid.UUID,
    payload: LearnerAnonymisationCreate,
    session: Session = Depends(get_session),
    context: SchoolContext = Depends(require_permission("students:write")),
) -> dict:
    _owner(context)
    student = session.scalar(
        select(Student)
        .where(Student.id == student_id, Student.school_id == context.school_id)
        .options(
            selectinload(Student.person),
            selectinload(Student.guardians).selectinload(GuardianLink.person),
        )
        .with_for_update()
    )
    if student is None:
        raise HTTPException(status_code=404, detail="Learner not found")
    if student.anonymized_at is not None:
        raise HTTPException(status_code=409, detail="Learner is already anonymised")
    if payload.confirmation_admission_no.strip() != student.admission_no:
        raise HTTPException(status_code=422, detail="Admission number confirmation does not match")
    review = review_learner_retention(student_id, session, context)
    if not review["eligible_for_anonymisation_review"]:
        raise HTTPException(
            status_code=409,
            detail={
                "message": "Learner is not eligible for anonymisation",
                "blockers": review["blockers"],
            },
        )
    policy = _active_policy(session, context.school_id)
    if policy is None:
        raise HTTPException(status_code=409, detail="No approved retention policy is active")

    guardian_links = list(student.guardians)
    guardian_ids = [link.id for link in guardian_links]
    identity_payload = {
        "student": {
            "admission_no": student.admission_no,
            "learner_identification_number": student.learner_identification_number,
            "first_name": student.person.first_name,
            "middle_name": student.person.middle_name,
            "last_name": student.person.last_name,
            "date_of_birth": student.person.date_of_birth.isoformat()
            if student.person.date_of_birth
            else None,
        },
        "guardians": [
            {
                "link_id": str(link.id),
                "person_id": str(link.person_id),
                "name": [link.person.first_name, link.person.middle_name, link.person.last_name],
                "phone": link.person.phone,
                "email": link.person.email,
            }
            for link in guardian_links
        ],
    }
    original_hash = hashlib.sha256(
        json.dumps(identity_payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    now = datetime.now(UTC)
    anonymisation = LearnerAnonymisation(
        school_id=context.school_id,
        student_id=student.id,
        retention_policy_id=policy.id,
        original_identity_hash=original_hash,
        minimized_fields_json=json.dumps(
            [
                "learner_name",
                "date_of_birth",
                "learner_identification_number",
                "admission_number",
                "nationality",
                "previous_school",
                "special_needs",
                "guardian_identity",
                "guardian_contacts",
                "guardian_invitations",
            ],
            separators=(",", ":"),
        ),
        reason=payload.reason.strip(),
        actor=context.actor,
        executed_at=now,
    )
    session.add(anonymisation)
    session.flush()

    if guardian_ids:
        invitations = session.scalars(
            select(GuardianInvitation).where(
                GuardianInvitation.school_id == context.school_id,
                GuardianInvitation.guardian_link_id.in_(guardian_ids),
            )
        ).all()
        for invitation in invitations:
            if invitation.status == "pending":
                invitation.status = "revoked"
                invitation.revoked_at = now
            invitation.invited_email = f"anonymised-{invitation.id.hex}@invalid.local"
            invitation.accepted_by_user_id = None

    original_guardian_people = {link.person.id: link.person for link in guardian_links}
    for index, link in enumerate(guardian_links, start=1):
        placeholder = Person(
            first_name="Former",
            last_name=f"Guardian {student.id.hex[:6].upper()}-{index}",
        )
        session.add(placeholder)
        session.flush()
        link.person = placeholder
        link.relationship = "other"
        link.can_receive_statements = False
    session.flush()
    for person_id, person in original_guardian_people.items():
        student_reference = session.scalar(
            select(Student.id).where(Student.person_id == person_id).limit(1)
        )
        guardian_reference = session.scalar(
            select(GuardianLink.id).where(GuardianLink.person_id == person_id).limit(1)
        )
        if student_reference is None and guardian_reference is None:
            session.delete(person)

    student.person.first_name = "Former"
    student.person.middle_name = None
    student.person.last_name = f"Learner {student.id.hex[:8].upper()}"
    student.person.phone = None
    student.person.email = None
    student.person.date_of_birth = None
    student.admission_no = f"ANON-{student.id.hex[:12].upper()}"
    student.learner_identification_number = None
    student.gender = "other"
    student.nationality = "Not retained"
    student.previous_school = None
    student.special_needs = None
    student.status = "archived"
    student.status_changed_at = now
    student.anonymized_at = now
    session.add(
        AuditEvent(
            school_id=context.school_id,
            entity_type="learner_anonymisation",
            entity_id=anonymisation.id,
            action="executed",
            actor=context.actor,
            summary=(
                f"Pseudonymised live learner identity under retention policy "
                f"version {policy.version}; financial evidence preserved"
            ),
        )
    )
    session.commit()
    return {
        "anonymisation_id": anonymisation.id,
        "student_id": student.id,
        "admission_no": student.admission_no,
        "anonymized_at": student.anonymized_at,
        "financial_evidence_preserved": True,
    }


def _owner(context: SchoolContext) -> None:
    if context.role != "owner":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only an institution owner can manage data-governance controls",
        )
    require_privileged_session(context)


def _student(session: Session, context: SchoolContext, student_id: uuid.UUID) -> Student:
    student = session.scalar(
        select(Student).where(
            Student.id == student_id,
            Student.school_id == context.school_id,
        )
    )
    if student is None:
        raise HTTPException(status_code=404, detail="Learner not found")
    return student


def _summary(hold: LearnerLegalHold) -> dict:
    return {
        "id": hold.id,
        "student_id": hold.student_id,
        "category": hold.category,
        "reference": hold.reference,
        "reason": hold.reason,
        "placed_by": hold.placed_by,
        "placed_at": hold.placed_at,
        "released_by": hold.released_by,
        "release_reason": hold.release_reason,
        "released_at": hold.released_at,
        "status": "released" if hold.released_at else "active",
    }


@router.get("/learners/{student_id}/legal-holds")
def list_learner_legal_holds(
    student_id: uuid.UUID,
    session: Session = Depends(get_session),
    context: SchoolContext = Depends(require_permission("students:read")),
) -> list[dict]:
    _student(session, context, student_id)
    holds = session.scalars(
        select(LearnerLegalHold)
        .where(
            LearnerLegalHold.school_id == context.school_id,
            LearnerLegalHold.student_id == student_id,
        )
        .order_by(LearnerLegalHold.placed_at.desc())
    ).all()
    return [_summary(hold) for hold in holds]


@router.post(
    "/learners/{student_id}/legal-holds",
    status_code=status.HTTP_201_CREATED,
)
def place_learner_legal_hold(
    student_id: uuid.UUID,
    payload: LearnerLegalHoldCreate,
    session: Session = Depends(get_session),
    context: SchoolContext = Depends(require_permission("students:write")),
) -> dict:
    _owner(context)
    student = _student(session, context, student_id)
    existing = session.scalar(
        select(LearnerLegalHold).where(
            LearnerLegalHold.school_id == context.school_id,
            LearnerLegalHold.student_id == student_id,
            LearnerLegalHold.released_at.is_(None),
        )
    )
    if existing is not None:
        raise HTTPException(status_code=409, detail="This learner already has an active legal hold")
    hold = LearnerLegalHold(
        school_id=context.school_id,
        student_id=student_id,
        category=payload.category,
        reference=payload.reference.strip() if payload.reference else None,
        reason=payload.reason.strip(),
        placed_by=context.actor,
    )
    session.add(hold)
    try:
        session.flush()
    except IntegrityError as error:
        session.rollback()
        raise HTTPException(
            status_code=409,
            detail="This learner already has an active legal hold",
        ) from error
    session.add(
        AuditEvent(
            school_id=context.school_id,
            entity_type="learner_legal_hold",
            entity_id=hold.id,
            action="placed",
            actor=context.actor,
            summary=(
                f"Placed legal hold on learner {student.admission_no}; "
                f"category {hold.category}"
            ),
        )
    )
    session.commit()
    session.refresh(hold)
    return _summary(hold)


@router.post("/legal-holds/{hold_id}/release")
def release_learner_legal_hold(
    hold_id: uuid.UUID,
    payload: LearnerLegalHoldRelease,
    session: Session = Depends(get_session),
    context: SchoolContext = Depends(require_permission("students:write")),
) -> dict:
    _owner(context)
    hold = session.scalar(
        select(LearnerLegalHold).where(
            LearnerLegalHold.id == hold_id,
            LearnerLegalHold.school_id == context.school_id,
        )
    )
    if hold is None:
        raise HTTPException(status_code=404, detail="Legal hold not found")
    if hold.released_at is not None:
        raise HTTPException(status_code=409, detail="Legal hold is already released")
    hold.released_by = context.actor
    hold.release_reason = payload.reason.strip()
    hold.released_at = datetime.now(UTC)
    session.add(
        AuditEvent(
            school_id=context.school_id,
            entity_type="learner_legal_hold",
            entity_id=hold.id,
            action="released",
            actor=context.actor,
            summary=f"Released legal hold for learner {hold.student_id}",
        )
    )
    session.commit()
    return _summary(hold)
