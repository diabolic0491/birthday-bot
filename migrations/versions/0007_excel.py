"""Persist actor-bound, expiring employee import confirmations."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = '0007_excel'
down_revision = '0006_events'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'employee_imports', sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('token_digest', sa.String(64), nullable=False, unique=True),
        sa.Column('actor_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('payload', JSONB(), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('consumed_at', sa.DateTime(timezone=True)),
    )


def downgrade():
    op.drop_table('employee_imports')
