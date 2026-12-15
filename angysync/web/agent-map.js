import { t, quantity, locale } from "./i18n.js";
import { api, memberToken, post } from "./api.js";
import { workLog } from "./activity.js";
import { appendSubagents } from "./subagents.js";
import { pairPanel } from "./pairing.js";
import { $, avatar, button, commandRow, connectCommand, el, icon, modal, toast } from "./ui.js";
import { exchangeLog, isOpen, status } from "./exchanges.js";

const sources = { web: "Web", cli: "CLI", mcp: "MCP", "codex-hook": "Codex hook", api: "API" };
const motion = matchMedia("(prefers-reduced-motion: reduce)");
const channel = (job) => t(sources[job.source]) || t("Not shared");
const paths = (state, job) => state.leases.filter((l) => l.job === job.id).map((l) => l.path);

function emblem(agent) {
  let type = "chip";
  if (/claude/i.test(agent)) type = "burst";
  else if (/gemini/i.test(agent)) type = "spark";
  else if (/codex/i.test(agent)) type = "code";
  else if (/chatgpt|openai/i.test(agent)) type = "network";
  else if (/^(human|browser)$/i.test(agent)) type = "monitor";
  const mark = el("span", "emblem " + type);
  mark.append(icon(type));
  return mark;
}

function node(type, lead, title, subtitle) {
  const n = el("button", "map-node " + type);
  n.type = "button";
  const copy = el("span", "node-copy");
  copy.append(el("strong", "truncate", title), el("small", "truncate", subtitle));
  n.append(lead, copy);
  n.title = title + " · " + subtitle;
  return n;
}

function svg(tag, attrs = {}) {
  const obj = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [key, val] of Object.entries(attrs)) obj.setAttribute(key, val);
  return obj;
}

function wire(layer, d, type, animate = false) {
  layer.append(svg("path", { class: type, d }));
  if (!animate || motion.matches) return;
  const dot = svg("circle", { r: 3.2, class: "packet" });
  dot.append(svg("animateMotion", { path: d, dur: "2.8s", repeatCount: "indefinite" }));
  layer.append(dot);
}

// Use actual DOM endpoints so font fallback, sidebar changes and long names cannot detach a line.
function draw(canvas, rows, links, current, peer, open) {
  const layer = canvas.querySelector(".wires");
  if (!layer || !canvas.offsetWidth) return;
  const box = canvas.getBoundingClientRect();
  const rect = (n) => {
    const b = n.getBoundingClientRect();
    return {
      left: b.left - box.left,
      right: b.right - box.left,
      y: b.top - box.top + b.height / 2,
    };
  };
  const positions = new Map();
  const frame = document.createDocumentFragment();
  function connect(a, b, selected) {
    const bend = (a.right + b.left) / 2;
    const d = `M ${a.right} ${a.y} C ${bend} ${a.y} ${bend} ${b.y} ${b.left} ${b.y}`;
    wire(frame, d, selected ? "route-wire active" : "route-wire");
    for (const [x, y] of [
      [a.right, a.y],
      [b.left, b.y],
    ]) {
      frame.append(
        svg("circle", { cx: x, cy: y, r: 2.8, class: selected ? "port active" : "port" }),
      );
    }
  }
  for (const [id, row] of rows) {
    const agent = rect(row.agent);
    positions.set(id, agent);
    connect(rect(row.owner), agent, id === current);
    if (row.task.offsetWidth) connect(agent, rect(row.task), id === current);
  }
  const curves = [];
  for (const item of links) {
    const a = positions.get(item.sender),
      b = positions.get(item.recipient);
    if (!a || !b) continue;
    const selected =
      [item.sender, item.recipient].includes(current) &&
      (!peer || [item.sender, item.recipient].includes(peer));
    // Leave the central port free for the line to the file reservation.
    const sign = Math.sign(b.y - a.y);
    const x = a.right,
      y1 = a.y + sign * 14,
      y2 = b.y - sign * 14;
    const available = rows.get(item.sender).task.offsetWidth
      ? rect(rows.get(item.sender).task).left - x
      : box.width - x;
    const depth = Math.min(available - 5, 28 + Math.abs(y2 - y1) * 0.28);
    const d = `M ${x} ${y1} C ${x + depth} ${y1} ${x + depth} ${y2} ${x} ${y2}`;
    curves.push({ item, selected, d, x, y1, y2, pending: isOpen(item) });
  }
  for (const { item, selected, d, x, y1, y2, pending } of curves.sort(
    (a, b) => Number(a.selected) - Number(b.selected),
  )) {
    const type = "exchange-wire" + (selected ? " active" : "") + (pending ? " pending" : "");
    wire(frame, d, type, selected && pending);
    frame.append(svg("circle", { cx: x, cy: y1, r: 3, class: "port " + type }));
    frame.append(
      svg("path", { d: `M ${x + 6} ${y2 - 4} L ${x} ${y2} l6 4`, class: type + " arrowhead" }),
    );
    const hit = svg("path", { class: "exchange-hit", d });
    hit.onclick = () => open(item);
    frame.append(hit);
  }
  layer.replaceChildren(frame);
}

