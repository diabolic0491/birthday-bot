"""Indexes justified by synthetic P1 EXPLAIN; no data or history changes."""
from alembic import op

revision = '0011_staff_indexes'
down_revision = '0010_admin_v2'
branch_labels = None
depends_on = None


def upgrade():
    op.create_index('ix_employee_status_name', 'employees', ['is_active', 'last_name', 'first_name', 'id'])
    op.create_index('ix_audit_object_id', 'audit_logs', ['entity', 'entity_id', 'id'])


def downgrade():
    op.drop_index('ix_audit_object_id', table_name='audit_logs')
    op.drop_index('ix_employee_status_name', table_name='employees')
