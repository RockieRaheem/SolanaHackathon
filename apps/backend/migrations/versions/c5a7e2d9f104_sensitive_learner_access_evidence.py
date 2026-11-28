"""Add immutable sensitive learner access evidence.

Revision ID: c5a7e2d9f104
Revises: b2e8a0c5d364
Create Date: 2026-11-22 20:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c5a7e2d9f104"
down_revision: str | None = "b2e8a0c5d364"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "sensitive_data_access_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "school_id", sa.Uuid(), sa.ForeignKey("schools.id", ondelete="RESTRICT"), nullable=False
        ),
        sa.Column(
            "student_id",
            sa.Uuid(),
            sa.ForeignKey("students.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("actor_user_id", sa.Uuid(), nullable=False),
        sa.Column("actor_role", sa.String(20), nullable=False),
        sa.Column("purpose", sa.String(80), nullable=False),
        sa.Column("access_level", sa.String(20), nullable=False),
        sa.Column("disclosed_fields_json", sa.Text(), nullable=False),
        sa.Column(
            "occurred_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint(
            "actor_role in ('owner','bursar','cashier','auditor')",
            name="ck_sensitive_access_actor_role",
        ),
        sa.CheckConstraint(
            "access_level in ('full','cashier_minimum','audit_minimum')",
            name="ck_sensitive_access_level",
        ),
    )
    op.create_index(
        "ix_sensitive_data_access_events_school_id", "sensitive_data_access_events", ["school_id"]
    )
    op.create_index(
        "ix_sensitive_data_access_events_student_id", "sensitive_data_access_events", ["student_id"]
    )
    op.create_index(
        "ix_sensitive_data_access_events_actor_user_id",
        "sensitive_data_access_events",
        ["actor_user_id"],
    )
    op.create_index(
        "ix_sensitive_access_school_student_time",
        "sensitive_data_access_events",
        ["school_id", "student_id", "occurred_at"],
    )
    op.execute("ALTER TABLE public.sensitive_data_access_events ENABLE ROW LEVEL SECURITY")
    op.execute("REVOKE ALL ON TABLE public.sensitive_data_access_events FROM anon, authenticated")
    op.execute(
        """
        CREATE FUNCTION private.protect_sensitive_data_access_event()
        RETURNS trigger LANGUAGE plpgsql SECURITY INVOKER SET search_path = '' AS $$
        BEGIN
          RAISE EXCEPTION 'Sensitive data access evidence is immutable';
        END; $$
        """
    )
    op.execute(
        "REVOKE ALL ON FUNCTION private.protect_sensitive_data_access_event() "
        "FROM PUBLIC, anon, authenticated"
    )
    op.execute(
        "CREATE TRIGGER sensitive_data_access_events_immutable BEFORE UPDATE OR DELETE "
        "ON public.sensitive_data_access_events FOR EACH ROW "
        "EXECUTE FUNCTION private.protect_sensitive_data_access_event()"
    )


def downgrade() -> None:
    op.execute(
        "DROP TRIGGER IF EXISTS sensitive_data_access_events_immutable "
        "ON public.sensitive_data_access_events"
    )
    op.execute("DROP FUNCTION IF EXISTS private.protect_sensitive_data_access_event()")
    op.drop_index(
        "ix_sensitive_access_school_student_time", table_name="sensitive_data_access_events"
    )
    op.drop_index(
        "ix_sensitive_data_access_events_actor_user_id", table_name="sensitive_data_access_events"
    )
    op.drop_index(
        "ix_sensitive_data_access_events_student_id", table_name="sensitive_data_access_events"
    )
    op.drop_index(
        "ix_sensitive_data_access_events_school_id", table_name="sensitive_data_access_events"
    )
    op.drop_table("sensitive_data_access_events")
