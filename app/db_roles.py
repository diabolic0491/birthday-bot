"""Provision one dedicated BirthdAI database. Run only as the cluster operator."""
import asyncio
import base64
import hashlib
import hmac
import os
import secrets

import asyncpg

from app.models import Base

OWNER = 'birthdai_owner'
MIGRATE = 'birthdai_migrate'
RUNTIME = 'birthdai_runtime'
BACKUP = 'birthdai_backup'
TABLES = set(Base.metadata.tables) | {'alembic_version'}
HISTORY = {'audit_logs', 'contribution_transactions'}
READ_ONLY = {'alembic_version', 'collection_participants', 'contribution_transactions'}


def quote(identifier):
    return '"' + identifier.replace('"', '""') + '"'


def verifier(password):
    # Printable ASCII secrets (hex from openssl rand) avoid SASLprep ambiguity.
    if len(password) < 24 or not password.isascii() or not all(33 <= ord(c) <= 126 for c in password):
        raise ValueError('Use distinct printable ASCII passwords of at least 24 characters')
    salt = secrets.token_bytes(16)
    salted = hashlib.pbkdf2_hmac('sha256', password.encode(), salt, 4096)
    client = hmac.digest(salted, b'Client Key', 'sha256')
    server = hmac.digest(salted, b'Server Key', 'sha256')
    encode = lambda value: base64.b64encode(value).decode()
    return f'SCRAM-SHA-256$4096:{encode(salt)}${encode(hashlib.sha256(client).digest())}:{encode(server)}'


def runtime_acl(execute, tables):
    """Called by Alembic as owner, after DDL, in the same transaction."""
    execute(f'REVOKE ALL ON ALL TABLES IN SCHEMA public FROM PUBLIC, {RUNTIME}, {BACKUP}')
    execute(f'REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM PUBLIC, {RUNTIME}, {BACKUP}')
    for table in sorted(tables):
        name = f'public.{quote(table)}'
        execute(f'GRANT SELECT ON {name} TO {RUNTIME}, {BACKUP}')
        if table in READ_ONLY:
            continue
        if table in HISTORY or table == 'collection_hidden_users':
            execute(f'GRANT INSERT ON {name} TO {RUNTIME}')
        elif table == 'collections':
            # Account linkage preserves historical beneficiary isolation.
            execute(f'GRANT UPDATE (responsible_id) ON {name} TO {RUNTIME}')
        else:
            execute(f'GRANT INSERT, UPDATE, DELETE ON {name} TO {RUNTIME}')
    execute(f'GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO {RUNTIME}')
    execute(f'GRANT SELECT ON ALL SEQUENCES IN SCHEMA public TO {BACKUP}')
    execute('REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA public FROM PUBLIC')


async def provision(conn, passwords):
    if len(set(passwords.values())) != len(passwords) or set(passwords) != {MIGRATE, RUNTIME, BACKUP}:
        raise ValueError('Use separate database credentials')
    digests = {role: verifier(password) for role, password in passwords.items()}
    async with conn.transaction():
        await conn.execute("SET LOCAL lock_timeout = '10s'")
        await conn.execute('SELECT pg_advisory_xact_lock(682194021)')
        database = quote(await conn.fetchval('SELECT current_database()'))
        existing = await conn.fetch("SELECT tablename FROM pg_tables WHERE schemaname='public'")
        names = {row['tablename'] for row in existing}
        if names - TABLES:
            raise ValueError('Unexpected public tables in this database')
        for role in (OWNER, MIGRATE, RUNTIME, BACKUP):
            if not await conn.fetchval('SELECT 1 FROM pg_roles WHERE rolname=$1', role):
                await conn.execute(f'CREATE ROLE {role}')
            memberships = await conn.fetch(
                '''SELECT r.rolname FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.roleid
                   JOIN pg_roles member ON member.oid=m.member WHERE member.rolname=$1''', role)
            if any(row['rolname'] != OWNER or role != MIGRATE for row in memberships):
                raise ValueError('Unexpected role memberships')
            await conn.execute(f'ALTER ROLE {role} NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT')
            if role == OWNER:
                await conn.execute(f'ALTER ROLE {role} NOLOGIN PASSWORD NULL')
            else:
                await conn.execute(f"ALTER ROLE {role} LOGIN PASSWORD '{digests[role]}'")
        await conn.execute(f'GRANT {OWNER} TO {MIGRATE} WITH INHERIT FALSE, SET TRUE')
        await conn.execute(f'ALTER DATABASE {database} OWNER TO {OWNER}')
        await conn.execute(f'REVOKE ALL ON DATABASE {database} FROM PUBLIC, {MIGRATE}, {RUNTIME}, {BACKUP}')
        await conn.execute(f'GRANT CONNECT ON DATABASE {database} TO {MIGRATE}, {RUNTIME}, {BACKUP}')
        await conn.execute(f'ALTER SCHEMA public OWNER TO {OWNER}')
        await conn.execute(f'REVOKE ALL ON SCHEMA public FROM PUBLIC, {MIGRATE}, {RUNTIME}, {BACKUP}')
        await conn.execute(f'GRANT USAGE ON SCHEMA public TO {RUNTIME}, {BACKUP}')
        for table in sorted(names):
            await conn.execute(f'ALTER TABLE public.{quote(table)} OWNER TO {OWNER}')
        if await conn.fetchval("SELECT to_regprocedure('public.immutable_history()') IS NOT NULL"):
            await conn.execute(f'ALTER FUNCTION public.immutable_history() OWNER TO {OWNER}')


async def main():
    passwords = {MIGRATE: os.environ['MIGRATE_PASSWORD'], RUNTIME: os.environ['RUNTIME_PASSWORD'],
                 BACKUP: os.environ['BACKUP_PASSWORD']}
    if os.environ['POSTGRES_PASSWORD'] in passwords.values():
        raise ValueError('Bootstrap password must be distinct')
    conn = await asyncpg.connect(host=os.environ.get('POSTGRES_HOST', 'db'),
                                 port=int(os.environ.get('POSTGRES_PORT', '5432')),
                                 database=os.environ['POSTGRES_DB'], user=os.environ['POSTGRES_USER'],
                                 password=os.environ['POSTGRES_PASSWORD'])
    try:
        await provision(conn, passwords)
    finally:
        await conn.close()


if __name__ == '__main__':
    try:
        asyncio.run(main())
    except (ValueError, KeyError, OSError, asyncpg.PostgresError):
        raise SystemExit('Provisioning failed. Check dedicated database, role conflicts and credentials.') from None
