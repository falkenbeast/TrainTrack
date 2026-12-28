"""add train_journey_lifecycles table

Revision ID: f1a2b3c4d5e6
Revises: e2b4f7a9c102
Create Date: 2026-12-27 14:55:00.000000
"""

from alembic import op
import sqlalchemy as sa

revision = "f1a2b3c4d5e6"
down_revision = "e2b4f7a9c102"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "train_journey_lifecycles",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("train_number", sa.String(10), nullable=False),
        sa.Column("service_date", sa.Date(), nullable=False),
        sa.Column("scheduled_origin_departure", sa.DateTime(timezone=True), nullable=True),
        sa.Column("scheduled_final_arrival", sa.DateTime(timezone=True), nullable=True),
        sa.Column("actual_origin_departure", sa.DateTime(timezone=True), nullable=True),
        sa.Column("actual_final_arrival", sa.DateTime(timezone=True), nullable=True),
        sa.Column("provider_status", sa.String(40), nullable=True),
        sa.Column(
            "is_cancelled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("completion_evidence_source", sa.String(60), nullable=True),
        sa.Column("evidence_source", sa.String(60), nullable=True),
        sa.Column("evidence_confidence", sa.String(20), nullable=True),
        sa.Column("internal_lifecycle_state", sa.String(30), nullable=False),
        sa.Column("passenger_status", sa.String(20), nullable=False),
        sa.Column("completion_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("next_scheduled_service_date", sa.Date(), nullable=True),
        sa.Column(
            "last_verified_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint(
            "train_number",
            "service_date",
            name="uq_train_journey_lifecycles_num_date",
        ),
    )
    op.create_index(
        "ix_train_journey_lifecycles_train_number",
        "train_journey_lifecycles",
        ["train_number"],
    )
    op.create_index(
        "ix_train_journey_lifecycles_service_date",
        "train_journey_lifecycles",
        ["service_date"],
    )
    op.create_index(
        "ix_train_journey_lifecycles_passenger_status",
        "train_journey_lifecycles",
        ["passenger_status"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_train_journey_lifecycles_passenger_status",
        table_name="train_journey_lifecycles",
    )
    op.drop_index(
        "ix_train_journey_lifecycles_service_date",
        table_name="train_journey_lifecycles",
    )
    op.drop_index(
        "ix_train_journey_lifecycles_train_number",
        table_name="train_journey_lifecycles",
    )
    op.drop_table("train_journey_lifecycles")
