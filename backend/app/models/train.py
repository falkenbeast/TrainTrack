from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import BigInteger, Boolean, DateTime, Identity, String, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base

if TYPE_CHECKING:
    from app.models.journey import Journey
    from app.models.route import Route


class Train(Base):
    """Master railway train entity keyed by unique train_number."""

    __tablename__ = "trains"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    train_number: Mapped[str] = mapped_column(
        String(10),
        nullable=False,
        unique=True,
        index=True,
    )
    train_name: Mapped[str | None] = mapped_column(String(150), nullable=True)

    # Future enrichment fields (not provided by NTES live status scraper)
    train_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    operator_zone: Mapped[str | None] = mapped_column(String(20), nullable=True)
    runs_on_days: Mapped[str | None] = mapped_column(String(20), nullable=True)

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("true"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    routes: Mapped[list["Route"]] = relationship(
        "Route",
        back_populates="train",
        passive_deletes=True,
    )
    journeys: Mapped[list["Journey"]] = relationship(
        "Journey",
        back_populates="train",
        passive_deletes=True,
    )
