"""Add versioned retention policy and learner status-age review.

Revision ID: a1d7f9b4c253
Revises: f0c6e8a3b142
Create Date: 2026-11-22 14:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a1d7f9b4c253"
down_revision: str | None = "f0c6e8a3b142"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "students",
        sa.Column("status_changed_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.execute("UPDATE students SET status_changed_at = created_at WHERE status_changed_at IS NULL")
    op.alter_column("students", "status_changed_at", nullable=False)
    op.create_table(
        "school_retention_policies",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "school_id",
            sa.Uuid(),
            sa.ForeignKey("schools.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("inactive_learner_months", sa.Integer(), nullable=False),
        sa.Column("policy_reference", sa.String(160), nullable=False),
        sa.Column("lawful_basis", sa.String(500), nullable=False),
        sa.Column("approved_by", sa.String(254), nullable=False),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("superseded_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "inactive_learner_months between 1 and 240",
            name="ck_retention_policy_inactive_months",
        ),
        sa.UniqueConstraint(
            "school_id",
            "version",
            name="uq_retention_policy_school_version",
        ),
    )
    op.create_index(
        "ix_school_retention_policies_school_id",
        "school_retention_policies",
        ["school_id"],
    )
    op.create_index(
        "uq_retention_policy_active_school",
        "school_retention_policies",
        ["school_id"],
        unique=True,
        postgresql_where=sa.text("is_active"),
    )
    op.execute("ALTER TABLE public.school_retention_policies ENABLE ROW LEVEL SECURITY")
    op.execute(
        "REVOKE ALL ON TABLE public.school_retention_policies FROM anon, authenticated"
    )
    op.execute(
        """
        CREATE FUNCTION private.track_student_status_change()
        RETURNS trigger LANGUAGE plpgsql SECURITY INVOKER SET search_path = '' AS $$
        BEGIN
          IF NEW.status IS DISTINCT FROM OLD.status THEN
            NEW.status_changed_at := now();
          ELSIF NEW.status_changed_at IS DISTINCT FROM OLD.status_changed_at THEN
            RAISE EXCEPTION 'Learner status timestamp is server controlled';
          END IF;
          RETURN NEW;
        END; $$
        """
    )
    op.execute(
        "REVOKE ALL ON FUNCTION private.track_student_status_change() "
        "FROM PUBLIC, anon, authenticated"
    )
    op.execute(
        "CREATE TRIGGER students_track_status_change BEFORE UPDATE ON public.students "
        "FOR EACH ROW EXECUTE FUNCTION private.track_student_status_change()"
    )
    op.execute(
        """
        CREATE FUNCTION private.protect_retention_policy_version()
        RETURNS trigger LANGUAGE plpgsql SECURITY INVOKER SET search_path = '' AS $$
        BEGIN
          IF TG_OP = 'DELETE' THEN
            RAISE EXCEPTION 'Retention policy versions cannot be deleted';
          END IF;
          IF OLD.is_active = false THEN
            RAISE EXCEPTION 'Superseded retention policy versions are immutable';
          END IF;
          IF NEW.id <> OLD.id OR NEW.school_id <> OLD.school_id
             OR NEW.version <> OLD.version
             OR NEW.inactive_learner_months <> OLD.inactive_learner_months
             OR NEW.policy_reference <> OLD.policy_reference
             OR NEW.lawful_basis <> OLD.lawful_basis
             OR NEW.approved_by <> OLD.approved_by OR NEW.approved_at <> OLD.approved_at
             OR NEW.created_at <> OLD.created_at OR NEW.is_active <> false
             OR NEW.superseded_at IS NULL THEN
            RAISE EXCEPTION 'Retention policy evidence is immutable';
          END IF;
          RETURN NEW;
        END; $$
        """
    )
    op.execute(
        "REVOKE ALL ON FUNCTION private.protect_retention_policy_version() "
        "FROM PUBLIC, anon, authenticated"
    )
    op.execute(
        "CREATE TRIGGER retention_policy_versions_protected BEFORE UPDATE OR DELETE "
        "ON public.school_retention_policies FOR EACH ROW "
        "EXECUTE FUNCTION private.protect_retention_policy_version()"
    )


def downgrade() -> None:
    op.execute(
        "DROP TRIGGER IF EXISTS retention_policy_versions_protected "
        "ON public.school_retention_policies"
    )
    op.execute("DROP FUNCTION IF EXISTS private.protect_retention_policy_version()")
    op.execute("DROP TRIGGER IF EXISTS students_track_status_change ON public.students")
    op.execute("DROP FUNCTION IF EXISTS private.track_student_status_change()")
    op.drop_index(
        "uq_retention_policy_active_school",
        table_name="school_retention_policies",
    )
    op.drop_index(
        "ix_school_retention_policies_school_id",
        table_name="school_retention_policies",
    )
    op.drop_table("school_retention_policies")
    op.drop_column("students", "status_changed_at")
