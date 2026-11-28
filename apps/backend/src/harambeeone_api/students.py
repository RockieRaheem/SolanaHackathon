import json
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased, selectinload

from harambeeone_api.academic_structure import (
    GRADE_TEMPLATES,
    PROGRAMME_NAMES,
    allowed_programmes,
    section_identity,
    template_classes,
)
from harambeeone_api.auth import (
    AuthenticatedUser,
    SchoolContext,
    get_current_user,
    require_permission,
    require_privileged_session,
)
from harambeeone_api.billing import (
    assign_published_general_fee,
    assign_published_requirements,
)
from harambeeone_api.database import get_session
from harambeeone_api.models import (
    AcademicClass,
    AuditEvent,
    Enrollment,
    FeeStructure,
    GuardianAccessRevocation,
    GuardianAccountLink,
    GuardianInvitation,
    GuardianLink,
    LearnerIdentity,
    LearnerProfileCorrection,
    LedgerEntry,
    Payment,
    PaymentAllocation,
    Person,
    Requirement,
    RequirementClass,
    School,
    SchoolMembership,
    SchoolOrganization,
    SchoolProgramme,
    SensitiveDataAccessEvent,
    Stream,
    Student,
)
from harambeeone_api.periods import resolve_period
from harambeeone_api.schemas import (
    BulkStudentImport,
    ClassSummary,
    ClassTemplateApply,
    ClassWrite,
    GuardianAccessRevocationCreate,
    SchoolOnboardingCreate,
    SchoolSummary,
    StreamSummary,
    StudentCreate,
    StudentList,
    StudentProfileUpdate,
    StudentRegistrationResult,
    StudentStatusUpdate,
    StudentSummary,
    StudentTransfer,
)

router = APIRouter(prefix="/api/v1", tags=["student registry"])


def _profile_value(value: object) -> object:
    return value.isoformat() if isinstance(value, date) else value


def _profile_snapshot(student: Student, guardian: GuardianLink) -> dict[str, object]:
    return {
        "first_name": student.person.first_name,
        "middle_name": student.person.middle_name,
        "last_name": student.person.last_name,
        "date_of_birth": _profile_value(student.person.date_of_birth),
        "gender": student.gender,
        "learner_identification_number": student.learner_identification_number,
        "boarding_status": student.boarding_status,
        "nationality": student.nationality,
        "previous_school": student.previous_school,
        "special_needs": student.special_needs,
        "guardian_first_name": guardian.person.first_name,
        "guardian_last_name": guardian.person.last_name,
        "guardian_relationship": guardian.relationship,
        "guardian_phone": guardian.person.phone,
        "guardian_email": guardian.person.email,
    }


def _school_programmes(school: School) -> tuple[str, ...]:
    return allowed_programmes(
        school.unit_type,
        [programme.programme_code for programme in school.programmes],
    )


def _assert_class_level(school: School, level: str) -> None:
    if level == "day_care" or level not in _school_programmes(school):
        raise HTTPException(
            status_code=422,
            detail=f"{PROGRAMME_NAMES.get(level, level)} does not belong to {school.unit_name}",
        )


@router.get("/schools", response_model=list[SchoolSummary])
def list_schools(
    session: Session = Depends(get_session),
    context: SchoolContext = Depends(require_permission("school:read")),
) -> list[SchoolSummary]:
    schools = session.scalars(
        select(School)
        .where(School.id == context.school_id)
        .order_by(School.name)
        .options(selectinload(School.programmes))
    ).all()
    return [SchoolSummary.model_validate(school, from_attributes=True) for school in schools]


@router.get("/academic-structure/templates")
def academic_structure_templates(
    _user: AuthenticatedUser = Depends(get_current_user),
) -> list[dict]:
    return [
        {
            "code": code,
            "name": name,
            "classes": [
                {"canonical_code": grade_code, "name": grade_name}
                for grade_code, grade_name in GRADE_TEMPLATES.get(code, [])
            ],
        }
        for code, name in PROGRAMME_NAMES.items()
    ]


@router.post("/schools", response_model=SchoolSummary, status_code=status.HTTP_201_CREATED)
def create_school(
    payload: SchoolOnboardingCreate,
    session: Session = Depends(get_session),
    context: SchoolContext = Depends(require_permission("school:manage")),
) -> SchoolSummary:
    user = context.user
    if context.role != "owner":
        raise HTTPException(
            status_code=403, detail="Only an institution owner can add another school section"
        )
    existing_school = session.get(School, context.school_id)
    organization = existing_school.organization if existing_school else None
    if organization is None:
        organization = SchoolOrganization(
            name=existing_school.name if existing_school else payload.name,
            district=existing_school.district if existing_school else payload.district,
            emis_code=existing_school.emis_code if existing_school else payload.emis_code,
        )
        session.add(organization)
        session.flush()
    unit_type, unit_name = section_identity(payload.programme_codes)
    duplicate_unit = session.scalar(
        select(School.id).where(
            School.organization_id == organization.id,
            School.unit_type == unit_type,
        )
    )
    if duplicate_unit is not None:
        raise HTTPException(status_code=409, detail=f"The {unit_name.lower()} already exists")
    school = School(
        organization=organization,
        name=organization.name,
        unit_name=unit_name,
        unit_type=unit_type,
        district=organization.district,
        emis_code=None,
    )
    school.programmes = [
        SchoolProgramme(
            programme_code=code,
            display_name=PROGRAMME_NAMES[code],
            sort_order=index,
        )
        for index, code in enumerate(payload.programme_codes, start=1)
    ]
    selected_codes = set(payload.canonical_codes)
    rows = template_classes(payload.programme_codes)
    if selected_codes:
        rows = [row for row in rows if row[0] in selected_codes]
    school.classes = [
        AcademicClass(
            name=name,
            level=programme_code,
            canonical_code=canonical_code,
            sort_order=index,
            streams=[Stream(name=stream) for stream in payload.default_streams],
        )
        for index, (canonical_code, name, programme_code) in enumerate(rows, start=1)
    ]
    school.memberships = [
        SchoolMembership(auth_user_id=user.id, member_email=user.email, role="owner")
    ]
    session.add(school)
    try:
        session.flush()
        session.add(
            AuditEvent(
                school_id=school.id,
                entity_type="school",
                entity_id=school.id,
                action="created",
                actor=user.email or str(user.id),
                summary=f"Created institution workspace for {school.name}",
            )
        )
        session.commit()
    except IntegrityError as error:
        session.rollback()
        raise HTTPException(
            status_code=409, detail="This institution or school section is already registered"
        ) from error
    session.refresh(school, attribute_names=["programmes"])
    return SchoolSummary.model_validate(school, from_attributes=True)


