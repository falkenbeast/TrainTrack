from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Index, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class CuratedTrainClassification(Base):
    """
    Curated, independently maintained train classification database.
    Single source of truth for TrainTrack's 7-category system:
    Vande Bharat, Rajdhani, Shatabdi, Duronto, Jan Shatabdi, Sampark Kranti, Others.
    """

    __tablename__ = "curated_train_classification"
    __table_args__ = (
        Index("ix_curated_train_number", "train_number", unique=True),
        Index("ix_curated_category_status_conf", "category", "service_status", "confidence"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    train_number: Mapped[str] = mapped_column(String(10), nullable=False, unique=True)
    train_name: Mapped[str] = mapped_column(String(200), nullable=False)
    category: Mapped[str] = mapped_column(String(40), nullable=False)
    origin_station: Mapped[str | None] = mapped_column(String(150), nullable=True)
    origin_station_code: Mapped[str | None] = mapped_column(String(15), nullable=True)
    destination_station: Mapped[str | None] = mapped_column(String(150), nullable=True)
    destination_station_code: Mapped[str | None] = mapped_column(String(15), nullable=True)
    running_days: Mapped[str | None] = mapped_column(String(60), nullable=True)
    service_status: Mapped[str] = mapped_column(String(30), nullable=False, default="ACTIVE")
    confidence: Mapped[str] = mapped_column(String(20), nullable=False, default="HIGH")
    source_name: Mapped[str] = mapped_column(String(120), nullable=False)
    source_url: Mapped[str | None] = mapped_column(String(300), nullable=True)
    verified_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )
