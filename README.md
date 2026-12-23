# DB Sync Manager

A dynamic, database-agnostic data synchronization tool. Sync data between
PostgreSQL, MySQL and Microsoft SQL Server - in any direction, with any
number of targets - running as a Windows Service with a GUI for
configuration and live monitoring. No command-line/coding knowledge needed
to configure, build, install or run it.

## Three ways this project is used

- **`run_manager.bat`** - developer/vendor-side ONLY. Sets up the Python
  environment and builds `DbSyncService.exe` + `DbSyncManager.exe` +
  the ready-to-zip `CustomerDeployment` folder (a brand-new install). It
  does not open any GUI.
- **`build_update_package.bat`** - developer/vendor-side ONLY. Same build,
  but packages just the 2 EXEs + a one-click `apply_update.bat` into an
  `UpdatePackage` folder, for patching a customer who is already up and
  running (see "Updating an already-deployed customer" below).
- **The Manager GUI** (`DbSyncManager.exe`, or `venv\Scripts\python -m
  app.main` from source) - where you or the customer configure sources,
  targets, jobs, activation, and install the Windows Service. Use this on
  whichever machine will actually run the sync (yours for local testing, or
  the customer's for a real deployment).

## Quick start (building the customer package)

1. Install Python 3.10+ from python.org (if not already installed).
2. Double-click `run_manager.bat`. First run installs the required packages
   (needs internet), then builds both EXEs and assembles `CustomerDeployment`.
   Re-run it any time after changing code to rebuild.
3. Zip the `CustomerDeployment` folder it produces and hand it to the
   customer (see "Deploying to a customer's site" below for their setup
   steps - activation, sources/targets/jobs, installing the service).

## Testing/configuring on your own machine (optional, for development)

Run the Manager directly instead of through a built EXE:

```
venv\Scripts\python.exe -m app.main
```

1. Go to the **Source** tab -> *Add Source* -> fill in host/database/user/
   password -> *Test Connection*. If the database doesn't exist yet, use
   *Create Database if Missing*. If the database engine itself isn't
   installed on this machine, use *Install DB Engine...* (uses Windows
   Package Manager / winget - needs internet + Administrator).
2. Go to the **Target** tab -> *Add Target* for each place you want data
   copied to. Choose **Remote** if it's an existing database you just
   connect to, or **Local** if you want this tool to manage/create it too.
3. Go to **Jobs / Mapping** -> *Add Job* -> pick the source table, pick a
   target, and map the fields (auto-filled, editable). Repeat *Add Target*
   to fan the same source table out to multiple destinations.
4. Go to **Build & Install** if you want to install the service on THIS
   machine too (same steps as the customer, below).
5. Go to **Live Monitor** to watch it running in real time.

## Deploying to a customer's site (no source code needed)

You don't need to copy this whole project to the customer. Build once here,
then hand over just the compiled programs:

1. Run `run_manager.bat`. It builds `dist\DbSyncService.exe` and
   `dist\DbSyncManager.exe`, then assembles a `CustomerDeployment` folder
   containing only:
   - `DbSyncService.exe`, `DbSyncManager.exe`
   - empty `config` and `logs` folders
   - a plain-language `README - READ ME FIRST.txt`
   No `.py` source files, no venv, nothing else - safe and small (~40 MB)
   to zip and copy.
2. Zip `CustomerDeployment` and copy/transfer it to the customer's machine
   (USB drive, remote desktop, email, etc.). No Python installation is
   required there.
3. On the customer's machine, unzip it anywhere and double-click
   `DbSyncManager.exe`. It will show an **Activation Required** screen with
   that machine's ID (see "Licensing / machine-locking" below) - activate it
   first.
4. **Enter the connection credentials directly on the customer's machine**
   (Source/Target tabs) - do NOT copy a `config\jobs.json` that already has
   passwords in it from your machine. See the security note below for why.
5. Use **Build & Install** -> *Restart as Administrator* -> *Install Service*
   -> *Start*. Done - with **Auto Start on Windows** ticked (the default) it now runs automatically on every Windows boot.

## Updating an already-deployed customer (bug fixes / changes)

`config\jobs.json` (sources, targets, jobs) and `config\license.lic` live
*next to* the EXEs, not inside them - so replacing the EXEs never touches a
customer's configuration or license. Updating is just swapping two files.

1. Fix the bug / make the change in your source.
2. Run `build_update_package.bat`. It builds both EXEs and assembles an
   `UpdatePackage` folder containing just the new EXEs plus a one-click
   `apply_update.bat` (and a short readme) - no source code, no config.
3. Zip `UpdatePackage` and send it to the customer (it can go anywhere on
   their machine - it does not need to be near their existing install).
4. The customer double-clicks `apply_update.bat`. It:
   - asks for Administrator rights (needed to control the Windows Service),
   - refuses (with a clear message) if DB Sync Manager is still open, since
     its program file needs to be replaced,
   - finds their existing install automatically by asking Windows where the
     running DB Sync Service was installed from - no need to know the path,
   - stops the service, replaces `DbSyncService.exe` and `DbSyncManager.exe`,
     and starts the service again.

Their jobs, connections and license are exactly as they were - nothing to
reconfigure or re-activate.

## Online distribution (one-line install + in-app update)

Every `run_manager.bat` / `build_update_package.bat` run ends by publishing the build to the **public** repo
[jkvijayakumar/db_sync_build_windows](https://github.com/jkvijayakumar/db_sync_build_windows) (source code lives in [jkvijayakumar/db_sync_windows](https://github.com/jkvijayakumar/db_sync_windows)), `develop` branch
(`publish_release.py`). That repo holds only `README.md`, `install.ps1`, `VERSION`, `DbSyncService.zip`,
`DbSyncManager.exe` and their `.sha256` files. There is no source. `develop`'s current commit is always the latest release.

### Version numbers (MAJOR.MINOR.PATCH)

`app/version.py` is the only place the version is kept. Each build asks which part to increase (or pass it: `run_manager.bat --bump patch`):

| Choice | When | Example |
|---|---|---|
| `patch` | bug fixes only | 1.4.2 → 1.4.3 |
| `minor` | new, backwards-compatible feature | 1.4.2 → 1.5.0 |
| `major` | breaking change (config format, manual upgrade steps) | 1.4.2 → 2.0.0 |
| `none` | rebuild the same version; cannot be published again | 1.4.2 |

The new number goes into the Manager title bar and About tab, the service log, each EXE's Windows file properties, `DbSyncService\VERSION`, the release repo's `VERSION` file, a `vX.Y.Z` tag and (if `gh` is installed) a GitHub Release with the binaries attached. A version is published only once: if `vX.Y.Z` already exists the publish step stops and asks for a bump. If the build fails, the version is put back. Commit the changed `app/version.py` in the source repo after a release (and tag it `vX.Y.Z` too if you like). `--no-publish` builds without publishing.

- `release/` in this project is a **nested git checkout** of that repo, with its own `.git` and remote. It is listed in `.gitignore` and never enters a source repo.
- The sources for its README and installer are in `distribution/`.
- If the push fails (no write access), the build is still committed in `release/`. Push it with
  `git -C release push -u origin develop`.

Customer install or upgrade, from any PowerShell window:

```
irm https://raw.githubusercontent.com/jkvijayakumar/db_sync_build_windows/develop/install.ps1 | iex
```

A downloaded `install.ps1` **file** is blocked by the default execution policy. Run it with
`powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1`.

- **Existing installs:** the installer finds them via the registered service and keeps `config\` and `logs\` as they are.
- **New installs:** go to `C:\Program Files\DbSync`, with Users given modify rights on `config\` and `logs\`.
- **Every run** applies **Auto Start on Windows** from `config\settings.json` (default ON = Automatic, OFF = Manual). New installs are Automatic.

In the Manager, **Build & Install → Check for Update / Install Update** works like this:
- It compares the published `VERSION` with `DbSyncService\VERSION` and offers the update only when the published version is higher. (For an old release with no `VERSION` file it falls back to comparing `DbSyncService.sha256` with `DbSyncService\.release_sha256`.)
- It swaps in the new service build: download, verify SHA256, stop, rename with retries, apply the Auto Start setting, start.
- It also replaces `DbSyncManager.exe` when the installed Manager's file version is lower. A running EXE can be renamed but not overwritten, so the old one becomes `DbSyncManager.exe.old` (deleted on the next start) and the user is offered a restart. Managers from before v2.0.1 don't have this: update them once with the installer.

## Live sync checkpoint and duplicates

- The service re-reads `config\jobs.json` every 5 seconds: jobs added, enabled, disabled or deleted in the Manager take effect without restarting the service. Edits to an existing job apply from its next cycle; a new target table is created when the target is added.
- Each job's checkpoint is the highest watermark value synced (`state.last_value` in `config\jobs.json`). Each cycle fetches only rows above it.
- Rows are written and committed in chunks of 2,000 (`commit_every` per job in `jobs.json` overrides it), and the checkpoint is saved after each chunk is committed to **all** targets. A long first pass (e.g. after a fresh install with no checkpoint) resumes where it stopped after a restart.
- A chunk never ends inside a run of equal watermark values, so a restart can't skip rows that share the boundary value.
- If a target can't be reached or a commit fails, the cycle stops and the checkpoint stays put, so no target misses rows. Rows already written are recognised next time by the primary-key upsert or the natural-key check.

## Resync, Failed Log, config export/import

- **Resync tab:** pick job + target + source date column + range (max 31 days).
  - The request is written to `config\resync_job.json`. The **service** processes it in batches of 500 using the same duplicate check as live sync, so re-running a range is always safe.
  - Its cursor is saved after every row, so it resumes after a service restart.
  - It is completely separate from the live sync checkpoint (`state` in `jobs.json`).
- **Failed Log tab:** ERROR entries only, newest first, tracebacks included.
  - *Clear Old Logs* copies the log to `logs\db_sync_<timestamp>.log`, then truncates the live file in place. The running service keeps logging without a restart.
- **Export / Import Configuration** (Build & Install tab):
  - The export is a `.dbsync` file encrypted with a passphrase (PBKDF2-SHA256 600k, AES-256-GCM), so it can be moved to another machine.
  - On import, each password is re-encrypted with that machine's DPAPI.
- **Concurrent writes:** all JSON state writes go through `app/core/atomic_io.py`, which uses a unique temp file, an in-process lock and retries. A naive fixed-`.tmp` + `os.replace` failed 3,595 of 3,600 writes in a 3-process × 8-thread stress test on Windows; this version had 0 failures.

## Licensing / machine-locking (stopping the EXE being reused elsewhere)

Every install is locked to one specific machine using a signed license file,
so a copy of `CustomerDeployment` handed to machine A won't run on machine B
without you issuing it a separate license.

**One-time setup (already done in this checkout):**
`licensing/keygen.py` generated a signing keypair:
- `licensing/private_key.pem` - **never share this, never put it on a
  customer machine, back it up somewhere safe.** If you lose it you can't
  issue new licenses (existing ones keep working).
- `licensing/public_key.pem` - already pasted into
  `app/core/license_manager.py` (`PUBLIC_KEY_PEM`). This is what's baked
  into every built EXE and can only *verify* licenses, never create them.

**Issuing a license to a customer:**
1. The customer runs `DbSyncManager.exe` on their machine. Since it isn't
   licensed yet, it shows an **Activation Required** screen with that
   machine's unique ID (also visible any time later in the **About /
   Contact** tab).
2. They send you that Machine ID (call/WhatsApp - 9788175571 / 8344989016).
3. On your own machine, run `venv\Scripts\python licensing\issue_license.py`
   (a small private tool - never ship this file or `private_key.pem`).
   Enter the customer's name and Machine ID, click *Generate License
   File...*, save it as `license.lic`.
4. Send that `license.lic` file back to the customer. They click *Load
   License File...* (on the Activation screen or the About tab) and pick it.
   The app is now permanently licensed for that one machine.

This uses Ed25519 signing (via the `cryptography` package): the license
file's contents are cryptographically signed, and the app checks both the
signature and that the machine ID matches the current computer. Editing the
file, forging a new one without the private key, or copying a valid license
to a different PC are all rejected - verified by testing all three during
development. The Windows Service re-checks the license about once a minute
while running, so moving the whole folder to another machine stops syncing
without needing a restart.

As with any app that ships its own verification logic, this raises the bar
against casual copying rather than being unbreakable against a determined
reverse-engineer - there's no purely software-based scheme that is.

### Security note: why credentials can't just be copied over

Passwords are encrypted at rest (`app/core/crypto.py`) using **Windows
DPAPI** in machine scope (`CRYPTPROTECT_LOCAL_MACHINE`). This is
deliberate:

- Any local account on that machine (including the `LocalSystem` account
  the Windows Service runs as) can decrypt it.
- But the encryption key is derived from that specific machine's own
  secrets, so an encrypted `config\jobs.json` copied to a different
  computer **cannot be decrypted there** - the passwords would just fail to
  connect. This is a feature, not a bug: it means a stolen/copied config
  file is useless on any other machine.
- Practical effect: always add Source/Target connections through the
  Manager GUI running on the machine that will actually run the service
  (the customer's machine), rather than preparing `jobs.json` on your
  machine and copying it over.

## Project layout

```
app/
  core/            database adapters, sync engine, config, crypto, licensing, logging
  gui/             the Manager application (Tkinter)
  service/         the Windows Service entry point (pywin32)
config/jobs.json   all connections + jobs (passwords are encrypted at rest
                   using Windows DPAPI, machine-scoped)
config/license.lic per-machine signed license (see Licensing section)
logs/db_sync.log   shared rotating log used by both the GUI and the service
dist/DbSyncManager.exe   built --onefile (fine for a double-clicked GUI)
dist/DbSyncService/      built --onedir (a folder, not a single file - avoids
                   a PyInstaller-onefile-under-a-Windows-Service issue where
                   self-extracting to a new temp folder on every launch can
                   make the Service Control Manager time out waiting for it)
CustomerDeployment/  ready-to-zip customer package (Build & Install tab)
licensing/         VENDOR-ONLY: keygen.py + issue_license.py + private_key.pem
                   - never copied into dist/ or CustomerDeployment
```

## How syncing works

Each **job** = one source table + a list of **target assignments** (target
connection + table + field mapping). On every cycle the job:

1. Reads rows from the source table - either only rows newer than a
   configured *watermark column* (e.g. an `updated_at`/id column), or the
   whole table if no watermark is set.
2. For each target, remaps the columns per the configured mapping and
   writes the row:
   - if a **primary key column** is set, performs a real upsert
     (`ON CONFLICT`/`ON DUPLICATE KEY`/`MERGE` depending on the target type)
   - otherwise, checks for an existing row using the chosen natural-key
     columns before inserting (dedupe-by-natural-key), the same pattern the
     original `attendance_sync.py` script used.
3. Persists the new watermark value back to `config/jobs.json`.

Adding a fourth database type later only means adding one more adapter
class in `app/core/db_adapter.py` - nothing else in the app is aware of
specific database engines.

### Conditional field values (generalizes the CUTOFF_TIME pattern)

The original `attendance_sync.py` script had a hardcoded rule: before
`CUTOFF_TIME` (1:30pm) counts as a check-in, after it counts as a check-out.
In the Jobs / Mapping editor, this is now a general-purpose **Rule** any
target column can have, not limited to time:

- In the field mapping table, click **Add Rule...** next to any row (or
  **+ Add Computed Field** to create a target column that isn't a direct
  copy of any single source column - e.g. `eventTime` can feed both a
  direct-copy `punchTime` column AND a separate rule-derived `isCheckin`
  column).
- A rule is: *IF `<compare column>` `<operator>` `<threshold>` THEN write
  `<value>` ELSE write `<value>`.*
  - Compare column: any source column being fetched for this job.
  - Value type: `time` (compares only the time-of-day, e.g. `13:30:00` -
    this is the CUTOFF_TIME case), `date`, `datetime`, `number`, or `text`.
  - Operator: `<`, `<=`, `>`, `>=`, `==`, `!=`.
  - THEN/ELSE value: either a fixed literal (e.g. `1` / `0`), or "copy
    source column" to pass another column's value straight through.
- Implemented in `app/core/condition.py` (pure evaluation logic, no GUI
  dependency) and wired into `app/core/sync_engine.py` - a bad/unparsable
  value on one row logs an error and skips just that row instead of
  failing the whole batch.

This is intentionally generic - "any condition in the future" just means
more `value_type`/`operator` support in `condition.py`, not a redesign.

## Manual (developer) commands

```
python -m venv venv
venv\Scripts\pip install -r requirements.txt
venv\Scripts\python -m app.main                       # run the Manager GUI
venv\Scripts\python -m app.service.db_sync_service debug   # run the sync loop in a console
```

## Notes / requirements

- Windows only (uses DPAPI + pywin32 Windows Services).
- MSSQL support requires "ODBC Driver 17 (or newer) for SQL Server" to be
  installed separately (Microsoft download) - the app will tell you if it's
  missing.
- Auto-installing a database engine or building EXEs both require an
  internet connection and Administrator rights.
