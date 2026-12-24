# Security policy

[中文](SECURITY.md) · [User guide](https://github.com/RoboQing/MediaAgent/blob/main/docs/README.en.md)

## Supported versions

| Version | Security fixes |
|---|---|
| 0.2.x | Yes |
| 0.1.x | Yes |
| Earlier development versions | No |

Security fixes ship in new patch releases. Use the deployment bundle or images from the latest stable GitHub release.

## Report a vulnerability

**Keep security issues out of public issues, discussions and pull requests.**

On this repository's **Security** page, choose **Report a vulnerability** to submit a private report on GitHub. Only you and the maintainers can see the report.

> Maintainers enable private reporting in **Settings → Code security → Private vulnerability reporting**. If the button is missing, open an issue asking for a private contact method. Omit all vulnerability details.

Please include as much of the following as possible.

- Affected version and deployment method, including whether you used the bundle or a source build and which Compose services are enabled.
- A description of the problem and potential impact.
- Steps to reproduce or a proof of concept.
- A suggested fix, if you have one.

Please leave real credentials, tokens and personal media files out of the report.

## What happens next

The maintainers check reproducibility and impact, prepare a fix on a private branch and publish a security advisory after releasing the fix. They will coordinate disclosure timing with you as needed and credit you in the advisory unless you prefer to remain anonymous.

## Scope

Examples of security issues include the following.

- Accessing MCP, goal MCP or the web app by bypassing authentication.
- Model output, a service response, a filename or an NFO file causing an unapproved write or file access outside configured storage.
- Integration credentials meant for `.env` or `private-input` appearing in logs, the database, chat history or model input.
- Overwriting, replacing or deleting a file without human approval.

Keep credentials out of chat. Messages are stored in the state database and sent to the model. Enter secrets using the private credential fields of a web proposal, `.env` or `mediaagent private-input` in a terminal.

See the [security model](docs/concepts/security-model.en.md) for trust boundaries. Anyone who can run Docker commands on the host or read the deployment directory already has administrator access. That access itself is outside the scope of vulnerability reports.
