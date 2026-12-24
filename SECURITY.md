# Security policy

BirthdAI is intended for private, single-organization deployments. The actively
maintained development branch is `develop`. Security reports are welcome.

## Reporting a vulnerability

Please contact the [repository owner](https://github.com/diabolic0491) through a
private contact method they make available, and ask for a private reporting
channel if needed. Do not post exploit details, credentials, Telegram data,
employee information, database dumps or screenshots containing personal data in
public issues, pull requests, or discussions.

A useful report identifies the affected version/commit, the affected component,
the potential impact, and a concise description reproducible with synthetic data
in an isolated local test environment. Redact secrets and personal information.
Please do not test against an organization's deployment without its explicit
authorization, access another user's data, or send real messages during testing.

The maintainer can review the report, assess a fix and coordinate disclosure.
No guaranteed response time or third-party certification is claimed.

## Deployment and testing

- Keep bot tokens, database credentials and real employee records out of Git.
- Use separate test bots and synthetic databases for testing.
- Keep production authorization checks active; do not expose the database or
  development-only preview server publicly.
- Apply dependency and security updates after validated CI and deployment review.

See [operations guidance](docs/OPERATIONS.md) for backup and restoration and
[Mini App setup](docs/MINI_APP_RUN.md) for isolated testing.
