"""Owner-side packaging safeguards; runtime behavior has separate integration tests."""

from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
import importlib.util
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import tomllib
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("review_package_builder", ROOT / "tools/review_package/build.py")
assert SPEC and SPEC.loader
builder = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(builder)


class ReviewPackageBuilderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "owner checkout with spaces"
        self.root.mkdir()

    def project(self, name: str = "engineering.sqlite") -> Path:
        folder = self.root / "confidential/projects"
        folder.mkdir(parents=True, exist_ok=True)
        project = folder / name
        project.write_bytes(b"selected project fixture")
        return project

    def test_runtime_is_console_onedir_with_only_explicit_package_assets(self) -> None:
        job = self.root / "confidential/review-build/job"
        command = builder.pyinstaller_command(self.root, job)
        self.assertEqual(command[:3], [sys.executable, "-m", "PyInstaller"])
        self.assertIn("--onedir", command)
        self.assertIn("--console", command)
        self.assertNotIn("--onefile", command)
        self.assertNotIn("--windowed", command)
        data = [command[index + 1] for index, item in enumerate(command) if item == "--add-data"]
        self.assertEqual(data, [f"{self.root / 'python-parser/src/plc_workbench' / name}:plc_workbench/{name}"
                                for name in ("workspace_assets", "review_assets")])
        self.assertEqual(command[command.index("--collect-submodules") + 1], "plc_workbench")
        self.assertEqual(command[command.index("--hidden-import") + 1], "l5x")
        for name in ("ctranslate2", "sentencepiece", "numpy", "torch"):
            self.assertIn(name, [command[index + 1] for index, item in enumerate(command)
                                 if item == "--exclude-module"])
        self.assertEqual(command[-1], str(self.root / "tools/review_package/entrypoint.py"))

    def test_selected_project_honors_last_selection_and_restores_cwd(self) -> None:
        default = self.project()
        selected = self.project("reviewed-project.sqlite")
        (default.parent / "last-project.json").write_text(json.dumps({"filename": selected.name}), encoding="utf-8")
        before = Path.cwd()
        self.assertEqual(builder.selected_project(None, self.root), selected)
        self.assertEqual(Path.cwd(), before)
        self.assertEqual(builder.selected_project(default, self.root), default)

    def test_invalid_selection_never_falls_back_or_creates_a_project(self) -> None:
        project = self.project()
        pointer = project.parent / "last-project.json"
        pointer.write_text('{"filename":"missing.sqlite"}', encoding="utf-8")
        before = Path.cwd()
        with self.assertRaisesRegex(ValueError, "previously selected project"):
            builder.selected_project(None, self.root)
        self.assertEqual(Path.cwd(), before)
        self.assertEqual(project.read_bytes(), b"selected project fixture")
        self.assertFalse((project.parent / "missing.sqlite").exists())

    def test_missing_project_is_reported_without_creation(self) -> None:
        with self.assertRaisesRegex(builder.BuildError, "No saved project"):
            builder.selected_project(None, self.root)
        self.assertFalse((self.root / "confidential/projects/engineering.sqlite").exists())

    def test_nonwindows_and_wrong_packager_fail_before_build(self) -> None:
        with patch.object(builder.sys, "platform", "linux"), patch.object(builder.subprocess, "run") as run:
            with self.assertRaisesRegex(builder.BuildError, "on Windows"):
                builder.build_runtime(self.root)
            run.assert_not_called()
        with patch.object(builder.sys, "platform", "win32"), patch.object(builder, "version", return_value="0.0"), \
                patch.object(builder.subprocess, "run") as run:
            with self.assertRaisesRegex(builder.BuildError, "locked version"):
                builder.build_runtime(self.root)
            run.assert_not_called()

    def test_missing_packager_has_click_launcher_recovery(self) -> None:
        with patch.object(builder.sys, "platform", "win32"), \
                patch.object(builder, "version", side_effect=builder.PackageNotFoundError):
            with self.assertRaisesRegex(builder.BuildError, "Create-Review-Zip.cmd"):
                builder.build_runtime(self.root)

    def test_build_preserves_prior_output_and_smoke_checks_new_runtime(self) -> None:
        previous = self.root / "confidential/review-build/previous/PLCWorkbench.exe"
        previous.parent.mkdir(parents=True)
        previous.write_bytes(b"previous")

        def run(command: list[str], **kwargs: object) -> None:
            if "PyInstaller" not in command:
                return
            runtime = Path(command[command.index("--distpath") + 1]) / "PLCWorkbench"
            runtime.mkdir(parents=True)
            (runtime / "PLCWorkbench.exe").write_bytes(b"fixture executable")
            for name in builder.ASSET_DIRS:
                (runtime / "_internal/plc_workbench" / name).mkdir(parents=True)
            self.assertTrue(Path(kwargs["env"]["PYINSTALLER_CONFIG_DIR"]).is_relative_to(runtime.parents[1]))

        with patch.object(builder.sys, "platform", "win32"), \
                patch.object(builder, "version", return_value=builder.PYINSTALLER_VERSION), \
                patch.object(builder, "copy_runtime_notices") as notices, \
                patch.object(builder.subprocess, "run", side_effect=run) as process, redirect_stdout(StringIO()):
            runtime = builder.build_runtime(self.root)
        self.assertEqual(previous.read_bytes(), b"previous")
        self.assertTrue(runtime.is_relative_to(self.root / "confidential/review-build"))
        self.assertEqual(process.call_args.args[0], [str(runtime / "PLCWorkbench.exe"), "--help"])
        self.assertEqual(process.call_args.kwargs["timeout"], 30)
        notices.assert_called_once_with(runtime)

    def test_runtime_notices_include_installed_license_texts_and_versions(self) -> None:
        runtime = self.root / "runtime"
        runtime.mkdir()
        python = self.root / "python"
        python.mkdir()
        (python / "LICENSE.txt").write_text("Python license fixture", encoding="utf-8")
        license_file = self.root / "LICENSE.txt"
        license_file.write_text("Package license fixture", encoding="utf-8")
        installed = SimpleNamespace(version="1.2.3", files=[Path("licenses/LICENSE.txt"), Path("module.py")],
                                    locate_file=lambda item: license_file)
        with patch.object(builder.sys, "base_prefix", str(python)), \
                patch.object(builder, "distribution", return_value=installed):
            builder.copy_runtime_notices(runtime)
        self.assertEqual((runtime / "licenses/Python-LICENSE.txt").read_text(), "Python license fixture")
        notices = (runtime / "THIRD-PARTY-NOTICES.txt").read_text()
        for name in builder.NOTICE_PACKAGES:
            self.assertIn(f"{name} 1.2.3", notices)
            self.assertEqual((runtime / "licenses" / name / "1-LICENSE.txt").read_text(), "Package license fixture")
        self.assertFalse(list(runtime.rglob("*.py")))

    def test_missing_python_license_blocks_export(self) -> None:
        runtime = self.root / "runtime"
        runtime.mkdir()
        with patch.object(builder.sys, "base_prefix", str(self.root / "missing-python")):
            with self.assertRaisesRegex(builder.BuildError, "Python runtime license"):
                builder.copy_runtime_notices(runtime)

    def test_missing_build_output_or_assets_cannot_be_exported(self) -> None:
        with patch.object(builder.sys, "platform", "win32"), \
                patch.object(builder, "version", return_value=builder.PYINSTALLER_VERSION), \
                patch.object(builder.subprocess, "run"), redirect_stdout(StringIO()):
            with self.assertRaisesRegex(builder.BuildError, "required runtime files"):
                builder.build_runtime(self.root)

    def test_main_exports_only_selected_project_and_new_runtime(self) -> None:
        project = self.project()
        runtime = self.root / "runtime"
        destination = self.root / "exports/review.zip"
        exporter = Mock(return_value=destination)
        module = SimpleNamespace(create_review_zip=exporter)
        with patch.dict(sys.modules, {"plc_workbench.review_package": module}), \
                patch.object(builder, "selected_project", return_value=project) as selection, \
                patch.object(builder, "build_runtime", return_value=runtime), redirect_stdout(StringIO()):
            result = builder.main(["--project", str(project), "--destination", str(destination)])
        self.assertEqual(result, 0)
        selection.assert_called_once_with(project)
        exporter.assert_called_once_with(project, runtime, destination)

    def test_existing_zip_and_failed_runtime_never_call_exporter(self) -> None:
        destination = self.root / "previous.zip"
        destination.write_bytes(b"keep")
        exporter = Mock()
        with patch.dict(sys.modules, {"plc_workbench.review_package": SimpleNamespace(create_review_zip=exporter)}), \
                patch.object(builder, "selected_project", return_value=self.project()), \
                patch.object(builder, "build_runtime") as runtime, redirect_stderr(StringIO()):
            self.assertEqual(builder.main(["--destination", str(destination)]), 1)
            runtime.assert_not_called()
            runtime.side_effect = subprocess.CalledProcessError(1, ["PyInstaller"])
            self.assertEqual(builder.main(["--destination", str(self.root / "new.zip")]), 1)
        exporter.assert_not_called()
        self.assertEqual(destination.read_bytes(), b"keep")

    def test_folder_open_failure_does_not_hide_successful_export(self) -> None:
        destination = self.root / "new.zip"
        with patch.dict(sys.modules, {"plc_workbench.review_package": SimpleNamespace(create_review_zip=Mock(return_value=destination))}), \
                patch.object(builder, "selected_project", return_value=self.project()), \
                patch.object(builder, "build_runtime", return_value=self.root / "runtime"), \
                patch.object(builder.os, "startfile", create=True, side_effect=OSError), redirect_stdout(StringIO()) as output:
            self.assertEqual(builder.main(["--destination", str(destination), "--open-folder"]), 0)
        self.assertIn("The ZIP is ready", output.getvalue())

    def test_default_export_location_and_pinned_click_launcher(self) -> None:
        destination = builder.default_destination(self.root)
        self.assertEqual(destination.parent, self.root / "confidential/review-packages")
        self.assertRegex(destination.name, r"^PLC-Review-\d{8}T\d{12}Z\.zip$")
        config = tomllib.loads((ROOT / "python-parser/pyproject.toml").read_text(encoding="utf-8"))
        self.assertIn(f"pyinstaller=={builder.PYINSTALLER_VERSION}", config["dependency-groups"]["packaging"])
        launcher = (ROOT / "Create-Review-Zip.cmd").read_text(encoding="utf-8")
        self.assertIn("--locked --group packaging", launcher)
        self.assertIn('"%~dp0tools\\review_package\\build.py" --open-folder', launcher)
        self.assertNotIn("bash", launcher.lower().replace("python, or bash", ""))
        self.assertNotIn("git ", launcher.lower())


if __name__ == "__main__":
    unittest.main()