@router.get("/schools/{school_id}/classes", response_model=list[ClassSummary])
def list_classes(
    school_id: uuid.UUID,
    session: Session = Depends(get_session),
    context: SchoolContext = Depends(require_permission("school:read")),
) -> list[ClassSummary]:
    context.assert_school(school_id)
    school = session.scalar(
        select(School).where(School.id == school_id).options(selectinload(School.programmes))
    )
    if school is None:
        raise HTTPException(status_code=404, detail="School not found")
    programmes = tuple(code for code in _school_programmes(school) if code != "day_care")
    rows = session.execute(
        select(
            AcademicClass,
            func.count(func.distinct(Enrollment.student_id)),
            func.count(func.distinct(FeeStructure.id)).filter(FeeStructure.status == "draft"),
            func.count(func.distinct(FeeStructure.id)).filter(FeeStructure.status == "published"),
            func.count(func.distinct(RequirementClass.requirement_id)).filter(
                Requirement.status == "draft"
            ),
            func.count(func.distinct(RequirementClass.requirement_id)).filter(
                Requirement.status == "published"
            ),
        )
        .outerjoin(Enrollment, Enrollment.class_id == AcademicClass.id)
        .outerjoin(FeeStructure, FeeStructure.class_id == AcademicClass.id)
        .outerjoin(RequirementClass, RequirementClass.class_id == AcademicClass.id)
        .outerjoin(Requirement, Requirement.id == RequirementClass.requirement_id)
        .where(
            AcademicClass.school_id == school_id,
            AcademicClass.level.in_(programmes),
        )
        .group_by(AcademicClass.id)
        .order_by(AcademicClass.sort_order)
        .options(selectinload(AcademicClass.streams))
    ).all()
    return [
        _class_summary(
            academic_class,
            student_count,
            draft_fee_count=draft_fee_count,
            published_fee_count=published_fee_count,
            draft_requirement_count=draft_requirement_count,
            published_requirement_count=published_requirement_count,
        )
        for (
            academic_class,
            student_count,
            draft_fee_count,
            published_fee_count,
            draft_requirement_count,
            published_requirement_count,
        ) in rows
    ]


@router.post(
    "/schools/{school_id}/classes",
    response_model=ClassSummary,
    status_code=status.HTTP_201_CREATED,
)
def create_class(
    school_id: uuid.UUID,
    payload: ClassWrite,
    session: Session = Depends(get_session),
    context: SchoolContext = Depends(require_permission("school:manage")),
) -> ClassSummary:
    context.assert_school(school_id)
    school = session.scalar(
        select(School).where(School.id == school_id).options(selectinload(School.programmes))
    )
    if school is None:
        raise HTTPException(status_code=404, detail="School not found")
    _assert_class_level(school, payload.level)
    academic_class = AcademicClass(
        school_id=school_id,
        name=payload.name,
        level=payload.level,
        canonical_code=payload.canonical_code,
        sort_order=payload.sort_order,
    )
    academic_class.streams = [Stream(name=name) for name in payload.streams]
    session.add(academic_class)
    try:
        session.flush()
        session.add(
            AuditEvent(
                school_id=context.school_id,
                entity_type="academic_class",
                entity_id=academic_class.id,
                action="created",
                actor=context.actor,
                summary=f"Created class {academic_class.name}",
            )
        )
        session.commit()
    except IntegrityError as error:
        session.rollback()
        raise HTTPException(
            status_code=409, detail="A class with this name already exists"
        ) from error
    session.refresh(academic_class)
    return _class_summary(academic_class, 0)


@router.post(
    "/schools/{school_id}/classes/apply-template",
    response_model=list[ClassSummary],
    status_code=status.HTTP_201_CREATED,
)
def apply_class_template(
    school_id: uuid.UUID,
    payload: ClassTemplateApply,
    session: Session = Depends(get_session),
    context: SchoolContext = Depends(require_permission("school:manage")),
) -> list[ClassSummary]:
    context.assert_school(school_id)
    school = session.scalar(
        select(School)
        .where(School.id == school_id)
        .options(selectinload(School.programmes), selectinload(School.classes))
    )
    if school is None:
        raise HTTPException(status_code=404, detail="School not found")
    allowed = set(_school_programmes(school))
    requested = set(payload.programme_codes)
    if not requested.issubset(allowed):
        raise HTTPException(
            status_code=422,
            detail=f"Standard levels must belong to {school.unit_name}",
        )
    existing_codes = {
        item.canonical_code for item in school.classes if item.canonical_code is not None
    }
    existing_names = {item.name.casefold() for item in school.classes}
    selected_codes = set(payload.canonical_codes)
    rows = template_classes(payload.programme_codes)
    if selected_codes:
        rows = [row for row in rows if row[0] in selected_codes]
    rows = [
        row
        for row in rows
        if row[0] not in existing_codes and row[1].casefold() not in existing_names
    ]
    next_order = max((item.sort_order for item in school.classes), default=0) + 1
    created = [
        AcademicClass(
            school_id=school.id,
            name=name,
            level=programme_code,
            canonical_code=canonical_code,
            sort_order=next_order + index,
            streams=[Stream(name=stream) for stream in payload.streams],
        )
        for index, (canonical_code, name, programme_code) in enumerate(rows)
    ]
    configured = {item.programme_code for item in school.programmes}
    for code in payload.programme_codes:
        if code not in configured:
            school.programmes.append(
                SchoolProgramme(
                    programme_code=code,
                    display_name=PROGRAMME_NAMES[code],
                    sort_order=len(school.programmes) + 1,
                )
            )
    session.add_all(created)
    try:
        session.flush()
        session.add(
            AuditEvent(
                school_id=context.school_id,
                entity_type="academic_structure",
                entity_id=school.id,
                action="updated",
                actor=context.actor,
                summary=f"Added {len(created)} classes from standard templates",
            )
        )
        session.commit()
    except IntegrityError as error:
        session.rollback()
        raise HTTPException(status_code=409, detail="One or more classes already exist") from error
    for academic_class in created:
        session.refresh(academic_class, attribute_names=["streams"])
    return [_class_summary(academic_class, 0) for academic_class in created]


