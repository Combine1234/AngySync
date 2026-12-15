import { t, quantity, locale } from "./i18n.js";
import { el, icon } from "./ui.js";

const collapsed = new Set();
const labels = {
  running: "Running",
  waiting: "Waiting",
  blocked: "Blocked",
  completed: "Completed",
  failed: "Failed",
  stopped: "Stopped",
};

export function appendSubagents(container, job, view) {
  const children = job.subagents;
  if (!children?.length) return;
  const key = view + "-" + (job.job || job.id);
  const group = el("details", "subagents");
  group.dataset.parent = job.job || job.id;
  group.open = !collapsed.has(key);
  const summary = el("summary");
  summary.dataset.mapKey = "subagents-" + key;
  const count = quantity(children.length, "{count} subagent", "{count} subagents");
  const running = children.filter((child) => child.status === "running").length;
  summary.append(icon("chevron"), el("span", "", count));
  if (running)
    summary.append(el("span", "subagent-count", t("{count} running", { count: running })));
  group.ontoggle = () => {
    if (!group.isConnected) return;
    if (group.open) collapsed.delete(key);
    else collapsed.add(key);
  };
  const list = el("ul");
  list.setAttribute(
    "aria-label",
    t("Subagents of {name} · Task #{seq}", { name: job.agent, seq: job.seq }),
  );
  for (const child of children) {
    const item = el("li", "subagent");
    const identity = el("div", "subagent-identity");
    const status = el("span", "subagent-status " + child.status, t(labels[child.status]));
    status.title = t("Updated {time}", {
      time: new Date(child.updated * 1000).toLocaleString(locale),
    });
    identity.append(el("strong", "", child.agent), status);
    const assignment = el("div", "subagent-assignment");
    if (child.task) assignment.append(el("span", "", child.task));
    if (child.progress && child.progress !== child.task)
      assignment.append(el("small", "", child.progress));
    if (!assignment.childElementCount)
      assignment.append(el("small", "", t("No task details shared")));
    item.append(identity, assignment);
    list.append(item);
  }
  group.append(summary, list);
  container.append(group);
}
