import { accountToken, api, memberToken, post, saveToken, signOut, takeInvitation } from "./api.js";
import { projectMenu, joinProject, inviteCode } from "./projects.js";
import { mergeDialog } from "./merge.js";
import {
  $,
  avatar,
  button,
  bytes,
  connectCommand,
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
import { pairPanel } from "./pairing.js";

let state,
  inbox,
  files = [],
  pending = [],
  view = "map",
  direct = null,
  cursor = 0;
let mode = "login",
  messages = [],
  syncing = null,
  fingerprint = "";
const unread = new Map();
const member = (id) =>
  state.members.find((m) => m.id === id) || { id, display: "Former member", color: 0 };
const context = { getState: () => state, member, refresh, navigate };
const work = workDialogs(context);
const map = agentMap(context, work);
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
$("guide").onclick = () => {
  const fields = modal("CLI guide", "", null);
  for (const [command, description] of [
    ["angysync token", "Find your private member token in a connected folder."],
    [connectCommand, "Link this workspace to your project. Enter your own token when prompted."],
    ["angysync mcp", "Use this as the stdio command for your coding agent."],
    ["angysync map --watch", "Follow agent exchanges, tasks and file reservations."],
    ["angysync demo --agents --port 8845", "Try two scripted agents on this computer."],
  ]) {
    fields.append(el("code", "guide-command", command), el("p", "small", description));
  }
  fields.append(
    el(
      "p",
      "small",
      "Hosting with angysync host on this computer? Use angysync --local open to sign in as the owner.",
    ),
  );
};
$("copyCommand").onclick = async () => {
  try {
    await navigator.clipboard.writeText(document.querySelector("#commandStep code").textContent);
    toast("Command copied");
  } catch {
    toast("Select the command and copy it manually.");
  }
};
$("otherMode").onclick = () =>
  document.querySelector(mode === "login" ? '[data-mode="join"]' : '[data-mode="login"]').click();
document.querySelectorAll("[data-mode]").forEach(
  (btn) =>
    (btn.onclick = () => {
      mode = btn.dataset.mode;
      const [label, placeholder, action, help, title, description] = labels[mode];
      document.querySelectorAll("[data-mode]").forEach((b) => {
        b.classList.toggle("selected", b === btn);
        if (b === btn) b.setAttribute("aria-current", "page");
        else b.removeAttribute("aria-current");
      });
      $("method").textContent = btn.textContent.trim();
      $("entryTitle").textContent = title;
      $("entryInfo").textContent = description;
      $("commandStep").hidden = mode !== "login";
      $("login").classList.toggle("step", mode === "login");
      $("otherMode").textContent = mode === "login" ? "Join with an invite" : "Back to sign in";
      $("workspaceField").hidden = mode !== "create";
      $("displayField").hidden = mode === "login";
      $("login").elements.room.required = mode === "create";
      $("login").elements.display.required = mode !== "login";
      $("login").elements.key.value = "";
      $("keyLabel").textContent = label;
      $("login").elements.key.placeholder = placeholder;
      $("keyHelp").textContent = help;
      $("loginError").textContent = "";
      $("connect").textContent = action;
    }),
);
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
    $("login").reset();
    await enter();
    if (mode !== "login") account(true, true);
  } catch (error) {
    $("loginError").textContent = error.message;
  } finally {
    $("connect").disabled = false;
  }
};

