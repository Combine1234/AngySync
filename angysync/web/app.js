import { t, quantity, setupLanguages, locale } from "./i18n.js";
import {
  accountToken,
  api,
  currentAccess,
  memberToken,
  post,
  saveToken,
  takeInvitation,
} from "./api.js";
import { account, signInForm } from "./accounts.js";
import { setupGuide } from "./setup.js";
import { projectAccordion, joinProject, inviteCode } from "./projects.js";
import { mergeDialog } from "./merge.js";
import { moveButton, renderTrash } from "./trash.js";
import {
  $,
  avatar,
  button,
  bytes,
  copyField,
  el,
  empty,
  icon,
  modal,
  tagged,
  toast,
} from "./ui.js";
import { download, history, uploadDialog } from "./transfers.js";
import { heartbeat, workDialogs } from "./work.js";
import { agentMap } from "./agent-map.js";
import { createFlow } from "./flow.js";
import { createStudio } from "./studio.js";

let state,
  inbox,
  files = [],
  trashPage = null,
  trash = null,
  trashCount = 0,
  pending = [],
  view = "map",
  direct = null,
  cursor = 0;
let mode = "login",
  pendingInvitation = "",
  messages = [],
  syncing = null,
  fingerprint = "";
const unread = new Map();
const member = (id) =>
  state.members.find((m) => m.id === id) || { id, display: t("Former member"), color: 0 };
const context = {
  openFlow: (job) => flow.focus(job),
  getState: () => state,
  member,
  refresh,
  navigate,
  get localHost() {
    return this.hostOnDevice && currentAccess() === accountToken();
  },
};
const work = workDialogs(context);
const map = agentMap(context, work);
let studio = createStudio(context);
let flow = createFlow(context, studio.openFile);
window.addEventListener("beforeunload", (event) => {
  if (!studio.modified()) return;
  event.preventDefault();
  event.returnValue = true;
});
const browse = () => navigate("files");
const upload = () => uploadDialog(browse, refresh);
const labels = {
  login: [
    "Member token",
    "angy_…",
    "Open workspace",
    "Your session stays in this tab.",
    "Open your workspace",
    "Sign in with your private member token.",
  ],
  join: [
    "Single-use invite",
    "join_…",
    "Join workspace",
    "An invite works once and expires after one hour.",
    "Join a workspace",
    "Use the invitation you received from the workspace owner.",
  ],
  create: [
    "Operator key",
    "Provider key",
    "Create workspace",
    "Keep the operator key private. Invite teammates after creating the workspace.",
    "Create a workspace",
    "Only the server operator can create workspaces.",
  ],
};
$("host").textContent = location.host;
const signIn = signInForm(enter);
$("guide").onclick = setupGuide;
$("copyCommand").onclick = async () => {
  try {
    await navigator.clipboard.writeText(document.querySelector("#commandStep code").textContent);
    toast(t("Command copied"));
  } catch {
    toast(t("Select the command and copy it manually."));
  }
};
$("otherMode").onclick = () =>
  document.querySelector(mode === "login" ? '[data-mode="join"]' : '[data-mode="login"]').click();
