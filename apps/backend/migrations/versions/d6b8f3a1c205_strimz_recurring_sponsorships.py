"""Add Strimz recurring sponsorship evidence.

Revision ID: d6b8f3a1c205
Revises: c5a7e2d9f104
Create Date: 2026-11-29 09:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d6b8f3a1c205"
down_revision: str | None = "c5a7e2d9f104"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint(
        "ck_support_payment_destinations_channel",
        "support_payment_destinations",
        type_="check",
    )
    op.create_check_constraint(
        "ck_support_payment_destinations_channel",
        "support_payment_destinations",
        "channel in ('schoolpay','bank','mobile_money','solana','strimz')",
    )
    op.create_table(
        "strimz_sponsorships",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "case_id",
            sa.Uuid(),
            sa.ForeignKey("support_cases.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "school_id",
            sa.Uuid(),
            sa.ForeignKey("schools.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "payment_destination_id",
            sa.Uuid(),
            sa.ForeignKey("support_payment_destinations.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("donor_auth_user_id", sa.Uuid()),
        sa.Column("idempotency_key", sa.String(80), nullable=False),
        sa.Column("public_reference", sa.String(32), nullable=False, unique=True),
        sa.Column("donor_display_name", sa.String(100)),
        sa.Column("strimz_plan_id", sa.String(120), unique=True),
        sa.Column("strimz_subscription_id", sa.String(120), unique=True),
        sa.Column("payer_address", sa.String(42)),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(4), nullable=False, server_default="USDC"),
        sa.Column("quote_ugx_per_usdc", sa.Numeric(18, 6), nullable=False),
        sa.Column("ugx_per_charge", sa.Numeric(18, 2), nullable=False),
        sa.Column("mode", sa.String(8), nullable=False, server_default="test"),
        sa.Column("status", sa.String(20), nullable=False, server_default="creating"),
        sa.Column("failure_reason", sa.String(240)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint("amount_minor >= 1000000", name="ck_strimz_sponsorship_amount"),
        sa.CheckConstraint("currency = 'USDC'", name="ck_strimz_sponsorship_currency"),
        sa.CheckConstraint("mode = 'test'", name="ck_strimz_sponsorship_mode"),
        sa.CheckConstraint(
            "status in ('creating','ready','active','at_risk','cancel_pending',"
            "'cancelled','lapsed','failed','closed')",
            name="ck_strimz_sponsorship_status",
        ),
        sa.UniqueConstraint("case_id", "idempotency_key", name="uq_strimz_sponsorship_key"),
    )
    op.create_index("ix_strimz_sponsorships_case_id", "strimz_sponsorships", ["case_id"])
    op.create_index("ix_strimz_sponsorships_school_id", "strimz_sponsorships", ["school_id"])
    op.create_index(
        "ix_strimz_sponsorships_payment_destination_id",
        "strimz_sponsorships",
        ["payment_destination_id"],
    )
    op.create_index(
        "ix_strimz_sponsorships_donor_auth_user_id",
        "strimz_sponsorships",
        ["donor_auth_user_id"],
    )
    op.create_index(
        "ix_strimz_sponsorship_case_status", "strimz_sponsorships", ["case_id", "status"]
    )
    op.create_table(
        "strimz_webhook_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("event_id", sa.String(120), nullable=False, unique=True),
        sa.Column("delivery_id", sa.String(120), unique=True),
        sa.Column("event_type", sa.String(48), nullable=False),
        sa.Column("mode", sa.String(8), nullable=False, server_default="test"),
        sa.Column("payload_hash", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="processing"),
        sa.Column(
            "received_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("processed_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("mode = 'test'", name="ck_strimz_webhook_mode"),
        sa.CheckConstraint(
            "status in ('processing','processed','ignored')", name="ck_strimz_webhook_status"
        ),
    )
    op.create_index(
        "ix_strimz_webhook_type_time",
        "strimz_webhook_events",
        ["event_type", "received_at"],
    )
    op.create_table(
        "strimz_charge_evidence",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "sponsorship_id",
            sa.Uuid(),
            sa.ForeignKey("strimz_sponsorships.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "pledge_id",
            sa.Uuid(),
            sa.ForeignKey("support_pledges.id", ondelete="RESTRICT"),
            unique=True,
        ),
        sa.Column("event_id", sa.String(120), nullable=False, unique=True),
        sa.Column("charge_id", sa.String(120), nullable=False, unique=True),
        sa.Column("transaction_id", sa.String(120), nullable=False, unique=True),
        sa.Column("onchain_tx_hash", sa.String(66), nullable=False, unique=True),
        sa.Column("payer_address", sa.String(42), nullable=False),
        sa.Column("merchant_address", sa.String(42), nullable=False),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("fee_amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("net_amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("block_number", sa.BigInteger(), nullable=False),
        sa.Column("block_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="confirmed"),
        sa.Column("review_reason", sa.String(240)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint("amount_minor > 0", name="ck_strimz_charge_amount"),
        sa.CheckConstraint(
            "status in ('confirmed','allocated','requires_review')",
            name="ck_strimz_charge_status",
        ),
    )
    op.create_index(
        "ix_strimz_charge_evidence_sponsorship_id",
        "strimz_charge_evidence",
        ["sponsorship_id"],
    )
    op.create_index(
        "ix_strimz_charge_evidence_pledge_id",
        "strimz_charge_evidence",
        ["pledge_id"],
        unique=True,
    )
    op.create_index(
        "ix_strimz_charge_sponsorship_time",
        "strimz_charge_evidence",
        ["sponsorship_id", "block_timestamp"],
    )
    for table in (
        "strimz_sponsorships",
        "strimz_webhook_events",
        "strimz_charge_evidence",
    ):
        op.execute(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"REVOKE ALL ON TABLE public.{table} FROM anon, authenticated")
    op.execute(
        """
        CREATE FUNCTION private.protect_strimz_financial_evidence()
        RETURNS trigger LANGUAGE plpgsql SECURITY INVOKER SET search_path = '' AS $$
        BEGIN
          IF TG_TABLE_NAME = 'strimz_webhook_events'
             AND OLD.status = 'processing'
             AND NEW.status IN ('processed', 'ignored')
             AND OLD.event_id = NEW.event_id
             AND OLD.payload_hash = NEW.payload_hash
             AND OLD.event_type = NEW.event_type
             AND OLD.mode = NEW.mode
          THEN
            RETURN NEW;
          END IF;
          IF TG_TABLE_NAME = 'strimz_charge_evidence'
             AND OLD.status = 'allocated'
             AND NEW.status = 'requires_review'
             AND NEW.review_reason IS NOT NULL
             AND OLD.event_id = NEW.event_id
             AND OLD.charge_id = NEW.charge_id
             AND OLD.transaction_id = NEW.transaction_id
             AND OLD.onchain_tx_hash = NEW.onchain_tx_hash
             AND OLD.amount_minor = NEW.amount_minor
          THEN
            RETURN NEW;
          END IF;
          RAISE EXCEPTION 'Strimz financial evidence is immutable';
        END; $$
        """
    )
    op.execute(
        "REVOKE ALL ON FUNCTION private.protect_strimz_financial_evidence() "
        "FROM PUBLIC, anon, authenticated"
    )
    for table in ("strimz_webhook_events", "strimz_charge_evidence"):
        op.execute(
            f"CREATE TRIGGER {table}_immutable BEFORE UPDATE OR DELETE ON public.{table} "
            "FOR EACH ROW EXECUTE FUNCTION private.protect_strimz_financial_evidence()"
        )


def downgrade() -> None:
    for table in ("strimz_charge_evidence", "strimz_webhook_events"):
        op.execute(f"DROP TRIGGER IF EXISTS {table}_immutable ON public.{table}")
    op.execute("DROP FUNCTION IF EXISTS private.protect_strimz_financial_evidence()")
    op.drop_table("strimz_charge_evidence")
    op.drop_table("strimz_webhook_events")
    op.drop_table("strimz_sponsorships")
    op.drop_constraint(
        "ck_support_payment_destinations_channel",
        "support_payment_destinations",
        type_="check",
    )
    op.create_check_constraint(
        "ck_support_payment_destinations_channel",
        "support_payment_destinations",
        "channel in ('schoolpay','bank','mobile_money','solana')",
    )
