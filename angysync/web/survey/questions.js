import { translate } from "../language.js";

// The form, owner dashboard and CSV share the same response codes and labels.
export function questionnaire(language) {
  const label = (source) => translate(language, source);
  return [
    {
      key: "hosting",
      title: label("What would you store with RoboTarn?"),
      hint: label(
        "Imagine AngySync could host a private workspace for your team. Which option would you prefer?",
      ),
      choices: {
        full: label("The full project, including working files"),
        selected: label("Only files we choose, such as large assets"),
        metadata: label("Only task history and agent updates"),
        self: label("Nothing. We prefer to host everything ourselves."),
        unsure: label("I’m not sure yet"),
      },
    },
    {
      key: "handoff",
      title: label("How should a teammate pick up your work?"),
      hint: label(
        "You are halfway through a change and a teammate is ready to take over. What should they open?",
      ),
      choices: {
        live: label("The shared folder at the last save, without a Git commit or merge"),
        snapshot: label("A saved checkpoint we can restore later"),
        git: label("A Git branch or pull request"),
        mixed: label("Choose between a shared folder and Git for each task"),
        unsure: label("We rarely hand off work or haven’t decided"),
      },
    },
    {
      key: "storage",
      title: label("How much space would one workspace need?"),
      hint: label("Include large files and versions you want to keep."),
      choices: {
        small: label("Up to 5 GB"),
        medium: label("Over 5 GB to 50 GB"),
        large: label("Over 50 GB to 250 GB"),
        extra: label("More than 250 GB"),
        unsure: label("I’m not sure yet"),
      },
    },
    {
      key: "priorities",
      title: label("What matters most to your team?"),
      hint: label("Choose up to three priorities for a hosted service."),
      multiple: true,
      choices: {
        restore: label("Backups and version recovery"),
        permissions: label("Access controls and activity logs"),
        export: label("Export or delete all our data"),
        remote: label("A remote environment to run code"),
        assets: label("Large, resumable file transfers"),
        agents: label("Agent coordination and API access"),
        discord: label("Discord notifications"),
        budget: label("Clear pricing and spending limits"),
        none: label("None of these"),
      },
    },
  ];
}
