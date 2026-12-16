import { t, quantity } from "./i18n.js";
import { accountToken, api, projectAccess, switchProject } from "./api.js";
import { $, button, bytes, el, field, icon, modal, toast } from "./ui.js";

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
  throw Error(t("Enter a join_ code or an invitation link."));
}

function canSwitch() {
  if (!$("transfer").hidden) throw Error(t("Finish your transfer before switching projects."));
  if ($("message").value.trim() && !confirm(t("Switch projects and discard your unsent message?")))
    return false;
  return true;
}

function createProject(display) {
  const fields = modal(t("Create project"), t("Create project"), async () => {
    if (!canSwitch()) return false;
    const result = await api("/projects", "POST", { name: name.value.trim() }, accountToken());
    switchProject(projectAccess(result));
  });
  fields.append(
    el(
      "p",
      "",
      t("You’ll own this project as {name}. Invite teammates after creating it.", {
        name: display,
      }),
    ),
  );
  const name = field(t("Project name"), "text", {
    placeholder: t("e.g. Studio Orbit"),
    maxLength: 64,
    required: true,
  });
  name.focus();
}

export function joinProject(invitation = "", display = "") {
  const fields = modal(t("Join project"), t("Join project"), async () => {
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
      t(
        "Use a single-use invite from the project owner on this server. Your other projects stay private.",
      ),
    ),
  );
  const code = field(t("Invite link or code"), "password", {
    value: invitation,
    placeholder: "join_…",
    required: true,
    autocomplete: "off",
  });
  const name = field(t("Display name"), "text", { required: true, maxLength: 64, value: display });
  (invitation ? name : code).focus();
}

function renameWorkspace(room, refresh) {
  const fields = modal(t("Rename workspace"), t("Save name"), async () => {
    const value = name.value.trim();
    if (!value) {
      name.focus();
      throw Error(t("Enter a workspace name."));
    }
    if (value === room.name) return;
    await api(
      "/projects/" + room.id + "/rename",
      "POST",
      { name: value, previous: room.name },
      accountToken(),
    );
    toast(t("Workspace renamed."));
    await refresh().catch(() => {}); // The next poll retries if the connection drops after saving.
  });
  fields.append(el("p", "", t("Everyone in this workspace will see the new name.")));
  const name = field(t("Workspace name"), "text", {
    value: room.name,
    maxLength: 64,
    required: true,
    autocomplete: "off",
  });
  name.select();
}

