# Security policy

We take the security of `bi-agent` and its users' data seriously.

## Supported versions

The project currently maintains the `0.1.x` series. Security fixes are prioritized on the main branch and included in the latest release.

## Reporting a vulnerability

Do not disclose an unresolved vulnerability through a public issue, discussion, or pull request.

Use the repository's private **Security -> Report a vulnerability** workflow to submit a report. Include as much of the following information as possible:

- Affected versions, modules, and runtime environment.
- Vulnerability type, impact, and reproducible steps or a minimal example.
- Preconditions required to trigger the issue.
- Possible mitigations or fix suggestions, if available.

Do not include real credentials, production data, or other people's personal information. Maintainers will use a private channel to confirm validation details and repair progress after receiving the report.

## Areas of interest

- Authentication, session, token issuance, and tenant-isolation bypasses.
- Authorization, row filtering, column masking, or query-guard bypasses.
- SQL compilation, read-only enforcement, resource limits, or executor isolation issues.
- Unauthorized queries, data disclosure, or tampering with persisted content caused by model output.
- Disclosure of credentials, platform configuration, API keys, or user data.
- Code-execution risks in dependencies and build workflows.

Do not test systems or data you do not own before a vulnerability has been confirmed and coordination has been agreed.
