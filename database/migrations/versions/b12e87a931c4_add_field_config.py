"""add field_config and field_configs table

Revision ID: b12e87a931c4
Revises: fcc219834e1a
Create Date: 2026-10-18 23:51:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b12e87a931c4'
down_revision: Union[str, Sequence[str], None] = 'fcc219834e1a'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Add field_config to campaigns
    op.add_column('campaigns', sa.Column('field_config', sa.JSON(), nullable=True))

    # Create field_configs table
    op.create_table(
        'field_configs',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=True),
        sa.Column('collection_fields', sa.JSON(), nullable=False),
        sa.Column('display_fields', sa.JSON(), nullable=False),
        sa.Column('export_fields', sa.JSON(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('user_id')
    )
    op.create_index(op.f('ix_field_configs_user_id'), 'field_configs', ['user_id'], unique=True)


def downgrade() -> None:
    op.drop_index(op.f('ix_field_configs_user_id'), table_name='field_configs')
    op.drop_table('field_configs')
    op.drop_column('campaigns', 'field_config')
