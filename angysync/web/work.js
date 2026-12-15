import { t, locale } from "./i18n.js";
import { api, post } from "./api.js";
import { appendSubagents } from "./subagents.js";
import { $, avatar, button, el, empty, field, icon, modal, toast } from "./ui.js";

const owned = new Set(JSON.parse(sessionStorage.getItem("angysync.owned") || "[]"));
function remember(id, add = true) {
  if (add) owned.add(id);
  else owned.delete(id);
  sessionStorage.setItem("angysync.owned", JSON.stringify([...owned]));
}
export async function heartbeat(state) {
  if (!state) return;
  for (const job of state.jobs.filter((j) => j.member === state.me && owned.has(j.id))) {
    const ids = state.leases.filter((l) => l.job === job.id).map((l) => l.id);
    for (let i = 0; i < Math.max(1, ids.length); i += 128)
      await post("/jobs/" + job.id + "/heartbeat", { leases: ids.slice(i, i + 128) });
  }
}
export function workDialogs(ctx) {
  const { refresh, navigate, member, getState } = ctx;
  function start(job = null, onStarted = null) {
    const ref = crypto.randomUUID();
    const origin = {};
    const fields = modal(
      job ? t("Reserve files") : t("Start a task"),
      job ? t("Reserve") : t("Start task"),
      async () => {
        const paths = files.value
          .split("\n")
          .map((p) => p.trim())
          .filter(Boolean);
        const labels = Object.fromEntries(
          Object.entries(origin)
            .map(([key, input]) => [key, input.value.trim()])
            .filter(([, value]) => value),
        );
        const task =
          job ||
          (await post("/jobs", {
            title: title.value,
            agent: "Browser",
            source: "web",
            ref,
            ...labels,
          }));
        remember(task.id);
        if (promptText?.value.trim()) {
          const result = await post("/jobs/" + task.id + "/prompt", {
            text: promptText.value.trim(),
            ref,
          });
          if (!result.shared) toast(t("This prompt was kept private."));
        }
        if (paths.length) {
          let result;
          try {
            result = await post("/jobs/" + task.id + "/claim", { paths, atomic: !partial.checked });
          } catch (e) {
            if (!job) {
              remember(task.id, false);
              await post("/jobs/" + task.id + "/finish");
              $("modal").close();
              toast(e.message);
              return;
            }
            throw e;
          }
          if (!result.ok)
            toast(
              t("{blocked} busy. {reserved} reserved. Check your inbox.", {
                blocked: result.blocked.length,
                reserved: result.acquired.length,
              }),
            );
        }
        await refresh();
        if (onStarted) onStarted(task.id);
        else navigate("work");
      },
    );
    let promptText;
    const title = job
      ? null
      : field(t("What are you working on?"), "text", {
          required: true,
          maxLength: 240,
          placeholder: t("Build the cart summary"),
        });
    if (!job && getState().share_prompts) {
      const shared = el("label", "", t("Prompt visible to this workspace (optional)"));
      promptText = el("textarea");
      promptText.maxLength = 6000;
      promptText.rows = 3;
      promptText.placeholder = t("Do not include credentials or private information.");
      shared.append(promptText);
      fields.append(shared);
    }
    const files = field(t("File paths · one per line"), "textarea", {
      placeholder: "src/cart.ts\nassets/cart.blend",
      required: !!job,
    });
    const label = el("label");
    const partial = el("input");
    partial.type = "checkbox";
    label.append(partial, t("Reserve independent paths even if another is busy"));
    fields.append(label);
    if (!job) {
      const details = el("details", "origin-fields");
      details.append(el("summary", "", t("Agent & device · optional")));
      const grid = el("div", "origin-grid");
      for (const [key, name, placeholder] of [
        ["agent", t("Agent"), "Browser"],
        ["device", t("Device nickname"), t("Studio laptop")],
        ["model", t("Model"), t("Model name")],
        ["mode", t("Mode"), t("Plan, Build, Review")],
      ]) {
        origin[key] = field(
          name,
          "text",
          { name: key, maxLength: 64, placeholder, autocomplete: "off" },
          grid,
        );
      }
      const suggestions = el("datalist");
      suggestions.id = "agentNames";
      for (const agent of ["Codex", "Claude Code", "Gemini CLI", "ChatGPT", "Claude", "Gemini"])
        suggestions.append(new Option(agent, agent));
      origin.agent.setAttribute("list", suggestions.id);
      details.append(
        grid,
        suggestions,
        el(
          "p",
          "small",
          t(
            "These labels are public in this workspace. Enter a nickname, never an IP or private path.",
          ),
        ),
      );
      fields.append(details);
    }
    fields.append(
      el(
        "p",
        "small",
        t(
          "The team can see your plan and paths. This tab renews reservations every 30 seconds. Finish the task to release them.",
        ),
      ),
    );
    (title || files).focus();
  }
  function offer(lease) {
    const state = getState();
    const fields = modal(t("Offer a handoff"), t("Send offer"), async () => {
      await post("/handoffs", { lease: lease.id, to: select.value });
      toast(t("Offer sent. Keep this task open until acceptance."));
    });
    fields.append(el("p", "mono", lease.path));
    const select = field(t("Recipient"), "select", { required: true });
    for (const person of state.members.filter((m) => m.id !== state.me)) {
      select.add(new Option(person.display, person.id));
    }
  }
  function taskCard(job, compact = false) {
    const state = getState();
    const user = member(job.member),
      leases = state.leases.filter((l) => l.job === job.id);
    const card = el("article", "job"),
      cap = el("div", "card-top");
    card.dataset.job = job.id;
    cap.append(
      avatar(user, true),
      el("span", "truncate", user.display),
      el("span", "tag truncate", job.agent),
    );
    card.append(cap, el("h3", "", job.title));
    const own = job.member === state.me;
    if (!compact)
      card.append(
        el(
          "p",
          "small",
          t("Prompt #{seq} · {count} reserved", { seq: job.seq, count: leases.length }) +
            " · " +
            new Date(job.created * 1000).toLocaleString(locale),
        ),
      );
    if (!leases.length && compact) card.append(el("small", "", t("Planning · no files reserved")));
    for (const lease of compact ? leases.slice(0, 2) : leases) {
      const path = el("div", "path");
      path.append(icon("lock"), el("span", "", lease.path));
      if (!compact && own) {
        path.append(el("div", "stretch-inline"));
        if (state.members.length > 1) path.append(button(t("Offer"), () => offer(lease), "text"));
        path.append(
          button(
            t("Release"),
            async () => {
              await post("/jobs/" + job.id + "/release", { leases: [lease.id] });
              await refresh();
            },
            "text",
          ),
        );
      }
      card.append(path);
    }
    if (compact && leases.length > 2)
      card.append(el("small", "", t("+{count} more files", { count: leases.length - 2 })));
    if (!compact) appendSubagents(card, job, "work");
    if (!compact && own) {
      const controls = el("div", "controls");
      controls.append(
        button(t("Reserve files"), () => start(job)),
        button(t("Finish task"), async () => {
          await post("/jobs/" + job.id + "/finish");
          remember(job.id, false);
          await refresh();
        }),
      );
      card.append(controls);
    }
    return card;
  }
  function renderInbox(inbox) {
    const target = $("cards");
    for (const alert of inbox.conflicts) {
      const card = el("div", "notice");
      card.append(
        el("h3", "", alert.holding ? t("You hold these files") : t("Reservation paused")),
        el(
          "p",
          "",
          alert.holding
            ? t("{name} started earlier and is waiting. You can keep working or offer a handoff.", {
                name: alert.other,
              })
            : t("{name} is working here. Wait for release or choose a different path.", {
                name: alert.other,
              }),
        ),
        ...alert.paths.map((p) => el("div", "path", p)),
        button(t("View work"), () => navigate("work"), "text"),
      );
      target.append(card);
    }
    for (const offer of inbox.offers) {
      const card = el("div", "notice");
      card.append(
        el("h3", "", t("{name} offered a handoff", { name: offer.sender })),
        el("p", "mono", offer.path),
        button(t("Review handoff"), () => {
          const fields = modal(t("Accept handoff"), t("Accept and reserve"), async () => {
            const result = await post("/handoffs/" + offer.id + "/accept", { checked: true });
            remember(result.job);
            await refresh();
            navigate("work");
          });
          fields.append(
            el(
              "p",
              "",
              t("Only the reservation will move. Check the version in your local folder first."),
            ),
          );
          const label = el("label"),
            check = el("input");
          check.type = "checkbox";
          check.required = true;
          label.append(check, t("I checked my local copy of {path}", { path: offer.path }));
          fields.append(label);
        }),
      );
      target.append(card);
    }
    for (const wait of inbox.available) {
      const card = el("div", "notice");
      card.append(
        el("h3", "", wait.path),
        el("p", "", t("The prior reservation ended. Check your local copy before trying again.")),
        button(t("Try to reserve again"), async () => {
          const r = await post("/jobs/" + wait.job + "/claim", { paths: [wait.path] });
          if (r.ok) remember(wait.job);
          toast(r.ok ? t("Reserved") : t("The path has another reservation."));
          await refresh();
        }),
      );
      target.append(card);
    }
    if (!target.children.length)
      target.append(
        empty(
          "bell",
          t("You're caught up"),
          t("Conflicts and incoming handoffs will appear here."),
        ),
      );
  }
  return { start, taskCard, renderInbox };
}