function showEntry(btn, preserve = false) {
  mode = btn.dataset.mode;
  const [label, placeholder, action, help, title, description] = labels[mode].map((key) => t(key));
  document.querySelectorAll("[data-mode]").forEach((b) => {
    b.classList.toggle("selected", b === btn);
    if (b === btn) b.setAttribute("aria-current", "page");
    else b.removeAttribute("aria-current");
  });
  $("method").textContent = mode === "create" ? t("Create workspace") : btn.textContent.trim();
  $("entryTitle").textContent = title;
  $("entryInfo").textContent = description;
  $("commandStep").hidden = mode !== "login";
  $("login").classList.toggle("step", mode === "login");
  if (mode === "create") pendingInvitation = "";
  $("otherMode").textContent =
    mode === "login"
      ? t("Join with an invite")
      : pendingInvitation
        ? t("Sign in and keep this invite")
        : t("Back to sign in");
  $("workspaceField").hidden = mode !== "create";
  $("displayField").hidden = mode === "login";
  $("login").elements.room.required = mode === "create";
  $("login").elements.display.required = mode !== "login";
  if (!preserve) $("login").elements.key.value = mode === "join" ? pendingInvitation : "";
  $("keyLabel").textContent = label;
  $("login").elements.key.placeholder = placeholder;
  $("keyHelp").textContent = help;
  $("loginError").textContent = "";
  $("connect").textContent = action;
  if (preserve) signIn.translate(mode);
  else signIn.choose(mode);
}
document.querySelectorAll("[data-mode]").forEach((btn) => {
  btn.onclick = () => showEntry(btn);
});
$("login").elements.key.addEventListener("input", () => {
  if (mode === "join" && pendingInvitation) {
    pendingInvitation = "";
    $("otherMode").textContent = t("Back to sign in");
  }
});
$("login").onsubmit = async (event) => {
  event.preventDefault();
  const data = new FormData(event.currentTarget),
    key = data.get("key").trim(),
    display = data.get("display").trim();
  $("connect").disabled = true;
  try {
    let token = key;
    if (mode === "create")
      token = (await api("/workspaces", "POST", { name: data.get("room").trim(), display }, key))
        .token;
    else if (mode === "join")
      token = (await api("/join", "POST", { invite: inviteCode(key), display }, "")).token;
    else await api("/state", "GET", null, key);
    saveToken(token);
    if (mode !== "login") pendingInvitation = "";
    $("login").reset();
    await enter();
    if (mode !== "login") account(context, true);
  } catch (error) {
    $("loginError").textContent = error.message;
  } finally {
    $("connect").disabled = false;
  }
};

const narrow = matchMedia("(max-width: 740px)");
const closeProjects = projectAccordion(context);
setupLanguages(() => {
  const current = studio.snapshot();
  flow.show(false);
  studio.show(false);
  $("flowView").replaceChildren();
  $("studioView").replaceChildren();
  studio = createStudio(context, current);
  flow = createFlow(context, studio.openFile);
  $("toast").hidden = true;
  $("workLog").lastChild.textContent = t("Work log");
  if (!state) {
    showEntry(document.querySelector('[data-mode="' + mode + '"]'), true);
    if (context.hostOnDevice)
      document.querySelector("#commandStep > p").textContent = t(
        "Hosting on this computer? Open the owner dashboard",
      );
    return;
  }
  closeProjects();
  $("projectLabel").textContent = t("Projects");
  $("live").textContent = t($("live").classList.contains("off") ? "Offline" : "Live");
  render();
});
function menu(open) {
  if (!open) closeProjects();
  const drawer = narrow.matches && open;
  $("nav").classList.toggle("open", drawer);
  $("shade").hidden = !drawer;
  $("menu").setAttribute("aria-expanded", String(drawer));
  document.querySelector("#app .main").inert = drawer;
  if (drawer) $("navClose").focus();
  else if (narrow.matches && $("nav").contains(document.activeElement)) $("menu").focus();
}
narrow.addEventListener("change", () => menu(false));
$("navClose").onclick = () => {
  if (narrow.matches) menu(false);
  else {
    closeProjects();
    $("app").classList.add("collapsed");
    $("menu").focus();
  }
};
$("menu").onclick = () => {
  if (narrow.matches) menu(true);
  else {
    $("app").classList.remove("collapsed");
    $("navClose").focus();
  }
};
$("shade").onclick = () => menu(false);
document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape" || $("modal").open) return;
  if (!$("projectPanel").hidden) {
    e.preventDefault();
    closeProjects();
    $("projects").focus();
  } else menu(false);
});
document
  .querySelectorAll("[data-view]")
  .forEach((btn) => (btn.onclick = () => navigate(btn.dataset.view)));
