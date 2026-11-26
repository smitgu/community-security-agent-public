# Contributing

## Scope

- In scope: the triage core, the server and web interface, the agent definitions and skills, the sample
  organizations and scenarios, tests, and documentation.
- Current target: local evaluation with the sample organizations and public information.
- Out of scope: production deployment, multi-tenant authentication, and real
  confidential or regulated data.

Open an issue first for large changes, new external services, or changes to data
boundaries. To propose a direction, add an idea to [`docs/plan.md`](docs/plan.md).

## Review focus

- Correctness and clear scope
- Security, privacy, secrets, and external data flows
- Compatibility of the API, the stored files, and the agent harness profiles
- Relevant tests or manual verification
- Documentation for changed setup or behavior

Do not commit credentials, local data folders, or real incident or organization data.
Report security-sensitive findings privately, as [`SECURITY.md`](SECURITY.md) describes.

## Pull requests

1. Branch from `main` and keep each PR focused on one change.
2. Run only the checks relevant to the change ([`docs/TESTING.md`](docs/TESTING.md)).
3. Update `README.md` or the guides in `docs/` when needed.
4. Link an issue when applicable, and describe the change, verification, and
   known limitations.
5. Include screenshots for visible UI changes.

Releases are prepared in the maintainers' working repository. An accepted pull request is applied
there with its author's credit and reaches `main` with the next release.
