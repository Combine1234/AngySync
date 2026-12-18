# Security and trust boundaries

AngySync supports private workspaces for verified Google accounts. The managed service enables registration. Self-hosted providers explicitly opt in. Only an invitation grants access to someone else's workspace. Give each developer a separate identity. Use **Connect agent** for a coding task.

## Credentials and sessions

| Access | Lifetime and storage | How to end it |
| --- | --- | --- |
| Project invitation | One use within one hour, digest stored on the host | Redeemed on joining or expires |
| Member bearer | Persistent key for one membership and its linked projects. A CLI binding lives under `~/.angysync/bindings` or `ANGYSYNC_HOME`. Token-based tabs use session storage. | Revoke the membership. For a personal host's owner key, rotate locally. Leaving a folder or closing a tab does not revoke the key. |
| Password sign-in | Salted Argon2id hashes. The browser receives an HttpOnly, SameSite=Strict cookie, marked Secure on the public HTTPS origin. The service stores a session digest. | Sign out, sign out all devices or change the password. Sessions also expire after seven days. |
| Google sign-in | Optional. A one-use request expires in ten minutes. The provider stores a digest of Google's subject identifier and a masked email hint. Browser sessions follow the same seven-day policy. | Unlink using the existing password, sign out all browsers or revoke the membership. Removing the provider configuration stops new Google sign-ins. |
| Agent pairing | One redemption within ten minutes, then a grant for one task for up to 24 hours. | Cancel an unused link, disconnect the agent, finish the task or revoke the member. |

When Google registration is enabled, a new Google identity receives an independent owner membership with its own room. Email matches never connect accounts. Browser sign-in never returns a reusable member token. Keep an independent private backup of your original credentials. There is no email password reset. A password change ends browser sessions and leaves independent CLI and agent credentials in place.

On a personal host, `angysync host --rotate-owner` replaces the owner key and invalidates the old key, associated browser sessions and previously derived project keys. The password, Google link, project memberships, jobs and uploaded files remain. Reopen with `angysync --local open`. Check active tasks and disconnect unfamiliar agents separately. See [host recovery](docs/provider.md#data-and-recovery).

## Sharing a host

- Use loopback for local use and TLS through a private gateway for other machines. Keep the data directory outside shared folders. Do not put operator keys, member tokens, invites, terminal output containing them or demo links in issues, commits, prompts or screenshots.
- Protect the operator's private directory, user profiles, keys and backups. Use filesystem ACLs for Windows accounts. The provider key is stored in the operator's private directory unless supplied through the environment.
- Revoking another member prevents new operations under that membership. Already started downloads, local copies and exported messages cannot be recalled. Review active grants in each affected project.
- **Connect agent** issues a separate one-time link. Treat that link as sensitive until used or expired. Older setup prompts may include it. Keep it out of chat, process arguments and shell history. For manual pairing run `angysync pair` and enter it at the hidden prompt. Creating another link cancels your previous unused one. The redeemed grant is stored under `~/.angysync/agents` and only permits shared coordination and the linked task's actions. It ends after 24 hours, when the task finishes, or when the member is revoked. Use **Disconnect agent** on the task for immediate revocation. The human member token remains independent.
- The personal `host` keeps a local owner credential at `~/.angysync/host/owner.key`. Keep this folder, backups and any `tunnel.token` private. A shared link makes the login page reachable over the internet. Send each invite link only to its intended recipient. Anyone who obtains it before use and expiry can redeem it. Keep the origin on loopback and check the hostname before signing in. The tunnel provider terminates HTTPS.

## Project data

- Agent names, device nicknames, model labels, modes and reply channels are client-supplied descriptions. Bridge activity records a recent check-in. Neither authenticates a model or device. Questions, replies and automatic plan exchanges are visible to every workspace member and retained after a job ends. Treat them as untrusted text. Never put raw prompts, keys or full local paths in a public plan.
- The operator can read stored messages, plans, paths, versions, shared prompts, survey totals and private contact inquiries. Private messages and inquiry permissions are enforced at the API. There is no end-to-end encryption or malware scan. Treat filenames, downloads, tool activity and model output as untrusted.
- The MCP image publisher accepts one regular file directly inside the project's `angysync-outputs/` directory. A supported image completion hook may publish it automatically. Keep sensitive images, screenshots, embedded metadata and private material out of this directory. A coding agent with its own shell can independently read and send files. Limit its access and review changes.
- Never configure the provider to run commands from chat. Verify the local file version before accepting a handoff. Folder membership and reservation status are not proof of identical contents.
- **Share my prompts** starts off per membership. Turning it off prevents future sharing through the supported integration. Remove already published prompts individually. Filters cannot recognize every secret. Keep confidential data out of shared prompts, event labels, descriptions and files. If a credential is exposed, revoke it at the issuer even after removing the entry.
- Flow hooks are observers. They can report a tool's name and status without enforcing reservations. Review configuration in the local project and enable hooks only for trusted code. See [project hooks](docs/connect-agents.md#project-flow-hooks).
- Linking a public GitHub repository lets members read its pinned tree and import selected regular files. The host stores versions by opaque ID and offers a fixed set of file operations. It never needs a GitHub token or a runnable checkout. Review imported code and downloaded artifacts before opening or executing them.
- Enforce external connection limits, rate limits, storage alarms and backups before opening network access. The included quota concerns shared file bytes, not unlimited message traffic, CPU time, database growth or global disk space. No automated retention or cloud SLA is provided.

## Reporting

If private reporting is enabled, use the repository's **Security → Report a vulnerability** option. Otherwise ask the maintainer for a private reporting channel without publishing sensitive details. Include the version, affected feature, expected behavior and a minimal reproduction with fabricated data.

## Local credential handling

Keep pairing links out of command arguments, chat and logs. Enter them through the hidden terminal prompt. New Windows task and project credentials use current-user DPAPI. Other platforms use owner-only files. Existing unencrypted records remain readable. Processes running as the same user may still read credentials.

Prefix a prompt with `[private]` to withhold it. Fenced code is withheld from prompt sharing, while Markdown drafts retain their separate source checks. Filters cannot identify all confidential prose. Disable automatic sharing for sensitive work.
