"""stage 22.2 station classifications

Revision ID: e2b4f7a9c102
Revises: d7c281308db4
Create Date: 2026-12-27 01:20:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e2b4f7a9c102"
down_revision: Union[str, Sequence[str], None] = "d7c281308db4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "station_classifications",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("station_code", sa.String(length=15), nullable=False),
        sa.Column(
            "station_category",
            sa.String(length=30),
            nullable=False,
            server_default="regional_station",
        ),
        sa.Column(
            "confidence",
            sa.String(length=15),
            nullable=False,
            server_default="LOW",
        ),
        sa.Column("classification_reason", sa.Text(), nullable=False),
        sa.Column("evidence_sources", sa.JSON(), nullable=False),
        sa.Column(
            "classification_version",
            sa.String(length=20),
            nullable=False,
            server_default="2.2.0",
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "station_category IN ('capital_hub', 'tier_1_hub', 'tier_2_hub', 'regional_station')",
            name="ck_station_classifications_category",
        ),
        sa.CheckConstraint(
            "confidence IN ('HIGH', 'MEDIUM', 'LOW')",
            name="ck_station_classifications_confidence",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("station_code"),
    )
    op.create_index(
        "ix_station_classifications_code",
        "station_classifications",
        ["station_code"],
        unique=True,
    )
    op.create_index(
        "ix_station_classifications_category",
        "station_classifications",
        ["station_category"],
        unique=False,
    )
    op.create_index(
        "ix_station_classifications_confidence",
        "station_classifications",
        ["confidence"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_station_classifications_confidence", table_name="station_classifications")
    op.drop_index("ix_station_classifications_category", table_name="station_classifications")
    op.drop_index("ix_station_classifications_code", table_name="station_classifications")
    op.drop_table("station_classifications")
