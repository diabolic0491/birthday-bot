"""Durable birthday reminder intents, recipients, settings and calendar."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0003_notifications'
down_revision = '0002_employees'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('users', sa.Column('started_at', sa.DateTime(timezone=True)))
    op.create_table(
        'reminder_settings',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('timezone', sa.String(100), nullable=False, server_default='Europe/Minsk'),
        sa.Column('send_hour', sa.Integer(), nullable=False, server_default='9'),
        sa.Column('send_minute', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('leap_policy', sa.String(10), nullable=False, server_default='feb28'),
        sa.CheckConstraint('id = 1', name='single_reminder_settings'),
        sa.CheckConstraint('send_hour BETWEEN 0 AND 23 AND send_minute BETWEEN 0 AND 59', name='reminder_time'),
        sa.CheckConstraint("leap_policy IN ('feb28', 'mar1')", name='leap_policy'),
    )
    op.execute("INSERT INTO reminder_settings (id) VALUES (1)")
    op.create_table(
        'recipient_chats',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('chat_id', sa.BigInteger(), nullable=False, unique=True),
        sa.Column('kind', sa.String(10), nullable=False),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='RESTRICT'), unique=True),
        sa.Column('approved_by_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('enabled', sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column('days', postgresql.JSONB(), nullable=False, server_default='[7, 3, 1, 0]'),
        sa.Column('extra_workday', sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.CheckConstraint("(kind = 'private' AND chat_id > 0 AND user_id IS NOT NULL) OR "
                           "(kind = 'group' AND chat_id < 0 AND user_id IS NULL)", name='recipient_kind'),
        sa.CheckConstraint("jsonb_typeof(days) = 'array' AND days <@ '[0, 1, 3, 7]'::jsonb", name='recipient_days'),
    )
    op.create_table('nonworking_days',
                    sa.Column('day', sa.Date(), primary_key=True),
                    sa.Column('is_working', sa.Boolean(), nullable=False))
    op.create_table(
        'notification_logs',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('event_key', sa.String(80), nullable=False),
        sa.Column('employee_id', sa.Integer(), sa.ForeignKey('employees.id', ondelete='SET NULL')),
        sa.Column('occurrence', sa.Date(), nullable=False),
        sa.Column('recipient_id', sa.Integer(), sa.ForeignKey('recipient_chats.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('scheduled_day', sa.Date(), nullable=False),
        sa.Column('kind', sa.String(20), nullable=False, server_default='birthday'),
        sa.Column('reasons', postgresql.JSONB(), nullable=False),
        sa.Column('due_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('next_attempt_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('status', sa.String(10), nullable=False, server_default='pending'),
        sa.Column('attempts', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('claim_token', sa.String(32)),
        sa.Column('lease_until', sa.DateTime(timezone=True)),
        sa.Column('uncertain', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('last_error', sa.String(40)),
        sa.Column('sent_at', sa.DateTime(timezone=True)),
        sa.Column('telegram_message_id', sa.BigInteger()),
        sa.UniqueConstraint('event_key', 'occurrence', 'recipient_id', 'scheduled_day', 'kind', name='notification_event_key'),
        sa.CheckConstraint("status IN ('pending', 'sending', 'retry', 'sent', 'skipped', 'failed')", name='notification_status'),
        sa.CheckConstraint('attempts >= 0', name='notification_attempts'),
    )
    op.create_index('ix_notification_ready', 'notification_logs', ['status', 'next_attempt_at'])


def downgrade():
    op.drop_table('notification_logs')
    op.drop_table('nonworking_days')
    op.drop_table('recipient_chats')
    op.drop_table('reminder_settings')
    op.drop_column('users', 'started_at')
