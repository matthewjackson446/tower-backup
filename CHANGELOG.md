# Changelog

## 0.1.0 — 2026-12-01

First packaged Docker and manual Unraid release (linux/amd64).

- Storage connections, backup jobs, scheduling, progress and isolated restores.
- Restore verification required before enabling schedules.
- Read-only source mounts and restricted container defaults.
- Versioned GHCR image, Unraid template and source archive with checksum.
- Duplicacy CLI 3.2.5 included, separately licensed.

Early release for trusted private networks; no application login.
Not yet listed in Unraid Community Applications. ARM64 is not released.
Existing private installations need explicit mount and credential migration;
this release does not upgrade them automatically.
