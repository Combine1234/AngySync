# Sign in with Google

[Hosted service](service.md) · [ภาษาไทย](service.th.md#google) · [Self-hosting](provider.md) · [Browser API](api.md#optional-google-sign-in)

Google is an optional way back into an **existing AngySync membership**. Each server has its own accounts. Google sign-in cannot create a workspace, accept an invitation on your behalf or change your role.

## Link your account

1. **New here?** Open your private invitation, choose a display name and select **Join workspace**. **Already a member?** Open the same server using your current password or private member token. Keep the membership that contains your work.
2. Select **Link Google** in the welcome window or your profile. If you have an AngySync password, confirm it first. Choose your own Google account in the Google popup.
3. Look for the check mark and masked address in your profile. On a second device, open the same server and choose **Sign in with Google**. Check the project list and **Work log**.

| After accepting an invitation | Returning on another device |
| --- | --- |
| [![Link Google in the welcome panel](images/google-link-invited.png)](images/google-link-invited.png) | [![Google and password options on the sign-in screen](images/google-sign-in.png)](images/google-sign-in.png) |

Screenshots show a local test workspace with example identities. The button appears only at the address configured by your operator.

**Received another invitation?** When signed out, open it and choose **Sign in and keep this invite**. Sign in with your existing account and confirm **Join project**. The original code stays in page memory until you leave or reload the page. Reopen the invitation if you closed the tab.

## Change your sign-in method

- **No link yet** means you need to enter with an invitation or an existing sign-in method, then link Google in your profile. An identical email address never merges accounts.
- **Already linked** means either the membership or the Google identity has a link. Sign in with the original method to review it. Ask the project owner before joining again under a different identity.
- **No Google button** means the operator has not enabled it at this address, or the browser could not load Google. Check the exact hostname and allow the Google account popup. Password and member-token sign-in work independently.
- **Changing Google accounts** requires a backup password. Choose **Set up sign-in** if necessary. Select **Unlink Google** and confirm your current password. All browser sessions end. Return with your password and link the new account.

<p align="center"><img src="images/google-linked-profile.png" alt="A masked Google account, the Unlink Google button and password settings in a private profile" width="452" /></p>

## Configure your own host

Only the server operator does this. People using a managed service skip this section.

1. Choose a stable HTTPS origin. In [Google Auth Platform](https://console.cloud.google.com/auth/clients), select your project, complete **Branding** and **Audience**, and add the team's test users if you use a testing audience.
2. Create an OAuth client of type **Web application**. In **Authorized JavaScript origins**, enter the exact origin, such as `https://team.example.org`. Include a non-default port where applicable. Omit any path, query and trailing slash. The popup sends its result to a JavaScript callback. No redirect URL or client secret is needed. See [Google's web client setup](https://developers.google.com/identity/gsi/web/guides/get-google-api-clientid).
3. Create `google.json` beside `workspace.sqlite` in the private data directory. For `angysync host` the default is `~/.angysync/host/data/`. For `angysync serve` use the directory passed to `--data`. With the supplied container use `/data` inside the persistent volume. Replace both sample values.

```json
{
  "origin": "https://team.example.org",
  "client_id": "1234567890-example.apps.googleusercontent.com"
}
```

4. Save only these two fields. Keep the file writable only by the operator. Refresh the sign-in page. Configuration changes take effect without restarting AngySync. Check `GET /v1/auth/google` on that exact origin. Expect `{"enabled":true,"invite_only":true}`. This confirms local configuration. Verify Google registration separately by linking an invited test user and signing in from another browser.
5. For local development, register the corresponding loopback origin with Google, for example `http://localhost:8844`. Use that exact address in the configuration and browser. One deployment accepts one configured origin at a time. Remove `google.json` to stop new Google sign-ins. Before disabling Google, help Google-only members add a password from their profile.

A reverse proxy must preserve the public `Host` and `Origin`, cookies and AngySync headers. It must allow Google Identity Services in the button frame. The server needs outbound HTTPS to Google's signing keys. The main workspace does not load the Google SDK. An unconfigured installation makes no Google requests.

## What is stored

The browser uses Google's [Sign in with Google button](https://developers.google.com/identity/gsi/web/guides/display-button). The provider [verifies the signed ID token](https://developers.google.com/identity/gsi/web/guides/verify-google-id-token), checks the one-use request against the browser and membership, and uses a digest of the stable Google subject to find the member. It stores a masked email hint for the private profile. It discards the Google ID token. The app requests no Drive or Gmail access.

Browser sessions last up to seven days, with twelve active sessions per membership. Password changes and **Sign out all devices** end the same sessions. CLI keys and paired agent tasks retain their own lifetimes. Protect the server database, backups and original member credentials.