const narrow = matchMedia("(max-width: 740px)");
function menu(open) {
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
  if (e.key === "Escape" && !$("modal").open) menu(false);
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
$("profile").onclick = () => account(false);
$("projects").onclick = () => {
  menu(false);
  projectMenu(state);
};
$("merge").onclick = () => mergeDialog(state, refresh);

function account(first, joined = false) {
  const fields = modal(
    joined ? "Connect your agent" : first ? "Save your member token" : "Account and connection",
    "",
    null,
  );
  if (joined) pairPanel(context, fields);
  fields.append(
    el("p", "", member(state.me).display + " · " + state.room.name),
    el(
      "p",
      "",
      "Save your private token before closing this tab. Returning members sign in with their token. To use the CLI, open Connect agent.",
    ),
  );
  if (first) {
    if (accountToken() !== memberToken())
      fields.append(el("p", "small", "This token opens this project only. Use your original sign-in token to return to your project list."));
    copyField("Private member token", memberToken());
  }
  else fields.append(button("Reveal my token", () => account(true)));
  fields.append(
    el("p", "mono", location.origin),
    button("Sign out of this tab", signOut, "danger"),
  );
}
$("invite").onclick = async () => {
  $("invite").disabled = true;
  try {
    const result = await post("/invites");
    const origin = state.public_url || location.origin;
    const fields = modal("Invite a teammate", "", null);
    fields.append(
      el(
        "p",
        "",
        "Invite someone to “" + state.room.name + "”. They can use Projects → Join project or open this link. It works once and expires in one hour.",
      ),
      el("p", "mono", origin),
    );
    if (origin.startsWith("http://"))
      fields.append(
        el(
          "p",
          "small",
          "This link is local to this computer. For a remote teammate, use the HTTPS address of your provider.",
        ),
      );
    if (navigator.clipboard)
      fields.append(
        button(
          "Copy invite link",
          async () => {
            await navigator.clipboard.writeText(origin + "/#invite=" + result.invite);
            $("modal").close();
            toast("Invite link copied");
          },
          "primary wide",
        ),
      );
    else copyField("Invite link", origin + "/#invite=" + result.invite);
    copyField("Invite code", result.invite);
  } catch (error) {
    toast(error.message);
  } finally {
    $("invite").disabled = false;
  }
};

function navigate(next, person = null) {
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
  $("teamSize").textContent =
    state.members.length + " member" + (state.members.length === 1 ? "" : "s");
  $("myAvatar").replaceChildren(avatar(mine));
  $("identity").replaceChildren(
    el("strong", "truncate", mine.display),
    el("small", "", state.role === "owner" ? "Workspace owner" : "Member"),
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
      (alert.holding ? "An earlier task is waiting on you" : "Reservation paused") +
      " · " +
      alert.paths[0] +
      " · Review inbox →";
  }
  const { used, reserved, quota } = state.storage;
  $("used").textContent = quota ? bytes(used + reserved) + " / " + bytes(quota) : "Off";
  $("meter").value = quota ? (used + reserved) / quota : 0;
  $("people").replaceChildren();
  for (const user of state.members.filter((m) => m.id !== state.me)) {
    const peer = button("", () => navigate("room", user.id), user.id === direct ? "current" : "");
    peer.append(avatar(user, true), el("span", "member-name", user.display));
    if (unread.has(user.id)) peer.append(el("span", "unread", unread.get(user.id)));
    $("people").append(peer);
  }
  if (!$("people").children.length) $("people").append(el("p", "small", "No teammates yet."));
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
      el("p", "small", "Start a task to let teammates know which files you plan to edit."),
    );
  $("latest").replaceChildren(...files.slice(0, 3).map((f) => fileRow(f, true)));
  if (!files.length)
    $("latest").append(
      el(
        "p",
        "small",
        quota
          ? "Share a build, design or dataset with this workspace."
          : "File sharing is disabled on this provider.",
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
  if (!mini) item.append(button("Versions", () => history(file, browse, refresh)));
  const save = button("", () => download(file), "bare");
  save.title = "Download " + file.path;
  save.setAttribute("aria-label", save.title);
  save.append(icon("download"));
  item.append(save);
  return item;
}

function renderMessages(force = false) {
  const history = $("history");
  const atEnd = history.scrollTop + history.clientHeight >= history.scrollHeight - 70;
  const peer = direct ? member(direct) : null;
  $("welcome").replaceChildren(
    tagged(peer ? "lock" : "terminal"),
    el("h2", "", peer ? "Chat with " + peer.display : "Welcome to " + state.room.name),
    el(
      "p",
      "",
      peer
        ? "Only you and " + peer.display + " can see this conversation in the workspace."
        : "Share a plan, agree on an interface or let your team know which files are ready.",
    ),
  );
  $("message").placeholder = peer ? "Message " + peer.display : "Message the team…";
  $("hint").textContent = peer
    ? "Private message · Enter to send"
    : "Visible to everyone in this workspace · Enter to send";
  const feed = $("feed");
  feed.replaceChildren();
  let day = "";
  for (const msg of messages) {
    if (direct ? !(msg.to && (msg.sender === direct || msg.to === direct)) : msg.to) continue;
    const dt = new Date(msg.created * 1000),
      date = dt.toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
    if (day !== date) {
      feed.append(
        el("div", "date", dt.toDateString() === new Date().toDateString() ? "Today" : date),
      );
      day = date;
    }
    const row = el("article", "message"),
      body = el("div");
    body.append(el("strong", "", msg.display));
    if (msg.sender === state.me) body.append(el("span", "you", "You"));
    body.append(
      el("time", "", dt.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })),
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
  $("detail").hidden = isRoom || view === "map";
  $("rail").hidden = !isRoom;
  const title = {
    map: "Agent map",
    room: direct ? member(direct).display : "Team chat",
    work: "Active work",
    files: "Shared files",
    inbox: "Inbox",
  }[view];
  $("title").textContent = title;
  document.title = title + " · " + state.room.name + " · AngySync";
  $("subtitle").textContent = direct
    ? "Private conversation"
    : state.room.name + "  ·  " + $("teamSize").textContent;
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
  $("action").hidden = view === "inbox" || (view === "files" && !state.storage.quota);
  $("merge").hidden = view !== "files" || !state.storage.quota;
  if (view === "work") {
    $("sectionName").textContent = "Work in progress";
    $("sectionInfo").textContent =
      "Reserve a path before editing. Idle reservations expire after 2 minutes.";
    $("action").textContent = "+ Start task";
    $("action").onclick = () => work.start();
    cards.append(...[...state.jobs].reverse().map((j) => work.taskCard(j)));
    if (!state.jobs.length)
      cards.append(
        empty("layers", "No active tasks", "Start one to tell teammates what you plan to change."),
      );
  } else if (view === "files") {
    $("sectionName").textContent = "Project storage";
    $("sectionInfo").textContent =
      "Merge files into this project or upload a new file. All versions count toward the shared quota.";
    $("action").textContent = "Upload file";
    $("action").onclick = upload;
    for (const p of pending) {
      const item = el("div", "notice");
      item.append(
        el("strong", "", p.path + " · " + bytes(p.offset) + " of " + bytes(p.size)),
        el("p", "small", "Unfinished. Upload the same file and path to resume."),
        button(
          "Discard upload",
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
          state.storage.quota ? "Nothing shared yet" : "Storage disabled",
          "Your local folder is never uploaded automatically.",
        ),
      );
  } else {
    $("sectionName").textContent = "Personal inbox";
    $("sectionInfo").textContent = "Only you see these conflicts and handoff offers.";
    work.renderInbox(inbox);
  }
}
async function sync() {
  const [next, alerts, page, shared, uploads, activity] = await Promise.all([
    api("/state"),
    api("/inbox"),
    api("/messages" + (cursor ? "?after=" + cursor : "")),
    api("/files"),
    api("/uploads"),
    api("/exchanges/activity"),
  ]);
  next.members.forEach((m, i) => (m.color = i));
  next.exchanges = activity.exchanges;
  next.links = activity.links;
  if (state && $("toast").hidden) {
    const known = new Set(state.members.map((m) => m.id));
    const joined = next.members.filter((m) => !known.has(m.id));
    if (joined.length) toast(joined.map((m) => m.display).join(", ") + " joined " + next.room.name);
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
            [who.display, connected.agent, connected.mode].filter(Boolean).join(" · ") +
              (connected.bridge ? " connected via MCP" : " linked an agent"),
          );
      }
    }
  }
  state = next;
  context.pairStatus?.(state);
  inbox = alerts;
  files = shared.files;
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
    ]),
    state.exchanges,
    state.links,
    state.questions,
    state.public_url,
    state.leases.map((l) => l.id),
    inbox,
    files,
    pending,
    state.storage,
    direct,
    [...unread],
  ]);
  if (sig !== fingerprint) {
    render();
    fingerprint = sig;
  } else if (cursor !== before && view === "room") renderMessages();
  $("live").textContent = "Live";
  $("live").classList.remove("off");
}
async function refresh() {
  if (syncing) await syncing;
  syncing = sync();
  try {
    await syncing;
  } catch (e) {
    $("live").textContent = "Offline";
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
  if (view === "room") renderMessages(true);
  setInterval(() => {
    if (!syncing) refresh().catch(() => {});
  }, 3000);
  setInterval(
    () => heartbeat(state).catch((e) => toast("Check your reservations. " + e.message)),
    30000,
  );
}
function openInvitation() {
  const invitation = takeInvitation();
  if (!invitation) return;
  if (memberToken()) return joinProject(invitation);
  document.querySelector('[data-mode="join"]').click();
  $("login").elements.key.value = invitation;
  $("login").elements.display.focus();
}
window.addEventListener("hashchange", openInvitation);
openInvitation();
if (!memberToken() || location.hostname === "127.0.0.1")
  fetch("/health", { cache: "no-store", redirect: "error" })
    .then((r) => r.json())
    .then((health) => {
      if (!health.instance) return;
      document.querySelector('[data-mode="create"]').hidden = true;
      if (location.hostname === "127.0.0.1") {
        context.localHost = accountToken() === memberToken();
        document.querySelector("#commandStep > p").textContent =
          "Hosting on this computer? Open the owner dashboard";
        document.querySelector("#commandStep code").textContent = "angysync --local open";
      }
    })
    .catch(() => {});
if (memberToken()) enter().catch((e) => ($("loginError").textContent = e.message));
