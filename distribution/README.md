# DB Sync for Windows

Installer and latest build of **DB Sync Manager**, which keeps databases in sync (PostgreSQL, MySQL, Microsoft SQL Server). It runs as a Windows Service.

The `develop` branch always holds the latest release. Every release has a version number **MAJOR.MINOR.PATCH** (see the `VERSION` file), is tagged `vMAJOR.MINOR.PATCH`, and is listed under [Releases](../../releases):

- **MAJOR**: a change that is not backwards compatible
- **MINOR**: a new feature that works with existing setups
- **PATCH**: bug fixes only

## Install or update

Open **PowerShell** (the Start menu → type `powershell` → Enter) and paste:

```powershell
irm https://raw.githubusercontent.com/jkvijayakumar/db_sync_build_windows/develop/install.ps1 | iex
```

Accept the Administrator (UAC) prompt.

### If you downloaded `install.ps1` as a file

Windows blocks downloaded script files by default. Running the file directly fails with *"running scripts is disabled on this system"*. Run it like this instead, from the folder where you saved it:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1
```

(The one-line command above is not affected by this, because it does not run a file.)

## What the installer does

- **New machine:** installs to `C:\Program Files\DbSync` and registers the **DB Sync Service** to start automatically with Windows (**Auto Start on Windows** is on by default). It then adds a Start-menu shortcut and opens DB Sync Manager. Activate the machine (send the Machine ID shown to your vendor), then set up sources, targets and jobs.
- **Machine that already has DB Sync installed:** finds the existing installation wherever it is and stops the service. It replaces the program files only, keeps your **Auto Start on Windows** choice, and starts the service again.
  - Jobs, connections, license (`config\`) and logs are **kept as they are**.
  - Nothing has to be re-entered or re-activated.
- Every download is checked against its published SHA256 hash before it is installed.

## Auto Start on Windows

DB Sync Manager → **Build & Install** → **Auto Start on Windows** (ticked by default). Ticked, the service starts with Windows. Unticked, it runs only when you click **Start**. Changing it needs the Manager to run as Administrator.

## Updating later

In DB Sync Manager → **Build & Install** → **Check for Update** shows the installed and the latest version. **Install Update** updates the background service in place when a higher version is available.

To get a newer **Manager** window as well, run the install command above again.

## Files

| File | Purpose |
|---|---|
| `install.ps1` | Installer / updater |
| `VERSION` | Version of this release (MAJOR.MINOR.PATCH) |
| `DbSyncService.zip` + `.sha256` | Background Windows Service |
| `DbSyncManager.exe` + `.sha256` | Configuration and monitoring app |
