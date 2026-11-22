"""Add immutable guardian access revocation evidence.

Revision ID: e9b5d7f2a031
Revises: d8a4c6e1f920
Create Date: 2026-11-22 10:30:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e9b5d7f2a031"
down_revision: str | None = "d8a4c6e1f920"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "guardian_access_revocations",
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
        sa.Column(
            "guardian_link_id",
            sa.Uuid(),
            sa.ForeignKey("guardian_links.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("auth_user_id", sa.Uuid()),
        sa.Column("scope", sa.String(16), nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("actor", sa.String(254), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "scope in ('portal','statements','both')",
            name="ck_guardian_access_revocations_scope",
        ),
    )
    op.create_index(
        "ix_guardian_access_revocations_school_id",
        "guardian_access_revocations",
        ["school_id"],
    )
    op.create_index(
        "ix_guardian_access_revocations_student_id",
        "guardian_access_revocations",
        ["student_id"],
    )
    op.create_index(
        "ix_guardian_access_revocations_guardian_link_id",
        "guardian_access_revocations",
        ["guardian_link_id"],
    )
    op.create_index(
        "ix_guardian_access_revocations_school_guardian",
        "guardian_access_revocations",
        ["school_id", "guardian_link_id"],
    )
    op.execute("ALTER TABLE public.guardian_access_revocations ENABLE ROW LEVEL SECURITY")
    op.execute(
        "REVOKE ALL ON TABLE public.guardian_access_revocations FROM anon, authenticated"
    )
    op.execute(
        """
        CREATE FUNCTION private.protect_guardian_access_revocation()
        RETURNS trigger LANGUAGE plpgsql SECURITY INVOKER SET search_path = '' AS $$
        BEGIN
          RAISE EXCEPTION 'Guardian access revocation evidence is immutable';
        END; $$
        """
    )
    op.execute(
        "REVOKE ALL ON FUNCTION private.protect_guardian_access_revocation() "
        "FROM PUBLIC, anon, authenticated"
    )
    op.execute(
        "CREATE TRIGGER guardian_access_revocations_immutable BEFORE UPDATE OR DELETE "
        "ON public.guardian_access_revocations FOR EACH ROW "
        "EXECUTE FUNCTION private.protect_guardian_access_revocation()"
    )


def downgrade() -> None:
    op.execute(
        "DROP TRIGGER IF EXISTS guardian_access_revocations_immutable "
        "ON public.guardian_access_revocations"
    )
    op.execute("DROP FUNCTION IF EXISTS private.protect_guardian_access_revocation()")
    op.drop_index(
        "ix_guardian_access_revocations_school_guardian",
        table_name="guardian_access_revocations",
    )
    op.drop_index(
        "ix_guardian_access_revocations_guardian_link_id",
        table_name="guardian_access_revocations",
    )
    op.drop_index(
        "ix_guardian_access_revocations_student_id",
        table_name="guardian_access_revocations",
    )
    op.drop_index(
        "ix_guardian_access_revocations_school_id",
        table_name="guardian_access_revocations",
    )
    op.drop_table("guardian_access_revocations")
