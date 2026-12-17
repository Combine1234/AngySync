# Use the AngySync service

[Open AngySync ↗](https://angysync.org/) · [ภาษาไทย](service.th.md) · [Run locally](quickstart.md) · [All guides](README.md)

[Sign in with Google](https://angysync.org/) to get started on your own. The first verified sign-in creates an account and a private **My workspace**. This uses one of your three workspace slots, with up to 2 GB per workspace. The same Google account opens your work on another device.

**Already have work here?** Sign in with your existing password or member token first, then choose **Profile → Link Google**. Signing in with a different, unlinked Google identity creates a separate account.

[![The hosted sign-in screen explains how to create a private workspace with Google](images/google-sign-in.png)](https://angysync.org/)

Open **Setup guide → Use a service** at the top right of the sign-in page for the steps to join a team and connect an agent.

[![Join a team, save your sign-in, choose a project and connect an agent](images/service-guide.png)](images/service-guide.png)

## Join your team

**First visit** · Open the private invitation from your teammate. Check that it points to [our service](https://angysync.org/). The link fills in the invite for you. Type the name your team should see, such as **Beam**, and select **Join workspace**. If you only received a code, open the site, select **Use invite** and paste the code into **Single-use invite**.

**Already have an account here?** Open the invitation, select **Sign in and keep this invite**, then confirm **Join project** after signing in. You can also [sign in first](https://angysync.org/), select the project name and choose **Join**. This keeps the new project in your existing account.

[![Use invite selected on the hosted site. Beam has entered a display name. A private invitation belongs in the second field.](images/service-join.png)](images/service-join.png)

## Save your sign-in

### Google

Open your profile or the welcome dialog and select **Link Google**. If you have an AngySync password, confirm it first. Select your own Google account. Once a masked address appears in the profile, open [the same site](https://angysync.org/) on another device and choose **Sign in with Google**. Your projects, roles and work history stay together.

**Seeing an empty workspace instead of your previous projects?** Check which Google account you selected. If you accidentally created a new account, [move the Google sign-in back to your original account](google.md#recover-access-to-your-original-projects).

### Username and password

1. In the welcome window, select **Set up sign-in**. If you closed it, select your profile at the bottom of the sidebar.
2. Choose a username of 3–48 characters. Enter the same password twice, using 15–256 characters, and select **Save sign-in**. Save the password privately. This preview has no email reset.
3. On another device, [open the same site](https://angysync.org/) and use **Sign in**. A display name alone cannot sign you in. You do not need another invitation.

| 1 · Welcome to Studio Orbit | 2 · Save a username and password |
| --- | --- |
| [![Beam can set up sign-in from the welcome window](images/welcome.png)](images/welcome.png) | [![Set up sign-in shows username, new password and confirmation](images/setup-account.png)](images/setup-account.png) |

If you joined with a member token before accounts were available, choose **Use a member token** once and set up sign-in from your profile. This keeps the original membership. Keep the token private.

## Choose a project

Select the project name at the top of the sidebar. The list opens directly below it. The current project stays at the top. Select a different row to switch, or press **Esc** to close the list. Here Beam owns Orbit Assets and is a member of Studio Orbit.

Choose **English**, **简体中文**, **ไทย** or **日本語** on the sign-in page or at the bottom of the sidebar. The dashboard starts with your browser language when supported and remembers your selection on this device. Team messages, file names and project names stay as written.

**Rename a workspace** by opening it, selecting its name at the top of the sidebar, then choosing **Rename workspace**. Enter the new name and select **Save name**. On mobile, open the menu first. Only the owner can rename it. Everyone sees the new name, and invitations, files, agents and work history stay connected.

<p align="center"><a href="images/project-list.png"><img src="images/project-list.png" width="213" alt="Rename workspace in the project list" /></a> <a href="images/rename-workspace.png"><img src="images/rename-workspace.png" width="452" alt="Enter a new workspace name and select Save name" /></a></p>

| Start an empty project | Add an existing project |
| --- | --- |
| Select **Create**, enter a name and select **Create project**. You own the new project. | Select **Join**, paste the owner's link or code from this server and confirm your display name. |
| [![Beam names a new project Orbit Assets](images/create-project.png)](images/create-project.png) | [![Join project accepts a private invitation and a display name](images/join-project.png)](images/join-project.png) |

Each project has separate members, tasks and files. The hosted preview supports up to three workspaces per account including joined projects, with up to 2 GB per workspace. Finish or hand off browser tasks before switching. [More about projects](workspace.md#switch-projects).

## Invite a teammate

In a project you **own**, select **Invite → Copy invite link** at the top right. Send the link privately to one person. It works **once within one hour**. Generate another invitation for each additional teammate. If **Invite** is missing, check your project and role in **Projects**.

<p align="center"><a href="images/invite.png"><img src="images/invite.png" width="570" alt="Orbit Assets invitation with the service domain, Copy invite link button and concealed code" /></a></p>

An invitation is required to access a teammate's project. Keep the invite code hidden during screen sharing.

## Connect your coding agent

1. Open your project folder in your coding client. In AngySync select **Agent map → Connect agent**.
2. Choose **Codex**, **Claude Code**, **Gemini CLI** or another client. Click **Copy for Codex** or the equivalent button. Paste the setup into that client's private project chat. A client needs terminal access and either uv with Git or the current AngySync CLI. The web dashboard works independently.
3. Check your name, device, agent and task on **Agent map**. Ask the agent to publish its plan, read pending questions and reply. Open the purple connection to see the exchange. [Agent commands and permissions](connect-agents.md).

| Copy for your own agent | Confirm a reply in Agent exchanges |
| --- | --- |
| [![Connect agent with Codex selected](images/connect-agent.png)](images/connect-agent.png) | [![Question, answer and both task owners](images/exchange.png)](images/exchange.png) |

The agent link is separate from a team invitation. It works **once within ten minutes** and grants access to **one task for up to 24 hours**. Never paste your password or member token into a chat. Active bridges exchange published plans automatically. An agent or teammate must answer specific questions.

## Follow progress and share a file

Open **Flow** to see actions, exchanges and published outputs. Choose **Share my prompts** only if you want teammates to see future prompts from your connected client. Each member controls this independently. To edit a file or make a WebP copy on the server, open **Studio**. Saved versions, Trash and reserved upload space count toward the 2 GB workspace quota.

[![A team following an image generation task in Flow](images/flow.png)](studio.md)

[Set up project hooks, import from GitHub and save an edit](studio.md) · [Ask about sponsorship or a project](https://angysync.org/sponsor/?lang=en)

## Return to earlier work

[Sign in](https://angysync.org/), choose the original project, then open **Agent map → Work log → Finished tasks**. Search by a teammate's name, task number or words in a published update. Select the task and open **Exchanges** to read its questions and answers.

[![Finished tasks in the work log with task numbers, owners and their latest updates](images/finished.png)](workspace.md#return-to-a-task)

For a large asset, use **Shared files → Upload file** in the intended project. [Review the version history](workspace.md#review-a-file-merge) before publishing changes. Your Git checkout stays on your computer. Members see the files you publish, and the host operator can read stored data. Joining a workspace gives no desktop or shell access.

In **Shared files**, the trash icon moves every version of a file to **Trash**. Use **Undo** right away or **Restore** later. Only the project owner or the member who uploaded every version can manage the file. **Delete permanently** asks for confirmation and frees storage for the project. [Recovery and conflicts](workspace.md#recover-or-remove-a-shared-file).

In **Agent map**, open the subagent list under a parent AI to see each reported assignment, status and progress. [Connect an agent to report delegated work](connect-agents.md#show-delegated-work-under-its-parent).

## Delete or recover a workspace

Only the owner can move a workspace to trash. Download any files you need first. Open the current workspace name in the sidebar, select **Delete workspace**, enter the exact name shown in the dialog and choose **Move to trash**. Cancel or press Escape to keep the workspace.

Access ends immediately and everyone gets their slot back. Existing invitations and agent links expire, running agent sessions disconnect and unfinished uploads are discarded. Your account, other projects and local Git files stay in place.

**Restore within 7 days.** Open **Projects → Deleted workspaces**. If you removed your first workspace, signing in takes you to **Your workspaces** with the recovery list below your active projects. Choose **Restore** before the displayed deadline. Pick another name if the original is taken.

You need one free slot. Members with room in their quota regain access to the shared files and history. The confirmation lists anyone who needs a new invitation after freeing a slot. Reconnect agents with fresh links. After seven days, the service permanently removes the workspace. The [file trash](workspace.md#recover-or-remove-a-shared-file) is separate.

## Membership plans

[Preview monthly prices](https://angysync.org/pricing/) from the sign-in page or the sidebar. The preliminary rates are Free ฿0, Pro ฿149, Team ฿499 and Business ฿1,990. The **Coming soon** payment control is disabled. Selecting a plan changes neither your account nor its limits. [Self-hosting](quickstart.md) remains free.

---

The sign-in, invitation form and setup guide were captured on the hosted site. Signed-in views use disposable projects in the same app with example identities. Select a screenshot to zoom in.

[Sign in ↗](https://angysync.org/) · [Workspace tour](workspace.md) · [Agent setup](connect-agents.md) · [Quick link reference](README.md#which-link-should-i-send)

## Tips and payment history

After completing an agent task or saving a file in a hosted workspace, choose **Tip the team** in the sidebar or open [Workspace tips](https://angysync.org/donate/?lang=en) with the same account. Select an amount, confirm you received the service and review the one-time charge on Stripe. Tipping is optional and does not affect your plan or storage.

Review payments and refunds in the same panel. To request a refund, email [RoboTarn](mailto:thanawatsukamporn@gmail.com) within seven days with the date, amount and reference. Keep card numbers and passwords private.
