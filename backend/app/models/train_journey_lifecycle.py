from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Identity,
    Index,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class TrainJourneyLifecycle(Base):
    """
    Persistent canonical lifecycle state keyed by (train_number, service_date).
    Stores verified schedule, actual departure/arrival, evidence provenance,
    5-hour completion expiry, and next scheduled operating date.
    """

    __tablename__ = "train_journey_lifecycles"
    __table_args__ = (
        UniqueConstraint(
            "train_number",
            "service_date",
            name="uq_train_journey_lifecycles_num_date",
        ),
        Index("ix_train_journey_lifecycles_train_number", "train_number"),
        Index("ix_train_journey_lifecycles_service_date", "service_date"),
        Index("ix_train_journey_lifecycles_passenger_status", "passenger_status"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    train_number: Mapped[str] = mapped_column(String(10), nullable=False)
    service_date: Mapped[date] = mapped_column(Date, nullable=False)

    scheduled_origin_departure: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    scheduled_final_arrival: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    actual_origin_departure: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    actual_final_arrival: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    provider_status: Mapped[str | None] = mapped_column(String(40), nullable=True)
    is_cancelled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    completion_evidence_source: Mapped[str | None] = mapped_column(
        String(60), nullable=True
    )
    evidence_source: Mapped[str | None] = mapped_column(String(60), nullable=True)
    evidence_confidence: Mapped[str | None] = mapped_column(String(20), nullable=True)

    internal_lifecycle_state: Mapped[str] = mapped_column(String(30), nullable=False)
    passenger_status: Mapped[str] = mapped_column(String(20), nullable=False)
    completion_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    next_scheduled_service_date: Mapped[date | None] = mapped_column(
        Date, nullable=True
    )

    last_verified_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