$("warning").onclick = () => navigate("inbox");
$("allWork").onclick = () => navigate("work");
$("allFiles").onclick = browse;
$("start").onclick = () => work.start();
$("share").onclick = upload;
$("attach").onclick = upload;
$("profile").onclick = () => account(context);
$("merge").onclick = () => mergeDialog(state, refresh);
$("invite").onclick = async () => {
  $("invite").disabled = true;
  try {
    const result = await post("/invites");
    const origin = state.public_url || location.origin;
    const fields = modal(t("Invite a teammate"), "", null);
    fields.append(
      el(
        "p",
        "",
        t(
          "Invite someone to “{name}”. They can use Projects → Join project or open this link. It works once and expires in one hour.",
          { name: state.room.name },
        ),
      ),
      el("p", "mono", origin),
    );
    if (origin.startsWith("http://"))
      fields.append(
        el(
          "p",
          "small",
          t(
            "This link is local to this computer. For a remote teammate, use the HTTPS address of your provider.",
          ),
        ),
      );
    if (navigator.clipboard)
      fields.append(
        button(
          t("Copy invite link"),
          async () => {
            await navigator.clipboard.writeText(origin + "/#invite=" + result.invite);
            $("modal").close();
            toast(t("Invite link copied"));
          },
          "primary wide",
        ),
      );
    else copyField(t("Invite link"), origin + "/#invite=" + result.invite, { concealed: true });
    copyField(t("Invite code"), result.invite, { concealed: true });
  } catch (error) {
    toast(error.message);
  } finally {
    $("invite").disabled = false;
  }
};

async function changeFolder(page) {
  if (view !== "files") return;
  if (page === trashPage && !trash?.error) return;
  trashPage = page;
  trash = null;
  $("detail").scrollTop = 0;
  render();
  if (page !== null) await refresh();
}
$("filesTab").onclick = () => changeFolder(null);
$("trashTab").onclick = () => changeFolder(0).catch((e) => toast(e.message));

function navigate(next, person = null) {
  trashPage = trash = null;
  if (person !== direct) $("message").value = "";
  if (next === "room") unread.delete(person);
  view = next;
  direct = person;
  menu(false);
  $("detail").scrollTop = 0;
  render();
  if (view === "room") renderMessages(true);
}
function rail() {
  const mine = member(state.me);
  $("invite").hidden = state.role !== "owner";
  $("workspaceInitial").textContent = Array.from(state.room.name)[0].toUpperCase();
  $("roomName").textContent = state.room.name;
  $("teamSize").textContent = quantity(state.members.length, "{count} member", "{count} members");
  $("myAvatar").replaceChildren(avatar(mine));
  $("identity").replaceChildren(
    el("strong", "truncate", mine.display),
    el("small", "", state.role === "owner" ? t("Workspace owner") : t("Member")),
  );
  $("jobCount").textContent = state.jobs.length || "";
  $("roomUnread").textContent =
    (view === "room" ? unread.get(null) : [...unread.values()].reduce((a, b) => a + b, 0)) || "";
  $("directList").hidden = view !== "room";
  $("questionCount").textContent = state.questions || "";
  const count = inbox.conflicts.length + inbox.available.length + inbox.offers.length;
  $("inboxCount").textContent = count || "";
  $("warning").hidden = !inbox.conflicts.length || view === "inbox";
  if (!$("warning").hidden) {
    const alert = inbox.conflicts[0];
    $("warning").textContent =
      (alert.holding ? t("An earlier task is waiting on you") : t("Reservation paused")) +
      " · " +
      alert.paths[0] +
      " · " +
      t("Review inbox →");
  }
  const { used, reserved, quota } = state.storage;
  $("used").textContent = quota
    ? bytes(used + reserved) + " / " + (quota === 2_000_000_000 ? "2 GB" : bytes(quota))
    : t("Off");
  $("meter").value = quota ? (used + reserved) / quota : 0;
  $("people").replaceChildren();
  for (const user of state.members.filter((m) => m.id !== state.me)) {
    const peer = button("", () => navigate("room", user.id), user.id === direct ? "current" : "");
    peer.append(avatar(user, true), el("span", "member-name", user.display));
    if (unread.has(user.id)) peer.append(el("span", "unread", unread.get(user.id)));
    $("people").append(peer);
  }
  if (!$("people").children.length) $("people").append(el("p", "small", t("No teammates yet.")));
  document.querySelectorAll("[data-view]").forEach((btn) => {
    const current = btn.dataset.view === view && !direct;
    btn.classList.toggle("current", current);
    if (current) btn.setAttribute("aria-current", "page");
    else btn.removeAttribute("aria-current");
  });
  $("summary").replaceChildren(
    ...state.jobs
      .slice(-3)
      .reverse()
      .map((j) => work.taskCard(j, true)),
  );
  if (!state.jobs.length)
    $("summary").append(
      el("p", "small", t("Start a task to let teammates know which files you plan to edit.")),
    );
  $("latest").replaceChildren(...files.slice(0, 3).map((f) => fileRow(f, true)));
  if (!files.length)
    $("latest").append(
      el(
        "p",
        "small",
        quota
          ? t("Share a build, design or dataset with this workspace.")
          : t("File sharing is disabled on this provider."),
      ),
    );
  $("share").hidden = !quota;
  $("attach").hidden = !!direct || !quota;
}

