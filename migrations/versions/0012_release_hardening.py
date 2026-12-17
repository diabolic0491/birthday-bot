"""Keep delivery intents through session GC and reject history truncation."""
from alembic import op

revision = '0012_release_hardening'
down_revision = '0011_staff_indexes'
branch_labels = None
depends_on = None

HISTORY = ('audit_logs', 'contribution_transactions')


def upgrade():
    op.drop_constraint('file_deliveries_session_digest_fkey', 'file_deliveries', type_='foreignkey')
    for table in HISTORY:
        op.execute(f'CREATE TRIGGER {table}_no_truncate BEFORE TRUNCATE ON {table} '
                   'FOR EACH STATEMENT EXECUTE FUNCTION immutable_history()')


def downgrade():
    # Keep historical intents. NOT VALID permits rows whose sessions were collected.
    for table in HISTORY:
        op.execute(f'DROP TRIGGER {table}_no_truncate ON {table}')
    op.execute('ALTER TABLE file_deliveries ADD CONSTRAINT file_deliveries_session_digest_fkey '
               'FOREIGN KEY (session_digest) REFERENCES api_sessions(digest) ON DELETE CASCADE NOT VALID')
