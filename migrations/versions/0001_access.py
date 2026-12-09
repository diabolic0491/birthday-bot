"""Users, employees and one-time invitations."""
from alembic import op
import sqlalchemy as sa

revision = '0001_access'
down_revision = None
branch_labels = None
depends_on = None


def role():
    return sa.Enum('admin', 'manager', 'employee', native_enum=False,
                   create_constraint=True, name='role')


def upgrade():
    op.create_table(
        'employees',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('first_name', sa.String(100), nullable=False),
        sa.Column('last_name', sa.String(100), nullable=False),
        sa.Column('patronymic', sa.String(100)),
        sa.Column('birth_day', sa.Integer(), nullable=False),
        sa.Column('birth_month', sa.Integer(), nullable=False),
        sa.Column('birth_year', sa.Integer()),
        sa.Column('department', sa.String(200)),
        sa.Column('position', sa.String(200)),
        sa.Column('hired_on', sa.Date()),
        sa.Column('comment', sa.Text()),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint('birth_month BETWEEN 1 AND 12', name='birth_month_range'),
        sa.CheckConstraint(
            'birth_day BETWEEN 1 AND CASE WHEN birth_month = 2 THEN 29 '
            'WHEN birth_month IN (4, 6, 9, 11) THEN 30 ELSE 31 END', name='birth_day_range'),
        sa.CheckConstraint('birth_year IS NULL OR birth_year BETWEEN 1 AND 9999', name='birth_year_range'),
        sa.CheckConstraint(
            'birth_year IS NULL OR birth_month != 2 OR birth_day != 29 OR '
            '(birth_year % 4 = 0 AND (birth_year % 100 != 0 OR birth_year % 400 = 0))',
            name='birth_leap_year'),
    )
    op.create_table(
        'users',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('telegram_id', sa.BigInteger(), nullable=False, unique=True),
        sa.Column('employee_id', sa.Integer(), sa.ForeignKey('employees.id', ondelete='RESTRICT'), unique=True),
        sa.Column('role', role(), nullable=False),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint('telegram_id > 0', name='positive_telegram_id'),
    )
    op.create_table(
        'invitations',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('token_digest', sa.String(64), nullable=False, unique=True),
        sa.Column('role', role(), nullable=False),
        sa.Column('employee_id', sa.Integer(), sa.ForeignKey('employees.id', ondelete='RESTRICT')),
        sa.Column('created_by_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('revoked_at', sa.DateTime(timezone=True)),
        sa.Column('used_at', sa.DateTime(timezone=True)),
        sa.Column('used_by_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='RESTRICT')),
        sa.CheckConstraint('expires_at > created_at', name='invitation_ttl'),
        sa.CheckConstraint('(used_at IS NULL) = (used_by_id IS NULL)', name='invitation_usage'),
        sa.CheckConstraint('NOT (used_at IS NOT NULL AND revoked_at IS NOT NULL)', name='invitation_terminal_state'),
    )


def downgrade():
    op.drop_table('invitations')
    op.drop_table('users')
    op.drop_table('employees')
