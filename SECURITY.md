# Security and deployment boundaries

Tower Backup 0.1 is an early release for a single administrator on a trusted
private network. It has no application login, TLS termination or multi-user
authorization. Anyone who can reach it with an allowed Host header can view
backup metadata, manage connections, change retention and request restores.
The Host allowlist is a DNS-rebinding defense, not authentication.

The supplied Compose file binds only to localhost. For remote use, bind to a
VPN address and restrict access with the VPN's access controls. Do not forward
the port publicly. A shared/untrusted LAN is not an adequate access boundary.
An authenticated reverse proxy needs separate configuration and review; it is
not a supported deployment in this release. CSRF and same-origin checks are
not substitutes for access control.

Only explicitly selected source directories should be mounted, read-only.
Never mount the Docker socket or host filesystem root. State and restored
files are sensitive: credentials are plaintext files protected by filesystem
permissions, not a separate encrypted vault. Protect appdata backups too.
Logs are redacted on a best-effort basis and can still contain filenames and
storage locations. Do not upload logs or appdata to public issues.

Keep an independent copy of storage passwords, provider recovery information,
and the private appdata needed for recovery. Configuration export does not
include credentials and is not a full recovery bundle.

This release has automated tests and offline restore validation, not an
independent security audit. Review your risk requirements before relying on
it as your only backup management system.
