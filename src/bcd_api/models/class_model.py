"""Class model - represents a school class/grade level."""

from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, Integer, String, Text
from sqlalchemy.orm import relationship

from src.bcd_api.core.database import Base
from src.shared.field_constraints import persisted_max_length


class Class(Base):
    """Represents a school class/grade level grouping for students."""

    __tablename__ = "class"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    name = Column(String(persisted_max_length("class", "name")), nullable=False, index=True)
    homeroom_teacher = Column(
        String(persisted_max_length("class", "homeroom_teacher")), nullable=True
    )
    notes = Column(Text, nullable=True)

    # Average age of students in this class (used for sorting youngest to oldest)
    average_age = Column(Integer, nullable=True)

    # Audit timestamps
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)
    updated_at = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    # Relationships
    borrowers = relationship("Borrower", back_populates="class_")

    def __repr__(self):
        return f"<Class(id={self.id}, name={self.name})>"
