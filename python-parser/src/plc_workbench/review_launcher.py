"""Portable review entry point: open an existing package or collect its return."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys

from plc_workbench import workspace
from plc_workbench.project_store import ProjectError
from plc_workbench.review_package import (
    ReviewPackageError, create_return_zip, read_project_info, validate_review_folder,
)
from plc_workbench.storage import StorageError


def _package_root(explicit: Path | None) -> Path:
    if explicit is None:
        if not getattr(sys, 'frozen', False):
            raise ReviewPackageError(
                'Run Start Review.cmd from the extracted review folder, '
                'or supply --package-root when running from source.'
            )
        explicit = Path(sys.executable).parent.parent
    root = explicit.resolve(strict=True)
    if not root.is_dir():
        raise ReviewPackageError('The review package folder could not be found.')
    return root


def _selected_project(root: Path, manifest: dict) -> Path:
    # Strict selection prevents the normal editor's convenient new-project
    # fallback from creating an empty database in a damaged review package.
    selected, _ = workspace._startup_project(None, automatic_import=True)
    if not selected.is_file() or selected.is_symlink():
        raise ReviewPackageError('The selected review project is missing or is not a regular file.')
    project = selected.resolve(strict=True)
    projects = root / 'confidential' / 'projects'
    if project.parent != projects.resolve(strict=True):
        raise ReviewPackageError('The selected review project is outside the package project folder.')
    info = read_project_info(project)
    base = manifest['base']
    if (any(info[key] != base[key] for key in ('active_run', 'snapshot_id', 'run_fingerprint'))
            or info['revision'] < base['revision']):
        raise ReviewPackageError(
            'The selected project does not belong to this review package baseline. '
            'Use the matching package for this project.'
        )
    return project


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Open or return a portable engineering review package.')
    parser.add_argument('--package-root', type=Path, help='Extracted review folder containing review-package.json.')
    parser.add_argument('--port', type=int, default=8745, help='Local review port (default: 8745).')
    parser.add_argument('--no-browser', action='store_true', help='Print the local review address without opening a browser.')
    parser.add_argument('--return', dest='create_return', action='store_true', help='Save a return ZIP containing the reviewed project.')
    parser.add_argument('--no-open-folder', action='store_true', help='Print the return ZIP path without opening its folder.')
    args = parser.parse_args(argv)
    if not 0 <= args.port <= 65535:
        parser.error('port must be between 0 and 65535')
    previous = Path.cwd()
    validated = False
    try:
        root = _package_root(args.package_root)
        os.chdir(root)
        manifest = validate_review_folder(root)
        validated = True
        if args.create_return:
            returned = create_return_zip(root)
            print(f'Return ZIP saved: {returned}', flush=True)
            if sys.platform == 'win32' and not args.no_open_folder:
                try:
                    os.startfile(str(returned.parent))
                except OSError:
                    print('The return ZIP is saved, but its folder could not be opened. Use the path above.', flush=True)
            return 0
        project = _selected_project(root, manifest)
        print('Starting the local engineering review.', flush=True)
        print('Keep this window open while reviewing. Use Stop workspace in the browser or Ctrl+C to close.', flush=True)
        options = ['--project', str(project), '--runs', str(root / 'confidential' / 'runs'),
                   '--port', str(args.port)]
        if args.no_browser:
            options.append('--no-browser')
        return workspace.main(options)
    except (ReviewPackageError, ProjectError, StorageError) as exc:
        print(f'Review package: {exc}', file=sys.stderr, flush=True)
        if not validated:
            print('Extract the whole review ZIP into a new folder before starting. Keep any existing review folder and its changes.',
                  file=sys.stderr, flush=True)
        return 1
    except OSError:
        message = ('Could not create the return ZIP. Check available disk space and folder access.'
                   if args.create_return and validated else
                   'Could not open the review package. Check that the whole ZIP was extracted and the folder is accessible.')
        print(message, file=sys.stderr, flush=True)
        return 1
    finally:
        os.chdir(previous)


if __name__ == '__main__':
    raise SystemExit(main())
