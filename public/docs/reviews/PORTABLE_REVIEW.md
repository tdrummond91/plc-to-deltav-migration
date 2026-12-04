# Windows review ZIP

Reviewers receive an extracted Windows application and one saved project. They
do not need Bash, Git, Python, uv, or command-line instructions. The application
opens in their normal browser at a local address; the coordinator's PC does not
need to remain online. No automatic download, analysis, pull or push runs on the
reviewer's machine.

## Coordinator: create a review

1. Open the intended project, check its source/run header and save your changes.
   Stop the workspace before handing the project to the next editor.
2. In the repository folder, double-click **Create-Review-Zip.cmd**.
3. Wait for the Windows application build. The first build may download the
   locked packaging tools through the existing uv environment. The completed
   ZIP's folder opens automatically: `confidential/review-packages/`.
4. Send that ZIP using the approved private engineering handoff location.

The coordinator uses the existing Windows development environment and uv to
build. The selected restored project is honored. Missing projects or broken
selection pointers fail rather than exporting an empty fallback project.
Existing ZIPs and earlier builds are retained.

The build command uses Windows certificate trust for uv dependency downloads;
TLS certificate verification stays enabled. If it still reports
`invalid peer certificate: UnknownIssuer`, ask IT to check the certificate chain
and approved trust configuration for PyPI access on that machine.

## Reviewer: open and return

1. Right-click the ZIP and choose **Extract All** into a writable local folder.
2. Open the extracted **PLC Review** folder and double-click **Start Review.cmd**.
3. Set your reviewer name in Project tools, make corrections and use the editor's
   Save actions. Keep the command window open while reviewing.
4. Save your changes, then click **Stop workspace** in the page header.
5. Double-click **Create Return.cmd**. Send the new ZIP in the **Returns** folder
   back to the coordinator. That folder opens automatically.

`.cmd` is a double-clickable Windows command script, like `.bat`. Opening the
browser's X closes that window; Stop workspace closes the local application.
The reviewer is never asked to type commands. Extract the whole archive rather
than opening one script from the compressed-folder preview. Keep the application
folder beside the scripts and project.

## What travels

The outgoing ZIP includes the bundled Windows runtime, browser assets, a short
READ ME, a consistent SQLite snapshot with source evidence/analysis and saved
decisions/history, and the saved translation cache when present. It excludes
the checkout, Git metadata, unrelated units, old backups, build output and the
optional translation model. Existing cached English can be displayed; missing
English stays original until prepared on a machine with the local model.
Browser-only guide checkmarks and unsaved forms are not engineering records and
are not transferred. The runtime is built for the coordinator's Windows Python
architecture; the reviewer must use a compatible Windows architecture.

The return ZIP contains a fresh saved project and optional cache, without another
copy of the runtime. Its manifest identifies the outgoing package, source and
base revision plus the returned revision and database digest. SQLite's backup
API includes committed WAL data and never copies an active database piecemeal.
Original project files are not migrated or edited while packaging.

## Sequential handoff and receiving a return

Keep one active editor per review. Retain both the outgoing and returned ZIPs.
Inspect the returned project as a separate copy before adopting it for the next
handoff; its `confidential/projects/engineering.sqlite` is a complete project.
The manifest records correspondence, but this release does **not** merge two
independently edited copies or automatically replace the coordinator's project.
If work continued on the coordinator's copy, preserve both and reconcile first.
The return launcher rejects a different analysis or a revision older than the
outgoing baseline. This is a consistency check, not a cryptographic signature.

For technical inspection on the coordinator's existing checkout, an explicitly
chosen returned database can be opened with the workspace's `--project` option.
The reviewer never performs this step. Keep all outgoing and returned packages
private: their databases contain the imported source, not just summary reports.

## Validation

267 focused tests pass, with one expected Windows symlink-permission skip.
The extracted Windows runtime was tested with Python, uv and Git absent from
PATH: all 34 workspace assets loaded, a review saved and survived reopening,
and a return ZIP retained its review and history. The original author's project
digest stayed unchanged. The packaged full report and Field I/O API loaded on
an independent synthetic project. These checks ran against the executable in
an extracted folder with spaces, not only the development interpreter.
Fresh visual inspection was unavailable because the browser control host was
unavailable; the UI regression tests passed.