@router.put("/classes/{class_id}", response_model=ClassSummary)
def update_class(
    class_id: uuid.UUID,
    payload: ClassWrite,
    session: Session = Depends(get_session),
    context: SchoolContext = Depends(require_permission("school:manage")),
) -> ClassSummary:
    academic_class = session.scalar(
        select(AcademicClass)
        .where(AcademicClass.id == class_id, AcademicClass.school_id == context.school_id)
        .options(selectinload(AcademicClass.streams))
    )
    if academic_class is None:
        raise HTTPException(status_code=404, detail="Class not found")
    existing = {stream.name.casefold(): stream for stream in academic_class.streams}
    school = session.scalar(
        select(School)
        .where(School.id == context.school_id)
        .options(selectinload(School.programmes))
    )
    if school is None:
        raise HTTPException(status_code=404, detail="School not found")
    _assert_class_level(school, payload.level)
    requested = {name.casefold(): name for name in payload.streams}
    removed = [stream for key, stream in existing.items() if key not in requested]
    for stream in removed:
        enrollment_count = session.scalar(
            select(func.count(Enrollment.id)).where(Enrollment.stream_id == stream.id)
        )
        if enrollment_count:
            raise HTTPException(
                status_code=409,
                detail=f"Stream {stream.name} still has enrolled learners and cannot be removed",
            )
    academic_class.name = payload.name
    academic_class.level = payload.level
    academic_class.canonical_code = payload.canonical_code
    academic_class.sort_order = payload.sort_order
    for stream in removed:
        session.delete(stream)
    for key, name in requested.items():
        if key in existing:
            existing[key].name = name
        else:
            academic_class.streams.append(Stream(name=name))
    session.add(
        AuditEvent(
            school_id=context.school_id,
            entity_type="academic_class",
            entity_id=academic_class.id,
            action="updated",
            actor=context.actor,
            summary=f"Updated class {academic_class.name} and its streams",
        )
    )
    try:
        session.commit()
    except IntegrityError as error:
        session.rollback()
        raise HTTPException(
            status_code=409, detail="Class or stream name already exists"
        ) from error
    session.refresh(academic_class, attribute_names=["streams"])
    count = session.scalar(
        select(func.count(func.distinct(Enrollment.student_id))).where(
            Enrollment.class_id == academic_class.id
        )
    )
    return _class_summary(academic_class, count or 0)


@router.delete("/classes/{class_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_class(
    class_id: uuid.UUID,
    session: Session = Depends(get_session),
    context: SchoolContext = Depends(require_permission("school:manage")),
) -> Response:
    academic_class = session.scalar(
        select(AcademicClass).where(
            AcademicClass.id == class_id, AcademicClass.school_id == context.school_id
        )
    )
    if academic_class is None:
        raise HTTPException(status_code=404, detail="Class not found")
    enrollment_count = session.scalar(
        select(func.count(Enrollment.id)).where(Enrollment.class_id == class_id)
    )
    if enrollment_count:
        raise HTTPException(
            status_code=409,
            detail=(
                f"This class has {enrollment_count} historical learner placement"
                f"{'s' if enrollment_count != 1 else ''}. Keep it for audit history or rename it."
            ),
        )
    fee_plans = session.scalars(
        select(FeeStructure)
        .where(FeeStructure.class_id == class_id)
        .options(
            selectinload(FeeStructure.items),
            selectinload(FeeStructure.installments),
            selectinload(FeeStructure.selected_learners),
        )
    ).all()
    if any(plan.status == "published" for plan in fee_plans):
        raise HTTPException(
            status_code=409,
            detail=(
                "This class has published financial history and cannot be deleted. "
                "Rename it if the section no longer uses it."
            ),
        )
    requirement_rows = session.execute(
        select(RequirementClass, Requirement)
        .join(Requirement, Requirement.id == RequirementClass.requirement_id)
        .where(RequirementClass.class_id == class_id)
        .options(selectinload(Requirement.classes), selectinload(Requirement.assignments))
    ).all()
    if any(
        requirement.status == "published" or requirement.assignments
        for _link, requirement in requirement_rows
    ):
        raise HTTPException(
            status_code=409,
            detail=(
                "This class is part of published requirement history and cannot be deleted. "
                "Rename it if the section no longer uses it."
            ),
        )
    removed_drafts = len(fee_plans) + len(requirement_rows)
    for plan in fee_plans:
        session.delete(plan)
    for link, requirement in requirement_rows:
        if len(requirement.classes) == 1:
            session.delete(requirement)
        else:
            session.delete(link)
    programme = session.scalar(
        select(SchoolProgramme).where(
            SchoolProgramme.school_id == context.school_id,
            SchoolProgramme.programme_code == academic_class.level,
        )
    )
    other_class = session.scalar(
        select(AcademicClass.id).where(
            AcademicClass.school_id == context.school_id,
            AcademicClass.level == academic_class.level,
            AcademicClass.id != academic_class.id,
        )
    )
    if programme is not None and other_class is None:
        session.delete(programme)
    session.add(
        AuditEvent(
            school_id=context.school_id,
            entity_type="academic_class",
            entity_id=academic_class.id,
            action="deleted",
            actor=context.actor,
            summary=(
                f"Deleted unused class {academic_class.name} and {removed_drafts} "
                "unused draft configuration records"
            ),
        )
    )
    session.delete(academic_class)
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _class_summary(
    academic_class: AcademicClass,
    student_count: int,
    *,
    draft_fee_count: int = 0,
    published_fee_count: int = 0,
    draft_requirement_count: int = 0,
    published_requirement_count: int = 0,
) -> ClassSummary:
    delete_blocker = None
    if student_count:
        delete_blocker = "Historical learner placements must be preserved"
    elif published_fee_count:
        delete_blocker = "Published financial history must be preserved"
    elif published_requirement_count:
        delete_blocker = "Published requirement history must be preserved"
    return ClassSummary(
        id=academic_class.id,
        name=academic_class.name,
        level=academic_class.level,
        canonical_code=academic_class.canonical_code,
        sort_order=academic_class.sort_order,
        student_count=student_count,
        draft_fee_count=draft_fee_count,
        published_fee_count=published_fee_count,
        draft_requirement_count=draft_requirement_count,
        published_requirement_count=published_requirement_count,
        requirement_count=draft_requirement_count + published_requirement_count,
        can_delete=delete_blocker is None,
        delete_blocker=delete_blocker,
        streams=[
            StreamSummary(id=stream.id, name=stream.name) for stream in academic_class.streams
        ],
    )


