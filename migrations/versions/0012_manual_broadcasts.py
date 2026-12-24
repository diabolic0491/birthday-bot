"""Add short-lived administrator-confirmed manual delivery intents (no data rewrite)."""
from alembic import op
import sqlalchemy as sa

revision = '0012_manual_broadcasts'
down_revision = '0011_staff_indexes'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('manual_broadcasts',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('actor_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('actor_epoch', sa.Integer(), nullable=False),
        sa.Column('body', sa.Text()),
        sa.Column('status', sa.String(20), server_default='draft', nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('confirmed_at', sa.DateTime(timezone=True)),
        sa.Column('finished_at', sa.DateTime(timezone=True)),
        sa.CheckConstraint("status IN ('draft','queued','finished','cancelled','expired')", name='manual_broadcast_status'),
        sa.CheckConstraint("body IS NULL OR length(body) BETWEEN 1 AND 1000", name='manual_broadcast_body'),
    )
    op.create_index('ix_manual_broadcast_status', 'manual_broadcasts', ['status','id'])
    op.create_index('ix_manual_broadcast_confirmed', 'manual_broadcasts', ['confirmed_at'])
    op.create_table('manual_broadcast_recipients',
        sa.Column('broadcast_id', sa.Integer(), sa.ForeignKey('manual_broadcasts.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='RESTRICT'), primary_key=True),
        sa.Column('access_epoch', sa.Integer(), nullable=False),
        sa.Column('status', sa.String(20), server_default='pending', nullable=False),
        sa.Column('attempted_at', sa.DateTime(timezone=True)),
        sa.Column('finished_at', sa.DateTime(timezone=True)),
        sa.CheckConstraint("status IN ('pending','attempting','sent','error','uncertain','skipped')", name='manual_broadcast_recipient_status'),
    )
    op.create_index('ix_manual_broadcast_recipient_state', 'manual_broadcast_recipients', ['broadcast_id','status','user_id'])


def downgrade():
    op.drop_table('manual_broadcast_recipients')
    op.drop_table('manual_broadcasts')
