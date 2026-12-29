"""add external_course_id to sessions for open edx courses

Revision ID: b7d9f1a3c5e8
Revises: a3c5e7f9b2d4
Create Date: 2026-12-29 23:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b7d9f1a3c5e8'
down_revision: Union[str, None] = 'a3c5e7f9b2d4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Open edX course key. Nullable and not backfilled: the course of the
    # existing sessions is unknown.
    op.add_column('sessions', sa.Column('external_course_id', sa.String(length=255), nullable=True))
    op.create_index(
        op.f('ix_sessions_external_course_id'), 'sessions', ['external_course_id'], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f('ix_sessions_external_course_id'), table_name='sessions')
    op.drop_column('sessions', 'external_course_id')
