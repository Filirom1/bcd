"""BibliographicRecord model - represents the intellectual content/metadata of a title."""

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import Boolean, CheckConstraint, Column, DateTime, Integer, String, Text
from sqlalchemy.orm import relationship

from src.bcd_api.core.database import Base
from src.shared.constants import BindingType, TargetAudience
from src.shared.field_constraints import persisted_max_length


class BibliographicRecord(Base):
    """Represents the intellectual content/metadata of a title (one record per title)."""

    __tablename__ = "bibliographic_record"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)

    # Identifiers
    isbn = Column(
        String(persisted_max_length("bibliographic_record", "isbn")), nullable=True, index=True
    )
    cover_image = Column(
        String(persisted_max_length("bibliographic_record", "cover_image")), nullable=True
    )  # local filename: '{isbn}.jpg'

    # Title information
    title = Column(
        String(persisted_max_length("bibliographic_record", "title")), nullable=False, index=True
    )
    subtitle = Column(
        String(persisted_max_length("bibliographic_record", "subtitle")), nullable=True
    )

    # Creator information (JSON arrays)
    authors = Column(Text, nullable=True)  # JSON array
    illustrators = Column(Text, nullable=True)  # JSON array

    # Publication information
    publisher = Column(
        String(persisted_max_length("bibliographic_record", "publisher")), nullable=True
    )
    publication_year = Column(Integer, nullable=True, index=True)
    collection = Column(
        String(persisted_max_length("bibliographic_record", "collection")), nullable=True
    )
    series_number = Column(
        String(persisted_max_length("bibliographic_record", "series_number")), nullable=True
    )

    # Language and format (from BNF API)
    language = Column(
        String(persisted_max_length("bibliographic_record", "language")), nullable=True, index=True
    )
    country_code = Column(
        String(persisted_max_length("bibliographic_record", "country_code")), nullable=True
    )
    binding_type = Column(
        String(persisted_max_length("bibliographic_record", "binding_type")), nullable=True
    )

    # Classification and categorization
    level = Column(String(persisted_max_length("bibliographic_record", "level")), nullable=True)
    medium_type = Column(
        String(persisted_max_length("bibliographic_record", "medium_type")),
        nullable=False,
        index=True,
    )
    target_audience = Column(
        String(persisted_max_length("bibliographic_record", "target_audience")),
        nullable=True,
        index=True,
    )

    # Dewey classification (UNIMARC 676$a / INTERMARC 676$i)
    dewey_number = Column(Text, nullable=True)

    # Subject and description
    keywords = Column(Text, nullable=True)  # JSON array
    description = Column(Text, nullable=True)

    # External reference links (one absolute URL per line; merged on enrichment)
    external_links = Column(Text, nullable=True)

    # Physical characteristics (from BNF API)
    page_count = Column(Integer, nullable=True)
    has_illustrations = Column(Boolean, nullable=True)
    dimensions = Column(
        String(persisted_max_length("bibliographic_record", "dimensions")), nullable=True
    )
    physical_size = Column(
        String(persisted_max_length("bibliographic_record", "physical_size")), nullable=True
    )

    # Denormalized item count (kept: used in orphan detection)
    total_items = Column(Integer, nullable=False, default=0)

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
        # NOTE: medium_type has NO constraint per spec FR-014 (plain text storage without normalization)
        # This allows values like "CD Audio", "DVD Vidéo", "Livre + CD", "Bande dessinée", etc.
        # Do NOT add CHECK constraint here - it violates the spec requirement for flexibility!
        CheckConstraint(
            f"target_audience IN ('{TargetAudience.CHILD.value}', '{TargetAudience.YOUTH.value}', "
            f"'{TargetAudience.ADULT.value}') OR target_audience IS NULL",
            name="check_target_audience",
        ),
        CheckConstraint(
            f"binding_type IN ('{BindingType.HARDCOVER.value}', '{BindingType.PAPERBACK.value}', "
            f"'{BindingType.SPIRAL.value}', '{BindingType.OTHER.value}') OR binding_type IS NULL",
            name="check_binding_type",
        ),
    )

    # Relationships
    items = relationship(
        "Item", back_populates="bibliographic_record", cascade="all, delete-orphan"
    )
    circulation_transactions = relationship(
        "CirculationTransaction",
        back_populates="bibliographic_record",
        cascade="all, delete-orphan",
    )
    holds = relationship(
        "Hold", back_populates="bibliographic_record", cascade="all, delete-orphan"
    )

    @property
    def isbn_value(self) -> Optional[str]:
        """ISBN/ISSN value without prefix (isbn: or issn:)."""
        if self.isbn is None:
            return None
        if self.isbn.startswith("isbn:") or self.isbn.startswith("issn:"):
            return self.isbn[5:]
        return self.isbn

    @property
    def identifier_type(self) -> str:
        """Type of identifier: 'issn' for periodicals, 'isbn' otherwise."""
        if self.isbn and self.isbn.startswith("issn:"):
            return "issn"
        return "isbn"

    def __repr__(self):
        return f"<BibliographicRecord(id={self.id}, isbn={self.isbn}, title={self.title})>"
