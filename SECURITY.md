# Security and privacy

> **Unofficial third-party app.** This project is unofficial and independent. It is neither endorsed nor supported by
> Roberts Space Industries or Cloud Imperium Games.

## Reporting a problem privately
Found a security problem, or something that exposes a player's data? **Don't open a public issue.** Use
**Report a vulnerability** on this repository's [Security](https://github.com/NoPaycheque/SC-DataLink/security) page.
Only the maintainer sees the report. Please include what you found, how to reproduce it, and which version.

Everything else (bugs, questions, ideas): [issues](https://github.com/NoPaycheque/SC-DataLink/issues).

## What the maintainer does
CIG's Star Citizen Developer Terms and Licence (`app/sctelemetry/LICENSE`, section 5) apply because SC DataLink
connects to the game's telemetry. So:
- **Fix it promptly** and publish a signed update (the app updates itself; see [docs/releasing.md](docs/releasing.md)).
- **Tell RSI within 24 hours** of an actual or reasonably suspected compromise that puts players, RSI or the game at
  risk: privately through RSI Support, without live credentials. Contain it, keep evidence, and share what's known.
- **Replace any compromised key** at once (the release signing key never leaves the publisher's PC and never goes in
  the repository).
- **Use multi-factor authentication** on the GitHub account that publishes releases.

## What the app keeps
Everything stays on the player's PC; the README's [Your data](README.md#your-data) section lists what's kept, for how
long, and how to delete it. The game's telemetry never leaves the PC (and the player's own paired phone), and the
telemetry passphrase is never sent to any page, the group, or the logs.
