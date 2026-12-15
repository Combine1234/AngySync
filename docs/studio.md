# Follow a task from the first prompt to the saved file

[ภาษาไทย](studio.th.md) · [Join the service](service.md) · [Start a local host](quickstart.md) · [Agent setup](connect-agents.md)

A designer asks for a launch cover. Their agent publishes a PNG. A teammate opens that exact version, makes a WebP copy on the host and downloads it for the website. Both people can follow the work without forwarding a chat transcript.

## Follow a task in Flow

Open **Flow** in the workspace sidebar. Filter by member, task or activity type. Pick **Images** to find a generated asset, or **Agent exchanges** to see a question and its reply. Use **Older events** to page back and **Back to live** to resume updates.

[![A launch task in Flow with a shared prompt, image generation progress and a published cover](images/flow.png)](images/flow.png)

The source tells you who recorded the step. The host can confirm a saved version or a transformation. An agent reports the steps and percentages it knows about. An image event can mark work in progress before a file exists. Select a published image or file to open its version in Studio.

[See Flow on a phone](images/flow-mobile.png) · [Trace an owner and device on the agent map](workspace.md#follow-an-exchange)

## Choose what to share

1. In **Flow**, choose **Connect agent**. Select the coding client, enable **Add project Flow hooks** and copy the setup into the private project chat. Review the local changes before enabling the hooks. If the task is already paired, [add hooks to the project](connect-agents.md#project-flow-hooks).
2. To publish your own future prompts, switch on **Share my prompts** and confirm **Enable sharing**. The switch starts off. Each member decides separately in each workspace. Leave it off to share tool activity without the prompt text.
3. Turn it off before entering anything private. To remove an earlier entry, choose **Remove prompt → Remove from Flow** on your own prompt. This does not erase copies someone has already seen or saved.

| Choose an integration | Decide whether to share prompts |
| --- | --- |
| [![Connect agent with project Flow hooks](images/flow-hooks.png)](images/flow-hooks.png) | [![Confirmation before sharing future prompts in this workspace](images/flow-opt-in.png)](images/flow-opt-in.png) |

Automatic capture depends on the events your coding client sends. Flow does not publish past chats, internal model reasoning, command arguments or full tool results. Common secret patterns are filtered, but the filter can miss private text. Everyone in the workspace and the host operator can read published content.

**To share the cover**, have the agent save an approved image as `angysync-outputs/cover.png` inside the paired project. A supported image tool can publish it automatically when its completion event includes the saved path. Otherwise ask the agent to call `publish_image_output` with its job ID and `cover.png`. Choose a fresh filename for each output. The host stores the file under `outputs/task-<number>/`. The coding client supplies the image generator.

## Bring a file in from GitHub

1. As the workspace owner, open **Studio → Link GitHub**. Enter a public repository URL or `owner/repository`. Leave the branch empty to use the default. Choose **Read repository**.
2. In **GitHub**, check the pinned commit and search for a file. Any member can select a regular file and choose **Import file**. Review the version warning if that path already exists.
3. Choose **Workspace** to open the saved copy. The editor links back to the source commit. Owners can **Check for updates**, change the source or disconnect it. Saved workspace versions remain available.

| Connect the source | Import a file |
| --- | --- |
| [![Repository and optional branch fields](images/link-git.png)](images/link-git.png) | [![Pinned commit and GitHub files available to import](images/git-browser.png)](images/git-browser.png) |

The source is read-only. Only selected files are imported. To bring a change back into Git, **Download** the version, review the diff in your checkout and use your usual commit and review process. For private repositories, upload only the files you are allowed to share. Leave access tokens out of the URL.

The browser lists compatible regular files in a complete tree of up to 5,000 entries. Imports are limited to 8 MiB per file. GitHub rate limits can interrupt a request. For larger assets use [Shared files](quickstart.md#share-a-large-file).

## Save a version another person can open

Open **Studio → New file**, enter a relative path such as `release/manifest.json` and select **Create file**. For an existing file, make a change and select **Save version** or press **Ctrl+S** or **⌘S**. Use **Link saves to my task** to associate the result with an active task in Flow.

[![Workspace file list beside a versioned text editor, task selector and save controls](images/studio.png)](images/studio.png)

Your teammate can open the saved version from the same workspace immediately. Unsaved typing stays in your tab. If another member saved first, your draft stays open. Use **Save a copy** with a new path to preserve both edits. Choose **Open latest** to inspect their changes after saving your draft.

| Review an older version | Process a file on the host |
| --- | --- |
| [![File history with a prior version selected](images/studio-versions.png)](images/studio-versions.png) | [![Choose a transformation and output path before running it](images/process.png)](images/process.png) |

Select **Versions** for history. To transform a saved input, select **Process**, choose an operation and give the result a different path from the input. **Run and save** publishes the result. For the launch cover, choose **Convert to WebP** and keep a separate output path to preserve the PNG.

| Input | Available operations | Limits |
| --- | --- | --- |
| UTF-8 text | Edit, normalize line endings to LF, format JSON, convert CSV to JSON | 256 KiB per text input. CSV needs unique headers and supports up to 150 columns and 20,000 data rows. |
| PNG, JPEG, WebP, GIF | Preview, make a PNG thumbnail, convert to WebP | 8 MiB, 16 megapixels and 16,384 pixels per side. Processing uses the first frame. |
| Larger or binary assets | Upload, version, download | Available workspace space and transfer limits |

On the hosted service, one account can use **three workspaces** including the home workspace and memberships it joins. Each workspace has **2 GB** (2,000,000,000 bytes). Versions, files in Trash and reserved upload bytes count toward it. [Review recovery options](workspace.md#recover-or-remove-a-shared-file) before permanent deletion. Self-hosted operators can choose a [storage policy](provider.md#storage-policy).

Studio runs the listed operations on stored files. You keep your own Git checkout, coding client and runtime. There is no shell, desktop access, background folder mirror or automatic push to GitHub.

The screenshots use a disposable workspace with example identities and files. Select a screenshot for full size.
