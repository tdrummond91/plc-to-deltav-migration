"""Build the Windows runtime and export one explicitly selected review project.

Run through Create-Review-Zip.cmd or uv's locked packaging group. Build work and
exports stay under confidential/; no Git commands or repository archive are used.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from importlib.metadata import PackageNotFoundError, distribution, version
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


REPO_ROOT = Path(__file__).resolve().parents[2]
PYINSTALLER_VERSION = "6.22.3"
ASSET_DIRS = ("workspace_assets", "review_assets")
# Saved translation wording remains in the project; model execution is optional
# and is deliberately not part of the portable review runtime.
EXCLUDED_MODULES = ("ctranslate2", "sentencepiece", "numpy", "torch")
NOTICE_PACKAGES = ("l5x", "pyinstaller", "pyinstaller-hooks-contrib")


class BuildError(ValueError):
    """An actionable owner-side packaging failure."""


def copy_runtime_notices(runtime: Path) -> None:
    """Keep redistributable runtime/build-tool license texts with the application."""
    notices = runtime / "licenses"
    notices.mkdir()
    python_license = next((Path(sys.base_prefix) / name for name in ("LICENSE.txt", "LICENSE")
                           if (Path(sys.base_prefix) / name).is_file()), None)
    if python_license is None:
        raise BuildError("The Python runtime license could not be found; no review ZIP was created.")
    shutil.copyfile(python_license, notices / "Python-LICENSE.txt")
    lines = ["PLC Workbench portable review - third-party notices", "",
             f"Python {sys.version.split()[0]}: licenses/Python-LICENSE.txt",
             "The Python license includes notices for its bundled components."]
    names = {"license", "license.txt", "license.md", "copying", "copying.txt", "notice", "notice.txt"}
    for package in NOTICE_PACKAGES:
        installed = distribution(package)
        licenses = sorted((item for item in installed.files or () if Path(item).name.lower() in names), key=str)
        if not licenses:
            raise BuildError(f"The {package} license could not be found; no review ZIP was created.")
        folder = notices / package
        folder.mkdir()
        for index, item in enumerate(licenses, 1):
            target = folder / f"{index}-{Path(item).name}"
            shutil.copyfile(installed.locate_file(item), target)
            lines.append(f"{package} {installed.version}: {target.relative_to(runtime).as_posix()}")
    lines.extend(("", "PyInstaller and its hooks are the tools used to build this application.",
                  "Optional translation model libraries and model files are not included.", ""))
    (runtime / "THIRD-PARTY-NOTICES.txt").write_text("\n".join(lines), encoding="utf-8")


def pyinstaller_command(repo: Path, job: Path) -> list[str]:
    """Collect only installed application modules and its two asset trees."""
    source = repo / "python-parser" / "src"
    command = [
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--onedir",
        "--console", "--noupx", "--name", "PLCWorkbench",
        "--contents-directory", "_internal",
        "--distpath", str(job / "dist"), "--workpath", str(job / "work"),
        "--specpath", str(job), "--paths", str(source),
        "--collect-submodules", "plc_workbench", "--hidden-import", "l5x",
    ]
    for name in ASSET_DIRS:
        command.extend(("--add-data", f"{source / 'plc_workbench' / name}:plc_workbench/{name}"))
    for name in EXCLUDED_MODULES:
        command.extend(("--exclude-module", name))
    command.append(str(repo / "tools" / "review_package" / "entrypoint.py"))
    return command


def build_runtime(repo: Path = REPO_ROOT) -> Path:
    """Build into a fresh directory; earlier builds and exports are preserved."""
    if sys.platform != "win32":
        raise BuildError("Build the portable Windows review app on Windows.")
    try:
        installed = version("pyinstaller")
    except PackageNotFoundError as exc:
        raise BuildError("Open Create-Review-Zip.cmd to install the locked packaging tools and build.") from exc
    if installed != PYINSTALLER_VERSION:
        raise BuildError("The packaging tools differ from the locked version. Open Create-Review-Zip.cmd.")
    root = repo.resolve()
    build_root = root / "confidential" / "review-build"
    # Refuse a redirected output location instead of writing outside the checkout.
    if not build_root.resolve().is_relative_to(root):
        raise BuildError("The confidential review-build folder must stay inside this checkout.")
    build_root.mkdir(parents=True, exist_ok=True)
    job = Path(tempfile.mkdtemp(prefix="build-", dir=build_root))
    print("Building the portable Windows application...", flush=True)
    environment = dict(os.environ, PYINSTALLER_CONFIG_DIR=str(job / "cache"))
    subprocess.run(pyinstaller_command(root, job), cwd=root, env=environment, check=True)
    runtime = job / "dist" / "PLCWorkbench"
    if not (runtime / "PLCWorkbench.exe").is_file() or not (runtime / "_internal").is_dir():
        raise BuildError("The Windows application build did not produce its required runtime files.")
    for name in ASSET_DIRS:
        if not (runtime / "_internal" / "plc_workbench" / name).is_dir():
            raise BuildError("The Windows application build is missing its browser assets.")
    # Catch missing dynamic imports before creating a reviewer-facing archive.
    subprocess.run([str(runtime / "PLCWorkbench.exe"), "--help"], cwd=job,
                   check=True, timeout=30)
    copy_runtime_notices(runtime)
    return runtime


def selected_project(explicit: Path | None, repo: Path = REPO_ROOT) -> Path:
    """Honor the workspace selection; never silently fall back from a bad pointer."""
    from plc_workbench.workspace import _startup_project

    if explicit is not None:
        explicit = explicit.absolute()
    previous = Path.cwd()
    try:
        os.chdir(repo)
        project, _ = _startup_project(explicit, automatic_import=True)
        selected = project.absolute()
        if selected.is_symlink() or not selected.is_file():
            raise BuildError("No saved project was found. Open the workbench and select or import the review project first.")
        return selected
    finally:
        os.chdir(previous)


def default_destination(repo: Path = REPO_ROOT) -> Path:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    return repo / "confidential" / "review-packages" / f"PLC-Review-{stamp}.zip"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build a portable Windows ZIP of the selected saved review project.")
    parser.add_argument("--project", type=Path, help="Explicit saved project; default is the workspace's selected project.")
    parser.add_argument("--destination", type=Path, help="New ZIP filename; default is confidential/review-packages/ with a timestamp.")
    parser.add_argument("--open-folder", action="store_true", help="Open the output folder after a successful export.")
    args = parser.parse_args(argv)
    try:
        from plc_workbench.review_package import create_review_zip

        project = selected_project(args.project)
        destination = args.destination.absolute() if args.destination else default_destination()
        if destination.exists() or destination.is_symlink():
            raise BuildError("That ZIP already exists. Choose a new filename to preserve the earlier export.")
        runtime = build_runtime()
        destination.parent.mkdir(parents=True, exist_ok=True)
        exported = create_review_zip(project, runtime, destination)
        print(f"\nReview ZIP created:\n{exported}\n", flush=True)
        print("Send this ZIP through your approved channel. It contains the selected project's private engineering evidence.")
        print("The reviewer extracts the ZIP and double-clicks Start Review.cmd. No Python or Bash installation is needed.")
        if args.open_folder:
            try:
                os.startfile(str(exported.parent))
            except OSError:
                print("The ZIP is ready. Open its folder using the path above.")
        return 0
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f"Could not create the review ZIP: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
