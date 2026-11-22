"""Add immutable learner profile correction evidence.

Revision ID: d8a4c6e1f920
Revises: f2b71a6c9d40
Create Date: 2026-11-22 09:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d8a4c6e1f920"
down_revision: str | None = "f2b71a6c9d40"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "learner_profile_corrections",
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
        sa.Column("changed_fields_json", sa.Text(), nullable=False),
        sa.Column("before_json", sa.Text(), nullable=False),
        sa.Column("after_json", sa.Text(), nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("actor", sa.String(254), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index(
        "ix_learner_profile_corrections_school_id",
        "learner_profile_corrections",
        ["school_id"],
    )
    op.create_index(
        "ix_learner_profile_corrections_student_id",
        "learner_profile_corrections",
        ["student_id"],
    )
    op.create_index(
        "ix_learner_profile_corrections_school_student",
        "learner_profile_corrections",
        ["school_id", "student_id"],
    )
    op.execute("ALTER TABLE public.learner_profile_corrections ENABLE ROW LEVEL SECURITY")
    op.execute(
        "REVOKE ALL ON TABLE public.learner_profile_corrections FROM anon, authenticated"
    )
    op.execute(
        """
        CREATE FUNCTION private.protect_learner_profile_correction()
        RETURNS trigger LANGUAGE plpgsql SECURITY INVOKER SET search_path = '' AS $$
        BEGIN
          RAISE EXCEPTION 'Learner profile correction evidence is immutable';
        END; $$
        """
    )
    op.execute(
        "REVOKE ALL ON FUNCTION private.protect_learner_profile_correction() "
        "FROM PUBLIC, anon, authenticated"
    )
    op.execute(
        "CREATE TRIGGER learner_profile_corrections_immutable BEFORE UPDATE OR DELETE "
        "ON public.learner_profile_corrections FOR EACH ROW "
        "EXECUTE FUNCTION private.protect_learner_profile_correction()"
    )


def downgrade() -> None:
    op.execute(
        "DROP TRIGGER IF EXISTS learner_profile_corrections_immutable "
        "ON public.learner_profile_corrections"
    )
    op.execute("DROP FUNCTION IF EXISTS private.protect_learner_profile_correction()")
    op.drop_index(
        "ix_learner_profile_corrections_school_student",
        table_name="learner_profile_corrections",
    )
    op.drop_index(
        "ix_learner_profile_corrections_student_id",
        table_name="learner_profile_corrections",
    )
    op.drop_index(
        "ix_learner_profile_corrections_school_id",
        table_name="learner_profile_corrections",
    )
    op.drop_table("learner_profile_corrections")
