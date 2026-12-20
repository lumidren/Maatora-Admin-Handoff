"""SQLAlchemy ORM model for uploaded PDF metadata stored in UPLOAD_DIR."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, Integer, Text, text
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class StoredFile(Base):
    """Metadata for PDF files saved under UUID filenames in UPLOAD_DIR (tdrs/T003)."""

    __tablename__ = "stored_files"
    __table_args__ = (
        CheckConstraint(
            "char_length(original_name) BETWEEN 1 AND 255",
            name="stored_files_original_name_chk",
        ),
        CheckConstraint("content_type = 'application/pdf'", name="stored_files_content_type_chk"),
        CheckConstraint(
            "size_bytes BETWEEN 1 AND 10485760",
            name="stored_files_size_bytes_chk",
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    original_name: Mapped[str] = mapped_column(Text, nullable=False)
    content_type: Mapped[str] = mapped_column(Text, nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    uploaded_by: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("admin_users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    uploaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("now()"),
    )
