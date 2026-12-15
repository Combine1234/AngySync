import { accountToken, api, projectAccess, switchProject } from "./api.js";
import { $, button, bytes, el, field, icon, modal } from "./ui.js";

export const projectList = async () =>
  (await api("/projects", "GET", null, accountToken())).projects;
export const openProject = (room) => api("/projects/" + room + "/open", "POST", {}, accountToken());

export function inviteCode(value) {
  const raw = value.trim();
  if (raw.startsWith("join_")) return raw;
  try {
    const link = new URL(raw);
    if (["http:", "https:"].includes(link.protocol)) {
      const code = new URLSearchParams(link.hash.slice(1)).get("invite");
      if (code?.startsWith("join_")) return code;
    }
  } catch {
    // Treat pasted input as data only. Never navigate to a supplied address.
  }
  throw Error("Enter a join_ code or an invitation link.");
}

function canSwitch() {
  if (!$("transfer").hidden) throw Error("Finish your transfer before switching projects.");
  if ($("message").value.trim() && !confirm("Switch projects and discard your unsent message?"))
    return false;
  return true;
}

function createProject(display) {
  const fields = modal("Create project", "Create project", async () => {
    if (!canSwitch()) return false;
    const result = await api("/projects", "POST", { name: name.value.trim() }, accountToken());
    switchProject(projectAccess(result));
  });
  fields.append(
    el("p", "", "You’ll own this project as " + display + ". Invite teammates after creating it."),
  );
  const name = field("Project name", "text", {
    placeholder: "e.g. Studio Orbit",
    maxLength: 64,
    required: true,
  });
  name.focus();
}

export function joinProject(invitation = "", display = "") {
  const fields = modal("Join project", "Join project", async () => {
    if (!canSwitch()) return false;
    const result = await api(
      "/projects/join",
      "POST",
      {
        invite: inviteCode(code.value),
        display: name.value.trim(),
      },
      accountToken(),
    );
    switchProject(projectAccess(result));
  });
  fields.append(
    el(
      "p",
      "",
      "Use a single-use invite from the project owner on this server. Your other projects stay private.",
    ),
  );
  const code = field("Invite link or code", "password", {
    value: invitation,
    placeholder: "join_…",
    required: true,
    autocomplete: "off",
  });
  const name = field("Display name", "text", { required: true, maxLength: 64, value: display });
  (invitation ? name : code).focus();
}

export async function projectMenu(state) {
  const fields = modal("Projects", "", null);
  const status = el("p", "small", "Loading projects…");
  fields.append(status);
  try {
    const { projects: entries, slots } = await api("/projects", "GET", null, accountToken());
    if (!status.isConnected) return;
    const actions = el("div", "project-actions");
    const create = button("Create project", () => createProject(entries[0].display), "primary");
    const join = button("Join project", () => joinProject("", entries[0].display), "secondary");
    create.prepend(icon("plus"));
    join.prepend(icon("login"));
    actions.append(create, join);
    fields.replaceChildren(actions);
    if (slots) {
      const size = slots.bytes === 2_000_000_000 ? "2 GB" : bytes(slots.bytes);
      const full = slots.used >= slots.max;
      create.disabled = join.disabled = full || !slots.primary;
      const bar = el("section", "workspace-limits");
      const text = el("div");
      text.append(
        el("strong", "", slots.used + " / " + slots.max + " workspaces"),
        el("span", "", size + " each"),
      );
      const meter = el("progress");
      meter.max = slots.max;
      meter.value = slots.used;
      meter.setAttribute("aria-label", "Workspace slots");
      bar.append(
        text,
        meter,
        el(
          "p",
          "small",
          !slots.primary
            ? "Manage workspaces from your primary account."
            : full
              ? "All slots are in use. Joined projects also count."
              : "Your home and joined projects each use one slot.",
        ),
      );
      fields.prepend(bar);
    }
    const list = el("div", "project-list");
    if (entries.length > 5) {
      const search = field("Search projects", "search", { placeholder: "Name or role" });
      search.oninput = () => {
        const term = search.value.trim().toLowerCase();
        for (const row of list.children) row.hidden = !row.textContent.toLowerCase().includes(term);
        status.textContent = list.querySelector("button:not([hidden])")
          ? ""
          : "No matching projects.";
      };
      status.textContent = "";
      fields.append(status);
    }
    fields.append(list);
    for (const project of entries) {
      const current = project.room === state.room.id;
      const row = button(
        "",
        async () => {
          if (!current && canSwitch())
            switchProject(projectAccess(await openProject(project.room)));
          else if (current) $("modal").close();
        },
        "project-row",
      );
      if (current) row.setAttribute("aria-current", "true");
      const info = el("span", "project-info");
      info.append(
        el("strong", "", project.name),
        el(
          "small",
          "",
          [
            project.role === "owner" ? "Owner" : "Member",
            project.display,
            project.members + (project.members === 1 ? " member" : " members"),
          ].join(" · "),
        ),
      );
      row.append(
        el("span", "tile", Array.from(project.name)[0]),
        info,
        icon(current ? "check" : "chevron"),
      );
      list.append(row);
      if (slots?.primary && project.role === "member" && project.id !== entries[0].id && !current) {
        const leave = button(
          "Leave",
          async () => {
            if (
              !confirm(
                "Leave " +
                  project.name +
                  "? Your tasks will end. Shared files will stay, and you’ll need a new invitation to return.",
              )
            )
              return;
            await api("/projects/" + project.room + "/leave", "POST", {}, accountToken());
            return projectMenu(state);
          },
          "text leave-workspace",
        );
        leave.setAttribute("aria-label", "Leave " + project.name);
        const group = el("div", "joined-project");
        group.append(row, leave);
        list.append(group);
      }
    }
    fields.append(
      el(
        "p",
        "small",
        "Return with the same account or original member token. Switching pauses browser task renewals in the project you leave.",
      ),
    );
  } catch (error) {
    status.textContent = error.message;
  }
}
