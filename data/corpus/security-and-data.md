# Security and Data Handling

## Encryption

All data is encrypted in transit with TLS 1.2+ and at rest with AES-256. Secrets (environment variables marked *secret*) are encrypted with per-workspace keys and are never shown in logs or the dashboard after creation.

## Compliance

Nimbus Cloud is **SOC 2 Type II** certified and GDPR compliant. HIPAA support (with a signed BAA) is available **only on the Enterprise plan**. We are not PCI DSS certified, so do not process raw card numbers in jobs.

## Data retention

- Run logs are kept according to your plan's log retention (3 days Free, 30 days Pro, 1 year Enterprise).
- Run metadata (status, duration, timestamps) is kept for 13 months.
- When a workspace is deleted, all data is permanently erased within **30 days**. Deletion cannot be undone.

## Data residency

Data stays in the project's region. EU customers who need EU data residency should create projects in `eu-west`.

## Access control

Workspace roles are Owner, Admin, Developer, and Viewer. Only Owners can delete a workspace or transfer ownership. Two-factor authentication can be made mandatory for all members under *Settings → Security* (Pro and Enterprise).

## Reporting a vulnerability

Report security issues to security@nimbus.example. We acknowledge reports within 2 business days and run a bug bounty for valid findings.
