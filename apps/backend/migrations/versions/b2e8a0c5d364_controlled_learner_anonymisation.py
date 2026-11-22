"""Add controlled learner anonymisation evidence and enforcement.

Revision ID: b2e8a0c5d364
Revises: a1d7f9b4c253
Create Date: 2026-11-22 16:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b2e8a0c5d364"
down_revision: str | None = "a1d7f9b4c253"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("students", sa.Column("anonymized_at", sa.DateTime(timezone=True)))
    op.create_table(
        "learner_anonymisations",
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
            "retention_policy_id",
            sa.Uuid(),
            sa.ForeignKey("school_retention_policies.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("original_identity_hash", sa.String(64), nullable=False),
        sa.Column("minimized_fields_json", sa.Text(), nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("actor", sa.String(254), nullable=False),
        sa.Column(
            "executed_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint("student_id", name="uq_learner_anonymisations_student"),
    )
    op.create_index(
        "ix_learner_anonymisations_school_id",
        "learner_anonymisations",
        ["school_id"],
    )
    op.create_index(
        "ix_learner_anonymisations_student_id",
        "learner_anonymisations",
        ["student_id"],
    )
    op.create_index(
        "ix_learner_anonymisations_school_time",
        "learner_anonymisations",
        ["school_id", "executed_at"],
    )
    op.execute("ALTER TABLE public.learner_anonymisations ENABLE ROW LEVEL SECURITY")
    op.execute("REVOKE ALL ON TABLE public.learner_anonymisations FROM anon, authenticated")
    op.execute(
        """
        CREATE FUNCTION private.protect_learner_anonymisation()
        RETURNS trigger LANGUAGE plpgsql SECURITY INVOKER SET search_path = '' AS $$
        BEGIN
          RAISE EXCEPTION 'Learner anonymisation evidence is immutable';
        END; $$
        """
    )
    op.execute(
        "REVOKE ALL ON FUNCTION private.protect_learner_anonymisation() "
        "FROM PUBLIC, anon, authenticated"
    )
    op.execute(
        "CREATE TRIGGER learner_anonymisations_immutable BEFORE UPDATE OR DELETE "
        "ON public.learner_anonymisations FOR EACH ROW "
        "EXECUTE FUNCTION private.protect_learner_anonymisation()"
    )
    op.execute(
        """
        CREATE FUNCTION private.protect_anonymised_student()
        RETURNS trigger LANGUAGE plpgsql SECURITY INVOKER SET search_path = '' AS $$
        BEGIN
          IF OLD.anonymized_at IS NOT NULL THEN
            RAISE EXCEPTION 'Anonymised learner identity is sealed';
          END IF;
          RETURN NEW;
        END; $$
        """
    )
    op.execute(
        "REVOKE ALL ON FUNCTION private.protect_anonymised_student() "
        "FROM PUBLIC, anon, authenticated"
    )
    op.execute(
        "CREATE TRIGGER students_anonymised_sealed BEFORE UPDATE ON public.students "
        "FOR EACH ROW EXECUTE FUNCTION private.protect_anonymised_student()"
    )
    op.execute(
        """
        CREATE FUNCTION private.reject_anonymised_learner_activity()
        RETURNS trigger LANGUAGE plpgsql SECURITY INVOKER SET search_path = '' AS $$
        DECLARE target_student uuid;
        BEGIN
          IF TG_TABLE_NAME = 'guardian_account_links' THEN
            SELECT gl.student_id INTO target_student
            FROM public.guardian_links gl WHERE gl.id = NEW.guardian_link_id;
          ELSE
            target_student := NEW.student_id;
          END IF;
          IF EXISTS (
            SELECT 1 FROM public.students s
            WHERE s.id = target_student AND s.anonymized_at IS NOT NULL
          ) THEN
            RAISE EXCEPTION 'New activity is not allowed for an anonymised learner';
          END IF;
          RETURN NEW;
        END; $$
        """
    )
    op.execute(
        "REVOKE ALL ON FUNCTION private.reject_anonymised_learner_activity() "
        "FROM PUBLIC, anon, authenticated"
    )
    for table in ("ledger_entries", "guardian_account_links", "support_cases", "support_referrals"):
        op.execute(
            f"CREATE TRIGGER {table}_reject_anonymised BEFORE INSERT ON public.{table} "
            "FOR EACH ROW EXECUTE FUNCTION private.reject_anonymised_learner_activity()"
        )


def downgrade() -> None:
    for table in ("support_referrals", "support_cases", "guardian_account_links", "ledger_entries"):
        op.execute(f"DROP TRIGGER IF EXISTS {table}_reject_anonymised ON public.{table}")
    op.execute("DROP FUNCTION IF EXISTS private.reject_anonymised_learner_activity()")
    op.execute("DROP TRIGGER IF EXISTS students_anonymised_sealed ON public.students")
    op.execute("DROP FUNCTION IF EXISTS private.protect_anonymised_student()")
    op.execute(
        "DROP TRIGGER IF EXISTS learner_anonymisations_immutable "
        "ON public.learner_anonymisations"
    )
    op.execute("DROP FUNCTION IF EXISTS private.protect_learner_anonymisation()")
    op.drop_index(
        "ix_learner_anonymisations_school_time",
        table_name="learner_anonymisations",
    )
    op.drop_index(
        "ix_learner_anonymisations_student_id",
        table_name="learner_anonymisations",
    )
    op.drop_index(
        "ix_learner_anonymisations_school_id",
        table_name="learner_anonymisations",
    )
    op.drop_table("learner_anonymisations")
    op.drop_column("students", "anonymized_at")
