"""Item model - represents a physical copy of a bibliographic record."""

from datetime import datetime, timezone

from sqlalchemy import Boolean, CheckConstraint, Column, Date, DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import relationship

from src.bcd_api.core.database import Base
from src.shared.constants import ItemCondition, ItemStatus
from src.shared.field_constraints import persisted_max_length


class Item(Base):
    """Represents a physical copy of a bibliographic record."""

    __tablename__ = "item"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    item_id = Column(
        String(persisted_max_length("item", "item_id")), nullable=False, unique=True, index=True
    )
    bibliographic_record_id = Column(
        Integer,
        ForeignKey("bibliographic_record.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # Location and classification.  For periodicals the existing call_number
    # column stores the explicit issue number; the UI labels it as such.
    call_number = Column(
        String(persisted_max_length("item", "call_number")), nullable=True, index=True
    )
    shelf_location = Column(String(persisted_max_length("item", "shelf_location")), nullable=True)

    # Item status
    condition = Column(
        String(persisted_max_length("item", "condition")),
        nullable=False,
        default=ItemCondition.GOOD.value,
        index=True,
    )
    status = Column(
        String(persisted_max_length("item", "status")),
        nullable=False,
        default=ItemStatus.AVAILABLE.value,
        index=True,
    )
    loanable = Column(Boolean, nullable=False, default=True, index=True)

    # Acquisition information
    acquisition_date = Column(Date, nullable=True)
    funding_source = Column(String(persisted_max_length("item", "funding_source")), nullable=True)

    # Timestamp of last checkout (kept: used in WHERE IS NULL filters + CSV export)
    last_borrowed_at = Column(DateTime, nullable=True, index=True)

    # Inventory tracking
    last_inventoried_at = Column(DateTime, nullable=True, index=True)

    # Audit timestamps
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)
    updated_at = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    # Constraints
    __table_args__ = (
        CheckConstraint(
            f"condition IN ('{ItemCondition.GOOD.value}', '{ItemCondition.DAMAGED.value}')",
            name="check_item_condition",
        ),
        CheckConstraint(
            f"status IN ('{ItemStatus.AVAILABLE.value}', '{ItemStatus.ON_LOAN.value}', "
            f"'{ItemStatus.ON_HOLD.value}', '{ItemStatus.IN_REPAIR.value}', "
            f"'{ItemStatus.LOST.value}', '{ItemStatus.WITHDRAWN.value}')",
            name="check_item_status",
        ),
    )

    # Relationships
    bibliographic_record = relationship("BibliographicRecord", back_populates="items")
    circulation_transactions = relationship(
        "CirculationTransaction", back_populates="item", cascade="all, delete-orphan"
    )

    @property
    def barcode(self) -> str:
        """Barcode is the item_id (frontend adds prefix for display/printing)."""
        return self.item_id

    def __repr__(self):
        return f"<Item(id={self.id}, item_id={self.item_id}, status={self.status})>"
