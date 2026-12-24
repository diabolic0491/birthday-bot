"""Mini App sessions, bounded replay/rate limits, idempotency and access epochs."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = '0009_miniapp'
down_revision = '0008_ux_v2'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('users', sa.Column('access_epoch', sa.Integer(), nullable=False, server_default='1'))
    op.add_column('events', sa.Column('version', sa.Integer(), nullable=False, server_default='1'))
    op.create_table('api_sessions', sa.Column('digest', sa.String(64), primary_key=True),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('access_epoch', sa.Integer(), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('revoked_at', sa.DateTime(timezone=True)))
    op.create_index('ix_api_sessions_user_id', 'api_sessions', ['user_id'])
    op.create_index('ix_api_sessions_expires_at', 'api_sessions', ['expires_at'])
    op.create_table('api_requests', sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('actor_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('operation', sa.String(120), nullable=False), sa.Column('key', sa.String(36), nullable=False),
        sa.Column('payload_digest', sa.String(64), nullable=False), sa.Column('result', JSONB()),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint('actor_id', 'operation', 'key', name='api_request_key'))
    op.create_index('ix_api_requests_expires_at', 'api_requests', ['expires_at'])
    for name in ('api_rate_buckets', 'api_launches'):
        column, length = ('key', 100) if name == 'api_rate_buckets' else ('digest', 64)
        op.create_table(name, sa.Column(column, sa.String(length), primary_key=True),
            sa.Column('count', sa.Integer(), nullable=False, server_default='1'),
            sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False))
        op.create_index(f'ix_{name}_expires_at', name, ['expires_at'])


def downgrade():
    for name in ('api_launches', 'api_rate_buckets', 'api_requests', 'api_sessions'):
        op.drop_table(name)
    op.drop_column('events', 'version')
    op.drop_column('users', 'access_epoch')
