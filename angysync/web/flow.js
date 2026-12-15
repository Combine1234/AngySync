import { api, post } from "./api.js";
import { $, el, icon, modal, button, empty, bytes, toast } from "./ui.js";
import {
  action,
  imagePath,
  local as t,
  options,
  previews,
  selector,
  timestamp,
} from "./artifacts.js";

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
};

export function createFlow(ctx, openFile) {
  const root = $("flowView");
  const media = previews(root);
  const kinds = {
    task: t("Tasks", "งาน"),
    prompt: t("Prompts", "พรอมป์"),
    process: t("Processing", "ประมวลผล"),
    image: t("Images", "รูปภาพ"),
    file: t("Files", "ไฟล์"),
    git: "Git",
    exchange: t("Agent exchanges", "เอเจนต์คุยกัน"),
    test: t("Tests", "ทดสอบ"),
    review: t("Reviews", "ตรวจงาน"),
  };
  const origin = {
    host: t("Host", "โฮสต์"),
    compute: t("Host", "โฮสต์"),
    reported: t("Agent report", "เอเจนต์รายงาน"),
    member: t("Member", "สมาชิก"),
    workspace: t("Workspace", "พื้นที่ทำงาน"),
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
    el("h2", "", t("Activity flow", "ความเคลื่อนไหว")),
    el(
      "p",
      "",
      t(
        "Follow tasks, agent actions and saved versions.",
        "ติดตามงาน สิ่งที่เอเจนต์ทำ และไฟล์ที่บันทึกไว้",
      ),
    ),
  );
  const share = button("", () => setSharing(!promptOn), "flow-switch");
  share.id = "sharePrompts";
  share.setAttribute("role", "switch");
  share.setAttribute("aria-label", t("Share my prompts", "แชร์พรอมป์ของฉัน"));
  share.append(
    el("span", "switch-slider"),
    document.createTextNode(t("Share my prompts", "แชร์พรอมป์ของฉัน")),
  );
  const setup = action("terminal", t("Connect agent", "เชื่อมต่อเอเจนต์"), () =>
    $("connectAgent").click(),
  );
  head.append(name, share, setup);
  const filters = el("div", "flow-filters");
  const team = selector(t("Filter by member", "กรองตามสมาชิก"));
  const task = selector(t("Filter by task", "กรองตามงาน"));
  const kind = selector(t("Filter by activity", "กรองตามกิจกรรม"));
  options(kind, t("All activity", "ทุกกิจกรรม"), Object.entries(kinds));
  const reset = button(t("Reset", "ล้างตัวกรอง"), clearFilters, "text");
  filters.append(kind, team, task, reset);
  const contentGrid = el("div", "flow-layout");
  const history = el("div", "flow-history");
  const rail = el("div", "flow-stream");
  const side = el("div", "flow-follow");
  const paging = el("div", "flow-paging");
  const previous = action("clock", t("Older events", "เก่ากว่านี้"), () => {
    pages.push(before);
    return reload();
  });
  const next = button(t("Newer events", "ใหม่กว่านี้"), () => {
    pages.pop();
    return reload();
  });
  const latest = button(
    t("Back to live", "กลับไปดูล่าสุด"),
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
          ? t("Sharing enabled for your future prompts here.", "เปิดแชร์พรอมป์ใหม่ในพื้นที่นี้แล้ว")
          : t(
              "Prompt sharing off. Previously shared prompts remain in Flow.",
              "ปิดแชร์แล้ว พรอมป์เดิมยังอยู่ใน Flow",
            ),
      );
      void reload();
    };
    if (!enable) return commit();
    const fields = modal(
      t("Share your prompts here?", "แชร์พรอมป์ในพื้นที่นี้หรือไม่"),
      t("Enable sharing", "เปิดแชร์"),
      commit,
    );
    fields.append(
      el(
        "p",
        "",
        t(
          "Everyone in this workspace can read your new prompts, including future members. This setting only affects your membership here.",
          "สมาชิกทุกคนในพื้นที่นี้รวมถึงคนที่เข้าร่วมภายหลังจะเห็นพรอมป์ใหม่ของคุณ การตั้งค่านี้มีผลกับคุณในพื้นที่นี้เท่านั้น",
        ),
      ),
      el(
        "p",
        "",
        t(
          "For automatic sharing, use Connect agent with Flow hooks in a supported project. Avoid including secrets or private data. Filters can miss sensitive text.",
          "หากต้องการแชร์อัตโนมัติ ให้เชื่อมต่อเอเจนต์พร้อม Flow hooks ในโปรเจกต์ที่รองรับ หลีกเลี่ยงคีย์ลับและข้อมูลส่วนตัว ตัวกรองอาจตรวจไม่พบทั้งหมด",
        ),
      ),
      el(
        "p",
        "",
        t(
          "Switch off at any time. You can remove individual prompts already shared from this view.",
          "ปิดได้ทุกเมื่อ หากต้องการลบพรอมป์ที่แชร์ไปแล้ว ให้ลบทีละรายการจากหน้านี้",
        ),
      ),
    );
  }
  function syncToggle(enabled) {
    promptOn = enabled;
    share.setAttribute("aria-checked", String(enabled));
    share.title = enabled
      ? t("Turn off automatic sharing", "ปิดการแชร์อัตโนมัติ")
      : t("Off for this workspace", "ยังไม่แชร์ในพื้นที่นี้");
  }
  function removePrompt(id) {
    modal(
      t("Remove this prompt?", "ลบพรอมป์นี้หรือไม่"),
      t("Remove from Flow", "ลบจาก Flow"),
      async () => {
        await api("/flow/prompts/" + id, "DELETE");
        await reload();
      },
    ).append(
      el(
        "p",
        "",
        t(
          "It will disappear from the shared history. Teammates may have already seen or copied it.",
          "ข้อความจะหายจากประวัติที่แชร์ เพื่อนอาจเห็นหรือคัดลอกไปก่อนแล้ว",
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
  function follow(tasks) {
    const key = JSON.stringify([tasks, task.value]);
    if (key === roster) return;
    roster = key;
    side.replaceChildren(el("h3", "", t("Track a task", "ติดตามงาน")));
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
        el(
          "small",
          "",
          item.agent + " · " + (item.ended ? t("Finished", "เสร็จแล้ว") : t("Active", "กำลังทำ")),
        ),
      );
      side.append(row);
    }
    if (!picks.length) side.append(el("p", "", t("New tasks appear here.", "งานใหม่จะแสดงที่นี่")));
    side.append(
      action("plus", t("Start task", "เริ่มงาน"), () => $("startMap").click(), "text"),
      el(
        "p",
        "flow-tips",
        t(
          "Flow shows workspace events and actions reported by connected agents. Only shared prompts and exported files appear here.",
          "Flow แสดงกิจกรรมในพื้นที่และสิ่งที่เอเจนต์รายงาน รวมถึงพรอมป์ที่เปิดแชร์และไฟล์ที่ส่งเข้ามา",
        ),
      ),
    );
  }
  function eventCard(event) {
    const node = el("article", "flow-event");
    node.dataset.id = event.id;
    node.dataset.kind = event.kind;
    node.dataset.status = event.status;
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
      job.title = t("Follow this task", "ติดตามงานนี้");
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
          t("Read more", "อ่านเพิ่มเติม"),
          () => {
            const folded = text.classList.toggle("is-folded");
            more.textContent = folded ? t("Read more", "อ่านเพิ่มเติม") : t("Collapse", "ย่อ");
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
      file.title = t("Open version in Studio", "เปิดเวอร์ชันนี้ใน Studio");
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
      foot.append(button(t("Remove prompt", "ลบพรอมป์"), () => removePrompt(event.id), "text"));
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
        filtered
          ? t("No matching activity", "ไม่พบกิจกรรมตามตัวกรอง")
          : t("Waiting for a first task", "รอเริ่มงานแรก"),
        filtered
          ? t("Try a different task or activity.", "ลองเปลี่ยนงานหรือประเภทกิจกรรม")
          : t(
              "Connect an agent or start work to see the timeline here.",
              "เชื่อมต่อเอเจนต์หรือเริ่มงานเพื่อดูประวัติที่นี่",
            ),
      );
      if (filtered) state.append(button(t("Clear filters", "ล้างตัวกรอง"), clearFilters));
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
        t("All members", "ทุกคน"),
        members.map((m) => [m.id, m.display]),
      );
      const jobs = data.tasks.map((j) => [j.id, "#" + j.seq + " · " + j.title]);
      if (task.value && !jobs.some(([id]) => id === task.value))
        jobs.push([task.value, task.selectedOptions[0].text]);
      options(task, t("All tasks", "ทุกงาน"), jobs);
      reset.hidden = !(kind.value || team.value || task.value);
      previous.hidden = !before;
      latest.hidden = next.hidden = !pages.length;
      syncToggle(data.share_prompts);
      follow(data.tasks);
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
      media.clear();
      rail.replaceChildren();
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
