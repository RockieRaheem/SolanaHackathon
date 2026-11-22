"""Add controlled learner legal holds.

Revision ID: f0c6e8a3b142
Revises: e9b5d7f2a031
Create Date: 2026-11-22 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f0c6e8a3b142"
down_revision: str | None = "e9b5d7f2a031"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "learner_legal_holds",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "school_id",
            sa.Uuid(),
            sa.ForeignKey("schools.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "student_id",
            sa.Uuid(),
            sa.ForeignKey("students.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("category", sa.String(24), nullable=False),
        sa.Column("reference", sa.String(120)),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("placed_by", sa.String(254), nullable=False),
        sa.Column(
            "placed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("released_by", sa.String(254)),
        sa.Column("release_reason", sa.String(500)),
        sa.Column("released_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "category in ('legal_proceeding','financial_dispute','safeguarding',"
            "'regulatory','other')",
            name="ck_learner_legal_holds_category",
        ),
        sa.CheckConstraint(
            "(released_at is null and released_by is null and release_reason is null) or "
            "(released_at is not null and released_by is not null and release_reason is not null)",
            name="ck_learner_legal_holds_release_state",
        ),
    )
    op.create_index("ix_learner_legal_holds_school_id", "learner_legal_holds", ["school_id"])
    op.create_index("ix_learner_legal_holds_student_id", "learner_legal_holds", ["student_id"])
    op.create_index(
        "ix_learner_legal_holds_school_student",
        "learner_legal_holds",
        ["school_id", "student_id"],
    )
    op.create_index(
        "uq_learner_legal_holds_active",
        "learner_legal_holds",
        ["school_id", "student_id"],
        unique=True,
        postgresql_where=sa.text("released_at is null"),
    )
    op.execute("ALTER TABLE public.learner_legal_holds ENABLE ROW LEVEL SECURITY")
    op.execute("REVOKE ALL ON TABLE public.learner_legal_holds FROM anon, authenticated")
    op.execute(
        """
        CREATE FUNCTION private.protect_learner_legal_hold()
        RETURNS trigger LANGUAGE plpgsql SECURITY INVOKER SET search_path = '' AS $$
        BEGIN
          IF TG_OP = 'DELETE' THEN
            RAISE EXCEPTION 'Legal hold evidence cannot be deleted';
          END IF;
          IF OLD.released_at IS NOT NULL THEN
            RAISE EXCEPTION 'Released legal hold evidence is immutable';
          END IF;
          IF NEW.id <> OLD.id OR NEW.school_id <> OLD.school_id
             OR NEW.student_id <> OLD.student_id OR NEW.category <> OLD.category
             OR NEW.reason <> OLD.reason OR NEW.placed_by <> OLD.placed_by
             OR NEW.placed_at <> OLD.placed_at
             OR NEW.reference IS DISTINCT FROM OLD.reference THEN
            RAISE EXCEPTION 'Placed legal hold evidence is immutable';
          END IF;
          RETURN NEW;
        END; $$
        """
    )
    op.execute(
        "REVOKE ALL ON FUNCTION private.protect_learner_legal_hold() "
        "FROM PUBLIC, anon, authenticated"
    )
    op.execute(
        "CREATE TRIGGER learner_legal_holds_protected BEFORE UPDATE OR DELETE "
        "ON public.learner_legal_holds FOR EACH ROW "
        "EXECUTE FUNCTION private.protect_learner_legal_hold()"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS learner_legal_holds_protected ON public.learner_legal_holds")
    op.execute("DROP FUNCTION IF EXISTS private.protect_learner_legal_hold()")
    op.drop_index("uq_learner_legal_holds_active", table_name="learner_legal_holds")
    op.drop_index("ix_learner_legal_holds_school_student", table_name="learner_legal_holds")
    op.drop_index("ix_learner_legal_holds_student_id", table_name="learner_legal_holds")
    op.drop_index("ix_learner_legal_holds_school_id", table_name="learner_legal_holds")
    op.drop_table("learner_legal_holds")
