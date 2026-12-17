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


LOCALE_SQL = """SELECT json_build_object(
    'encoding', pg_encoding_to_char(encoding), 'provider', datlocprovider,
    'collation', datcollate, 'ctype', datctype, 'icu_locale', daticulocale,
    'icu_rules', daticurules, 'collation_version', datcollversion,
    'actual_version', pg_database_collation_actual_version(oid))
    FROM pg_database WHERE datname=current_database()"""
LOCALE_KEYS = {'encoding', 'provider', 'collation', 'ctype', 'icu_locale', 'icu_rules',
               'collation_version', 'actual_version'}


def validate_locale(metadata):
    if (not isinstance(metadata, dict) or set(metadata) != LOCALE_KEYS
            or metadata['provider'] not in ('c', 'i')
            or any(not isinstance(metadata[k], str) or not metadata[k] for k in ('encoding', 'collation', 'ctype'))
            or any(value is not None and (not isinstance(value, str) or '\0' in value)
                   for value in metadata.values())
            or (metadata['provider'] == 'i' and not metadata['icu_locale'])
            or metadata['collation_version'] != metadata['actual_version']):
        raise BackupError('Локаль БД неполная или версия collation не совпадает. Восстановление остановлено.')
    return metadata


class DatabaseTools:
    def __init__(self, *, container=None, compose_file='compose.yaml', env_file='.env', project=None):
        self.prefix = (['docker', 'exec', '-i', container] if container else
                       ['docker', 'compose', *(['--project-name', project] if project else []), '--file', compose_file, '--env-file', env_file, 'exec', '-T', 'db'])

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

    def locale(self, target=None):
        credentials = ('db="$POSTGRES_DB"; user="${BIRTHDAI_BACKUP_USER:-$POSTGRES_USER}"; '
                       'export PGPASSWORD="${BIRTHDAI_BACKUP_PASSWORD:-$POSTGRES_PASSWORD}"; ')
        if target is not None:
            credentials = 'db="$2"; user="$POSTGRES_USER"; '
        try:
            raw = self.run(credentials + 'exec psql -X -At -v ON_ERROR_STOP=1 '
                           '--username="$user" --dbname="$db" --command="$1"',
                           LOCALE_SQL, target or '')
            return validate_locale(json.loads(raw))
        except (ValueError, TypeError):
            raise BackupError('Не удалось определить локаль PostgreSQL.') from None

    def dump(self, destination):
        self.run('export PGPASSWORD="${BIRTHDAI_BACKUP_PASSWORD:-$POSTGRES_PASSWORD}"; '
                 'exec pg_dump --format=custom --no-owner --no-acl '
                 '--username="${BIRTHDAI_BACKUP_USER:-$POSTGRES_USER}" --dbname="$POSTGRES_DB"', stdout=destination)

    def validate(self, archive):
        with archive.open('rb') as stream:
            self.run('exec pg_restore --list', stdin=stream)

    def create_target(self, name, metadata):
        locale = validate_locale(metadata)
        options = [f"--encoding={locale['encoding']}",
                   "--locale-provider=" + ('icu' if locale['provider'] == 'i' else 'libc'),
                   f"--lc-collate={locale['collation']}", f"--lc-ctype={locale['ctype']}"]
        if locale['provider'] == 'i':
            options.append(f"--icu-locale={locale['icu_locale']}")
            if locale['icu_rules']:
                options.append(f"--icu-rules={locale['icu_rules']}")
        self.run('name="$1"; shift; test "$name" != "$POSTGRES_DB" && '
                 'exec createdb --username="$POSTGRES_USER" --maintenance-db=template1 '
                 '--template=template0 "$@" -- "$name"', name, *options)
        if self.locale(name) != locale:
            raise BackupError('Локаль или версия collation назначения отличается. Новая пустая БД сохранена.')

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
    locale = tools.locale()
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
    if tools.locale() != locale:
        raise BackupError('Локаль источника изменилась во время резервирования.')
    manifest = {
        'format_version': 2, 'postgres_major': 16, 'locale': locale,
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
        valid = (manifest['format_version'] in (1, 2) and manifest['postgres_major'] == 16
                 and archive.stat().st_size == manifest['bytes'] and checksum(archive) == manifest['sha256'])
    except (OSError, ValueError, KeyError, TypeError):
        raise BackupError('Копия или манифест недоступны либо повреждены.') from None
    if not valid:
        raise BackupError('Проверка размера или SHA-256 копии не пройдена.')
    if manifest['format_version'] == 2:
        validate_locale(manifest.get('locale'))
    tools.validate(archive)
    return archive


def restore(tools, directory, target, *, legacy_locale=None):
    if not isinstance(target, str) or not re.fullmatch(r'birthday_restore_[a-z0-9_]{1,40}', target):
        raise BackupError('Имя новой БД должно иметь вид birthday_restore_имя, латиница/цифры/подчёркивание.')
    archive = verify(tools, directory)
    # createdb refuses an existing database. Restore never uses --clean or drops data.
    manifest = json.loads((Path(directory) / 'manifest.json').read_text(encoding='utf-8'))
    locale = manifest.get('locale') if manifest['format_version'] == 2 else legacy_locale
    if locale is None:
        raise BackupError('У старой копии нет локали. Укажите проверенные метаданные источника через --legacy-locale.')
    tools.create_target(target, validate_locale(locale))
    try:
        tools.restore(archive, target)
    except BackupError:
        raise BackupError('Восстановление не завершено. Новая БД сохранена для проверки, '
                          'повторите операцию с другим новым именем.') from None


def main():
    parser = argparse.ArgumentParser(description='Резервная копия и восстановление PostgreSQL 16.')
    parser.add_argument('--container', help='Контейнер PostgreSQL, альтернатива Docker Compose.')
    parser.add_argument('--compose-file', default='compose.yaml')
    parser.add_argument('--project', help='Имя Compose-проекта.')
    parser.add_argument('--legacy-locale', type=Path, help='JSON метаданных исходной БД для копии v1.')
    parser.add_argument('--env-file', default='.env')
    parser.add_argument('action', choices=('backup', 'verify', 'restore'))
    parser.add_argument('directory', type=Path, help='Новый каталог копии или каталог существующей копии.')
    parser.add_argument('--target-db', help='Только новая БД birthday_restore_имя.')
    args = parser.parse_args()
    tools = DatabaseTools(container=args.container, compose_file=args.compose_file, env_file=args.env_file, project=args.project)
    try:
        if args.action == 'backup':
            backup(tools, args.directory)
        elif args.action == 'verify':
            verify(tools, args.directory)
        else:
            legacy = json.loads(args.legacy_locale.read_text()) if args.legacy_locale else None
            restore(tools, args.directory, args.target_db, legacy_locale=legacy)
    except BackupError as error:
        print(str(error), file=sys.stderr)
        return 1
    except (OSError, ValueError):
        # Do not expose source paths, database errors or credentials in terminal logs.
        print('Операция не выполнена. Проверьте доступ, параметры и целостность копии. '
              'Каталог копии и целевая БД должны быть новыми для создания.', file=sys.stderr)
        return 1
    print('Операция завершена.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
