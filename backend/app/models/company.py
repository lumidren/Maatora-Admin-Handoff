"""SQLAlchemy ORM models for companies and company contracts."""

from datetime import date, datetime
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    desc,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class Company(Base):
    """Customer company profile (P003, P004, engineering/database.md)."""

    __tablename__ = "companies"
    __table_args__ = (
        CheckConstraint("char_length(name) BETWEEN 1 AND 100", name="companies_name_chk"),
        CheckConstraint(
            "char_length(contact_name) BETWEEN 1 AND 100", name="companies_contact_name_chk"
        ),
        CheckConstraint(
            "contact_phone ~ '^\\+[1-9][0-9]{1,14}$'", name="companies_contact_phone_chk"
        ),
        CheckConstraint(
            "char_length(contact_email) BETWEEN 3 AND 254", name="companies_contact_email_chk"
        ),
        CheckConstraint(
            "char_length(contact_address) BETWEEN 1 AND 500", name="companies_contact_address_chk"
        ),
        CheckConstraint("version >= 1", name="companies_version_chk"),
        Index("companies_name_key", func.lower(text("name")), unique=True),
        Index("companies_list_idx", desc("is_active"), func.lower(text("name"))),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    contract_signed_on: Mapped[date] = mapped_column(Date, nullable=False)
    contract_starts_on: Mapped[date] = mapped_column(Date, nullable=False)
    contact_name: Mapped[str] = mapped_column(Text, nullable=False)
    contact_phone: Mapped[str] = mapped_column(Text, nullable=False)
    contact_email: Mapped[str] = mapped_column(Text, nullable=False)
    contact_address: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class Contract(Base):
    """Signed company contract with mandatory PDF (P004, engineering/database.md)."""

    __tablename__ = "contracts"
    __table_args__ = (
        CheckConstraint("char_length(number) BETWEEN 1 AND 100", name="contracts_number_chk"),
        CheckConstraint(
            "char_length(contractor_name) BETWEEN 1 AND 100", name="contracts_contractor_name_chk"
        ),
        CheckConstraint("version >= 1", name="contracts_version_chk"),
        CheckConstraint("ends_on IS NULL OR ends_on >= starts_on", name="contracts_dates_in_order"),
        UniqueConstraint("company_id", "number", name="contracts_number_key"),
        UniqueConstraint("pdf_file_id", name="contracts_pdf_file_key"),
        Index("contracts_company_idx", "company_id", desc("signed_on"), desc("id")),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    company_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("companies.id", ondelete="RESTRICT"),
        nullable=False,
    )
    number: Mapped[str] = mapped_column(Text, nullable=False)
    contractor_name: Mapped[str] = mapped_column(Text, nullable=False)
    signed_on: Mapped[date] = mapped_column(Date, nullable=False)
    starts_on: Mapped[date] = mapped_column(Date, nullable=False)
    ends_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    pdf_file_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("stored_files.id", ondelete="RESTRICT"),
        nullable=False,
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
