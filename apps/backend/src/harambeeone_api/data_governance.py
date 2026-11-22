import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from harambeeone_api.auth import SchoolContext, require_permission, require_privileged_session
from harambeeone_api.database import get_session
from harambeeone_api.models import AuditEvent, LearnerLegalHold, Student
from harambeeone_api.schemas import LearnerLegalHoldCreate, LearnerLegalHoldRelease

router = APIRouter(prefix="/api/v1/data-governance", tags=["data governance"])


def _owner(context: SchoolContext) -> None:
    if context.role != "owner":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only an institution owner can manage legal holds",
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
