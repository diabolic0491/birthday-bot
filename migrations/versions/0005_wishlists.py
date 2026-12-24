"""Optional public employee wishlists, independent of collections and purchases."""
from alembic import op
import sqlalchemy as sa

revision = '0005_wishlists'
down_revision = '0004_collections'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'wishlist_items', sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('employee_id', sa.Integer(), sa.ForeignKey('employees.id', ondelete='CASCADE'), nullable=False),
        sa.Column('title', sa.String(200), nullable=False), sa.Column('url', sa.String(2048)),
        sa.Column('estimated_cost', sa.Numeric(14, 2)),
        sa.Column('currency', sa.String(3), nullable=False, server_default='BYN'),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint('length(btrim(title)) > 0', name='wishlist_title'),
        sa.CheckConstraint("estimated_cost IS NULL OR (estimated_cost >= 0 AND estimated_cost != 'NaN'::numeric)", name='wishlist_cost'),
        sa.CheckConstraint("currency ~ '^[A-Z]{3}$'", name='wishlist_currency'),
    )
    op.create_index('ix_wishlist_employee', 'wishlist_items', ['employee_id', 'id'])


def downgrade():
    op.drop_table('wishlist_items')
