# Security and trust boundaries

AngySync 0.1 is a preview for small, trusted teams. Do not deploy it as an open public hosting service. The owner controls invitations and revocation. Each member token is a credential for that entire membership, including private messages, jobs and shared artifacts. Give each developer their own membership. For an isolated bot identity, create a separate member.

- Use loopback for local use and TLS through a private gateway for other machines. Keep the data directory outside shared folders. Do not put operator keys, member tokens, invites, terminal output containing them or demo links in issues, commits, prompts or screenshots.
- New issued credentials are returned once. Member and invitation tokens are stored as digests on the server. The provider key is stored in the operator's private directory unless supplied via environment. Local clients store member tokens under the current user's `~/.angysync/bindings`, or `ANGYSYNC_HOME`. Protect the user profile and its backups. Use filesystem ACLs for Windows accounts. The web client uses session storage. Signing out or leaving a folder does not revoke a token.
- The owner can revoke another member. Revocation prevents new authenticated operations. Already started downloads, local copies and exported messages cannot be recalled. There is no self-service owner recovery or token rotation in this release.
- The server stores chat, plans, relative paths, transfer metadata and explicitly uploaded file bytes. The operator can read them. Private messages enforce API visibility, not end-to-end encryption. The service does not scan uploads for malware. Treat all downloads, filenames, peer messages and model output as untrusted.
- The MCP bridge does not expose an upload or execution tool. A model with its own shell access could independently read or send files. Do not give untrusted agents access to secrets. Use normal sandboxing, protected branches, review and tests. A cooperative reservation cannot prevent all writes.
- Never configure the provider to run commands from chat. Verify the local file version before accepting a handoff. Folder membership and reservation status are not proof of identical contents.
- Enforce external connection limits, rate limits, storage alarms and backups before opening network access. The included quota concerns shared file bytes, not unlimited message traffic, CPU time, database growth or global disk space. No automated retention or cloud SLA is provided.

## Reporting

If private reporting is enabled, use the repository's **Security → Report a vulnerability** option. Otherwise ask the maintainer for a private reporting channel without publishing sensitive details. Include the version, affected feature, expected behavior and a minimal reproduction with fabricated data.
