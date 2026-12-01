# Tower Backup

[![Validate](https://github.com/matthewjackson446/tower-backup/actions/workflows/validate.yml/badge.svg)](https://github.com/matthewjackson446/tower-backup/actions/workflows/validate.yml)

An independent, self-hosted dashboard for Duplicacy CLI. Connect your own storage,
choose folders, schedule backups, inspect logs and restore into an isolated directory.

**0.1.0 is an early release for trusted private networks.** There is no application
login. Read [SECURITY.md](SECURITY.md). Versioned images are published to
ghcr.io/matthewjackson446/tower-backup. This is a manual Unraid installation,
not a Community Applications listing.

## Features

- OneDrive Personal/Business, Google Drive, HTTPS S3-compatible and Backblaze B2 setup.
- Encrypted initialization or connection to existing Duplicacy storage.
- Named jobs, read-only source browsing, exclusions, per-job pause and manual runs.
- Daily scheduling, upload threads and configurable retention.
- Real progress where available, clearly labelled historical timing otherwise.
- Connection tests, isolated file restore and sample SHA-256 verification.
- Configuration export without credentials.

One destination is selected per job. Add another job for a second destination;
this makes independent backups, not copies of existing snapshots. Existing job
sources and destinations are immutable to preserve recovery history.

## Requirements

Linux Docker and Compose v2, an existing source folder, persistent appdata, and
provider credentials. The build downloads official Duplicacy CLI 3.2.5 and verifies
a pinned SHA-256. No existing Duplicacy container or paid web application is needed.
The published release supports linux/amd64 (x86-64 Unraid). ARM64 is not released.

## Install with Docker Compose

1. Extract this source package on the Docker host.
2. Copy `.env.example` to `.env`. Replace APPDATA_DIR and SOURCE_DIR with absolute
   paths. Keep appdata and restores outside the backup source tree.
3. Create `state` and `restores` inside APPDATA_DIR, private to the administrator
   (for example, using `mkdir -p` and `chmod 700`).
4. Keep BIND_ADDRESS=127.0.0.1 for host-local use. For remote access use the server's
   VPN/private management address and include that address or hostname in ALLOWED_HOSTS.
   Restrict VPN access. Do not bind publicly or on an unrestricted shared LAN.
5. Run `docker compose config --quiet`, then `docker compose pull && docker compose up -d`
   (or `sh deploy.sh`). Open port 3876 on the configured address.

Sources are read-only; state and restores are writable. Missing bind directories
fail startup. The container has no Docker socket, a read-only root filesystem and
bounded resources. It runs as root with only DAC_READ_SEARCH for source permissions.
Never mount the host root, appdata or secrets as backup sources.

For multiple sources, add separate read-only mounts to compose.yaml and set
SOURCE_ROOTS to a JSON array of their container paths, such as
`["/sources/documents", "/sources/photos"]`. Mount changes require recreation.

## First-run setup

1. Storage connections: add a connection. Authorize token-based providers using
   the linked Duplicacy page and import the downloaded JSON token, or enter access keys.
2. Choose existing Duplicacy storage, or explicitly confirm encrypted initialization.
   Enter the storage encryption password and keep an independent recovery copy.
   Wait for the connection test to succeed.
3. Add a backup job, selecting a mounted folder and destination. Optional relative
   exclusions such as `cache/` and `*.tmp` affect future snapshots.
4. Run Back up, then Test restore on a job for every destination to be scheduled.
5. Choose schedule and retention in Settings, then enable scheduling.

Scheduling and cleanup start disabled. Adding an unverified destination pauses
scheduling until its sample restore passes. Cleanup requires verified recovery and
successful backups/checks, and targets only configured job snapshot IDs, including
paused jobs. Do not use those IDs with an independent scheduled writer.
Pausing a schedule does not cancel work. Stop after this step finishes the current
CLI operation before skipping subsequent steps.

## Unraid

Download Tower-Backup.xml from the [v0.1.0 release](https://github.com/matthewjackson446/tower-backup/releases/tag/v0.1.0).
Copy it to /boot/config/plugins/dockerMan/templates-user/my-Tower-Backup.xml
on Unraid, then select it under Docker / Add Container / Template.
Set source and appdata paths. The template pulls
ghcr.io/matthewjackson446/tower-backup:0.1.0; no local build is required.

In Advanced View, change the -p address in Extra Parameters from localhost to your
private management/VPN IP, and set Allowed hosts to the address/hostname used by
the browser. Leave Privileged disabled and sources read-only. The template does
not publish to every interface by default. Do not manage one container through
both Compose and the template.

The template includes a versioned icon URL. This manual template is
not a Community Applications listing. External Unraid notifications are not
installed automatically by this package.

## Maintenance and recovery

Installer settings: .env, mounts, SOURCE_ROOTS, ALLOWED_HOSTS, initial TZ,
STATE_DIR (default /state), RESTORE_DIR (default /restores). Runtime job/schedule
settings: state/config.json, with a prior copy in config.previous.json.
Connections: state/connections.json and protected state/connection-secrets.
Logs and restored files remain until deliberately removed or archived.

Scheduling runs at most once per local date and catches up after downtime. Saving
settings does not start immediate catch-up. Preserve private appdata, storage
passwords and provider recovery credentials; configuration export is not a complete
recovery bundle.

For upgrades, wait until idle, back up appdata privately, then select the desired release tag and pull/recreate
with the same mounts. Release tags are fixed; latest follows the newest release.
Keep the previous tag and pre-upgrade appdata copy for rollback. Do not delete volumes. Earlier private installations can
retain config and repository state but must explicitly configure source mounts,
allowed hosts and optional CREDENTIALS_PATH for imported credentials. No other
application's configuration or schedules are changed automatically. Prevent
simultaneous schedules when migrating.

## Limits

Snapshot checks verify referenced chunks, not a full download-and-hash of all
files. Sample restore proves that sample, not an entire disaster recovery. Live
databases need consistent dumps or snapshots. File restore accepts restricted
exact relative paths; snapshot browsing is log-based. There is no public login,
visual recovery browser, email service, remote mount manager or encryption-password
rotation wizard. Other CLI backends are not exposed by this UI.

## Development

Run `python -m unittest discover -s . -p "test_*.py" -v`,
`node test_progress_ui.cjs`, `node test_onboarding_ui.cjs` and `node --check app.js`.
`python qa_preview.py` runs disposable first-run UI on localhost:8877 with real
operations disabled. integration_storage.py tests the installed CLI with temporary
local encrypted storage; run in the image with --network none and no production
mounts. See [RELEASE_CHECKS.md](RELEASE_CHECKS.md).

## Licensing and sharing

Original code and icons use the [MIT license](LICENSE). Duplicacy is separately
licensed by Acrosync: personal use is free; non-trial commercial backups require
the applicable license. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
This is not an official Duplicacy product.

Share this clean source package or a clean image built from it. Never share private
appdata, credentials, logs, restored files, .env or old installation archives.
The release source package intentionally contains no Git history.