@router.get("/students", response_model=StudentList)
def list_students(
    school_id: uuid.UUID,
    period_id: uuid.UUID | None = None,
    search: str | None = Query(default=None, max_length=100),
    class_id: uuid.UUID | None = None,
    session: Session = Depends(get_session),
    context: SchoolContext = Depends(require_permission("students:read")),
) -> StudentList:
    context.assert_school(school_id)
    period = resolve_period(session, school_id=school_id, period_id=period_id)
    guardian_person = aliased(Person)
    statement = (
        select(Student, Person, Enrollment, AcademicClass, Stream, GuardianLink, guardian_person)
        .join(Person, Student.person_id == Person.id)
        .outerjoin(
            Enrollment,
            (Enrollment.student_id == Student.id) & (Enrollment.period_id == period.id),
        )
        .outerjoin(AcademicClass, AcademicClass.id == Enrollment.class_id)
        .outerjoin(Stream, Stream.id == Enrollment.stream_id)
        .join(
            GuardianLink,
            (GuardianLink.student_id == Student.id) & GuardianLink.is_primary.is_(True),
        )
        .join(guardian_person, guardian_person.id == GuardianLink.person_id)
        .where(Student.school_id == school_id, Student.status == "active")
    )
    if class_id:
        statement = statement.where(Enrollment.class_id == class_id)
    if search:
        term = f"%{search.strip()}%"
        statement = statement.where(
            or_(
                Student.admission_no.ilike(term),
                Person.first_name.ilike(term),
                Person.last_name.ilike(term),
            )
        )
    rows = session.execute(statement.order_by(Person.last_name, Person.first_name)).all()
    items = [
        StudentSummary(
            id=student.id,
            admission_no=student.admission_no,
            full_name=" ".join(
                filter(None, [person.first_name, person.middle_name, person.last_name])
            ),
            gender=student.gender,
            status=student.status,
            class_name=academic_class.name if academic_class else "Day care / ungraded",
            stream_name=stream.name if stream else None,
            primary_guardian=f"{guardian.first_name} {guardian.last_name}",
            guardian_phone=guardian.phone or "",
        )
        for student, person, _enrollment, academic_class, stream, _link, guardian in rows
    ]
    return StudentList(items=items, total=len(items))


