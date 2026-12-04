"""Private, sequential review handoffs with consistent database snapshots.

The ZIP carries a frozen application and one explicit project, never a checkout.
Returns are new snapshots for inspection, not automatic merges or replacements.
"""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import tempfile
from typing import Any
from uuid import uuid4
import zipfile

from .project_store import ProjectError, ProjectStore, _APPLICATION_ID, _SCHEMA_VERSION
from .storage import _workspace_path

PROJECT = 'confidential/projects/engineering.sqlite'
MANIFEST = 'review-package.json'
_IDENTITY = ('active_run', 'snapshot_id', 'run_fingerprint')


class ReviewPackageError(ValueError):
    """Actionable local handoff error without raw source or database details."""


def _existing_file(path: Path) -> Path:
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise ReviewPackageError('A required review file is missing. Extract the whole ZIP to a writable folder first.')
    return path.resolve()


def _under(root: Path, relative: str) -> Path:
    path = root / relative
    if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
        raise ReviewPackageError('Review files must stay inside the extracted review folder.')
    return path


def read_project_info(path: Path) -> dict[str, Any]:
    """Read a saved project's identity without creating or migrating it."""
    source = _existing_file(path)
    try:
        with closing(sqlite3.connect(source.as_uri() + '?mode=ro', uri=True)) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute('BEGIN')
            if (connection.execute('PRAGMA application_id').fetchone()[0] != _APPLICATION_ID
                    or connection.execute('PRAGMA user_version').fetchone()[0] != _SCHEMA_VERSION):
                raise ReviewPackageError('This project needs a compatible workbench version before it can be shared.')
            row = connection.execute('SELECT revision,active_run FROM project WHERE singleton=1').fetchone()
            if row is None or not row['active_run']:
                raise ReviewPackageError('Analyze and load a source project before creating a review ZIP.')
            run = connection.execute('SELECT snapshot_id,fingerprint FROM runs WHERE id=?',
                                     (row['active_run'],)).fetchone()
            if run is None:
                raise ReviewPackageError('The selected analysis is missing from this project.')
            info = {'revision': row['revision'], 'active_run': row['active_run'],
                    'snapshot_id': run['snapshot_id'], 'run_fingerprint': run['fingerprint']}
            if (type(info['revision']) is not int or info['revision'] < 1
                    or any(not isinstance(info[key], str) or not info[key] or len(info[key]) > 256
                           for key in _IDENTITY)):
                raise ReviewPackageError('The project identity or revision is invalid. Keep this file and use a verified backup.')
            return info
    except sqlite3.Error as exc:
        raise ReviewPackageError('The saved project could not be read. Keep the original project and try its backup.') from exc


def _snapshot(source: Path, target: Path) -> None:
    """SQLite online backup includes committed WAL data and excludes unsaved edits."""
    source = _existing_file(source)
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        with closing(sqlite3.connect(source.as_uri() + '?mode=ro', uri=True)) as original, \
             closing(sqlite3.connect(target)) as copied:
            original.backup(copied)
            if copied.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise ReviewPackageError('The review snapshot did not pass its database integrity check.')
    except sqlite3.Error as exc:
        raise ReviewPackageError('Could not snapshot the saved project. Save and stop the workspace, then retry.') from exc


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def _stamp() -> str:
    return datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')


def _launcher(*, returning: bool) -> bytes:
    action = ' --return' if returning else ''
    title = 'Create review return' if returning else 'PLC Workbench review'
    # No shell installation, elevated execution, policy changes or network steps.
    lines = ['@echo off', 'setlocal', f'title {title}', 'cd /d "%~dp0"',
        'if not exist "application\\PLCWorkbench.exe" (',
        '  echo Extract the whole review ZIP first, then open this file from the extracted folder.',
        '  pause', '  exit /b 1', ')',
        f'"%~dp0application\\PLCWorkbench.exe" --package-root "%~dp0."{action}',
        'if errorlevel 1 (', '  pause', '  exit /b 1', ')',
        *(['echo Return package ready. You can close this window.', 'pause'] if returning else []),
        'endlocal', '']
    return '\r\n'.join(lines).encode('ascii')