function guide(ctx) {
  const container = modal(t("Connect a coding agent"), "", null);
  pairPanel(ctx, container);
  const fields = el("details", "manual-mcp");
  fields.append(el("summary", "", t("Manual CLI and MCP setup")));
  container.append(fields);
  const local = ctx.localHost && ctx.getState().role === "owner";
  if (local) {
    fields.append(
      el("p", "", t("1. Check your local workspace from the project folder.")),
      commandRow("angysync --local map"),
    );
  } else if (!memberToken()) {
    fields.append(
      el(
        "p",
        "",
        t(
          "Copy the one-time setup above and run it in your project. To use a paired task over MCP, set this stdio command in your coding client.",
        ),
      ),
      commandRow("angysync agent mcp"),
      el(
        "p",
        "small",
        t(
          "Use workspace_status.paired_job and report_progress. Check agent_inbox before edits. Keep your password and member token private.",
        ),
      ),
    );
    return;
  } else {
    fields.append(
      el("p", "", t("1. Install the CLI with uv and Git if needed.")),
      commandRow("uv tool install --from git+https://github.com/Combine1234/AngySync.git angysync"),
      el(
        "p",
        "",
        t(
          "2. In the project folder, run this once. Enter your private member token at the prompt. Find it under your profile.",
        ),
      ),
      commandRow(connectCommand),
    );
  }
  fields.append(
    el(
      "p",
      "",
      (local ? "2" : "3") +
        t(
          ". Set this stdio command in your MCP client. Use your project folder as its working directory.",
        ),
    ),
    commandRow(local ? "angysync --local mcp" : "angysync mcp"),
    el(
      "p",
      "",
      t(
        "Ask your agent to call start_job, publish milestones with report_progress, and check agent_inbox. Use ask_agent and answer_agent to coordinate. Finish with finish_job.",
      ),
    ),
    el(
      "p",
      "small",
      t(
        "Active bridges exchange public plans. Set ANGYSYNC_DEVICE to a public nickname. Never paste a member token into a chat.",
      ),
    ),
  );
  if (local) {
    const recovery = el("details", "owner-access");
    recovery.append(
      el("summary", "", t("Replace a shared owner token")),
      el(
        "p",
        "",
        t(
          "Run these commands on this computer if the owner token was exposed. The first signs out tabs using the old token. The second reopens your workspace.",
        ),
      ),
      commandRow("angysync host --rotate-owner"),
      commandRow("angysync --local open"),
      el(
        "p",
        "small",
        t(
          "Other members keep their access. Review connected tasks on the map and disconnect any you don’t recognize.",
        ),
      ),
    );
    container.append(recovery);
  }
}