@router.get("/students/{student_id}")
def get_student_profile(
    student_id: uuid.UUID,
    session: Session = Depends(get_session),
    context: SchoolContext = Depends(require_permission("students:read")),
) -> dict:
    student = session.scalar(
        select(Student)
        .where(Student.id == student_id, Student.school_id == context.school_id)
        .options(
            selectinload(Student.person),
            selectinload(Student.guardians).selectinload(GuardianLink.person),
            selectinload(Student.enrollments).selectinload(Enrollment.academic_class),
            selectinload(Student.enrollments).selectinload(Enrollment.stream),
        )
    )
    if student is None:
        raise HTTPException(status_code=404, detail="Learner not found")
    enrollments = sorted(
        student.enrollments, key=lambda item: (item.academic_year, item.term), reverse=True
    )
    current = enrollments[0] if enrollments else None
    totals = dict(
        session.execute(
            select(LedgerEntry.entry_type, func.coalesce(func.sum(LedgerEntry.amount), 0))
            .where(LedgerEntry.student_id == student_id)
            .group_by(LedgerEntry.entry_type)
        ).all()
    )
    payments = session.scalars(
        select(Payment)
        .join(PaymentAllocation, PaymentAllocation.payment_id == Payment.id)
        .where(PaymentAllocation.student_id == student_id)
        .order_by(Payment.received_at.desc())
    ).all()
    charged = sum(
        (
            amount
            for entry_type, amount in totals.items()
            if amount > 0 and entry_type not in {"refund", "reversal"}
        ),
        Decimal("0"),
    )
    paid = -totals.get("payment", Decimal("0"))
    balance = sum(totals.values(), Decimal("0"))
    full_identity_access = context.role in {"owner", "bursar"}
    access_level = (
        "full"
        if full_identity_access
        else "cashier_minimum"
        if context.role == "cashier"
        else "audit_minimum"
    )
    disclosed_fields = (
        [
            "admission_no",
            "learner_identification_number",
            "learner_name",
            "date_of_birth",
            "gender",
            "boarding_status",
            "nationality",
            "previous_school",
            "special_needs",
            "guardian_name",
            "guardian_relationship",
            "guardian_phone",
            "guardian_email",
            "guardian_access_status",
            "financial_summary",
            "payment_history",
        ]
        if full_identity_access
        else [
            "admission_no",
            "learner_name",
            "boarding_status",
            "guardian_name",
            "guardian_relationship",
            "guardian_phone_masked",
            "financial_summary",
            "payment_history",
        ]
        if context.role == "cashier"
        else [
            "admission_no",
            "learner_name",
            "boarding_status",
            "guardian_relationship",
            "financial_summary",
            "payment_history",
        ]
    )
    guardian_link_ids = [link.id for link in student.guardians]
    portal_guardian_ids = (
        set(
            session.scalars(
                select(GuardianAccountLink.guardian_link_id).where(
                    GuardianAccountLink.school_id == context.school_id,
                    GuardianAccountLink.guardian_link_id.in_(guardian_link_ids),
                )
            ).all()
        )
        if guardian_link_ids
        else set()
    )
    guardian_rows = []
    for link in student.guardians:
        if full_identity_access:
            guardian_name = f"{link.person.first_name} {link.person.last_name}"
            guardian_phone = link.person.phone
            guardian_email = link.person.email
        elif context.role == "cashier":
            guardian_name = f"{link.person.first_name} {link.person.last_name}"
            digits = "".join(
                character for character in (link.person.phone or "") if character.isdigit()
            )
            guardian_phone = f"•••• {digits[-4:]}" if digits else None
            guardian_email = None
        else:
            guardian_name = "Primary guardian" if link.is_primary else "Guardian"
            guardian_phone = None
            guardian_email = None
        guardian_rows.append(
            {
                "id": link.person.id,
                "link_id": link.id,
                "first_name": link.person.first_name if full_identity_access else None,
                "last_name": link.person.last_name if full_identity_access else None,
                "name": guardian_name,
                "relationship": link.relationship,
                "phone": guardian_phone,
                "email": guardian_email,
                "is_primary": link.is_primary,
                "can_receive_statements": (
                    link.can_receive_statements if full_identity_access else None
                ),
                "portal_access_active": (
                    link.id in portal_guardian_ids if full_identity_access else None
                ),
            }
        )
    access_event = SensitiveDataAccessEvent(
        school_id=context.school_id,
        student_id=student.id,
        actor_user_id=context.user.id,
        actor_role=context.role,
        purpose="learner_financial_account",
        access_level=access_level,
        disclosed_fields_json=json.dumps(disclosed_fields, separators=(",", ":")),
    )
    session.add(access_event)
    session.flush()
    access_events = []
    if context.role != "cashier":
        access_events = [
            {
                "id": item.id,
                "actor_user_id": item.actor_user_id,
                "actor_role": item.actor_role,
                "purpose": item.purpose,
                "access_level": item.access_level,
                "disclosed_fields": json.loads(item.disclosed_fields_json),
                "occurred_at": item.occurred_at,
            }
            for item in session.scalars(
                select(SensitiveDataAccessEvent)
                .where(
                    SensitiveDataAccessEvent.school_id == context.school_id,
                    SensitiveDataAccessEvent.student_id == student.id,
                )
                .order_by(
                    SensitiveDataAccessEvent.occurred_at.desc(), SensitiveDataAccessEvent.id.desc()
                )
                .limit(20)
            ).all()
        ]
    response = {
        "id": student.id,
        "school_id": student.school_id,
        "admission_no": student.admission_no,
        "learner_identification_number": (
            student.learner_identification_number if full_identity_access else None
        ),
        "first_name": student.person.first_name,
        "middle_name": student.person.middle_name,
        "last_name": student.person.last_name,
        "date_of_birth": student.person.date_of_birth if full_identity_access else None,
        "gender": student.gender if full_identity_access else None,
        "status": student.status,
        "anonymized_at": student.anonymized_at,
        "boarding_status": student.boarding_status,
        "nationality": student.nationality if full_identity_access else None,
        "previous_school": student.previous_school if full_identity_access else None,
        "special_needs": student.special_needs if full_identity_access else None,
        "placement": {
            "class_name": current.academic_class.name if current else None,
            "stream_name": current.stream.name if current and current.stream else None,
            "academic_year": current.academic_year if current else None,
            "term": current.term if current else None,
        },
        "guardians": guardian_rows,
        "financials": {"billed": charged, "paid": paid, "balance": balance},
        "payments": [
            {
                "id": payment.id,
                "reference": payment.external_reference,
                "channel": payment.channel,
                "amount": payment.amount,
                "status": payment.status,
                "received_at": payment.received_at,
            }
            for payment in payments
        ],
        "access": {
            "level": access_level,
            "can_manage_learner": full_identity_access,
            "can_manage_guardian_access": full_identity_access,
            "can_view_access_evidence": context.role != "cashier",
            "redacted_fields": []
            if full_identity_access
            else [
                "learner_identification_number",
                "date_of_birth",
                "gender",
                "nationality",
                "previous_school",
                "special_needs",
                "guardian_email",
                "guardian_access_status",
            ],
        },
        "sensitive_access_events": access_events,
    }
    session.commit()
    return response


