from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    CheckConstraint,
    DateTime,
    Index,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class StationClassification(Base):
    """
    Persistent four-tier railway station hierarchy classification.
    Categories: capital_hub, tier_1_hub, tier_2_hub, regional_station.
    """

    __tablename__ = "station_classifications"
    __table_args__ = (
        CheckConstraint(
            "station_category IN ('capital_hub', 'tier_1_hub', 'tier_2_hub', 'regional_station')",
            name="ck_station_classifications_category",
        ),
        CheckConstraint(
            "confidence IN ('HIGH', 'MEDIUM', 'LOW')",
            name="ck_station_classifications_confidence",
        ),
        Index("ix_station_classifications_code", "station_code", unique=True),
        Index("ix_station_classifications_category", "station_category"),
        Index("ix_station_classifications_confidence", "confidence"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    station_code: Mapped[str] = mapped_column(String(15), nullable=False, unique=True)
    station_category: Mapped[str] = mapped_column(
        String(30), nullable=False, default="regional_station"
    )
    confidence: Mapped[str] = mapped_column(String(15), nullable=False, default="LOW")
    classification_reason: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_sources: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    classification_version: Mapped[str] = mapped_column(
        String(20), nullable=False, default="2.2.0"
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
