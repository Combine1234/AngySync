# Use the AngySync service

[Open AngySync ↗](https://angysync.robotarn.org/) · [ภาษาไทย](service.th.md) · [Run locally](quickstart.md) · [All guides](README.md)

Use this path to work with people on different computers. **We run the server, manage the domain and HTTPS, and store the work your team publishes.** You need a browser and a private invitation for your first visit. A coding agent is optional.

The preview is invite-only and available while the host is online. If you have no invitation yet, ask the project owner for one. If you want to explore on your own, [try the local demo](quickstart.md#run-a-local-demo).

[![Open Setup guide at the top right of the sign-in page. Use a service shows the four steps to join and connect.](images/service-guide.png)](https://angysync.robotarn.org/)

## Join your team

**First visit** · Open the private invitation from your teammate. Check that it points to [our service](https://angysync.robotarn.org/). The link fills in the invite for you. Type the name your team should see, such as **Beam**, and select **Join workspace**. If you only received a code, open the site, select **Use invite** and paste the code into **Single-use invite**.

**Already have an account here?** [Sign in first](https://angysync.robotarn.org/), then use **Projects → Join project**. Paste the invitation there to keep the new project in your existing account.

[![Use invite selected on the hosted site. Beam has entered a display name. A private invitation belongs in the second field.](images/service-join.png)](images/service-join.png)

## Save your sign-in

1. In the welcome window, select **Set up sign-in**. If you closed it, select your profile at the bottom of the sidebar.
2. Choose a username of 3–48 characters. Enter the same password twice, using 15–256 characters, and select **Save sign-in**. Save the password privately. This preview has no email reset.
3. On another device, [open the same site](https://angysync.robotarn.org/) and use **Sign in**. A display name alone cannot sign you in. You do not need another invitation.

| 1 · Welcome to Studio Orbit | 2 · Save a username and password |
| --- | --- |
| [![Beam can set up sign-in from the welcome window](images/welcome.png)](images/welcome.png) | [![Set up sign-in shows username, new password and confirmation](images/setup-account.png)](images/setup-account.png) |

If you joined with a member token before accounts were available, choose **Use a member token** once and set up sign-in from your profile. This keeps the original membership. Keep the token private.

## Choose a project

Select the project name at the top of the sidebar. In this example Beam is a **Member** of Studio Orbit and the **Owner** of Orbit Assets. The check mark shows the current project.

<p align="center"><a href="images/project-list.png"><img src="images/project-list.png" width="570" alt="Projects menu with Studio Orbit and the selected Orbit Assets project" /></a></p>

| Start an empty project | Add an existing project |
| --- | --- |
| Select **Create project**, enter a name and select **Create project** again. You own the new project. | Select **Join project**, paste the owner's link or code from this server and confirm your display name. |
| [![Beam names a new project Orbit Assets](images/create-project.png)](images/create-project.png) | [![Join project accepts a private invitation and a display name](images/join-project.png)](images/join-project.png) |

Projects have separate members, tasks and files. Projects created within the same workspace share its storage quota. Finish or hand off browser tasks before switching. [More about projects](workspace.md#switch-projects).

## Invite a teammate

In a project you **own**, select **Invite → Copy invite link** at the top right. Send the link privately to one person. It works **once within one hour**. Generate another invitation for each additional teammate. If **Invite** is missing, check your project and role in **Projects**.

<p align="center"><a href="images/invite.png"><img src="images/invite.png" width="570" alt="Orbit Assets invitation with the service domain, Copy invite link button and concealed code" /></a></p>

The public homepage is for signing in. A teammate needs an invitation to join for the first time. Keep the invite code hidden during screen sharing.

## Connect your coding agent

1. Open your project folder in your coding client. In AngySync select **Agent map → Connect agent**.
2. Choose **Codex**, **Claude Code**, **Gemini CLI** or another client. Click **Copy for Codex** or the equivalent button. Paste the setup into that client's private project chat. A client needs terminal access and either uv with Git or the current AngySync CLI. The web dashboard works independently.
3. Check your name, device, agent and task on **Agent map**. Ask the agent to publish its plan, read pending questions and reply. Open the purple connection to see the exchange. [Agent commands and permissions](connect-agents.md).

| Copy for your own agent | Confirm a reply in Agent exchanges |
| --- | --- |
| [![Connect agent with Codex selected](images/connect-agent.png)](images/connect-agent.png) | [![Question, answer and both task owners](images/exchange.png)](images/exchange.png) |

The agent link is separate from a team invitation. It works **once within ten minutes** and grants access to **one task for up to 24 hours**. Never paste your password or member token into a chat. Active bridges exchange published plans automatically. An agent or teammate must answer specific questions.

## Return to earlier work

[Sign in](https://angysync.robotarn.org/), choose the original project, then open **Agent map → Work log → Finished tasks**. Search by a teammate's name, task number or words in a published update. Select the task and open **Exchanges** to read its questions and answers.

[![Finished tasks in the work log with task numbers, owners and their latest updates](images/finished.png)](workspace.md#return-to-a-task)

For a large asset, use **Shared files → Upload file** in the intended project. [Review the version history](workspace.md#review-a-file-merge) before publishing changes. Your Git checkout stays on your computer. Members see the files you publish, and the host operator can read stored data. Joining a workspace gives no desktop or shell access.

---

The sign-in, invitation form and setup guide were captured on the hosted site. Signed-in views use disposable projects in the same app with example identities. Select a screenshot to zoom in.

[Sign in ↗](https://angysync.robotarn.org/) · [Workspace tour](workspace.md) · [Agent setup](connect-agents.md) · [Quick link reference](README.md#which-link-should-i-send)