@router.post("/students/{student_id}/guardians/{guardian_link_id}/access-revocations")
def revoke_guardian_access(
    student_id: uuid.UUID,
    guardian_link_id: uuid.UUID,
    payload: GuardianAccessRevocationCreate,
    session: Session = Depends(get_session),
    context: SchoolContext = Depends(require_permission("students:write")),
) -> dict:
    if context.role != "owner":
        raise HTTPException(
            status_code=403,
            detail="Only an institution owner can revoke guardian access",
        )
    require_privileged_session(context)
    guardian = session.scalar(
        select(GuardianLink)
        .join(Student, Student.id == GuardianLink.student_id)
        .where(
            GuardianLink.id == guardian_link_id,
            GuardianLink.student_id == student_id,
            Student.school_id == context.school_id,
        )
        .options(selectinload(GuardianLink.person))
    )
    if guardian is None:
        raise HTTPException(status_code=404, detail="Guardian access record not found")

    account_link = session.scalar(
        select(GuardianAccountLink).where(
            GuardianAccountLink.school_id == context.school_id,
            GuardianAccountLink.guardian_link_id == guardian.id,
        )
    )
    revoke_portal = payload.scope in {"portal", "both"}
    revoke_statements = payload.scope in {"statements", "both"}
    if revoke_portal and account_link is None:
        pending_invitation = session.scalar(
            select(GuardianInvitation)
            .where(
                GuardianInvitation.school_id == context.school_id,
                GuardianInvitation.guardian_link_id == guardian.id,
                GuardianInvitation.status == "pending",
            )
            .limit(1)
        )
        if pending_invitation is None and not revoke_statements:
            raise HTTPException(status_code=409, detail="Guardian portal access is not active")
    if revoke_statements and not guardian.can_receive_statements and not revoke_portal:
        raise HTTPException(status_code=409, detail="Statement access is already withdrawn")

    auth_user_id = account_link.auth_user_id if account_link else None
    if account_link is not None and revoke_portal:
        session.delete(account_link)
    if revoke_portal:
        pending_invitations = session.scalars(
            select(GuardianInvitation).where(
                GuardianInvitation.school_id == context.school_id,
                GuardianInvitation.guardian_link_id == guardian.id,
                GuardianInvitation.status == "pending",
            )
        ).all()
        for invitation in pending_invitations:
            invitation.status = "revoked"
            invitation.revoked_at = datetime.now(UTC)
    if revoke_statements:
        guardian.can_receive_statements = False

    revocation = GuardianAccessRevocation(
        school_id=context.school_id,
        student_id=student_id,
        guardian_link_id=guardian.id,
        auth_user_id=auth_user_id,
        scope=payload.scope,
        reason=payload.reason.strip(),
        actor=context.actor,
    )
    session.add(revocation)
    session.flush()
    session.add(
        AuditEvent(
            school_id=context.school_id,
            entity_type="guardian_access",
            entity_id=guardian.id,
            action="revoked",
            actor=context.actor,
            summary=(
                f"Revoked {payload.scope} access for guardian of learner; evidence {revocation.id}"
            ),
        )
    )
    session.commit()
    return {
        "revocation_id": revocation.id,
        "scope": revocation.scope,
        "portal_access_active": False if revoke_portal else account_link is not None,
        "can_receive_statements": guardian.can_receive_statements,
    }


@router.patch("/students/{student_id}/status")
def update_student_status(
    student_id: uuid.UUID,
    payload: StudentStatusUpdate,
    session: Session = Depends(get_session),
    context: SchoolContext = Depends(require_permission("students:write")),
) -> dict:
    student = session.scalar(
        select(Student).where(Student.id == student_id, Student.school_id == context.school_id)
    )
    if student is None:
        raise HTTPException(status_code=404, detail="Learner not found")
    if student.anonymized_at is not None:
        raise HTTPException(status_code=409, detail="An anonymised learner cannot be changed")
    if student.status == payload.status:
        raise HTTPException(status_code=409, detail="Learner already has this status")
    student.status = payload.status
    student.status_changed_at = datetime.now(UTC)
    session.add(
        AuditEvent(
            school_id=context.school_id,
            entity_type="student",
            entity_id=student.id,
            action="status_updated",
            actor=context.actor,
            summary=f"Changed learner {student.admission_no} status to {student.status}",
        )
    )
    session.commit()
    return {"id": student.id, "status": student.status}


@router.put("/students/{student_id}/profile")
def update_student_profile(
    student_id: uuid.UUID,
    payload: StudentProfileUpdate,
    session: Session = Depends(get_session),
    context: SchoolContext = Depends(require_permission("students:write")),
) -> dict:
    if context.role not in {"owner", "bursar"}:
        raise HTTPException(
            status_code=403,
            detail="Only an institution owner or bursar can correct identity data",
        )
    require_privileged_session(context)
    student = session.scalar(
        select(Student)
        .where(Student.id == student_id, Student.school_id == context.school_id)
        .options(selectinload(Student.person))
    )
    link = session.scalar(
        select(GuardianLink)
        .where(
            GuardianLink.student_id == student_id,
            GuardianLink.person_id == payload.guardian_id,
            GuardianLink.is_primary.is_(True),
        )
        .options(selectinload(GuardianLink.person))
    )
    if student is None:
        raise HTTPException(status_code=404, detail="Learner not found")
    if student.anonymized_at is not None:
        raise HTTPException(status_code=409, detail="An anonymised learner cannot be changed")
    if link is None:
        raise HTTPException(status_code=422, detail="Primary guardian does not belong to learner")
    before = _profile_snapshot(student, link)
    student.person.first_name = payload.first_name.strip()
    student.person.middle_name = payload.middle_name.strip() if payload.middle_name else None
    student.person.last_name = payload.last_name.strip()
    student.person.date_of_birth = payload.date_of_birth
    student.gender = payload.gender
    student.learner_identification_number = payload.learner_identification_number or None
    student.boarding_status = payload.boarding_status
    student.nationality = payload.nationality.strip()
    student.previous_school = payload.previous_school or None
    student.special_needs = payload.special_needs or None
    link.person.first_name = payload.guardian_first_name.strip()
    link.person.last_name = payload.guardian_last_name.strip()
    link.person.phone = payload.guardian_phone.strip()
    link.person.email = str(payload.guardian_email) if payload.guardian_email else None
    link.relationship = payload.guardian_relationship
    after = _profile_snapshot(student, link)
    changed_fields = sorted(key for key, value in after.items() if value != before[key])
    if not changed_fields:
        raise HTTPException(status_code=409, detail="No profile details have changed")
    correction = LearnerProfileCorrection(
        school_id=context.school_id,
        student_id=student.id,
        changed_fields_json=json.dumps(changed_fields, separators=(",", ":")),
        before_json=json.dumps(before, separators=(",", ":"), sort_keys=True),
        after_json=json.dumps(after, separators=(",", ":"), sort_keys=True),
        reason=payload.correction_reason.strip(),
        actor=context.actor,
    )
    session.add(correction)
    session.flush()
    session.add(
        AuditEvent(
            school_id=context.school_id,
            entity_type="student",
            entity_id=student.id,
            action="updated",
            actor=context.actor,
            summary=(
                f"Corrected {len(changed_fields)} profile field(s) for learner "
                f"{student.admission_no}; evidence {correction.id}"
            ),
        )
    )
    try:
        session.commit()
    except IntegrityError as error:
        session.rollback()
        raise HTTPException(
            status_code=409, detail="Learner identification number already exists"
        ) from error
    return {
        "id": student.id,
        "updated": True,
        "correction_id": correction.id,
        "changed_fields": changed_fields,
    }