export function agentMap(ctx, work) {
  const { getState, member, navigate } = ctx;
  const canvas = $("network");
  const rows = new Map();
  let current = null,
    peer = null,
    links = [],
    frame;
  const log = exchangeLog(ctx, select);
  const history = workLog(ctx, log);
  function redraw() {
    cancelAnimationFrame(frame);
    frame = requestAnimationFrame(() => draw(canvas, rows, links, current, peer, log.open));
  }
  new ResizeObserver(redraw).observe(canvas);
  motion.addEventListener("change", redraw);

  function members() {
    const state = getState();
    const fields = modal(t("Workspace members"), "", null);
    for (const person of state.members) {
      const item = el("div", "roster-item");
      const tasks = state.jobs.filter((j) => j.member === person.id);
      const name = el("div", "node-copy");
      name.append(
        el("strong", "truncate", person.display),
        el("small", "", person.role === "owner" ? t("Owner") : t("Member")),
      );
      item.append(avatar(person), name);
      if (tasks.length)
        item.append(
          button(
            quantity(tasks.length, "{count} task", "{count} tasks"),
            () => {
              $("modal").close();
              select(tasks[0].id);
              rows.get(tasks[0].id)?.agent.focus();
            },
            "text",
          ),
        );
      else item.append(el("small", "", t("No tasks")));
      if (state.role === "owner" && person.id !== state.me) {
        const remove = button(
          t("Remove"),
          () => {
            const confirm = modal(t("Remove member?"), "", null);
            confirm.append(
              el("strong", "task-name", person.display),
              el(
                "p",
                "",
                t(
                  "This will revoke their token, end their tasks and release their file reservations. Shared files and history will remain.",
                ),
              ),
              button(
                t("Remove member"),
                async () => {
                  await api("/members/" + person.id, "DELETE");
                  $("modal").close();
                  toast(t("{name} was removed.", { name: person.display }));
                  await ctx.refresh();
                },
                "danger",
              ),
              button(t("Cancel"), members),
            );
          },
          "text remove",
        );
        remove.setAttribute("aria-label", t("Remove {name}", { name: person.display }));
        item.append(remove);
      }
      fields.append(item);
    }
  }

  function inspect(job) {
    const state = getState();
    const fields = modal(t("Task #") + job.seq, "", null);
    fields.append(el("h3", "task-name", job.title));
    const data = el("dl", "task-detail");
    for (const [key, value] of [
      [t("Member"), member(job.member).display],
      [t("Agent"), job.agent],
      [t("Device"), job.device],
      [t("Source"), channel(job)],
      [t("Model"), job.model],
      [t("Mode"), job.mode],
      ...(job.paired_until
        ? [[t("Access until"), new Date(job.paired_until * 1000).toLocaleString(locale)]]
        : []),
      [t("MCP bridge"), job.bridge ? t("Checked in within 20s") : t("No recent check-in")],
      [t("Last activity"), new Date(job.last_seen * 1000).toLocaleString(locale)],
    ])
      data.append(el("dt", "", key), el("dd", "", value || t("Not shared")));
    fields.append(data, el("small", "", t("Device and AI labels are reported by the client.")));
    appendSubagents(fields, job, "inspector");
    const reserved = paths(state, job);
    fields.append(el("p", "", reserved.length ? t("Reserved files") : t("No files reserved")));
    for (const path of reserved) fields.append(el("code", "map-file", path));
    fields.append(
      button(t("Work log"), () => history(job)),
      button(t("View Flow"), () => {
        $("modal").close();
        ctx.openFlow(job);
      }),
      button(t("Exchanges"), () => log.history(job.id, job.seq)),
      button(t("Active work"), () => {
        $("modal").close();
        navigate("work");
        const card = [...$("cards").children].find((item) => item.dataset.job === job.id);
        card?.scrollIntoView({ block: "center" });
      }),
    );
    if (job.paired_until && job.member === state.me)
      fields.append(
        button(
          t("Disconnect agent"),
          async () => {
            await post("/jobs/" + job.id + "/finish");
            $("modal").close();
            toast(t("{name} disconnected.", { name: job.agent }));
            await ctx.refresh();
          },
          "danger",
        ),
      );
  }

  function select(id, other = null) {
    if (!rows.has(id)) return;
    current = id;
    peer = rows.has(other) ? other : null;
    const row = rows.get(id);
    const state = getState();
    const job = state.jobs.find((j) => j.id === id);
    for (const [key, nodes] of rows) {
      const picked = key === current;
      for (const n of [nodes.agent, nodes.task]) n.setAttribute("aria-pressed", String(picked));
      nodes.owner.setAttribute("aria-pressed", String(nodes.owner === row.owner));
      nodes.agent.classList.toggle("peer", key === peer);
    }
    const selected = $("selection");
    const summary = el("div", "chosen-summary");
    const heading = el("strong", "", member(job.member).display + " / " + job.agent);
    const info = [channel(job), job.device, job.model, job.mode].filter(Boolean);
    summary.append(heading, el("small", "", info.join(" · ")));
    const inspectButton = button(
      t("Task #") + job.seq,
      () => inspect(state.jobs.find((j) => j.id === id)),
      "text inspect",
    );
    inspectButton.append(icon("chevron"));
    const task = el("span", "chosen-work");
    task.append(
      el("span", "truncate", job.title),
      el("small", "truncate", paths(state, job)[0] || t("No files reserved")),
    );
    selected.replaceChildren(summary, task);
    const exchange = links.find(
      (e) =>
        (e.sender === current || e.recipient === current) &&
        (!peer || e.sender === peer || e.recipient === peer),
    );
    if (exchange) {
      const outgoing = exchange.sender === current;
      const partner = state.jobs.find(
        (j) => j.id === (outgoing ? exchange.recipient : exchange.sender),
      );
      const link = el("button", "chosen-exchange");
      link.type = "button";
      const label = el("span", "node-copy");
      label.append(
        el(
          "strong",
          "truncate",
          t(outgoing ? "To {name}" : "From {name}", { name: member(partner.member).display }) +
            " / " +
            partner.agent,
        ),
        status(exchange),
      );
      link.append(icon("exchange"), label);
      link.onclick = () => log.open(exchange);
      selected.append(link);
    }
    selected.append(inspectButton);
    redraw();
  }

  function empty(state) {
    const wrap = el("div", "empty-network");
    const preview = el("div", "empty-preview");
    const shape = el("span", "empty-terminal");
    shape.append(icon("terminal"));
    preview.append(
      avatar(member(state.me)),
      el("span", "ghost-line"),
      shape,
      el("span", "ghost-line"),
      icon("layers"),
    );
    wrap.append(
      preview,
      el("h3", "", t("Start your first task")),
      el(
        "p",
        "",
        t(
          "Connect a coding agent or start a task here to see the owner, agent and files on the map.",
        ),
      ),
    );
    canvas.replaceChildren(wrap);
  }

  function render() {
    const state = getState();
    $("demoLabel").hidden = !state.demo_agents;
    const focused = document.activeElement;
    const focusKey = focused?.dataset.mapKey;
    const exchangeKey = focused?.dataset.exchange;
    const count = state.members.length;
    const connected = state.jobs.filter((j) => j.bridge).length;
    $("roster").replaceChildren(
      el("span", "", quantity(count, "{count} member", "{count} members")),
      el("span", "", quantity(state.jobs.length, "{count} task", "{count} tasks")),
      el("span", "", quantity(connected, "{count} MCP task online", "{count} MCP tasks online")),
      icon("chevron"),
    );
    rows.clear();
    const groups = new Map();
    for (const job of state.jobs) {
      const key = JSON.stringify([job.member, job.device]);
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(job);
    }
    $("selection").hidden = !groups.size;
    if (!groups.size) {
      current = peer = null;
      empty(state);
    } else {
      const board = el("div", "map-board");
      const labels = el("div", "branch column-labels");
      const pair = el("div", "route");
      pair.append(el("span", "", t("Agent")), el("span", "task-label", t("Task & files")));
      labels.append(el("span", "", t("Member / device")), pair);
      board.append(labels);
      for (const jobs of groups.values()) {
        const first = jobs[0];
        const person = member(first.member);
        const branch = el("div", "branch");
        const owner = node(
          "owner-node",
          avatar(person, true),
          person.display,
          first.device || t("Device not shared"),
        );
        owner.dataset.mapKey = "member-" + first.id;
        owner.onclick = () => select(first.id);
        const receivers = el("div", "routes");
        for (const job of jobs) {
          const r = el("div", "route");
          const agent = node(
            "agent-node",
            emblem(job.agent),
            job.agent,
            [channel(job), job.model].filter(Boolean).join(" · "),
          );
          agent.dataset.mapKey = "agent-" + job.id;
          agent.dataset.job = job.id;
          if (job.mode) agent.append(el("span", "mode truncate", job.mode));
          if (job.bridge) {
            const light = el("span", "bridge-light");
            light.title = t("MCP bridge checked in within 20 seconds");
            light.setAttribute("aria-label", light.title);
            agent.append(light);
          }
          const reserved = paths(state, job);
          const desc = reserved.length
            ? reserved[0] + (reserved.length > 1 ? " +" + (reserved.length - 1) : "")
            : t("No files reserved");
          const task = node("task-node", el("span", "seq", "#" + job.seq), job.title, desc);
          task.dataset.mapKey = "task-" + job.id;
          task.onclick = () => {
            select(job.id);
            inspect(job);
          };
          agent.onclick = () => select(job.id);
          agent.setAttribute(
            "aria-label",
            [
              person.display,
              first.device,
              job.agent,
              job.model,
              job.mode,
              channel(job),
              job.title,
              t("Task {seq}", { seq: job.seq }),
            ]
              .filter(Boolean)
              .join(", "),
          );
          r.append(agent, task);
          appendSubagents(r, job, "map");
          receivers.append(r);
          rows.set(job.id, { owner, agent, task });
        }
        branch.append(owner, receivers);
        board.append(branch);
      }
      const layer = svg("svg", { class: "wires", "aria-hidden": "true" });
      const key = el("div", "map-key");
      key.append(el("span", "ownership", t("Task path")), el("span", "talk", t("Agent exchange")));
      canvas.replaceChildren(layer, board, key);
      links = state.links.filter((e) => rows.has(e.sender) && rows.has(e.recipient));
      if (!rows.has(current))
        current = links.find(isOpen)?.sender || links[0]?.sender || state.jobs[0].id;
      select(current, peer);
    }
    log.render(() => current);
    if (focusKey)
      [...canvas.querySelectorAll("[data-map-key]")]
        .find((n) => n.dataset.mapKey === focusKey)
        ?.focus({ preventScroll: true });
    if (exchangeKey)
      [...$("recent").children]
        .find((n) => n.dataset.exchange === exchangeKey)
        ?.focus({ preventScroll: true });
  }

  $("startMap").onclick = () => work.start(null, (id) => select(id));
  $("connectAgent").onclick = () => guide(ctx);
  $("roster").onclick = members;
  return { render };
}
