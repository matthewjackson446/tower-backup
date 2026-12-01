# Tower Backup 0.1.0 release checks

Prepared 1 December 2026. Scope: clean source distribution for private-network
use. The existing production deployment was not modified during release work.

## Passed

- 47 Python backend tests, including empty installation, configurable hosts and
  sources, first-run settings, per-destination restore gates, source immutability,
  credential rollback/redaction, request protection and retention scoping.
- Node checks for progress states and first-run UI state/destination selection;
  JavaScript syntax validation.
- A standalone Linux x86_64 Docker build downloaded upstream CLI 3.2.5 and verified
  its SHA-256, with no pre-existing Duplicacy container, credentials or binary.
- An offline integration run started with empty state, initialized encrypted
  local storage, created a job, backed up and restored a file, matched SHA-256,
  enabled scheduling and verified persistence after service reinitialization.
- Compose started with fictional data and fresh persistent directories. HTTP
  assets, empty-state responses, hostname rejection, settings save and persistence
  after container restart passed. Source and application filesystem writes were
  rejected by the running container.
- The manual Unraid template parsed successfully and has read-only sources,
  Privileged disabled, and loopback-only default port binding.
- Gitleaks 8.30.1, verified against its official archive checksum, found no secrets
  in the 3 historical commits scanned or the candidate source directory. Reports
  were fully redacted. This is scanner evidence, not a guarantee against every
  possible secret format.

## Limits and publication boundary

- Browser-based visual QA could not run because the computer-use process failed
  to start in the Windows execution environment. HTTP and automated UI-state
  checks passed; visual layout still merits review before a broad release.
- ARM64 download support is present but has not been runtime-tested. No new live
  cloud accounts were used; cross-provider behavior needs account-specific testing.
- Unraid template runtime installation has not been tested on a clean Unraid host.
- There has been no independent security audit. The application has no login and
  is not suitable for public internet exposure.
- Existing Git history contains old installation-specific details. This source
  archive deliberately omits Git history, appdata, logs and credentials. Publish
  the clean archive into a fresh repository if needed; do not make the old history
  public without separately sanitizing it.
