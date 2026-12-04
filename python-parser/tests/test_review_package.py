"""Portable handoffs retain complete saved decisions, using invented source only."""
from pathlib import Path
from contextlib import closing
from tempfile import TemporaryDirectory
import json
import sqlite3
import unittest
import zipfile

from plc_workbench.project_store import ProjectStore
from plc_workbench.review_package import (ReviewPackageError, create_review_zip,
    create_return_zip, read_project_info, validate_review_folder)
from test_project_store import invented_run


class ReviewPackageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.project = self.root / 'author' / 'engineering.sqlite'
        self.run = invented_run(self.root / 'runs')
        with ProjectStore(self.project) as store:
            store.import_run(self.run)
        self.runtime = self.root / 'runtime'
        (self.runtime / '_internal').mkdir(parents=True)
        (self.runtime / 'PLCWorkbench.exe').write_bytes(b'invented executable')
        (self.runtime / '_internal' / 'asset.txt').write_text('invented asset')

    def unpack(self):
        output = create_review_zip(self.project, self.runtime, self.root / 'out.zip')
        unpacked = self.root / 'folder with spaces'
        with zipfile.ZipFile(output) as archive:
            archive.extractall(unpacked)
        return next(unpacked.iterdir())

    def test_zip_has_click_launchers_complete_project_and_no_checkout(self):
        source_before = self.project.read_bytes()
        folder = self.unpack()
        manifest = validate_review_folder(folder)
        with ProjectStore(folder / manifest['project']) as store:
            self.assertEqual(store.artifact('snapshot.L5X'), (self.run / 'snapshot.L5X').read_bytes())
            self.assertEqual(store.state()['revision'], manifest['base']['revision'])
        self.assertEqual(self.project.read_bytes(), source_before)
        self.assertTrue((folder / 'application' / 'PLCWorkbench.exe').is_file())
        for name in ('Start Review.cmd', 'Create Return.cmd'):
            cmd = (folder / name).read_text()
            self.assertIn('application\\PLCWorkbench.exe', cmd)
            self.assertNotIn('powershell', cmd.lower())
            self.assertNotIn('bash', cmd.lower())
            self.assertNotIn('git ', cmd.lower())
        self.assertIn('--return', (folder / 'Create Return.cmd').read_text())
        self.assertNotIn(str(self.root), json.dumps(manifest))
        self.assertFalse((folder / '.git').exists())

    def test_return_contains_saved_changes_history_and_baseline_without_runtime(self):
        folder = self.unpack()
        manifest = validate_review_folder(folder)
        with ProjectStore(folder / manifest['project']) as store:
            store.mutate({'op': 'category', 'name': 'Invented reviewer category'},
                        expected_revision=store.state()['revision'], author='Invented reviewer')
        output = create_return_zip(folder)
        with zipfile.ZipFile(output) as archive:
            names = archive.namelist()
            self.assertFalse(any('application/' in name for name in names))
            returned = json.loads(archive.read(next(n for n in names if n.endswith('review-return.json'))))
            self.assertEqual(returned['base'], manifest['base'])
            self.assertEqual(returned['package_id'], manifest['package_id'])
            self.assertGreater(returned['returned']['revision'], manifest['base']['revision'])
            archive.extractall(self.root / 'received')
        received = next((self.root / 'received').rglob('engineering.sqlite'))
        with ProjectStore(received) as store:
            self.assertIn('Invented reviewer category', [c['name'] for c in store.state()['categories']])
            self.assertEqual(store.state()['history'][0]['author'], 'Invented reviewer')

    def test_translation_cache_included_as_consistent_sqlite_snapshot(self):
        cache = self.project.with_suffix('.translations.sqlite')
        with closing(sqlite3.connect(cache)) as connection:
            connection.execute('CREATE TABLE test_cache(word TEXT)')
            connection.execute("INSERT INTO test_cache VALUES ('Invented English')")
            connection.commit()
        folder = self.unpack()
        with closing(sqlite3.connect(folder / 'confidential/projects/engineering.translations.sqlite')) as copied:
            self.assertEqual(copied.execute('SELECT word FROM test_cache').fetchone()[0], 'Invented English')
        with zipfile.ZipFile(create_return_zip(folder)) as returned:
            self.assertTrue(any(n.endswith('engineering.translations.sqlite') for n in returned.namelist()))

    def test_return_honors_restored_project_and_never_replaces_old_zip(self):
        folder = self.unpack()
        project_folder = folder / 'confidential/projects'
        with ProjectStore(project_folder / 'engineering.sqlite') as store:
            store.backup(project_folder / 'restored-test.sqlite')
        with ProjectStore(project_folder / 'restored-test.sqlite') as restored:
            restored.mutate({'op': 'category', 'name': 'Restored edit'},
                           expected_revision=restored.state()['revision'], author='Reviewer')
        (project_folder / 'last-project.json').write_text(json.dumps({'filename': 'restored-test.sqlite'}))
        first = create_return_zip(folder)
        second = create_return_zip(folder)
        self.assertNotEqual(first, second)
        self.assertTrue(first.is_file())
        with zipfile.ZipFile(second) as archive:
            result = json.loads(archive.read(next(n for n in archive.namelist() if n.endswith('review-return.json'))))
            self.assertEqual(result['returned']['revision'], 2)

    def test_bad_or_missing_input_does_not_create_empty_project_or_replace_output(self):
        missing = self.root / 'missing.sqlite'
        with self.assertRaises(ReviewPackageError):
            create_review_zip(missing, self.runtime, self.root / 'missing.zip')
        self.assertFalse(missing.exists())
        output = self.root / 'reserved.zip'
        output.write_bytes(b'keep')
        with self.assertRaises(ReviewPackageError):
            create_review_zip(self.project, self.runtime, output)
        self.assertEqual(output.read_bytes(), b'keep')
        with self.assertRaises(ReviewPackageError):
            validate_review_folder(self.root / 'absent')
        self.assertFalse((self.root / 'absent').exists())

    def test_empty_project_rejected_and_wrong_source_return_rejected(self):
        empty = self.root / 'empty.sqlite'
        with ProjectStore(empty):
            pass
        with self.assertRaises(ReviewPackageError):
            create_review_zip(empty, self.runtime, self.root / 'empty.zip')
        folder = self.unpack()
        target = folder / 'confidential/projects/engineering.sqlite'
        with ProjectStore(target) as store:
            store.import_run(invented_run(self.root / 'other-run', text='XIO(Input)OTE(Output);'))
        with self.assertRaises(ReviewPackageError):
            create_return_zip(folder)

    def test_uncommitted_database_changes_are_not_exported(self):
        with closing(sqlite3.connect(self.project)) as writer:
            writer.execute('PRAGMA journal_mode=WAL')
            writer.execute('UPDATE project SET revision=999 WHERE singleton=1')
            folder = self.unpack()
            self.assertEqual(read_project_info(folder / 'confidential/projects/engineering.sqlite')['revision'], 1)
            writer.rollback()

    def test_manifest_cannot_redirect_project_or_select_missing_restore(self):
        folder = self.unpack()
        path = folder / 'review-package.json'
        manifest = json.loads(path.read_text())
        manifest['project'] = '../../author/engineering.sqlite'
        path.write_text(json.dumps(manifest))
        with self.assertRaises(ReviewPackageError):
            validate_review_folder(folder)
        manifest['project'] = 'confidential/projects/engineering.sqlite'
        path.write_text(json.dumps(manifest))
        (folder / 'confidential/projects/last-project.json').write_text('{"filename":"missing.sqlite"}')
        with self.assertRaises(ReviewPackageError):
            create_return_zip(folder)

    def test_malformed_project_revision_fails_with_actionable_error(self):
        folder = self.unpack()
        project = folder / 'confidential/projects/engineering.sqlite'
        for invalid in ('bad', 0, -1):
            with self.subTest(revision=invalid):
                with closing(sqlite3.connect(project)) as connection:
                    connection.execute('UPDATE project SET revision=?', (invalid,))
                    connection.commit()
                with self.assertRaisesRegex(ReviewPackageError, 'revision is invalid'):
                    validate_review_folder(folder)