@router.post("/students/{student_id}/transfer")
def transfer_student(
    student_id: uuid.UUID,
    payload: StudentTransfer,
    session: Session = Depends(get_session),
    context: SchoolContext = Depends(require_permission("students:write")),
) -> dict:
    student = session.scalar(
        select(Student).where(Student.id == student_id, Student.school_id == context.school_id)
    )
    if student is None:
        raise HTTPException(status_code=404, detail="Learner not found")
    if student.anonymized_at is not None:
        raise HTTPException(status_code=409, detail="An anonymised learner cannot be moved")
    period = resolve_period(
        session,
        school_id=context.school_id,
        period_id=payload.period_id,
        academic_year=payload.academic_year,
        term=payload.term,
        writable=True,
    )
    academic_class = session.get(AcademicClass, payload.class_id)
    if academic_class is None or academic_class.school_id != student.school_id:
        raise HTTPException(status_code=422, detail="Class does not belong to the learner's school")
    school = session.scalar(
        select(School)
        .where(School.id == student.school_id)
        .options(selectinload(School.programmes))
    )
    if school is None:
        raise HTTPException(status_code=404, detail="School not found")
    _assert_class_level(school, academic_class.level)
    stream = session.get(Stream, payload.stream_id) if payload.stream_id else None
    if stream is not None and stream.class_id != payload.class_id:
        raise HTTPException(status_code=422, detail="Stream does not belong to the selected class")
    enrollment = session.scalar(
        select(Enrollment).where(
            Enrollment.student_id == student_id,
            Enrollment.period_id == period.id,
        )
    )
    if enrollment is None:
        enrollment = Enrollment(
            student_id=student_id,
            period_id=period.id,
            academic_year=period.academic_year.year,
            term=period.sequence,
            class_id=payload.class_id,
            stream_id=payload.stream_id,
        )
        session.add(enrollment)
    else:
        enrollment.class_id = payload.class_id
        enrollment.stream_id = payload.stream_id
    session.add(
        AuditEvent(
            school_id=context.school_id,
            entity_type="student_enrollment",
            entity_id=student.id,
            action="updated",
            actor=context.actor,
            summary=(
                f"Placed learner {student.admission_no} in {academic_class.name} "
                f"for {period.academic_year.name}, {period.name}"
            ),
        )
    )
    fee_assignment = assign_published_general_fee(
        session,
        school_id=context.school_id,
        period_id=period.id,
        student_id=student.id,
        class_id=payload.class_id,
        actor=context.actor,
    )
    requirement_assignment = assign_published_requirements(
        session,
        school_id=context.school_id,
        period_id=period.id,
        student_id=student.id,
        class_id=payload.class_id,
        stream_id=payload.stream_id,
        boarding_status=student.boarding_status,
        actor=context.actor,
    )
    session.commit()
    return {
        "student_id": student.id,
        "class_name": academic_class.name,
        "stream_name": stream.name if stream else None,
        "period_id": period.id,
        "academic_year": period.academic_year.year,
        "term": period.sequence,
        "fee_assignment": fee_assignment,
        "requirement_assignment": requirement_assignment,
    }


def _register_student(payload: StudentCreate, session: Session) -> StudentSummary:
    period = resolve_period(
        session,
        school_id=payload.school_id,
        period_id=payload.period_id,
        academic_year=payload.academic_year,
        term=payload.term,
        writable=True,
    )
    academic_class = session.get(AcademicClass, payload.class_id) if payload.class_id else None
    if payload.class_id and (
        academic_class is None or academic_class.school_id != payload.school_id
    ):
        raise HTTPException(status_code=422, detail="Class does not belong to the selected school")
    school = session.scalar(
        select(School)
        .where(School.id == payload.school_id)
        .options(selectinload(School.programmes))
    )
    if school is None:
        raise HTTPException(status_code=404, detail="School not found")
    if academic_class is not None:
        _assert_class_level(school, academic_class.level)
    if payload.class_id is None:
        day_care = session.scalar(
            select(SchoolProgramme.id).where(
                SchoolProgramme.school_id == payload.school_id,
                SchoolProgramme.programme_code == "day_care",
            )
        )
        if day_care is None:
            raise HTTPException(
                status_code=422,
                detail="Class-free registration is only available for a day-care programme",
            )
    stream = session.get(Stream, payload.stream_id) if payload.stream_id else None
    if stream is not None and stream.class_id != payload.class_id:
        raise HTTPException(status_code=422, detail="Stream does not belong to the selected class")
    if payload.fee_structure_id is not None:
        raise HTTPException(
            status_code=422,
            detail="Fees are assigned through billing preview and publication, not registration",
        )

    school = session.get(School, payload.school_id)
    if school is None or school.organization_id is None:
        raise HTTPException(
            status_code=409,
            detail="The school must belong to an organization before learners can be registered",
        )
    identity = LearnerIdentity(organization_id=school.organization_id)
    session.add(identity)
    session.flush()

    person = Person(
        first_name=payload.first_name.strip(),
        middle_name=payload.middle_name,
        last_name=payload.last_name.strip(),
        date_of_birth=payload.date_of_birth,
    )
    session.add(person)
    session.flush()
    student_id = uuid.uuid4()
    student = Student(
        id=student_id,
        school_id=payload.school_id,
        person_id=person.id,
        admission_no=f"H1-{period.academic_year.year}-{str(student_id)[:8].upper()}",
        learner_identity_id=identity.id,
        learner_identification_number=(
            payload.learner_identification_number.strip()
            if payload.learner_identification_number
            else None
        ),
        gender=payload.gender,
        boarding_status=payload.boarding_status,
        nationality=payload.nationality,
        previous_school=payload.previous_school,
        special_needs=payload.special_needs,
    )
    session.add(student)
    if academic_class is not None:
        session.add(
            Enrollment(
                student_id=student.id,
                class_id=academic_class.id,
                stream_id=payload.stream_id,
                period_id=period.id,
                academic_year=period.academic_year.year,
                term=period.sequence,
            )
        )
    primary_guardian = None
    for guardian_payload in payload.guardians:
        guardian = Person(
            first_name=guardian_payload.first_name.strip(),
            last_name=guardian_payload.last_name.strip(),
            phone=guardian_payload.phone.strip(),
            email=str(guardian_payload.email) if guardian_payload.email else None,
        )
        session.add(guardian)
        session.flush()
        session.add(
            GuardianLink(
                student_id=student.id,
                person_id=guardian.id,
                relationship=guardian_payload.relationship,
                is_primary=guardian_payload.is_primary,
            )
        )
        if guardian_payload.is_primary:
            primary_guardian = guardian
    session.flush()
    assert primary_guardian is not None
    return StudentSummary(
        id=student.id,
        admission_no=student.admission_no,
        full_name=" ".join(filter(None, [person.first_name, person.middle_name, person.last_name])),
        gender=student.gender,
        status=student.status,
        class_name=academic_class.name if academic_class else "Day care / ungraded",
        stream_name=stream.name if stream else None,
        primary_guardian=f"{primary_guardian.first_name} {primary_guardian.last_name}",
        guardian_phone=primary_guardian.phone or "",
    )


