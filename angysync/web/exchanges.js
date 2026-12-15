import { api, post } from "./api.js";
import { $, button, el, field, icon, modal, toast } from "./ui.js";

const channels = {
  mcp: "MCP",
  web: "Member via web",
  api: "API",
  cli: "CLI",
  bridge: "Auto plan",
};
const statuses = {
  waiting: "Awaiting reply",
  received: "Received",
  answered: "Answered",
  closed: "Closed",
  idle: "Idle",
};

export const isOpen = (item) => item.status === "waiting" || item.status === "received";

export function status(item) {
  const tag = el("span", "exchange-status " + item.status, statuses[item.status]);
  tag.prepend(icon(item.status === "answered" ? "check" : "clock"));
  return tag;
}

function names(item) {
  const who = el("span", "exchange-names");
  for (const side of ["sender", "recipient"]) {
    if (side === "recipient") who.append(icon("arrow"));
    const name = el("span", "truncate", item[side + "_agent"]);
    name.append(el("span", "exchange-member", " / " + item[side + "_name"]));
    name.title = name.textContent + " · #" + item[side + "_seq"];
    who.append(name);
  }
  return who;
}

function description(item, side) {
  return item[side + "_agent"] + " · " + item[side + "_name"] + " · #" + item[side + "_seq"];
}

