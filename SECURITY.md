# Security policy

## Report privately

Use [Report a vulnerability](https://github.com/strmt7/ha-spectrum-sentinel/security/advisories/new)
to contact the repository maintainers through GitHub's private reporting path.
Include the affected component, version or commit, Home Assistant version,
installation mode, observed impact, and steps or fixtures that use synthetic
measurements. Use ordinary GitHub issues for non-security compatibility bugs.

Do not include collector keys, Home Assistant credentials, IP addresses, device
identifiers, backups, raw radio captures, or unredacted logs. If you cannot use
the private form, open a public issue asking for a private contact without
posting the finding itself.

## Deployment scope

- The collector key authorizes measurement submission, not Home Assistant
  sign-in or administration. Use a high-entropy key only for this integration.
  Keep it out of source control, URLs, shell history, and public reports.
- Use TLS for collector traffic, restrict reachability to the intended
  collectors, and separate radio capture privileges from Core. Do not expose
  the measurement endpoints directly to untrusted networks.
- Rotate or disable the collector key in integration options if it is exposed.
  Measurement ingestion pauses while Core replaces the previous runtime. The
  updated key must also be installed on each authorized collector. Confirm
  reporting has resumed; add no exception for an old credential.
- Treat Home Assistant backups and explicitly exported evidence as sensitive.
  Absence of a report is not evidence of a clear RF band. Do not use this
  integration as the only basis for a security or safety decision.

See the [candidate verification and promotion gates](docs/release-readiness.md)
for the scope of software, OCI, and field qualification.
