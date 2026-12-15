import { api } from "./api.js";
import { $, button, el, field, icon, modal } from "./ui.js";

const labels = {
  started: "Started",
  progress: "Progress",
  finished: "Finished",
  snapshot: "Last known state",
};

// Both histories use an ID cursor. Discard late responses after a search or a room change.
export function historyList(ctx, { path, select, search, list, query, rows, render, empty }) {
  const room = ctx.getState().room.id;
  let version = 0,
    timer;
  async function load(before) {
    const request = ++version;
    const params = new URLSearchParams({ limit: 15 });
    if (before) params.set("before", before);
    if (search.value.trim()) params.set("q", search.value.trim());
    query(params, select.value);
    $("formError").textContent = "";
    list.setAttribute("aria-busy", "true");
    if (!before) list.replaceChildren(el("p", "small", "Loading…"));
    const valid = () => request === version && list.isConnected && ctx.getState().room.id === room;
    try {
      const data = await api(path + "?" + params);
      if (!valid()) return;
      if (before) list.querySelector(".older")?.remove();
      else list.replaceChildren();
      list.append(...data[rows].map(render));
      if (!list.children.length) list.append(el("p", "small", empty));
      if (data.before)
        list.append(button("Load older", () => load(data.before), "secondary older"));
    } catch (error) {
      if (!valid()) return;
      if (!before) list.replaceChildren();
      $("formError").textContent = error.message;
    } finally {
      if (valid()) list.removeAttribute("aria-busy");
    }
  }
  select.onchange = () => {
    clearTimeout(timer);
    load();
  };
  search.oninput = () => {
    ++version;
    clearTimeout(timer);
    list.replaceChildren();
    timer = setTimeout(() => {
      if (list.isConnected) load();
    }, 180);
  };
  load();
}

export function workLog(ctx, exchanges) {
  const { getState, member } = ctx;
  function show(task = null) {
    const fields = modal("Work log", "", null);
    const filters = el("div", "history-filters");
    fields.append(filters);
    const select = field("Task", "select", {}, filters);
    select.add(new Option("All updates", "all"));
    select.add(new Option("Finished tasks", "finished"));
    select.add(new Option("My tasks", "mine"));
    for (const job of getState().jobs)
      select.add(
        new Option("#" + job.seq + " · " + member(job.member).display + " / " + job.agent, job.id),
      );
    if (task && !getState().jobs.some((j) => j.id === task.id))
      select.add(new Option("#" + task.seq + " · " + task.agent, task.id));
    select.value = task?.id || "all";
    const search = field(
      "Search work log",
      "search",
      { maxLength: 120, placeholder: "#, person or plan" },
      filters,
    );
    const list = el("div", "work-timeline");
    fields.append(list);
    function row(item) {
      const entry = el("article", "work-update " + item.kind);
      const meta = el("div", "work-meta");
      const time = new Date(item.created * 1000);
      const stamp = el(
        "time",
        "",
        time.toLocaleString(undefined, {
          month: "short",
          day: "numeric",
          hour: "2-digit",
          minute: "2-digit",
        }),
      );
      stamp.dateTime = time.toISOString();
      stamp.title = time.toLocaleString();
      const labelKind =
        item.kind === "snapshot" && item.ended != null
          ? "Finished · saved state"
          : labels[item.kind];
      meta.append(el("span", "", labelKind), stamp);
      const label = "#" + item.seq + " · " + item.display + " / " + item.agent;
      const summary = el("strong", "work-owner", label);
      const origin = [item.device, item.source?.toUpperCase(), item.model, item.mode].filter(
        Boolean,
      );
      entry.append(meta, summary);
      if (origin.length) entry.append(el("small", "work-origin", origin.join(" · ")));
      entry.append(el("p", "work-title", item.title));
      const links = el("div", "work-links");
      if (select.value !== item.job) {
        links.append(button("Task #" + item.seq, () => show({ ...item, id: item.job }), "text"));
      }
      links.append(button("Exchanges", () => exchanges.history(item.job, item.seq), "text"));
      entry.append(links);
      return entry;
    }
    historyList(ctx, {
      path: "/activity",
      select,
      search,
      list,
      rows: "updates",
      render: row,
      empty: "No matching work updates.",
      query: (params, value) => {
        if (value === "finished" || value === "mine") params.set("view", value);
        else if (value !== "all") params.set("job", value);
      },
    });
  }
  const open = button("Work log", () => show(), "work-log-button");
  open.prepend(icon("clock"));
  open.id = "workLog";
  $("roster").closest(".map-head").querySelector("h2").after(open);
  return show;
}
