"""Diagnostic question banks (one per course unit) and each student's diagnostics."""
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.database import Base


class DiagnosticBank(Base):
    """Questions of a section the guide covers, or of a unit. New content, new bank."""

    __tablename__ = "diagnostic_banks"
    __table_args__ = (
        UniqueConstraint(
            "external_course_id", "unit_id", "content_hash",
            name="uq_diagnostic_banks_unit_content",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    external_course_id: Mapped[str] = mapped_column(String(255), nullable=False)
    # The unit's block id, or "section:<name>" when all the units of a section share it.
    unit_id: Mapped[str] = mapped_column(String(255), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    # pending | running | ready | failed | skipped (too little text)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    # Where the typical errors come from: guide | generated
    source: Mapped[str | None] = mapped_column(String(20), default=None)
    # Whether a teacher reviewed the bank.
    validated: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    # Names of the course, section, subsection and unit.
    names: Mapped[dict] = mapped_column(JSONB, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    # [{"error", "correction"}]
    typical_errors: Mapped[list] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    # [{"bloom", "question", "correct", "error", "distractor", "typical_error", "correction"}]
    questions: Mapped[list] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    model: Mapped[str | None] = mapped_column(String(100), default=None)
    # What was rejected, or why there is no bank.
    detail: Mapped[str | None] = mapped_column(Text, default=None)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)


class CourseDiagnostic(Base):
    """A student's diagnostic in a course section: answers, result and level."""

    __tablename__ = "course_diagnostics"
    __table_args__ = (
        UniqueConstraint(
            "student_id", "external_course_id", "section", name="uq_course_diagnostics_section"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id"), nullable=False)
    external_course_id: Mapped[str] = mapped_column(String(255), nullable=False)
    section: Mapped[str] = mapped_column(String(255), nullable=False)
    bank_id: Mapped[int | None] = mapped_column(
        ForeignKey("diagnostic_banks.id", ondelete="SET NULL"), default=None
    )
    # in_progress | completed
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="in_progress")
    correct_answers: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Level in this course only; Student.global_level is not touched.
    level: Mapped[str | None] = mapped_column(String(30), default=None)
    # [{"question", "answer", "kind"}]
    answers: Mapped[list] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
