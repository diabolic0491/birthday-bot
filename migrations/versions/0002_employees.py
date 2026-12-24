"""Versioned employee cards and durable deletion confirmations."""
from alembic import op
import sqlalchemy as sa

revision = '0002_employees'
down_revision = '0001_access'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('employees', sa.Column('version', sa.Integer(), nullable=False, server_default='1'))
    op.create_table(
        'employee_deletions',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('token_digest', sa.String(64), nullable=False, unique=True),
        sa.Column('employee_id', sa.Integer(), sa.ForeignKey('employees.id', ondelete='CASCADE'), nullable=False),
        sa.Column('actor_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('employee_version', sa.Integer(), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    )


def downgrade():
    op.drop_table('employee_deletions')
    op.drop_column('employees', 'version')
