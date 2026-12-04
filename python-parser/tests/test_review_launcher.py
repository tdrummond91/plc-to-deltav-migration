"""Portable launcher checks using temporary, invented review folders."""
from __future__ import annotations

from contextlib import ExitStack, redirect_stderr, redirect_stdout
from copy import deepcopy
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from plc_workbench import review_launcher
from plc_workbench.project_store import ProjectError
from plc_workbench.review_package import ReviewPackageError


BASE = {'revision': 7, 'active_run': 'invented-run', 'snapshot_id': 'invented-snapshot',
        'run_fingerprint': 'a' * 64, 'project_sha256': 'b' * 64}


class ReviewLauncherTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(prefix='review launcher ')
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name) / 'Review folder with spaces'
        self.projects = self.root / 'confidential' / 'projects'
        self.projects.mkdir(parents=True)
        self.project = self.projects / 'engineering.sqlite'
        self.project.write_bytes(b'Invented project placeholder; read_project_info is mocked.')
        self.manifest = {'base': deepcopy(BASE)}
        self.info = {key: value for key, value in BASE.items() if key != 'project_sha256'}
        self.stdout, self.stderr = io.StringIO(), io.StringIO()
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(redirect_stdout(self.stdout))
        self.stack.enter_context(redirect_stderr(self.stderr))
        self.validate = self.stack.enter_context(patch.object(review_launcher, 'validate_review_folder', return_value=self.manifest))
        self.read = self.stack.enter_context(patch.object(review_launcher, 'read_project_info', return_value=self.info))
        self.start = self.stack.enter_context(patch.object(review_launcher.workspace, 'main', return_value=0))
        self.return_zip = self.root / 'returns' / 'Review return.zip'
        self.create_return = self.stack.enter_context(patch.object(review_launcher, 'create_return_zip', return_value=self.return_zip))
        self.open_folder = self.stack.enter_context(patch.object(review_launcher.os, 'startfile', create=True))

    def invoke(self, *options: str) -> int:
        return review_launcher.main(['--package-root', str(self.root), *options])

    def test_start_validates_before_opening_existing_project_with_port_and_no_browser(self) -> None:
        previous = Path.cwd()
        events: list[str] = []

        def validate(root: Path) -> dict:
            self.assertEqual(root, self.root.resolve())
            self.assertEqual(Path.cwd(), root)
            events.append('validate')
            return self.manifest

        def read(path: Path) -> dict:
            self.assertEqual(path, self.project.resolve())
            events.append('read')
            return self.info

        def start(argv: list[str]) -> int:
            self.assertEqual(Path.cwd(), self.root.resolve())
            self.assertEqual(argv, ['--project', str(self.project.resolve()),
                                    '--runs', str(self.root.resolve() / 'confidential' / 'runs'),
                                    '--port', '8899', '--no-browser'])
            self.assertNotIn('--import-run', argv)
            events.append('start')
            return 0

        self.validate.side_effect, self.read.side_effect, self.start.side_effect = validate, read, start
        with patch.object(review_launcher.workspace, '_startup_project', wraps=review_launcher.workspace._startup_project) as selection:
            self.assertEqual(self.invoke('--port', '8899', '--no-browser'), 0)
        selection.assert_called_once_with(None, automatic_import=True)
        self.assertEqual(events, ['validate', 'read', 'start'])
        self.assertEqual(Path.cwd(), previous)
        self.assertIn('Keep this window open', self.stdout.getvalue())
        self.assertIn('Stop workspace', self.stdout.getvalue())
        self.create_return.assert_not_called()
        self.open_folder.assert_not_called()

    def test_default_port_forwards_existing_workspace_exit_code(self) -> None:
        self.start.return_value = 1
        self.assertEqual(self.invoke(), 1)
        self.assertEqual(self.start.call_args.args[0][-2:], ['--port', '8745'])
        self.assertNotIn('--no-browser', self.start.call_args.args[0])

    def test_frozen_executable_resolves_package_root_from_application_parent(self) -> None:
        executable = self.root / 'application' / 'PLCWorkbench.exe'
        with patch.object(review_launcher.sys, 'frozen', True, create=True), \
                patch.object(review_launcher.sys, 'executable', str(executable)):
            self.assertEqual(review_launcher.main(['--no-browser']), 0)
        self.validate.assert_called_once_with(self.root.resolve())

    def test_explicit_root_overrides_frozen_executable_location(self) -> None:
        with patch.object(review_launcher.sys, 'frozen', True, create=True), \
                patch.object(review_launcher.sys, 'executable', str(self.root / 'wrong' / 'folder' / 'app.exe')):
            self.assertEqual(self.invoke(), 0)
        self.validate.assert_called_once_with(self.root.resolve())

    def test_source_start_requires_explicit_package_root(self) -> None:
        with patch.object(review_launcher.sys, 'frozen', False, create=True):
            self.assertEqual(review_launcher.main([]), 1)
        self.assertIn('--package-root', self.stderr.getvalue())
        self.validate.assert_not_called()
        self.start.assert_not_called()

    def test_missing_or_invalid_manifest_does_not_select_or_create_a_project(self) -> None:
        self.project.unlink()
        self.validate.side_effect = ReviewPackageError('The review manifest is missing or invalid.')
        with patch.object(review_launcher.workspace, '_startup_project') as selection:
            self.assertEqual(self.invoke(), 1)
        selection.assert_not_called()
        self.start.assert_not_called()
        self.read.assert_not_called()
        self.assertFalse(self.project.exists())
        self.assertIn('Extract the whole review ZIP', self.stderr.getvalue())

    def test_missing_project_independently_stops_before_workspace_can_create_blank_database(self) -> None:
        self.project.unlink()
        self.assertEqual(self.invoke(), 1)
        self.assertFalse(self.project.exists())
        self.read.assert_not_called()
        self.start.assert_not_called()
        self.assertIn('selected review project is missing', self.stderr.getvalue())

    def test_bad_saved_selection_stops_instead_of_falling_back_to_default(self) -> None:
        pointer = self.projects / 'last-project.json'
        for contents in ('{broken', json.dumps({'filename': 'missing.sqlite'})):
            with self.subTest(contents=contents):
                pointer.write_text(contents, encoding='utf-8')
                self.assertEqual(self.invoke(), 1)
        self.start.assert_not_called()
        self.read.assert_not_called()

    def test_restored_copy_is_selected_and_its_baseline_checked(self) -> None:
        restored = self.projects / 'restored-copy.sqlite'
        restored.write_bytes(b'Invented restored project.')
        (self.projects / 'last-project.json').write_text(json.dumps({'filename': restored.name}), encoding='utf-8')
        self.info['revision'] = 9
        self.assertEqual(self.invoke(), 0)
        self.read.assert_called_once_with(restored.resolve())
        self.assertEqual(self.start.call_args.args[0][1], str(restored.resolve()))

    def test_different_source_or_older_revision_stops_before_workspace_start(self) -> None:
        for key, value in (('active_run', 'other-run'), ('snapshot_id', 'other-snapshot'),
                           ('run_fingerprint', 'c' * 64), ('revision', 6)):
            with self.subTest(key=key):
                self.read.return_value = {**self.info, key: value}
                self.assertEqual(self.invoke(), 1)
        self.start.assert_not_called()
        self.assertIn('does not belong', self.stderr.getvalue())

    def test_invalid_database_stops_before_workspace_start(self) -> None:
        self.read.side_effect = ProjectError('The selected project could not be read.')
        self.assertEqual(self.invoke(), 1)
        self.start.assert_not_called()
        self.assertIn('could not be read', self.stderr.getvalue())

    def test_selected_project_outside_package_is_rejected(self) -> None:
        outside = Path(self.temporary.name) / 'outside.sqlite'
        outside.write_bytes(b'Outside project.')
        with patch.object(review_launcher.workspace, '_startup_project', return_value=(outside, '')):
            self.assertEqual(self.invoke(), 1)
        self.read.assert_not_called()
        self.start.assert_not_called()

    def test_symlink_project_is_rejected(self) -> None:
        outside = Path(self.temporary.name) / 'outside.sqlite'
        outside.write_bytes(b'Outside project.')
        linked = self.projects / 'linked.sqlite'
        try:
            linked.symlink_to(outside)
        except OSError:
            self.skipTest('This Windows account cannot create symlinks.')
        with patch.object(review_launcher.workspace, '_startup_project', return_value=(linked, '')):
            self.assertEqual(self.invoke(), 1)
        self.read.assert_not_called()
        self.start.assert_not_called()

    def test_missing_folder_and_file_root_report_friendly_errors(self) -> None:
        for root in (self.root / 'missing', self.project):
            with self.subTest(root=root):
                self.assertEqual(review_launcher.main(['--package-root', str(root)]), 1)
        self.validate.assert_not_called()
        self.start.assert_not_called()
        self.assertIn('review package', self.stderr.getvalue())

    def test_return_opens_containing_folder_on_windows_without_starting_workspace(self) -> None:
        with patch.object(review_launcher.sys, 'platform', 'win32'):
            self.assertEqual(self.invoke('--return'), 0)
        self.create_return.assert_called_once_with(self.root.resolve())
        self.open_folder.assert_called_once_with(str(self.return_zip.parent))
        self.start.assert_not_called()
        self.assertIn(str(self.return_zip), self.stdout.getvalue())

    def test_return_no_open_folder_option_and_other_platform_do_not_launch_folder(self) -> None:
        with patch.object(review_launcher.sys, 'platform', 'win32'):
            self.assertEqual(self.invoke('--return', '--no-open-folder'), 0)
        with patch.object(review_launcher.sys, 'platform', 'linux'):
            self.assertEqual(self.invoke('--return'), 0)
        self.open_folder.assert_not_called()
        self.start.assert_not_called()

    def test_return_archive_survives_folder_open_error(self) -> None:
        self.open_folder.side_effect = OSError('Explorer could not open the folder.')
        with patch.object(review_launcher.sys, 'platform', 'win32'):
            self.assertEqual(self.invoke('--return'), 0)
        self.assertIn('return ZIP is saved', self.stdout.getvalue())

    def test_return_failure_does_not_open_folder(self) -> None:
        self.create_return.side_effect = ReviewPackageError('Stop the workspace before creating a return.')
        self.assertEqual(self.invoke('--return'), 1)
        self.open_folder.assert_not_called()
        self.start.assert_not_called()
        self.assertIn('Stop the workspace', self.stderr.getvalue())
        self.assertNotIn('Extract the whole review ZIP', self.stderr.getvalue())

    def test_invalid_ports_fail_before_package_validation(self) -> None:
        for port in ('-1', '65536', 'not-a-port'):
            with self.subTest(port=port), self.assertRaises(SystemExit) as raised:
                self.invoke('--port', port)
            self.assertEqual(raised.exception.code, 2)
        self.validate.assert_not_called()
        self.start.assert_not_called()


if __name__ == '__main__':
    unittest.main()