_GUIDE = '''PLC WORKBENCH REVIEW

1. Right-click the ZIP and choose Extract All. Use a writable local folder.
2. Open the extracted folder and double-click Start Review.cmd.
   The browser opens your saved analysis. Keep the command window open.
3. Set your reviewer name in Project tools. Save each correction in the editor.
   Source evidence stays unchanged; classifications, names and groups retain history.
4. When finished, save your changes and click Stop workspace in the header.
5. Double-click Create Return.cmd. Send the new ZIP from the Returns folder
   back to the person coordinating the review. The folder opens automatically.

One editor at a time: pass the latest returned project to the next reviewer.
Do not run inside the ZIP or replace this folder with another extracted copy.
The browser's X closes that browser window; Stop workspace closes the application.
No Git, Bash, Python installation or internet access is needed for review.
Existing English translations are included when available. New translations
require the optional local model on the coordinator's machine.
Browser-only guide checkmarks and unsaved forms are not saved project decisions.

This package and its returns contain private source and engineering information.
Keep them in the project's approved internal handoff location, outside Git.
'''


def _destination(path: Path) -> Path:
    target = _workspace_path(Path(path))
    if target.suffix.lower() != '.zip' or target.exists() or target.is_symlink():
        raise ReviewPackageError('Choose a new ZIP filename. Existing packages are never replaced.')
    target.parent.mkdir(parents=True, exist_ok=True)
    return target


def _write_zip(target: Path, folder_name: str, files: dict[str, Path | bytes]) -> Path:
    # Exclusive creation also protects against a second export racing this one.
    owned = False
    try:
        with target.open('xb') as stream:
            owned = True
            with zipfile.ZipFile(stream, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
                for name, value in files.items():
                    destination = f'{folder_name}/{name}'
                    if isinstance(value, Path):
                        archive.write(value, destination)
                    else:
                        archive.writestr(destination, value)
        return target
    except (OSError, ValueError, zipfile.BadZipFile) as exc:
        if owned:
            target.unlink(missing_ok=True)
        raise ReviewPackageError('Could not finish the ZIP. Check free space and choose a new writable folder.') from exc


def _json_bytes(value: dict) -> bytes:
    return json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False).encode('utf-8')


def _project_files(project: Path, staging: Path) -> tuple[dict[str, Path | bytes], dict]:
    read_project_info(project)  # Fail before creating any empty database.
    copied = staging / 'engineering.sqlite'
    _snapshot(project, copied)
    # Validate a snapshot, never migrate/change the owner's active database.
    try:
        with ProjectStore(copied):
            pass
    except ProjectError as exc:
        raise ReviewPackageError('The project snapshot is invalid. Open the original in the workbench first.') from exc
    info = read_project_info(copied)
    info['project_sha256'] = _sha256(copied)
    files: dict[str, Path | bytes] = {PROJECT: copied}
    cache = project.with_suffix('.translations.sqlite')
    if cache.exists() or cache.is_symlink():
        cache_copy = staging / 'engineering.translations.sqlite'
        _snapshot(cache, cache_copy)
        files['confidential/projects/engineering.translations.sqlite'] = cache_copy
    return files, info


def create_review_zip(project: Path, runtime: Path, destination: Path) -> Path:
    """Bundle one saved project with the explicitly supplied Windows runtime."""
    project = _existing_file(_workspace_path(project))
    runtime = Path(runtime)
    if runtime.is_symlink() or not runtime.is_dir():
        raise ReviewPackageError('Build the Windows application runtime before creating the review ZIP.')
    runtime = runtime.resolve()
    _existing_file(runtime / 'PLCWorkbench.exe')
    if not (runtime / '_internal').is_dir():
        raise ReviewPackageError('The complete application runtime folder is required.')
    files: dict[str, Path | bytes] = {}
    for path in runtime.rglob('*'):
        if path.is_symlink() or not path.resolve().is_relative_to(runtime):
            raise ReviewPackageError('The application runtime must contain ordinary local files, not links.')
        if path.is_file():
            files['application/' + path.relative_to(runtime).as_posix()] = path
    target = _destination(destination)
    with tempfile.TemporaryDirectory(prefix='.review-snapshot-', dir=target.parent) as temporary:
        data, info = _project_files(project, Path(temporary))
        manifest = {'schema_version': 1, 'kind': 'plc_review_package', 'package_id': str(uuid4()),
                    'created_utc': datetime.now(timezone.utc).isoformat(), 'project': PROJECT, 'base': info}
        files.update(data)
        files.update({MANIFEST: _json_bytes(manifest), 'Start Review.cmd': _launcher(returning=False),
                      'Create Return.cmd': _launcher(returning=True), 'READ ME.txt': _GUIDE.encode('utf-8')})
        return _write_zip(target, 'PLC Review', files)