function fileRow(file, mini = false) {
  const item = el("div", "file-row"),
    mark = el("span", "file-icon"),
    desc = el("div");
  mark.append(icon("file"));
  const title = el("strong", mini ? "truncate" : "", file.path);
  title.title = file.path;
  desc.append(
    title,
    el("small", "", "v" + file.version + " · " + bytes(file.size) + " · " + file.author),
  );
  item.append(mark, desc);
  if (!mini) item.append(button(t("Versions"), () => history(file, browse, refresh)));
  const save = button("", () => download(file), "bare");
  save.title = t("Download {name}", { name: file.path });
  save.setAttribute("aria-label", save.title);
  save.append(icon("download"));
  item.append(save);
  if (!mini && file.can_manage) item.append(moveButton(file, refresh));
  return item;
}

function renderMessages(force = false) {
  const history = $("history");
  const atEnd = history.scrollTop + history.clientHeight >= history.scrollHeight - 70;
  const peer = direct ? member(direct) : null;
  $("welcome").replaceChildren(
    tagged(peer ? "lock" : "terminal"),
    el(
      "h2",
      "",
      peer
        ? t("Chat with {name}", { name: peer.display })
        : t("Welcome to {name}", { name: state.room.name }),
    ),
    el(
      "p",
      "",
      peer
        ? t("Only you and {name} can see this conversation in the workspace.", {
            name: peer.display,
          })
        : t("Share a plan, agree on an interface or let your team know which files are ready."),
    ),
  );
  $("message").placeholder = peer
    ? t("Message {name}…", { name: peer.display })
    : t("Message the team…");
  $("hint").textContent = peer
    ? t("Private message · Enter to send")
    : t("Visible to everyone in this workspace · Enter to send");
  const feed = $("feed");
  feed.replaceChildren();
  let day = "";
  for (const msg of messages) {
    if (direct ? !(msg.to && (msg.sender === direct || msg.to === direct)) : msg.to) continue;
    const dt = new Date(msg.created * 1000),
      date = dt.toLocaleDateString(locale, { month: "short", day: "numeric", year: "numeric" });
    if (day !== date) {
      feed.append(
        el("div", "date", dt.toDateString() === new Date().toDateString() ? t("Today") : date),
      );
      day = date;
    }
    const row = el("article", "message"),
      body = el("div");
    body.append(el("strong", "", msg.display));
    if (msg.sender === state.me) body.append(el("span", "you", t("You")));
    body.append(
      el("time", "", dt.toLocaleTimeString(locale, { hour: "2-digit", minute: "2-digit" })),
      el("p", "", msg.text),
    );
    row.append(avatar({ ...member(msg.sender), display: msg.display }), body);
    feed.append(row);
  }
  if (atEnd || force) history.scrollTop = history.scrollHeight;
}
function render() {
  rail();
  const isRoom = view === "room";
  $("conversation").hidden = !isRoom;
  $("agentMap").hidden = view !== "map";
  const isTool = view === "flow" || view === "studio";
  flow.show(view === "flow");
  studio.show(view === "studio");
  $("detail").hidden = isRoom || view === "map" || isTool;
  $("rail").hidden = !isRoom;
  const title = {
    map: t("Agent map"),
    flow: t("Flow"),
    studio: t("Studio"),
    room: direct ? member(direct).display : t("Team chat"),
    work: t("Active work"),
    files: t("Shared files"),
    inbox: t("Inbox"),
  }[view];
  $("title").textContent = title;
  document.title = title + " · " + state.room.name + " · AngySync";
  $("subtitle").textContent = direct
    ? t("Private conversation")
    : state.room.name + "  ·  " + $("teamSize").textContent;
  if (isTool) return;
  if (view === "map") {
    map.render();
    return;
  }
  if (isRoom) {
    renderMessages();
    return;
  }
  const cards = $("cards");
  cards.replaceChildren();
  const inTrash = trashPage !== null;
  $("storageTabs").hidden = view !== "files";
  $("action").hidden = view === "inbox" || inTrash || (view === "files" && !state.storage.quota);
  $("merge").hidden = view !== "files" || inTrash || !state.storage.quota;
  if (view === "work") {
    $("sectionName").textContent = t("Work in progress");
    $("sectionInfo").textContent = t(
      "Reserve a path before editing. Idle reservations expire after 2 minutes.",
    );
    $("action").textContent = t("+ Start task");
    $("action").onclick = () => work.start();
    cards.append(...[...state.jobs].reverse().map((j) => work.taskCard(j)));
    if (!state.jobs.length)
      cards.append(
        empty(
          "layers",
          t("No active tasks"),
          t("Start one to tell teammates what you plan to change."),
        ),
      );
  } else if (view === "files") {
    $("filesTab").setAttribute("aria-pressed", String(!inTrash));
    $("trashTab").setAttribute("aria-pressed", String(inTrash));
    $("trashCount").textContent = trashCount || "";
    if (inTrash) {
      $("sectionName").textContent = t("Trash");
      $("sectionInfo").textContent = t(
        "Restore all versions or delete them permanently. Files in Trash still count toward the shared quota.",
      );
      renderTrash(cards, trash, trashPage, changeFolder, refresh);
      return;
    }
    $("sectionName").textContent = t("Project storage");
    $("sectionInfo").textContent = t(
      "Merge files into this project or upload a new file. All versions count toward the shared quota.",
    );
    $("action").textContent = t("Upload file");
    $("action").onclick = upload;
    for (const p of pending) {
      const item = el("div", "notice");
      item.append(
        el(
          "strong",
          "",
          p.path + " · " + t("{done} of {total}", { done: bytes(p.offset), total: bytes(p.size) }),
        ),
        el("p", "small", t("Unfinished. Upload the same file and path to resume.")),
        button(
          t("Discard upload"),
          async () => {
            await api("/uploads/" + p.id, "DELETE");
            await refresh();
          },
          "text",
        ),
      );
      cards.append(item);
    }
    cards.append(...files.map((f) => fileRow(f)));
    if (!cards.children.length)
      cards.append(
        empty(
          "folder",
          state.storage.quota ? t("Nothing shared yet") : t("Storage disabled"),
          t("Your local folder is never uploaded automatically."),
        ),
      );
  } else {
    $("sectionName").textContent = t("Personal inbox");
    $("sectionInfo").textContent = t("Only you see these conflicts and handoff offers.");
    work.renderInbox(inbox);
  }
}
async function sync() {
  const requestedTrash = trashPage;
  const [next, alerts, page, shared, uploads, activity, bin] = await Promise.all([
    api("/state"),
    api("/inbox"),
    api("/messages" + (cursor ? "?after=" + cursor : "")),
    api("/files"),
    api("/uploads"),
    api("/exchanges/activity"),
    requestedTrash === null
      ? null
      : api("/trash?limit=50&skip=" + requestedTrash * 50).catch((e) => ({ error: e.message })),
  ]);
  next.members.forEach((m, i) => (m.color = i));
  next.exchanges = activity.exchanges;
  next.links = activity.links;
  if (state && $("toast").hidden) {
    const known = new Set(state.members.map((m) => m.id));
    const joined = next.members.filter((m) => !known.has(m.id));
    if (joined.length)
      toast(
        t("{who} joined {room}", {
          who: joined.map((m) => m.display).join(", "),
          room: next.room.name,
        }),
      );
    else {
      const previous = new Set(state.jobs.filter((j) => j.bridge).map((j) => j.id));
      const seen = new Set(state.jobs.map((j) => j.id));
      const connected = next.jobs.find(
        (j) =>
          j.member !== next.me &&
          ((j.bridge && !previous.has(j.id)) || (j.paired_until && !seen.has(j.id))),
      );
      if (connected) {
        const who = next.members.find((m) => m.id === connected.member);
        if (who)
          toast(
            t(connected.bridge ? "{name} connected via MCP" : "{name} linked an agent", {
              name: [who.display, connected.agent, connected.mode].filter(Boolean).join(" · "),
            }),
          );
      }
    }
  }
  state = next;
  context.pairStatus?.(state);
  inbox = alerts;
  files = shared.files;
  trashCount = shared.trash_count;
  const showTrash = requestedTrash === trashPage && bin && !trash;
  if (requestedTrash === trashPage) trash = bin;
  pending = uploads.uploads;
  if (direct && !state.members.some((m) => m.id === direct)) {
    direct = null;
    $("message").value = "";
  }
  const before = cursor;
  if (fingerprint) {
    for (const msg of page.messages) {
      const channel = msg.to ? msg.sender : null;
      if (msg.sender !== next.me && (view !== "room" || direct !== channel))
        unread.set(channel, (unread.get(channel) || 0) + 1);
    }
  }
  cursor = page.cursor;
  messages = messages.concat(page.messages).slice(-500);
  const sig = JSON.stringify([
    state.room.name,
    state.members,
    state.jobs.map((j) => [
      j.id,
      j.title,
      j.bridge,
      j.device,
      j.source,
      j.mode,
      j.model,
      j.paired_until,
      j.subagents,
    ]),
    state.exchanges,
    state.links,
    state.questions,
    state.public_url,
    state.leases.map((l) => l.id),
    inbox,
    files,
    trashCount,
    trashPage,
    trash,
    pending,
    state.storage,
    state.share_prompts,
    direct,
    [...unread],
  ]);
  if (sig !== fingerprint || showTrash) {
    render();
    fingerprint = sig;
  } else if (cursor !== before && view === "room") renderMessages();
  if (view === "flow") void flow.refresh();
  if (view === "studio") void studio.refresh();
  $("live").textContent = t("Live");
  $("live").classList.remove("off");
}
async function refresh() {
  if (syncing) await syncing;
  syncing = sync();
  try {
    await syncing;
  } catch (e) {
    $("live").textContent = t("Offline");
    $("live").classList.add("off");
    throw e;
  } finally {
    syncing = null;
  }
}
$("composer").onsubmit = async (event) => {
  event.preventDefault();
  const text = $("message").value.trim(),
    recipient = direct;
  if (!text) return;
  const send = $("composer").querySelector(".send");
  if (send.disabled) return;
  send.disabled = true;
  try {
    await post("/messages", { text, to: recipient });
    if (direct === recipient && $("message").value.trim() === text) $("message").value = "";
    await refresh();
    renderMessages(true);
  } catch (error) {
    toast(error.message);
  } finally {
    send.disabled = false;
    $("message").focus();
  }
};
async function enter() {
  await refresh();
  $("gate").hidden = true;
  $("app").hidden = false;
  if (pendingInvitation) {
    // A returning user can attach an invitation to their existing account.
    // Keep the one-use code in this tab only, and confirm before redeeming it.
    joinProject(pendingInvitation, member(state.me).display);
    pendingInvitation = "";
  }
  if (view === "room") renderMessages(true);
  setInterval(() => {
    if (!syncing) refresh().catch(() => {});
  }, 3000);
  setInterval(
    () => heartbeat(state).catch((e) => toast(t("Check your reservations.") + " " + e.message)),
    30000,
  );
}
function openInvitation() {
  const invitation = takeInvitation();
  if (!invitation) return;
  if (memberToken() || state) return joinProject(invitation, state ? member(state.me).display : "");
  pendingInvitation = invitation;
  document.querySelector('[data-mode="join"]').click();
  $("login").elements.display.focus();
}
window.addEventListener("hashchange", openInvitation);
if (!memberToken() || location.hostname === "127.0.0.1")
  fetch("/health", { cache: "no-store", redirect: "error" })
    .then((r) => r.json())
    .then((health) => {
      if (!health.instance) return;
      document.querySelector('[data-mode="create"]').hidden = true;
      if (location.hostname === "127.0.0.1") {
        context.hostOnDevice = true;
        document.querySelector("#commandStep > p").textContent = t(
          "Hosting on this computer? Open the owner dashboard",
        );
        document.querySelector("#commandStep code").textContent = "angysync --local open";
      }
    })
    .catch(() => {});
(memberToken() ? enter() : signIn.restore())
  .then(openInvitation)
  .catch((e) => ($("passwordError").textContent = e.message));
