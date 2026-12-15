import { t } from "./i18n.js";
import { api, post } from "./api.js";
import { $, el, icon, modal, button, empty, bytes, toast } from "./ui.js";
import { action, imagePath, options, previews, selector, timestamp } from "./artifacts.js";

const symbols = {
  task: "layers",
  prompt: "terminal",
  process: "chip",
  image: "spark",
  file: "file",
  git: "network",
  test: "check",
  review: "code",
  exchange: "exchange",
  subagent: "network",
  storage: "folder",
};

export function createFlow(ctx, openFile) {
  const root = $("flowView");
  const media = previews(root);
  const kinds = {
    task: t("Tasks"),
    prompt: t("Prompts"),
    process: t("Processing"),
    image: t("Images"),
    file: t("Files"),
    git: "Git",
    exchange: t("Agent exchanges"),
    subagent: t("Subagents"),
    storage: t("Storage history"),
    test: t("Tests"),
    review: t("Reviews"),
  };
  const origin = {
    host: t("Host"),
    compute: t("Host"),
    reported: t("Agent report"),
    member: t("Member"),
    workspace: t("Workspace"),
  };
  let mounted = false,
    iteration = 0,
    loading = false,
    last = "",
    roster = "",
    promptOn = false;
  let before = null;
  const pages = [];
  const content = el("div", "flow-content");
  const head = el("div", "flow-head");
  const name = el("div");
  name.append(
    el("h2", "", t("Activity flow")),
    el("p", "", t("Follow tasks, agent actions and saved versions.")),
  );
  const share = button("", () => setSharing(!promptOn), "flow-switch");
  share.id = "sharePrompts";
  share.setAttribute("role", "switch");
  share.setAttribute("aria-label", t("Share my prompts"));
  share.append(el("span", "switch-slider"), document.createTextNode(t("Share my prompts")));
  const setup = action("terminal", t("Connect agent"), () => $("connectAgent").click());
  head.append(name, share, setup);
  const filters = el("div", "flow-filters");
  const team = selector(t("Filter by member"));
  const task = selector(t("Filter by task"));
  const kind = selector(t("Filter by activity"));
  options(kind, t("All activity"), Object.entries(kinds));
  const reset = button(t("Reset"), clearFilters, "text");
  filters.append(kind, team, task, reset);
  const contentGrid = el("div", "flow-layout");
  const history = el("div", "flow-history");
  const rail = el("div", "flow-stream");
  const side = el("div", "flow-follow");
  const paging = el("div", "flow-paging");
  const previous = action("clock", t("Older events"), () => {
    pages.push(before);
    return reload();
  });
  const next = button(t("Newer events"), () => {
    pages.pop();
    return reload();
  });
  const latest = button(
    t("Back to live"),
    () => {
      pages.length = 0;
      return reload();
    },
    "text",
  );
  const warn = el("p", "flow-error");
  warn.setAttribute("role", "status");
  warn.hidden = true;
  paging.append(previous, next);
  history.append(latest, rail, paging);
  contentGrid.append(history, side);
  content.append(head, filters, warn, contentGrid);
  root.append(content);
  for (const filter of [task, kind, team])
    filter.onchange = () => {
      pages.length = 0;
      void reload();
    };

  async function setSharing(enable) {
    const commit = async () => {
      const result = await post("/flow/preferences", { enabled: enable });
      syncToggle(result.enabled);
      ctx.getState().share_prompts = result.enabled;
      toast(
        result.enabled
          ? t("Sharing enabled for your future prompts here.")
          : t("Prompt sharing off. Previously shared prompts remain in Flow."),
      );
      void reload();
    };
    if (!enable) return commit();
    const fields = modal(t("Share your prompts here?"), t("Enable sharing"), commit);
    fields.append(
      el(
        "p",
        "",
        t(
          "Everyone in this workspace can read your new prompts, including future members. This setting only affects your membership here.",
        ),
      ),
      el(
        "p",
        "",
        t(
          "For automatic sharing, use Connect agent with Flow hooks in a supported project. Avoid including secrets or private data. Filters can miss sensitive text.",
        ),
      ),
      el(
        "p",
        "",
        t(
          "Switch off at any time. You can remove individual prompts already shared from this view.",
        ),
      ),
    );
  }
  function syncToggle(enabled) {
    promptOn = enabled;
    share.setAttribute("aria-checked", String(enabled));
    share.title = enabled ? t("Turn off automatic sharing") : t("Off for this workspace");
  }
  function removePrompt(id) {
    modal(t("Remove this prompt?"), t("Remove from Flow"), async () => {
      await api("/flow/prompts/" + id, "DELETE");
      await reload();
    }).append(
      el(
        "p",
        "",
        t(
          "It will disappear from the shared history. Teammates may have already seen or copied it.",
        ),
      ),
    );
  }
  function choose(id) {
    task.value = id;
    team.value = "";
    pages.length = 0;
    return reload();
  }
  function clearFilters() {
    kind.value = "";
    return choose("");
  }
  function follow(tasks, events) {
    const prompt = events.find((e) => e.kind === "prompt");
    const key = JSON.stringify([tasks, task.value, prompt?.id]);
    if (key === roster) return;
    roster = key;
    side.replaceChildren();
    if (prompt) {
      const jump = button(
        "",
        () => {
          const item = rail.querySelector('[data-id="' + prompt.id + '"]');
          item?.scrollIntoView({ block: "center" });
          item?.focus({ preventScroll: true });
        },
        "flow-last-prompt",
      );
      jump.append(
        el("span", "", t("Shared prompt") + " · #" + prompt.seq),
        el("strong", "", prompt.display),
        el("p", "", prompt.detail),
      );
      side.append(jump);
    }
    side.append(el("h3", "", t("Track a task")));
    const open = tasks.filter((item) => !item.ended);
    const picks = [...open, ...tasks.filter((item) => item.ended)].slice(0, 6);
    const focus = tasks.find((item) => item.id === task.value);
    if (focus && !picks.includes(focus)) picks.unshift(focus);
    for (const item of picks) {
      const selected = item.id === task.value;
      const row = button("", () => choose(selected ? "" : item.id), "flow-track");
      row.setAttribute("aria-pressed", String(selected));
      const heading = el("span", "flow-track-meta");
      heading.append(
        icon(item.ended ? "check" : "clock"),
        document.createTextNode("#" + item.seq + " · " + item.display),
      );
      row.append(
        heading,
        el("strong", "", item.title),
        el("small", "", item.agent + " · " + (item.ended ? t("Finished") : t("Active"))),
      );
      side.append(row);
    }
    if (!picks.length) side.append(el("p", "", t("New tasks appear here.")));
    side.append(
      action("plus", t("Start task"), () => $("startMap").click(), "text"),
      el(
        "p",
        "flow-tips",
        t(
          "Flow shows workspace events and actions reported by connected agents. Only shared prompts and exported files appear here.",
        ),
      ),
    );
  }
  function eventCard(event) {
    const node = el("article", "flow-event");
    node.dataset.id = event.id;
    node.dataset.kind = event.kind;
    node.dataset.status = event.status;
    node.tabIndex = -1;
    const mark = el("div", "flow-point");
    mark.append(icon(symbols[event.kind] || "clock"));
    const body = el("div", "flow-detail");
    const meta = el("div", "flow-meta");
    meta.append(el("strong", "", event.display));
    if (event.job) {
      const job = button(
        "#" + event.seq + " · " + event.agent,
        () => choose(event.job),
        "flow-job",
      );
      job.title = t("Follow this task");
      meta.append(job);
    }
    meta.append(el("span", "flow-status", event.status), timestamp(event.created));
    const title = el("h3", "", event.label);
    body.append(meta, title);
    if (event.detail) {
      const text = el("p", "flow-description", event.detail);
      body.append(text);
      if (event.detail.length > 450 || event.detail.split("\n").length > 6) {
        text.classList.add("is-folded");
        const more = button(
          t("Read more"),
          () => {
            const folded = text.classList.toggle("is-folded");
            more.textContent = folded ? t("Read more") : t("Collapse");
            more.setAttribute("aria-expanded", String(!folded));
          },
          "text",
        );
        more.setAttribute("aria-expanded", "false");
        body.append(more);
      }
    }
    if (event.progress != null) {
      const line = el("div", "flow-progress");
      const meter = el("progress");
      meter.max = 100;
      meter.value = event.progress;
      meter.setAttribute("aria-label", event.label);
      line.append(meter, document.createTextNode(event.progress + "%"));
      body.append(line);
    }
    if (event.file_id) {
      const file = action(
        "file",
        event.path + " · v" + event.version + " · " + bytes(event.size),
        () => openFile({ ...event, id: event.file_id }),
        "flow-output",
      );
      file.title = t("Open version in Studio");
      file.append(icon("arrow"));
      if (imagePath(event.path) && event.origin !== "compute") {
        file.classList.add("has-image");
        file.prepend(media.add(event.file_id, event.path));
      }
      body.append(file);
    }
    const foot = el("div", "flow-source");
    foot.append(
      el(
        "span",
        "",
        [origin[event.origin] || event.origin, event.source, event.model, event.mode, event.device]
          .filter(Boolean)
          .join(" · "),
      ),
    );
    if (event.kind === "prompt" && event.member === ctx.getState().me) {
      foot.append(button(t("Remove prompt"), () => removePrompt(event.id), "text"));
    }
    body.append(foot);
    node.append(mark, body);
    return node;
  }
  function timeline(events) {
    const existing = new Map(
      Array.from(rail.querySelectorAll(".flow-event"), (e) => [e.dataset.id, e]),
    );
    const output = [];
    let day;
    for (const entry of events) {
      const nextDay = new Date(entry.created * 1000).toLocaleDateString(undefined, {
        day: "numeric",
        month: "short",
        year: "numeric",
      });
      if (nextDay !== day) output.push(el("div", "flow-day", (day = nextDay)));
      const signature = JSON.stringify(entry);
      let item = existing.get(String(entry.id));
      if (item?.signature !== signature) {
        if (item) media.clear(item);
        item = eventCard(entry);
        item.signature = signature;
      }
      existing.delete(String(entry.id));
      output.push(item);
    }
    for (const item of existing.values()) media.clear(item);
    if (!events.length) {
      const filtered = kind.value || team.value || task.value || pages.length;
      const state = empty(
        "network",
        filtered ? t("No matching activity") : t("Waiting for a first task"),
        filtered
          ? t("Try a different task or activity.")
          : t("Connect an agent or start work to see the timeline here."),
      );
      if (filtered) state.append(button(t("Clear filters"), clearFilters));
      output.push(state);
    }
    const focus = rail.contains(document.activeElement) && document.activeElement;
    const anchor =
      root.scrollTop > 120 &&
      Array.from(rail.querySelectorAll(".flow-event")).find(
        (e) => e.getBoundingClientRect().bottom > root.getBoundingClientRect().top,
      );
    const top = anchor && anchor.getBoundingClientRect().top;
    rail.replaceChildren(...output);
    if (focus?.isConnected) focus.focus({ preventScroll: true });
    if (anchor?.isConnected) root.scrollTop += anchor.getBoundingClientRect().top - top;
  }
  async function refresh(force = false) {
    if (!mounted || (loading && !force)) return;
    const turn = ++iteration;
    loading = true;
    try {
      const query = new URLSearchParams({ limit: "40" });
      if (task.value) query.set("job", task.value);
      if (team.value) query.set("member", team.value);
      if (kind.value) query.set("kind", kind.value);
      if (pages.length) query.set("before", pages.at(-1));
      const data = await api("/flow?" + query);
      if (turn !== iteration) return;
      warn.hidden = true;
      const members = ctx.getState().members;
      const sig = JSON.stringify([query.toString(), data, members.map((m) => m.id)]);
      if (sig === last) return;
      last = sig;
      before = data.before;
      options(
        team,
        t("All members"),
        members.map((m) => [m.id, m.display]),
      );
      const jobs = data.tasks.map((j) => [j.id, "#" + j.seq + " · " + j.title]);
      if (task.value && !jobs.some(([id]) => id === task.value))
        jobs.push([task.value, task.selectedOptions[0].text]);
      options(task, t("All tasks"), jobs);
      reset.hidden = !(kind.value || team.value || task.value);
      previous.hidden = !before;
      latest.hidden = next.hidden = !pages.length;
      syncToggle(data.share_prompts);
      follow(data.tasks, data.events);
      timeline(data.events);
    } catch (error) {
      if (turn === iteration) {
        warn.hidden = false;
        warn.textContent = error.message;
      }
    } finally {
      if (turn === iteration) loading = false;
    }
  }
  function reload() {
    root.scrollTop = 0;
    return refresh(true);
  }
  function show(visible) {
    root.hidden = !visible;
    if (mounted === visible) return;
    mounted = visible;
    if (visible) {
      syncToggle(ctx.getState().share_prompts);
      void reload();
    } else {
      iteration++;
      loading = false;
      last = "";
      roster = "";
      media.clear();
      rail.replaceChildren();
      side.replaceChildren();
    }
  }
  function focus(job) {
    if (!Array.from(task.options).some((o) => o.value === job.id))
      task.add(new Option("#" + job.seq + " · " + job.title, job.id));
    kind.value = "";
    ctx.navigate("flow");
    if (mounted) return choose(job.id);
  }
  return { show, refresh, focus };
}
