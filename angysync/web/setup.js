import { t } from "./i18n.js";
import { $, button, commandRow, connectCommand, el, icon, modal } from "./ui.js";

function step(number, title, description, command) {
  const entry = el("section", "setup-step");
  const heading = el("strong");
  heading.append(el("span", "mono", String(number).padStart(2, "0")), title);
  entry.append(heading, el("p", "small", description));
  if (command) entry.append(commandRow(command));
  return entry;
}

function serviceSteps() {
  return [
    el(
      "p",
      "setup-intro",
      t(
        "When Google signup is available, sign in to create your own private workspace. Joining someone else's workspace requires their invitation.",
      ),
    ),
    step(
      1,
      t("Join your team"),
      t(
        "Open the owner's invite link, choose a display name and select Join workspace. Already a member? Sign in on the same server.",
      ),
    ),
    step(
      2,
      t("Save your sign-in"),
      t(
        "In your profile, choose Link Google if available or Set up sign-in for a password. Use the same method on your next device.",
      ),
    ),
    step(
      3,
      t("Choose a project"),
      t(
        "Open Projects in the sidebar. Create your own project or join another one with an invitation.",
      ),
    ),
    step(
      4,
      t("Connect an agent when you need one"),
      t(
        "Select Agent map → Connect agent. Choose your client, then paste the one-time setup into its chat with your project open.",
      ),
    ),
  ];
}

function localSteps() {
  return [
    el(
      "p",
      "setup-intro",
      t(
        "Your computer stores the workspace. Local access uses 127.0.0.1, with no public domain or tunnel required.",
      ),
    ),
    step(
      1,
      t("Install the CLI"),
      t("Install uv and Git first. Run this in a terminal."),
      "uv tool install --from git+https://github.com/Combine1234/AngySync.git angysync",
    ),
    step(
      2,
      t("Start the host"),
      t("Choose the project and owner names on first launch. Keep this terminal open."),
      'angysync host --name "Studio Orbit" --as Mai',
    ),
    step(
      3,
      t("Open the owner dashboard"),
      t("Run this in a second terminal on the same computer."),
      "angysync --local open",
    ),
    el(
      "p",
      "small setup-note",
      t("Stop with Ctrl+C in the host terminal. Run angysync host again to reopen your workspace."),
    ),
  ];
}

function cliGuide(local) {
  const details = el("details", "setup-cli");
  details.append(el("summary", "", local ? t("Local CLI and demo") : t("Optional member CLI")));
  const commands = local
    ? [
        ["angysync --local map --watch", t("Follow the home project's agent map.")],
        ["angysync --local mcp", t("Use this stdio command in the host owner's project.")],
        ["angysync demo --agents --port 8845", t("Try two scripted agents in a disposable room.")],
      ]
    : [
        [
          "angysync agent mcp",
          t("Already paired a task? Use this stdio command in the project folder."),
        ],
        [
          connectCommand,
          t("For full member access instead, enter your own member token privately at the prompt."),
        ],
        ["angysync token", t("Find your private member token in a connected folder.")],
        ["angysync mcp", t("Use this as the stdio command for a connected folder.")],
        ["angysync map --watch", t("Follow agent exchanges, tasks and file reservations.")],
      ];
  for (const [command, description] of commands)
    details.append(el("p", "small", description), commandRow(command));
  return details;
}

export function setupGuide() {
  const fields = modal(t("Setup guide"), "", null);
  const controls = el("div", "setup-choice");
  controls.setAttribute("role", "group");
  controls.setAttribute("aria-label", t("Where to run AngySync"));
  const content = el("div", "setup-content");
  const service = button(t("Use a service"), () => choose(false));
  const local = button(t("Run locally"), () => choose(true));
  service.prepend(icon("server"));
  local.prepend(icon("terminal"));
  controls.append(service, local);
  fields.append(controls, content);
  function choose(onDevice) {
    local.setAttribute("aria-pressed", String(onDevice));
    service.setAttribute("aria-pressed", String(!onDevice));
    content.replaceChildren(...(onDevice ? localSteps() : serviceSteps()), cliGuide(onDevice));
    $("formError").textContent = "";
    $("modal").scrollTop = 0;
  }
  choose(["127.0.0.1", "localhost", "[::1]"].includes(location.hostname));
}
