"""Corporate events, delivery audience and optional collection association."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = '0006_events'
down_revision = '0005_wishlists'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'events', sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('title', sa.String(160), nullable=False),
        sa.Column('starts_on', sa.Date(), nullable=False), sa.Column('starts_at', sa.Time()),
        sa.Column('location', sa.String(160)),
        sa.Column('annual', sa.Boolean(), nullable=False, server_default='false'),
        sa.Column('cancelled', sa.Boolean(), nullable=False, server_default='false'),
        sa.Column('responsible_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('all_private', sa.Boolean(), nullable=False, server_default='true'),
        sa.Column('days', JSONB(), nullable=False, server_default='[7, 3, 1, 0]'),
        sa.CheckConstraint('length(btrim(title)) > 0', name='event_title'),
        sa.CheckConstraint("jsonb_typeof(days) = 'array' AND days <@ '[0, 1, 3, 7]'::jsonb", name='event_days'),
    )
    op.create_table(
        'event_recipients',
        sa.Column('event_id', sa.Integer(), sa.ForeignKey('events.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('recipient_id', sa.Integer(), sa.ForeignKey('recipient_chats.id', ondelete='RESTRICT'), primary_key=True),
    )
    for table in ('collections', 'notification_logs'):
        op.add_column(table, sa.Column('event_id', sa.Integer(), sa.ForeignKey('events.id', ondelete='RESTRICT')))


def downgrade():
    for table in ('collections', 'notification_logs'):
        op.drop_column(table, 'event_id')
    op.drop_table('event_recipients')
    op.drop_table('events')
