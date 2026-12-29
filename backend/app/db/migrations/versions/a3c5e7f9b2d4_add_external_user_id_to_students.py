"""add external_user_id to students for open edx identity

Revision ID: a3c5e7f9b2d4
Revises: 6dbb1d73935c
Create Date: 2026-11-08 10:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a3c5e7f9b2d4'
down_revision: Union[str, None] = '6dbb1d73935c'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Open edX auth_user.id. Nullable and not backfilled: existing students are
    # linked the first time their Open edX user reaches the provider endpoint.
    op.add_column('students', sa.Column('external_user_id', sa.Integer(), nullable=True))
    op.create_index(
        op.f('ix_students_external_user_id'), 'students', ['external_user_id'], unique=True
    )


def downgrade() -> None:
    op.drop_index(op.f('ix_students_external_user_id'), table_name='students')
    op.drop_column('students', 'external_user_id')
