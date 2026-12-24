"""PostgreSQL 16 backup and restore through the project's Docker database."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys


class BackupError(Exception):
    pass


class DatabaseTools:
    def __init__(self, *, container=None, compose_file='compose.yaml', env_file='.env'):
        self.prefix = (['docker', 'exec', '-i', container] if container else
                       ['docker', 'compose', '--file', compose_file, '--env-file', env_file, 'exec', '-T', 'db'])

    def run(self, command, *args, stdin=None, stdout=None):
        # Shell source is constant. Identifiers are passed as positional parameters.
        script = 'export PGPASSWORD="$POSTGRES_PASSWORD"; ' + command
        try:
            result = subprocess.run(
                [*self.prefix, 'sh', '-c', script, 'birthday-backup', *args],
                stdin=stdin, stdout=stdout or subprocess.PIPE, stderr=subprocess.PIPE, check=False,
            )
        except OSError:
            raise BackupError('Не удалось запустить Docker.') from None
        if result.returncode:
            # PostgreSQL diagnostics may contain row contents or connection parameters.
            raise BackupError('Операция PostgreSQL завершилась ошибкой. Проверьте контейнер и параметры.')
        return result.stdout

    def source_name(self):
        return self.run('printf "%s" "$POSTGRES_DB"').decode()

    def dump(self, destination):
        self.run('exec pg_dump --format=custom --no-owner --no-acl '
                 '--username="$POSTGRES_USER" --dbname="$POSTGRES_DB"', stdout=destination)

    def validate(self, archive):
        with archive.open('rb') as stream:
            self.run('exec pg_restore --list', stdin=stream)

    def create_target(self, name):
        self.run('test "$1" != "$POSTGRES_DB" && exec createdb --username="$POSTGRES_USER" '
                 '--maintenance-db=template1 --template=template0 -- "$1"', name)

    def restore(self, archive, name):
        with archive.open('rb') as stream:
            self.run('exec pg_restore --single-transaction --exit-on-error --no-owner --no-acl '
                     '--username="$POSTGRES_USER" --dbname="$1"', name, stdin=stream)


def checksum(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def backup(tools, directory):
    directory = Path(directory)
    # A unique private directory prevents overwriting earlier backups.
    directory.mkdir(mode=0o700, parents=False, exist_ok=False)
    partial = directory / 'database.partial'
    archive = directory / 'database.dump'
    descriptor = os.open(partial, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(descriptor, 'wb') as stream:
        tools.dump(stream)
        stream.flush()
        os.fsync(stream.fileno())
    with partial.open('rb') as stream:
        header = stream.read(5)
    if header != b'PGDMP':
        raise BackupError('Получен неверный формат копии.')
    tools.validate(partial)
    manifest = {
        'format_version': 1, 'postgres_major': 16,
        'created_at': datetime.now(timezone.utc).isoformat(),
        'bytes': partial.stat().st_size, 'sha256': checksum(partial),
    }
    partial.rename(archive)
    descriptor = os.open(directory / 'manifest.partial', os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(descriptor, 'w', encoding='utf-8') as stream:
        json.dump(manifest, stream, indent=2)
        stream.flush()
        os.fsync(stream.fileno())
    (directory / 'manifest.partial').rename(directory / 'manifest.json')
    return archive


def verify(tools, directory):
    directory = Path(directory)
    archive = directory / 'database.dump'
    try:
        manifest = json.loads((directory / 'manifest.json').read_text(encoding='utf-8'))
        valid = (manifest['format_version'] == 1 and manifest['postgres_major'] == 16
                 and archive.stat().st_size == manifest['bytes'] and checksum(archive) == manifest['sha256'])
    except (OSError, ValueError, KeyError, TypeError):
        raise BackupError('Копия или манифест недоступны либо повреждены.') from None
    if not valid:
        raise BackupError('Проверка размера или SHA-256 копии не пройдена.')
    tools.validate(archive)
    return archive


def restore(tools, directory, target):
    if not isinstance(target, str) or not re.fullmatch(r'birthday_restore_[a-z0-9_]{1,40}', target):
        raise BackupError('Имя новой БД должно иметь вид birthday_restore_имя, латиница/цифры/подчёркивание.')
    archive = verify(tools, directory)
    # createdb refuses an existing database. Restore never uses --clean or drops data.
    tools.create_target(target)
    try:
        tools.restore(archive, target)
    except BackupError:
        raise BackupError('Восстановление не завершено. Новая БД сохранена для проверки, '
                          'повторите операцию с другим новым именем.') from None


def main():
    parser = argparse.ArgumentParser(description='Резервная копия и восстановление PostgreSQL 16.')
    parser.add_argument('--container', help='Контейнер PostgreSQL, альтернатива Docker Compose.')
    parser.add_argument('--compose-file', default='compose.yaml')
    parser.add_argument('--env-file', default='.env')
    parser.add_argument('action', choices=('backup', 'verify', 'restore'))
    parser.add_argument('directory', type=Path, help='Новый каталог копии или каталог существующей копии.')
    parser.add_argument('--target-db', help='Только новая БД birthday_restore_имя.')
    args = parser.parse_args()
    tools = DatabaseTools(container=args.container, compose_file=args.compose_file, env_file=args.env_file)
    try:
        if args.action == 'backup':
            backup(tools, args.directory)
        elif args.action == 'verify':
            verify(tools, args.directory)
        else:
            restore(tools, args.directory, args.target_db)
    except BackupError as error:
        print(str(error), file=sys.stderr)
        return 1
    except OSError:
        # Do not expose source paths, database errors or credentials in terminal logs.
        print('Операция не выполнена. Проверьте доступ, параметры и целостность копии. '
              'Каталог копии и целевая БД должны быть новыми для создания.', file=sys.stderr)
        return 1
    print('Операция завершена.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
