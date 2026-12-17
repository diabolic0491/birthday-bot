import os

import pytest

from scripts.backup import BackupError, DatabaseTools, backup, restore, verify


UNICODE = dict(encoding='UTF8', provider='c', collation='C.UTF-8', ctype='C.UTF-8',
               icu_locale=None, icu_rules=None, collation_version=None, actual_version=None)


class FakeDatabase:
    def __init__(self):
        self.created = []
        self.restored = []

    def dump(self, stream):
        stream.write(b'PGDMP-synthetic-only')

    def validate(self, archive):
        assert archive.read_bytes().startswith(b'PGDMP')

    def locale(self):
        return UNICODE

    def create_target(self, name, metadata):
        assert metadata == UNICODE
        if name in self.created:
            raise BackupError('already exists')
        self.created.append(name)

    def restore(self, archive, name):
        self.restored.append(name)


def test_archive_manifest_permissions_and_safe_restore(tmp_path):
    tools = FakeDatabase()
    folder = tmp_path / 'copy'
    archive = backup(tools, folder)
    assert archive == verify(tools, folder)
    if os.name == 'posix':
        assert archive.stat().st_mode & 0o077 == 0
        assert (folder / 'manifest.json').stat().st_mode & 0o077 == 0
    restore(tools, folder, 'birthday_restore_test')
    assert tools.restored == ['birthday_restore_test']
    with pytest.raises(BackupError):
        restore(tools, folder, 'birthday_restore_test')
    assert len(tools.restored) == 1
    with pytest.raises(FileExistsError):
        backup(tools, folder)


def test_tampering_and_incomplete_dump_never_create_target(tmp_path):
    tools = FakeDatabase()
    folder = tmp_path / 'copy'
    archive = backup(tools, folder)
    archive.write_bytes(b'PGDMP-modified')
    with pytest.raises(BackupError):
        restore(tools, folder, 'birthday_restore_test')
    assert tools.created == []
    (folder / 'manifest.json').unlink()
    with pytest.raises(BackupError):
        verify(tools, folder)


@pytest.mark.parametrize('name', ['birthday', 'postgres', 'birthday_restore_', 'birthday_restore_x;drop',
                                  'birthday_restore_' + 'a' * 41, None])
def test_restore_target_validation(tmp_path, name):
    tools = FakeDatabase()
    with pytest.raises(BackupError):
        restore(tools, tmp_path, name)
    assert tools.created == []


def test_dump_failure_keeps_incomplete_copy_private(tmp_path):
    class Failing(FakeDatabase):
        def dump(self, stream):
            stream.write(b'partial')
            raise BackupError('failed')
    folder = tmp_path / 'failed'
    with pytest.raises(BackupError):
        backup(Failing(), folder)
    assert not (folder / 'manifest.json').exists()
    if os.name == 'posix':
        assert (folder / 'database.partial').stat().st_mode & 0o077 == 0


def test_subprocess_arguments_and_diagnostics_do_not_expose_secrets(monkeypatch):
    import subprocess
    calls = []

    def run(args, **kwargs):
        calls.append(args)
        return subprocess.CompletedProcess(args, 1, stdout=b'', stderr=b'synthetic_secret')
    monkeypatch.setattr(subprocess, 'run', run)
    tools = DatabaseTools(container='synthetic_postgres')
    with pytest.raises(BackupError) as error:
        tools.create_target('birthday_restore_test', UNICODE)
    assert 'synthetic_secret' not in str(error.value)
    assert calls[0][-5] == 'birthday_restore_test'
    assert any('$POSTGRES_PASSWORD' in arg for arg in calls[0])


def test_legacy_manifest_verifies_but_requires_explicit_locale(tmp_path):
    import json
    tools = FakeDatabase()
    folder = tmp_path / 'old'
    backup(tools, folder)
    path = folder / 'manifest.json'
    data = json.loads(path.read_text())
    data['format_version'] = 1
    del data['locale']
    path.write_text(json.dumps(data))
    verify(tools, folder)
    with pytest.raises(BackupError, match='локали'):
        restore(tools, folder, 'birthday_restore_legacy')
    restore(tools, folder, 'birthday_restore_legacy', legacy_locale=UNICODE)
