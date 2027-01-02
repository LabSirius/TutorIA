"""add diagnostic banks and course diagnostics

Revision ID: c9e1a3b5d7f0
Revises: b7d9f1a3c5e8
Create Date: 2027-01-01 21:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'c9e1a3b5d7f0'
down_revision: Union[str, None] = 'b7d9f1a3c5e8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'diagnostic_banks',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('external_course_id', sa.String(length=255), nullable=False),
        sa.Column('unit_id', sa.String(length=255), nullable=False),
        sa.Column('content_hash', sa.String(length=64), nullable=False),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('source', sa.String(length=20), nullable=True),
        sa.Column('validated', sa.Boolean(), server_default=sa.text('false'), nullable=False),
        sa.Column('names', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('content', sa.Text(), nullable=False),
        sa.Column('typical_errors', postgresql.JSONB(astext_type=sa.Text()),
                  server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column('questions', postgresql.JSONB(astext_type=sa.Text()),
                  server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column('model', sa.String(length=100), nullable=True),
        sa.Column('detail', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'),
                  nullable=False),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('external_course_id', 'unit_id', 'content_hash',
                            name='uq_diagnostic_banks_unit_content'),
    )
    op.create_table(
        'course_diagnostics',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('student_id', sa.Integer(), nullable=False),
        sa.Column('external_course_id', sa.String(length=255), nullable=False),
        sa.Column('section', sa.String(length=255), nullable=False),
        sa.Column('bank_id', sa.Integer(), nullable=True),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('correct_answers', sa.Integer(), nullable=False),
        sa.Column('level', sa.String(length=30), nullable=True),
        sa.Column('answers', postgresql.JSONB(astext_type=sa.Text()),
                  server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column('started_at', sa.DateTime(timezone=True), server_default=sa.text('now()'),
                  nullable=False),
        sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['bank_id'], ['diagnostic_banks.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['student_id'], ['students.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('student_id', 'external_course_id', 'section',
                            name='uq_course_diagnostics_section'),
    )


def downgrade() -> None:
    op.drop_table('course_diagnostics')
    op.drop_table('diagnostic_banks')
