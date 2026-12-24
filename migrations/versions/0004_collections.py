"""Voluntary collections, append-only money history and confidential audit."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0004_collections'
down_revision = '0003_notifications'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'collections', sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('title', sa.String(200), nullable=False),
        sa.Column('beneficiary_id', sa.Integer(), sa.ForeignKey('employees.id', ondelete='RESTRICT')),
        sa.Column('responsible_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('created_by_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('opened_on', sa.Date(), nullable=False), sa.Column('deadline', sa.Date(), nullable=False),
        sa.Column('currency', sa.String(3), nullable=False, server_default='BYN'),
        sa.Column('target', sa.Numeric(14, 2)), sa.Column('fixed_amount', sa.Numeric(14, 2)),
        sa.Column('gift_cost', sa.Numeric(14, 2), nullable=False, server_default='0'),
        sa.Column('status', sa.String(10), nullable=False, server_default='open'),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("status IN ('open', 'closed', 'archived')", name='collection_status'),
        sa.CheckConstraint("target IS NULL OR (target >= 0 AND target != 'NaN'::numeric)", name='collection_target'),
        sa.CheckConstraint("fixed_amount IS NULL OR (fixed_amount > 0 AND fixed_amount != 'NaN'::numeric)", name='collection_fixed'),
        sa.CheckConstraint("gift_cost >= 0 AND gift_cost != 'NaN'::numeric", name='collection_cost'),
        sa.CheckConstraint("currency ~ '^[A-Z]{3}$'", name='collection_currency'),
    )
    op.create_table(
        'collection_participants', sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('collection_id', sa.Integer(), sa.ForeignKey('collections.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('employee_id', sa.Integer(), sa.ForeignKey('employees.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('included', sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column('opted_out', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.UniqueConstraint('collection_id', 'employee_id', name='collection_member'),
        sa.UniqueConstraint('id', 'collection_id', name='participant_collection_key'),
    )
    op.create_table(
        'collection_hidden_users',
        sa.Column('collection_id', sa.Integer(), sa.ForeignKey('collections.id', ondelete='RESTRICT'), primary_key=True),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='RESTRICT'), primary_key=True),
    )
    op.create_table(
        'contribution_transactions', sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('collection_id', sa.Integer(), sa.ForeignKey('collections.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('participant_id', sa.Integer(), sa.ForeignKey('collection_participants.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('author_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('kind', sa.String(10), nullable=False), sa.Column('amount', sa.Numeric(14, 2), nullable=False),
        sa.Column('operation_key', sa.String(100), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint('collection_id', 'operation_key', name='contribution_operation'),
        sa.CheckConstraint("(kind = 'payment' AND amount > 0) OR (kind = 'refund' AND amount < 0)", name='contribution_sign'),
        sa.CheckConstraint("amount != 'NaN'::numeric", name='contribution_finite'),
        sa.ForeignKeyConstraint(['participant_id', 'collection_id'],
                                ['collection_participants.id', 'collection_participants.collection_id'],
                                name='contribution_member_collection', ondelete='RESTRICT'),
    )
    op.create_table(
        'audit_logs', sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('actor_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='RESTRICT')),
        sa.Column('collection_id', sa.Integer(), sa.ForeignKey('collections.id', ondelete='RESTRICT')),
        sa.Column('entity', sa.String(30), nullable=False), sa.Column('entity_id', sa.String(80), nullable=False),
        sa.Column('action', sa.String(40), nullable=False), sa.Column('details', postgresql.JSONB(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.add_column('notification_logs', sa.Column('collection_id', sa.Integer()))
    op.create_foreign_key('notification_collection', 'notification_logs', 'collections', ['collection_id'], ['id'], ondelete='RESTRICT')
    op.execute("""CREATE FUNCTION immutable_history() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN RAISE EXCEPTION 'history is append only'; END; $$""")
    for table in ('contribution_transactions', 'audit_logs'):
        op.execute(f'CREATE TRIGGER {table}_immutable BEFORE UPDATE OR DELETE ON {table} '
                   'FOR EACH ROW EXECUTE FUNCTION immutable_history()')


def downgrade():
    op.drop_constraint('notification_collection', 'notification_logs', type_='foreignkey')
    op.drop_column('notification_logs', 'collection_id')
    op.drop_table('audit_logs')
    op.drop_table('contribution_transactions')
    op.execute('DROP FUNCTION immutable_history()')
    op.drop_table('collection_hidden_users')
    op.drop_table('collection_participants')
    op.drop_table('collections')
