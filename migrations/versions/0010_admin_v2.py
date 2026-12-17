"""Additive import review, audit snapshots and private file delivery intents."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
revision='0010_admin_v2'
down_revision='0009_miniapp'
branch_labels=None
depends_on=None

def upgrade():
    for name,length in [('actor_name',220),('actor_role',20),('object_name',220),('correlation_id',36)]:
        op.add_column('audit_logs',sa.Column(name,sa.String(length)))
    op.add_column('audit_logs',sa.Column('source',sa.String(20),nullable=False,server_default='unknown'))
    op.add_column('audit_logs',sa.Column('result',sa.String(20),nullable=False,server_default='success'))
    op.create_index('ix_audit_actor_time','audit_logs',['actor_id','created_at','id'])
    op.create_index('ix_audit_entity_time','audit_logs',['entity','created_at','id'])
    op.create_index('ix_audit_time','audit_logs',['created_at','id'])
    op.add_column('employee_imports',sa.Column('mode',sa.String(10),nullable=False,server_default='create'))
    op.add_column('employee_imports',sa.Column('review',JSONB(),nullable=False,server_default='[]'))
    op.create_table('file_deliveries',sa.Column('id',sa.Integer(),primary_key=True),
        sa.Column('actor_id',sa.Integer(),sa.ForeignKey('users.id',ondelete='RESTRICT'),nullable=False),
        sa.Column('session_digest',sa.String(64),sa.ForeignKey('api_sessions.digest',ondelete='CASCADE'),nullable=False),
        sa.Column('parameters',JSONB(),nullable=False),sa.Column('status',sa.String(20),nullable=False,server_default='pending'),
        sa.Column('reason',sa.String(40)),sa.Column('created_at',sa.DateTime(timezone=True),nullable=False,server_default=sa.func.now()),
        sa.Column('expires_at',sa.DateTime(timezone=True),nullable=False),sa.Column('sent_at',sa.DateTime(timezone=True)))
    op.create_index('ix_file_deliveries_expires_at','file_deliveries',['expires_at'])

def downgrade():
    op.drop_table('file_deliveries')
    op.drop_column('employee_imports','review');op.drop_column('employee_imports','mode')
    for name in ['ix_audit_actor_time','ix_audit_entity_time','ix_audit_time']:op.drop_index(name,table_name='audit_logs')
    for name in ['actor_name','actor_role','object_name','correlation_id','source','result']:op.drop_column('audit_logs',name)