function timestamp(seconds) {
  return new Date(seconds * 1000).toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function exchangeLog(ctx, highlight) {
  const { getState, refresh, member } = ctx;
  function ask(selection) {
    const state = getState();
    const owned = state.jobs.filter((j) => j.member === state.me);
    const fields = modal("Ask another agent", "Send question", async () => {
      await post("/jobs/" + from.value + "/ask", {
        to: to.value,
        text: text.value.trim(),
        via: "web",
      });
      await refresh();
      highlight(from.value, to.value);
      toast("Question sent to the selected task");
    });
    fields.append(
      el(
        "p",
        "small",
        "The workspace will see this question as a member request from your task. An agent or its owner can answer.",
      ),
    );
    const from = field("Your task", "select", { required: true });
    const to = field("Send to", "select", { required: true });
    const option = (j) =>
      new Option(
        "#" + j.seq + " · " + member(j.member).display + " / " + j.agent + " · " + j.title,
        j.id,
      );
    for (const job of owned) from.add(option(job));
    if (owned.some((j) => j.id === selection)) from.value = selection;
    function targets() {
      to.replaceChildren(...state.jobs.filter((j) => j.id !== from.value).map(option));
      if (selection !== from.value && state.jobs.some((j) => j.id === selection))
        to.value = selection;
    }
    from.onchange = targets;
    targets();
    const text = field("Question", "text", {
      required: true,
      maxLength: 2000,
      placeholder: "Which response fields should I expect?",
    });
    text.focus();
  }

  function detail(item) {
    const state = getState();
    const canReply =
      item.kind === "question" &&
      isOpen(item) &&
      state.jobs.some((j) => j.id === item.recipient && j.member === state.me);
    const fields = modal("Exchange #" + item.id, canReply ? "Reply as member" : "", async () => {
      await post("/jobs/" + item.recipient + "/answer", {
        question: item.id,
        text: reply.value.trim(),
        via: "web",
      });
      await refresh();
      highlight(item.sender, item.recipient);
      toast("Reply saved");
    });
    fields.append(status(item));
    const add = (side, text, at, via) => {
      const entry = el("section", "exchange-entry");
      entry.append(
        el("strong", "", description(item, side)),
        el("small", "", channels[via] + " · " + timestamp(at)),
        el("p", "", text),
      );
      fields.append(entry);
    };
    add("sender", item.question, item.created, item.via);
    if (item.answered != null) add("recipient", item.answer, item.answered, item.reply_via);
    else {
      fields.append(el("p", "small", "To " + description(item, "recipient")));
      if (item.received != null)
        fields.append(el("small", "", "Received " + timestamp(item.received)));
      if (item.kind === "plan" && isOpen(item))
        fields.append(
          el("p", "small", "Waiting for the receiving MCP bridge to share its public plan."),
        );
    }
    let reply;
    if (canReply) {
      reply = field("Public reply", "text", { required: true, maxLength: 2000 });
      fields.append(
        el("p", "small", "Your reply will be labeled as a member response from the web."),
      );
    }
  }

  function row(item, compact = false) {
    const btn = el("button", "exchange-row" + (compact ? " compact" : ""));
    btn.type = "button";
    btn.dataset.exchange = item.id;
    const body = el("span", "exchange-copy");
    const line = el("span", "exchange-line");
    line.append(names(item), status(item));
    const question = el("span", "excerpt truncate", item.question);
    body.append(line, question);
    if (item.answer != null && !compact) {
      const answer = el("span", "excerpt reply truncate", item.answer);
      answer.prepend(icon("arrow"));
      body.append(answer);
    }
    const meta = el("span", "exchange-meta");
    meta.append(
      el("span", "", channels[item.via]),
      el("time", "", timestamp(item.answered ?? item.created)),
    );
    btn.append(body, meta, icon("chevron"));
    btn.onclick = () => {
      highlight(item.sender, item.recipient);
      detail(item);
    };
    return btn;
  }

  function history(filter = "all") {
    const fields = modal("Exchange history", "", null);
    const select = field("Show", "select");
    select.add(new Option("All exchanges", "all"));
    select.add(new Option("Needs my reply", "mine"));
    select.add(new Option("Waiting for a reply", "pending"));
    for (const job of getState().jobs)
      select.add(
        new Option("#" + job.seq + " · " + member(job.member).display + " / " + job.agent, job.id),
      );
    select.value = filter;
    const list = el("div", "exchange-history");
    fields.append(list);
    let version = 0;
    async function read(before = null) {
      const req = ++version;
      const query = new URLSearchParams({ limit: 15 });
      if (select.value === "mine") {
        query.set("mine", "true");
        query.set("pending", "true");
      } else if (select.value === "pending") query.set("pending", "true");
      else if (select.value !== "all") query.set("job", select.value);
      if (before) query.set("before", before);
      else list.replaceChildren();
      $("formError").textContent = "";
      try {
        const data = await api("/exchanges?" + query);
        if (req !== version || !list.isConnected) return;
        list.querySelector(".older")?.remove();
        list.append(...data.exchanges.map((item) => row(item, true)));
        if (!list.children.length) list.append(el("p", "small", "No matching exchanges."));
        if (data.before)
          list.append(button("Load older", () => read(data.before), "secondary older"));
      } catch (e) {
        if (req === version && list.isConnected) $("formError").textContent = e.message;
      }
    }
    select.onchange = () => read();
    read();
  }

  function render(selection) {
    const state = getState();
    $("askAgent").hidden = state.jobs.length < 2 || !state.jobs.some((j) => j.member === state.me);
    $("askAgent").onclick = () => ask(selection());
    $("historyLog").hidden = !state.exchanges.length;
    $("historyLog").onclick = () => history();
    const log = $("recent");
    log.replaceChildren();
    if (state.questions) {
      log.append(
        button(
          state.questions +
            (state.questions === 1 ? " question needs" : " questions need") +
            " your reply →",
          () => history("mine"),
          "outstanding",
        ),
      );
    }
    const items = state.exchanges.slice(0, 5);
    if (!items.length) {
      log.append(
        el(
          "p",
          "log-empty",
          "When two MCP bridges connect, they exchange public plans here. Questions and replies stay with their tasks.",
        ),
      );
    }
    log.append(...items.map((item) => row(item)));
  }
  async function open(link) {
    highlight(link.sender, link.recipient);
    const item = getState().exchanges.find((e) => e.id === link.id);
    if (item) return detail(item);
    const fields = modal("Exchange #" + link.id, "", null);
    const loading = el("p", "small", "Loading…");
    fields.append(loading);
    try {
      const page = await api("/exchanges?question=" + link.id);
      if (!loading.isConnected) return;
      if (page.exchanges.length) detail(page.exchanges[0]);
      else loading.textContent = "Exchange not found.";
    } catch (error) {
      if (loading.isConnected) loading.textContent = error.message;
    }
  }
  return { render, history, open };
}
