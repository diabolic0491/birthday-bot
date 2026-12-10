"""Explicit private staff notification grants; preserve historical finance."""
from alembic import op
import sqlalchemy as sa

revision = '0008_ux_v2'
down_revision = '0007_excel'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('wishlist_items', sa.Column('request_key', sa.String(100), nullable=True))
    op.create_unique_constraint('uq_wishlist_request_key', 'wishlist_items', ['request_key'])
    op.add_column('users', sa.Column('is_bootstrap', sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column('recipient_chats', sa.Column('authorized', sa.Boolean(), nullable=False, server_default=sa.false()))
    op.execute("""UPDATE users SET is_bootstrap = true WHERE id IN
        (SELECT entity_id::integer FROM audit_logs WHERE entity = 'user' AND action = 'bootstrapped'
         AND entity_id ~ '^[0-9]+$')""")
    # Only an original active bootstrap admin may retain their personal recipient.
    op.execute("""UPDATE recipient_chats r SET authorized = true WHERE kind = 'private'
        AND EXISTS (SELECT 1 FROM users u LEFT JOIN employees e ON e.id = u.employee_id
            WHERE u.id = r.user_id AND u.id = r.approved_by_id AND u.is_bootstrap
              AND u.role = 'admin' AND u.is_active AND u.started_at IS NOT NULL
              AND u.telegram_id = r.chat_id AND (u.employee_id IS NULL OR e.is_active))""")
    op.execute('UPDATE recipient_chats SET enabled = false WHERE NOT authorized')
    op.execute("""UPDATE notification_logs SET status = 'skipped', last_error = 'ux_v2_policy',
        uncertain = uncertain OR status = 'sending', claim_token = NULL, lease_until = NULL
        WHERE status IN ('pending', 'retry', 'sending') AND
          (collection_id IS NOT NULL OR kind LIKE 'collection%' OR recipient_id IN
              (SELECT id FROM recipient_chats WHERE NOT authorized OR NOT enabled))""")


def downgrade():
    # Revoked recipients stay revoked; downgrade must never revive old mailings.
    op.drop_constraint('uq_wishlist_request_key', 'wishlist_items', type_='unique')
    op.drop_column('wishlist_items', 'request_key')
    op.drop_column('recipient_chats', 'authorized')
    op.drop_column('users', 'is_bootstrap')