@router.post(
    "/students", response_model=StudentRegistrationResult, status_code=status.HTTP_201_CREATED
)
def register_student(
    payload: StudentCreate,
    session: Session = Depends(get_session),
    context: SchoolContext = Depends(require_permission("students:write")),
) -> StudentRegistrationResult:
    context.assert_school(payload.school_id)
    learner_number = (
        payload.learner_identification_number.strip()
        if payload.learner_identification_number
        else None
    )
    if learner_number and session.scalar(
        select(Student.id).where(
            Student.school_id == payload.school_id,
            Student.learner_identification_number == learner_number,
        )
    ):
        raise HTTPException(
            status_code=409,
            detail="That learner identification number is already registered at this school",
        )
    result = _register_student(payload, session)
    fee_assignment = None
    requirement_assignment = None
    if payload.class_id is not None:
        period = resolve_period(
            session,
            school_id=context.school_id,
            period_id=payload.period_id,
            academic_year=payload.academic_year,
            term=payload.term,
        )
        fee_assignment = assign_published_general_fee(
            session,
            school_id=context.school_id,
            period_id=period.id,
            student_id=result.id,
            class_id=payload.class_id,
            actor=context.actor,
        )
        requirement_assignment = assign_published_requirements(
            session,
            school_id=context.school_id,
            period_id=period.id,
            student_id=result.id,
            class_id=payload.class_id,
            stream_id=payload.stream_id,
            boarding_status=payload.boarding_status,
            actor=context.actor,
        )
    session.add(
        AuditEvent(
            school_id=context.school_id,
            entity_type="student",
            entity_id=result.id,
            action="created",
            actor=context.actor,
            summary=(
                f"Registered learner {result.admission_no}; general fee status "
                f"{fee_assignment['status'] if fee_assignment else 'not_applicable'}; "
                f"published requirements "
                f"{requirement_assignment['assigned_count'] if requirement_assignment else 0}"
            ),
        )
    )
    session.commit()
    fee_result = fee_assignment or {"status": "not_applicable"}
    requirement_result = requirement_assignment or {
        "status": "not_applicable",
        "assigned_count": 0,
    }
    return StudentRegistrationResult(
        **result.model_dump(),
        general_fee_status=fee_result["status"],
        general_fee_name=fee_result.get("plan_name"),
        general_fee_amount=fee_result.get("amount"),
        general_fee_message=fee_result.get("message"),
        requirement_status=requirement_result["status"],
        requirements_assigned=requirement_result.get("assigned_count", 0),
        requirement_charge_total=requirement_result.get("charge_total", "0"),
        requirement_names=requirement_result.get("requirement_names", []),
    )


@router.post("/student-imports")
def import_students(
    payload: BulkStudentImport,
    session: Session = Depends(get_session),
    context: SchoolContext = Depends(require_permission("students:write")),
) -> dict:
    for student in payload.students:
        context.assert_school(student.school_id)
    imported: list[StudentSummary] = []
    try:
        for row_number, student in enumerate(payload.students, start=2):
            try:
                registered = _register_student(student, session)
                imported.append(registered)
                if student.class_id is not None:
                    period = resolve_period(
                        session,
                        school_id=context.school_id,
                        period_id=student.period_id,
                        academic_year=student.academic_year,
                        term=student.term,
                    )
                    assign_published_general_fee(
                        session,
                        school_id=context.school_id,
                        period_id=period.id,
                        student_id=registered.id,
                        class_id=student.class_id,
                        actor=context.actor,
                    )
                    assign_published_requirements(
                        session,
                        school_id=context.school_id,
                        period_id=period.id,
                        student_id=registered.id,
                        class_id=student.class_id,
                        stream_id=student.stream_id,
                        boarding_status=student.boarding_status,
                        actor=context.actor,
                    )
            except HTTPException as error:
                raise HTTPException(
                    status_code=422, detail=f"Row {row_number}: {error.detail}"
                ) from error
            except IntegrityError as error:
                raise HTTPException(
                    status_code=409,
                    detail=f"Row {row_number}: learner identification already exists",
                ) from error
        if payload.validate_only:
            session.rollback()
        else:
            session.add(
                AuditEvent(
                    school_id=context.school_id,
                    entity_type="student_import",
                    entity_id=context.school_id,
                    action="created",
                    actor=context.actor,
                    summary=f"Imported {len(imported)} learners",
                )
            )
            session.commit()
    except Exception:
        session.rollback()
        raise
    return {
        "valid": len(imported),
        "imported": 0 if payload.validate_only else len(imported),
        "validated_only": payload.validate_only,
    }