export function projectAccordion({ getState, refresh }) {
  const trigger = $("projects");
  const panel = $("projectPanel");
  const list = $("projectList");
  const search = $("projectSearch");
  const status = $("projectStatus");
  const actions = $("projectActions");
  const retry = $("retryProjects");
  const limits = el("section", "workspace-limits");
  const create = $("projectCreate");
  const rename = $("projectRename");
  const join = $("projectJoin");
  panel.append(limits);
  let generation = 0;

  function close() {
    if (panel.hidden) return;
    generation++;
    panel.hidden = true;
    panel.removeAttribute("aria-busy");
    trigger.setAttribute("aria-expanded", "false");
    $("projectLabel").textContent = t("Projects");
    list.replaceChildren();
  }

  function filter() {
    const term = search.value.trim().toLowerCase();
    for (const row of list.children) row.hidden = !row.title.toLowerCase().includes(term);
    status.textContent =
      term && !list.querySelector(":scope > :not([hidden])") ? t("No matching projects.") : "";
    list.scrollTop = 0;
  }

  function showLimits(slots) {
    limits.hidden = !slots;
    create.disabled = join.disabled = !!slots && (slots.used >= slots.max || !slots.primary);
    if (!slots) return;
    const size = slots.bytes === 2_000_000_000 ? "2 GB" : bytes(slots.bytes);
    const label = el("div");
    label.append(
      el("strong", "", t("{used} / {max} workspaces", slots)),
      el("span", "", t("{size} each", { size })),
    );
    const meter = el("progress");
    meter.max = slots.max;
    meter.value = slots.used;
    meter.setAttribute("aria-label", t("Workspace slots"));
    const info = !slots.primary
      ? t("Manage workspaces from your primary account.")
      : slots.used >= slots.max
        ? t("All slots are in use. Joined projects also count.")
        : t("Your home and joined projects each use one slot.");
    limits.replaceChildren(label, meter, el("p", "small", info));
  }

  function projectRow(project, canLeave) {
    const role = project.role === "owner" ? t("Owner") : t("Member");
    const members = quantity(project.members, "{count} member", "{count} members");
    const row = el("button", "project-row");
    row.title = [project.name, role, project.display, members].join(" · ");
    const info = el("span", "project-info");
    info.append(el("strong", "", project.name), el("small", "", role + " · " + members));
    row.append(el("span", "tile", Array.from(project.name)[0]), info, icon("chevron"));
    row.onclick = async () => {
      if (panel.hasAttribute("aria-busy")) return;
      try {
        if (!canSwitch()) return;
        panel.setAttribute("aria-busy", "true");
        row.setAttribute("aria-busy", "true");
        status.textContent = "";
        const entry = await openProject(project.room);
        if (row.isConnected) switchProject(projectAccess(entry));
      } catch (error) {
        if (row.isConnected) status.textContent = error.message;
      } finally {
        if (row.isConnected) {
          panel.removeAttribute("aria-busy");
          row.removeAttribute("aria-busy");
        }
      }
    };
    if (!canLeave) return row;
    const leave = button(
      "",
      async () => {
        if (
          panel.hasAttribute("aria-busy") ||
          !confirm(
            t(
              "Leave {name}? Your tasks will end. Shared files will stay, and you’ll need a new invitation to return.",
              { name: project.name },
            ),
          )
        )
          return;
        panel.setAttribute("aria-busy", "true");
        try {
          await api("/projects/" + project.room + "/leave", "POST", {}, accountToken());
          if (row.isConnected) await expand();
        } finally {
          if (row.isConnected) panel.removeAttribute("aria-busy");
        }
      },
      "bare leave-workspace",
    );
    leave.title = t("Leave {name}", { name: project.name });
    leave.setAttribute("aria-label", leave.title);
    leave.append(icon("login"));
    const group = el("div", "joined-project");
    group.title = row.title;
    group.append(row, leave);
    return group;
  }

  async function expand() {
    const request = ++generation;
    const state = getState();
    panel.hidden = false;
    trigger.setAttribute("aria-expanded", "true");
    $("projectLabel").textContent = state.role === "owner" ? t("Owner") : t("Member");
    search.value = "";
    list.replaceChildren();
    search.hidden = actions.hidden = retry.hidden = limits.hidden = true;
    panel.setAttribute("aria-busy", "true");
    status.textContent = t("Loading projects…");
    try {
      const { projects: entries, slots } = await api("/projects", "GET", null, accountToken());
      if (request !== generation) return;
      // The current project stays in the trigger. Keep alternatives right below it.
      const others = entries.filter((p) => p.room !== state.room.id);
      list.replaceChildren(
        ...others.map((p) =>
          projectRow(p, slots?.primary && p.role === "member" && p.id !== entries[0].id),
        ),
      );
      showLimits(slots);
      list.scrollTop = 0;
      search.hidden = entries.length <= 5;
      status.textContent = others.length ? "" : t("No other projects yet.");
      rename.hidden = state.role !== "owner";
      rename.onclick = () => renameWorkspace(getState().room, refresh);
      create.onclick = () => {
        if (!panel.hasAttribute("aria-busy")) createProject(entries[0].display);
      };
      join.onclick = () => {
        if (!panel.hasAttribute("aria-busy")) joinProject("", entries[0].display);
      };
      actions.hidden = false;
    } catch (error) {
      if (request !== generation) return;
      status.textContent = error.message;
      retry.hidden = false;
    } finally {
      if (request === generation) panel.removeAttribute("aria-busy");
    }
  }

  search.oninput = filter;
  retry.onclick = expand;
  trigger.onclick = () => (panel.hidden ? expand() : close());
  $("projectSwitcher").onkeydown = async (event) => {
    if (!["ArrowDown", "ArrowUp"].includes(event.key)) return;
    event.preventDefault();
    const down = event.key === "ArrowDown";
    if (panel.hidden && down) await expand();
    if (panel.hidden || panel.hasAttribute("aria-busy")) return;
    const options = [trigger, ...panel.querySelectorAll("input, button")].filter(
      (node) => !node.disabled && !node.closest("[hidden]"),
    );
    const index = options.indexOf(document.activeElement);
    if (index !== -1) options[index + (down ? 1 : -1)]?.focus();
  };
  return close;
}
