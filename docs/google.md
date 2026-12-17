# Sign in with Google

[Hosted service](service.md) · [ภาษาไทย](service.th.md#google) · [Self-hosting](provider.md) · [Browser API](api.md#optional-google-sign-in)

On the [managed service](service.md), choose **Sign in with Google**. On your first verified sign-in, AngySync creates an account and a private **My workspace**. This counts as one of the three hosted workspaces. You are the only member until you invite someone. Each server manages its own accounts.

If you already have work under a password or member token, link Google from that account first. A new Google identity opens a separate workspace, even if the email looks familiar. Google sign-in never enrolls you in someone else's project.

## Link your account

1. **Joining a team by invitation?** Open the private link, choose a display name and select **Join workspace**. **Already a member?** Open the same server using your current password or private member token. Keep the membership that contains your work.
2. Select **Link Google** in the welcome window or your profile. If you have an AngySync password, confirm it first. Choose your own Google account in the Google popup.
3. Look for the check mark and masked address in your profile. On a second device, open the same server and choose **Sign in with Google**. Check the project list and **Work log**.

| After accepting an invitation | Returning on another device |
| --- | --- |
| [![Link Google in the welcome panel](images/google-link-invited.png)](images/google-link-invited.png) | [![Google and password options on the sign-in screen](images/google-sign-in.png)](images/google-sign-in.png) |

The welcome panel shows a test workspace. The sign-in screen shows the managed service. The Google button appears only at the address configured by your operator.

**Received another invitation?** When signed out, open it and choose **Sign in and keep this invite**. Sign in with your existing account and confirm **Join project**. The original code stays in page memory until you leave or reload the page. Reopen the invitation if you closed the tab.

## Recover access to your original projects

If **My workspace** is empty, check that you chose the Google account you linked before. If you signed in with a new Google identity, your original projects are still under your previous sign-in.

1. Confirm you can still open the original account with its password or member token in a separate browser.
2. In the new account, choose **Set up sign-in** and save a username and password. You can use them later to return to any work you saved there.
3. Choose **Unlink Google** in the new account and confirm its password. This ends the browser sessions for that account.
4. Return to the original account and choose **Profile → Link Google**. Select the Google account you just unlinked. Files and projects remain separate.

## Change your sign-in method

- **No link yet** can appear on a self-hosted server that requires invitations. Join with an invitation or sign in with your current method, then link Google in your profile.
- **Already linked** means either the membership or the Google identity has a link. Sign in with the original method to review it. Ask the project owner before joining again under a different identity.
- **No Google button** means the operator has not enabled it at this address, or the browser could not load Google. Check the exact hostname and allow the Google account popup. Password and member-token sign-in work independently.
- **Changing Google accounts** requires a backup password. Choose **Set up sign-in** if necessary. Select **Unlink Google** and confirm your current password. All browser sessions end. Return with your password and link the new account.

<p align="center"><img src="images/google-linked-profile.png" alt="A masked Google account, the Unlink Google button and password settings in a private profile" width="452" /></p>

## Configure your own host

This section is for an operator integrating a separate browser client with the [authentication API](api.md#optional-google-sign-in). The public Core package provides the API. The AngySync website is deployed separately. People using the managed service can skip this section.

1. Choose a stable HTTPS origin. In [Google Auth Platform](https://console.cloud.google.com/auth/clients), select your project, complete **Branding** and **Audience**, and add the team's test users if you use a testing audience.
2. Create an OAuth client of type **Web application**. In **Authorized JavaScript origins**, enter the exact origin, such as `https://team.example.org`. Include a non-default port where applicable. Omit any path, query and trailing slash. The popup sends its result to a JavaScript callback. No redirect URL or client secret is needed. See [Google's web client setup](https://developers.google.com/identity/gsi/web/guides/get-google-api-clientid).
3. Create `google.json` beside `workspace.sqlite` in the private data directory. For `angysync host` the default is `~/.angysync/host/data/`. For `angysync serve` use the directory passed to `--data`. With the supplied container use `/data` inside the persistent volume. Replace both sample values.

```json
{
  "origin": "https://team.example.org",
  "client_id": "1234567890-example.apps.googleusercontent.com"
}
```

4. Save these two fields. Keep the file writable only by the operator. By default, Google sign-in works for linked members only. Check `GET /v1/auth/google` on your configured origin for `{"enabled":true,"invite_only":true}`.
5. To allow anyone who can authenticate with your configured Google client to start a private workspace, create an empty `google-signup.enabled` file beside `google.json`. The status changes to `{"enabled":true,"invite_only":false}`. Removing that file stops new registrations while linked accounts keep working. Refresh the page after changes. No restart is needed. Set storage limits and monitor free space before opening registration.
6. For local development, register the corresponding loopback origin with Google, for example `http://localhost:8844`. Use that exact address in the configuration and browser. Remove `google.json` to stop new Google sign-ins. Before disabling Google, help Google-only members add a password from their profile.

When moving domains, add both exact HTTPS origins to the same Google Web client. Set `origin` to the new address and optionally add `"additional_origins": ["https://old.example.org"]` to the same JSON object during the transition. Each address must be unique, with no path or wildcard. Sign in again on the new domain. Accounts remain linked to the same Google identity, while browser cookies and single-use challenges remain specific to each origin. Remove the old entry when the transition is complete. Local HTTP development uses a single loopback origin.

A reverse proxy must preserve the public `Host` and `Origin`, cookies and AngySync headers. It must allow Google Identity Services in the button frame. The server needs outbound HTTPS to Google's signing keys. The main workspace does not load the Google SDK. An unconfigured installation makes no Google requests.

## What is stored

The browser uses Google's [Sign in with Google button](https://developers.google.com/identity/gsi/web/guides/display-button). The provider [verifies the signed ID token](https://developers.google.com/identity/gsi/web/guides/verify-google-id-token), checks the one-use request against the browser and membership, and uses a digest of the stable Google subject to find the member. A new workspace uses the given name from Google as its member label when available, with a generic nickname as fallback. It stores a masked email hint for the private profile. It discards the Google ID token. The app requests no Drive or Gmail access.

Browser sessions last up to seven days, with twelve active sessions per membership. Password changes and **Sign out all devices** end the same sessions. CLI keys and paired agent tasks retain their own lifetimes. Protect the server database, backups and original member credentials.
