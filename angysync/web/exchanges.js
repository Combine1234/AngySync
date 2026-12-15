import { t, quantity, locale } from "./i18n.js";
import { api, post } from "./api.js";
import { historyList } from "./activity.js";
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
  const tag = el("span", "exchange-status " + item.status, t(statuses[item.status]));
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
  return new Date(seconds * 1000).toLocaleString(locale, {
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
    const fields = modal(t("Ask another agent"), t("Send question"), async () => {
      await post("/jobs/" + from.value + "/ask", {
        to: to.value,
        text: text.value.trim(),
        via: "web",
      });
      await refresh();
      highlight(from.value, to.value);
      toast(t("Question sent to the selected task"));
    });
    fields.append(
      el(
        "p",
        "small",
        t(
          "The workspace will see this question as a member request from your task. An agent or its owner can answer.",
        ),
      ),
    );
    const from = field(t("Your task"), "select", { required: true });
    const to = field(t("Send to"), "select", { required: true });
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
    const text = field(t("Question"), "text", {
      required: true,
      maxLength: 2000,
      placeholder: t("Which response fields should I expect?"),
    });
    text.focus();
  }

  function detail(item) {
    const state = getState();
    const canReply =
      item.kind === "question" &&
      isOpen(item) &&
      state.jobs.some((j) => j.id === item.recipient && j.member === state.me);
    const fields = modal(
      t("Exchange #") + item.id,
      canReply ? t("Reply as member") : "",
      async () => {
        await post("/jobs/" + item.recipient + "/answer", {
          question: item.id,
          text: reply.value.trim(),
          via: "web",
        });
        await refresh();
        highlight(item.sender, item.recipient);
        toast(t("Reply saved"));
      },
    );
    fields.append(status(item));
    if (item.follow_up_of) {
      const action =
        item.continued_by_job === item.recipient ? t("Picked up from") : t("Follow-up to");
      fields.append(
        button(
          action + " #" + item.follow_up_of,
          () => open({ id: item.follow_up_of }),
          "text exchange-link",
        ),
      );
    }
    if (item.continued_by)
      fields.append(
        button(
          t("Continued in #") + item.continued_by,
          () => open({ id: item.continued_by }),
          "text exchange-link",
        ),
      );
    const add = (side, text, at, via) => {
      const entry = el("section", "exchange-entry");
      entry.append(
        el("strong", "", description(item, side)),
        el("small", "", t(channels[via]) + " · " + timestamp(at)),
        el("p", "", text),
      );
      fields.append(entry);
    };
    add("sender", item.question, item.created, item.via);
    if (item.answered != null) add("recipient", item.answer, item.answered, item.reply_via);
    else {
      fields.append(el("p", "small", t("To {name}", { name: description(item, "recipient") })));
      if (item.received != null)
        fields.append(el("small", "", t("Received {time}", { time: timestamp(item.received) })));
      if (item.kind === "plan" && isOpen(item))
        fields.append(
          el("p", "small", t("Waiting for the receiving MCP bridge to share its public plan.")),
        );
    }
    let reply;
    if (canReply) {
      reply = field(t("Public reply"), "text", { required: true, maxLength: 2000 });
      fields.append(
        el("p", "small", t("Your reply will be labeled as a member response from the web.")),
      );
    }
    if (item.kind !== "question" || item.status !== "closed" || item.continued_by) return;
    const owned = state.jobs.filter((j) => j.member === state.me);
    const recipients = state.jobs.filter((j) => j.member === item.recipient_member);
    const incoming = owned.filter((j) => j.id !== item.sender);
    if (
      item.recipient_member === state.me &&
      incoming.length &&
      state.jobs.some((j) => j.id === item.sender)
    )
      fields.append(button(t("Pick up question"), () => resume(item, incoming)));
    if (item.sender_member === state.me) {
      const from = owned.filter((j) => recipients.some((r) => r.id !== j.id));
      if (from.length)
        fields.append(button(t("Send follow-up"), () => resume(item, from, recipients)));
      else
        fields.append(
          el("p", "small", t("Both members need an active task to continue this question.")),
        );
    }
  }

  function resume(item, sources, targets = null) {
    const room = getState().room.id;
    const title = targets ? t("Send follow-up") : t("Pick up question");
    const fields = modal(title, title, async () => {
      if (getState().room.id !== room)
        throw Error(t("The workspace changed. Open this question again."));
      const result = await post("/jobs/" + source.value + "/continue", {
        question: item.id,
        to: to?.value || null,
        via: "web",
      });
      await refresh();
      if (fields !== $("fields") || !source.isConnected) return false;
      highlight(source.value, to?.value || item.sender);
      await open({ id: result.id });
      return false;
    });
    fields.append(
      el("p", "", item.question),
      el(
        "p",
        "small",
        t("This keeps the original exchange #{id} and links the new task to it.", { id: item.id }),
      ),
    );
    const option = (j) =>
      new Option(
        "#" + j.seq + " · " + member(j.member).display + " / " + j.agent + " · " + j.title,
        j.id,
      );
    const source = field(t("Your active task"), "select", { required: true });
    for (const j of sources) source.add(option(j));
    let to;
    if (targets) {
      to = field(t("Recipient task"), "select", { required: true });
      source.onchange = () =>
        to.replaceChildren(...targets.filter((j) => j.id !== source.value).map(option));
      source.onchange();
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
      el("span", "", t(channels[item.via])),
      el("time", "", timestamp(item.answered ?? item.created)),
    );
    btn.append(body, meta, icon("chevron"));
    btn.onclick = () => {
      highlight(item.sender, item.recipient);
      detail(item);
    };
    return btn;
  }

  function history(filter = "all", seq = null) {
    const fields = modal(t("Exchange history"), "", null);
    const filters = el("div", "history-filters");
    fields.append(filters);
    const select = field(t("Show"), "select", {}, filters);
    select.add(new Option(t("All exchanges"), "all"));
    select.add(new Option(t("Needs my reply"), "mine"));
    select.add(new Option(t("Waiting for a reply"), "pending"));
    select.add(new Option(t("Closed without reply"), "unresolved"));
    for (const job of getState().jobs)
      select.add(
        new Option("#" + job.seq + " · " + member(job.member).display + " / " + job.agent, job.id),
      );
    if (seq && !getState().jobs.some((j) => j.id === filter))
      select.add(new Option(t("Task #") + seq, filter));
    select.value = filter;
    const search = field(
      t("Search exchanges"),
      "search",
      { maxLength: 120, placeholder: t("Question or reply") },
      filters,
    );
    const list = el("div", "exchange-history");
    fields.append(list);
    historyList(ctx, {
      path: "/exchanges",
      select,
      search,
      list,
      rows: "exchanges",
      render: (item) => row(item, true),
      empty: t("No matching exchanges."),
      query: (query, value) => {
        if (value === "mine") {
          query.set("mine", "true");
          query.set("pending", "true");
        } else if (value === "pending" || value === "unresolved") query.set(value, "true");
        else if (value !== "all") query.set("job", value);
      },
    });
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
          quantity(
            state.questions,
            "{count} question needs your reply →",
            "{count} questions need your reply →",
          ),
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
          t(
            "When two MCP bridges connect, they exchange public plans here. Questions and replies stay with their tasks.",
          ),
        ),
      );
    }
    log.append(...items.map((item) => row(item)));
  }
  async function open(link) {
    if (link.sender) highlight(link.sender, link.recipient);
    const item = getState().exchanges.find((e) => e.id === link.id);
    if (item) return detail(item);
    const fields = modal(t("Exchange #") + link.id, "", null);
    const loading = el("p", "small", t("Loading…"));
    fields.append(loading);
    try {
      const page = await api("/exchanges?question=" + link.id);
      if (!loading.isConnected) return;
      if (page.exchanges.length) detail(page.exchanges[0]);
      else loading.textContent = t("Exchange not found.");
    } catch (error) {
      if (loading.isConnected) loading.textContent = error.message;
    }
  }
  return { render, history, open };
}
