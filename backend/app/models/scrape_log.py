from datetime import date, datetime

from sqlalchemy import BigInteger, Boolean, Date, DateTime, Identity, Index, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class ScrapeExecutionLog(Base):
    """
    Lightweight operational log of NTES scrape executions.
    Stores outcome metadata only (never raw HTML or sensitive data).
    """

    __tablename__ = "scrape_execution_logs"
    __table_args__ = (
        Index("ix_scrape_logs_executed_at", "executed_at"),
        Index("ix_scrape_logs_status_executed", "status", "executed_at"),
        Index("ix_scrape_logs_train_executed", "train_number", "executed_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    train_number: Mapped[str] = mapped_column(String(10), nullable=False)
    journey_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    trigger_source: Mapped[str] = mapped_column(
        String(20), nullable=False, default="SCHEDULER", server_default="SCHEDULER"
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    source_complete: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    error_category: Mapped[str | None] = mapped_column(String(60), nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    executed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
