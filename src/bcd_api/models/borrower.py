"""Borrower model - represents library users (students, teachers, staff)."""

from datetime import datetime, timezone

from sqlalchemy import Boolean, CheckConstraint, Column, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import relationship

from src.bcd_api.core.database import Base
from src.shared.constants import BorrowerRole
from src.shared.field_constraints import persisted_max_length


class Borrower(Base):
    """Represents a library user (student, teacher, or staff)."""

    __tablename__ = "borrower"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    borrower_id = Column(
        String(persisted_max_length("borrower", "borrower_id")),
        nullable=False,
        unique=True,
        index=True,
    )
    external_id = Column(
        String(persisted_max_length("borrower", "external_id")),
        nullable=True,
        unique=True,
        index=True,
    )
    first_name = Column(String(persisted_max_length("borrower", "first_name")), nullable=False)
    last_name = Column(String(persisted_max_length("borrower", "last_name")), nullable=False)
    full_name = Column(
        String(persisted_max_length("borrower", "full_name")), nullable=False, index=True
    )

    role = Column(String(persisted_max_length("borrower", "role")), nullable=False, index=True)
    class_id = Column(
        Integer, ForeignKey("class.id", ondelete="SET NULL"), nullable=True, index=True
    )
    grade_level = Column(String(persisted_max_length("borrower", "grade_level")), nullable=True)

    active = Column(Boolean, nullable=False, default=True, index=True)
    blocked_reason = Column(
        String(persisted_max_length("borrower", "blocked_reason")), nullable=True
    )

    email = Column(String(persisted_max_length("borrower", "email")), nullable=True)
    phone = Column(String(persisted_max_length("borrower", "phone")), nullable=True)
    notes = Column(Text, nullable=True)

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
            f"role IN ('{BorrowerRole.STUDENT.value}', '{BorrowerRole.TEACHER.value}', '{BorrowerRole.STAFF.value}')",
            name="check_borrower_role",
        ),
    )

    # Relationships
    class_ = relationship("Class", back_populates="borrowers")
    circulation_transactions = relationship(
        "CirculationTransaction", back_populates="borrower", cascade="all, delete-orphan"
    )
    holds = relationship("Hold", back_populates="borrower", cascade="all, delete-orphan")

    @property
    def barcode(self) -> str:
        """Barcode is the borrower_id (frontend adds prefix for display/printing)."""
        return self.borrower_id

    def __repr__(self):
        return f"<Borrower(id={self.id}, borrower_id={self.borrower_id}, name={self.full_name}, role={self.role})>"