def _same_source(info: dict, baseline: dict) -> bool:
    return (all(info[key] == baseline[key] for key in _IDENTITY)
            and info['revision'] >= baseline['revision'])


def validate_review_folder(root: Path) -> dict:
    root = Path(root).resolve()
    path = _existing_file(_under(root, MANIFEST))
    if path.stat().st_size > 16 * 1024:
        raise ReviewPackageError('The review package manifest is invalid.')
    try:
        manifest = json.loads(path.read_text(encoding='utf-8'))
        base = manifest['base']
        if (manifest['schema_version'] != 1 or manifest['kind'] != 'plc_review_package'
                or manifest['project'] != PROJECT
                or not re.fullmatch(r'[0-9a-f-]{36}', manifest['package_id'])
                or type(base['revision']) is not int or base['revision'] < 1
                or any(not isinstance(base[key], str) or not base[key] or len(base[key]) > 256 for key in _IDENTITY)
                or not re.fullmatch(r'[0-9a-f]{64}', base['project_sha256'])):
            raise ValueError('Invalid manifest')
    except (OSError, ValueError, KeyError, TypeError, RecursionError) as exc:
        raise ReviewPackageError('The review package manifest is invalid. Use a complete fresh extraction.') from exc
    if not _same_source(read_project_info(_under(root, PROJECT)), base):
        raise ReviewPackageError('This project does not match the outgoing review. Keep both copies for the coordinator.')
    return manifest


def create_return_zip(root: Path) -> Path:
    """Snapshot the selected review into a new return ZIP; never adopt it automatically."""
    root = Path(root).resolve()
    manifest = validate_review_folder(root)
    project = _under(root, PROJECT)
    pointer = _under(root, 'confidential/projects/last-project.json')
    if pointer.exists() or pointer.is_symlink():
        try:
            if pointer.is_symlink() or pointer.stat().st_size > 1024:
                raise ValueError('Invalid selection')
            name = json.loads(pointer.read_text(encoding='utf-8'))['filename']
            if not isinstance(name, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*\.sqlite', name):
                raise ValueError('Invalid selection')
            project = _under(root, 'confidential/projects/' + name)
        except (OSError, ValueError, KeyError, TypeError, RecursionError) as exc:
            raise ReviewPackageError('The selected project is missing or invalid. Open the review and check its backup before returning it.') from exc
    target = _destination(_under(root, f'Returns/review-return-{_stamp()}-{uuid4().hex[:8]}.zip'))
    with tempfile.TemporaryDirectory(prefix='.return-snapshot-', dir=target.parent) as temporary:
        files, info = _project_files(project, Path(temporary))
        if not _same_source(info, manifest['base']):
            raise ReviewPackageError('The selected project belongs to a different analysis or an older revision. Keep both copies for the coordinator.')
        returned = {'schema_version': 1, 'kind': 'plc_review_return', 'package_id': manifest['package_id'],
                    'created_utc': datetime.now(timezone.utc).isoformat(), 'base': manifest['base'], 'returned': info}
        files['review-return.json'] = _json_bytes(returned)
        files['READ ME.txt'] = (
            'SAVED REVIEW RETURN\n\nThis ZIP contains the saved project, source evidence and review history.\n'
            'Unsaved forms are not included. The manifest identifies the outgoing baseline.\n'
            'Keep the original and returned projects. Inspect the returned copy before adopting it.\n'
            'Do not overwrite a project that was edited independently after this review was sent.\n'
            'No automatic merge or parser-wide rule change has been performed.\n'
        ).encode('utf-8')
        return _write_zip(target, 'PLC Review Return', files)
