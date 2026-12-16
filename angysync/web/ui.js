import { t } from "./i18n.js";
// All application data is inserted as text, never as HTML or SVG markup.
export const $ = (id) => document.getElementById(id);
export function el(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined) node.textContent = text;
  return node;
}
const paths = {
  globe: "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M3 12h18M12 3c-5 5-5 13 0 18 5-5 5-13 0-18",
  network: "M2 9h6v6H2zM16 3h6v6h-6zM16 15h6v6h-6zM8 12h4m0 0V6h4m-4 6v6h4",
  exchange: "M3 8h17l-4-4m5 12H4l4 4",
  chip: "M5 5h14v14H5zM9 9h6v6H9zM9 2v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3M9 19v3m6-3v3",
  spark: "M12 2C11 9 9 11 2 12c7 1 9 3 10 10 1-7 3-9 10-10-7-1-9-3-10-10z",
  burst: "M12 2v20M2 12h20M5 5l14 14M5 19 19 5M8 3l8 18M3 16l18-8M16 3 8 21M3 8l18 8",
  code: "M8 6l-6 6 6 6M16 6l6 6-6 6M14 3l-4 18",
  monitor: "M3 4h18v13H3zM12 17v4M8 21h8",
  chevron: "M9 6l6 6-6 6",
  check: "M4 12l5 5L20 6",
  clock: "M12 3a9 9 0 1 0 0 18 9 9 0 1 0 0-18M12 7v5l3 2",
  login: "M13 4h7v16h-7M3 12h12m-5-5 5 5-5 5",
  copy: "M8 8h12v13H8zM16 5V3H4v13h1",
  server: "M3 4h18v6H3zM3 14h18v6H3zM6 7h2M6 17h2",
  panel: "M3 4h18v16H3zM9 4v16M16 9l-3 3 3 3",
  terminal: "M4 6l6 6-6 6M13 18h7",
  chat: "M5 4h14a2 2 0 012 2v10a2 2 0 01-2 2H9l-6 4V6a2 2 0 012-2M8 9h8m-8 4h5",
  layers: "M2 7l10-5 10 5-10 5zM2 12l10 5 10-5M2 17l10 5 10-5",
  folder: "M3 5h7l2 3h9v11H3zM3 11h18",
  trash: "M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7M14 10v7",
  bell: "M5 10a7 7 0 0114 0v4l2 4H3l2-4zM10 21h4",
  more: "M5 12h.1M12 12h.1M19 12h.1",
  invite: "M14 21v-2a5 5 0 00-5-5H7a5 5 0 00-5 5v2M8 3a4 4 0 100 8 4 4 0 100-8M15 10h7M18.5 6.5v7",
  clip: "M21 11l-8.8 8.8a6 6 0 01-8.5-8.5l9-9a4 4 0 015.6 5.7l-9 9a2 2 0 01-2.8-2.8l8-8",
  send: "M3 3l19 9-19 9 3-9zM6 12h16",
  plus: "M12 5v14M5 12h14",
  pencil: "M4 16 16 4a2.8 2.8 0 0 1 4 4L8 20l-5 1 1-5zM14 6l4 4",
  arrow: "M4 12h16M14 6l6 6-6 6",
  upload: "M4 16v5h16v-5M12 16V3M6 9l6-6 6 6",
  download: "M4 16v5h16v-5M12 3v12M6 9l6 6 6-6",
  close: "M6 6l12 12M6 18L18 6",
  lock: "M5 10h14v11H5zM8 10V7a4 4 0 018 0v3M12 15v2",
  file: "M5 2h9l5 5v15H5zM14 2v6h5M9 13h6M9 17h4",
};
export function icon(name) {
  const ns = "http://www.w3.org/2000/svg",
    svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("class", "icon");
  svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS(ns, "path");
  path.setAttribute("d", paths[name]);
  if (name === "more") path.setAttribute("stroke-width", "3.5");
  svg.append(path);
  return svg;
}
document.querySelectorAll("[data-icon]").forEach((n) => n.replaceWith(icon(n.dataset.icon)));
export function button(title, fn, cls = "secondary") {
  const btn = el("button", cls, title);
  btn.type = "button";
  btn.onclick = async () => {
    btn.disabled = true;
    try {
      await fn();
    } catch (e) {
      if ($("modal").open) $("formError").textContent = e.message;
      else toast(e.message);
    } finally {
      btn.disabled = false;
    }
  };
  return btn;
}
export function avatar(member, mini = false) {
  const title = member.display;
  const letters = title
    .split(/\s+/)
    .slice(0, 2)
    .map((s) => Array.from(s)[0])
    .join("")
    .toUpperCase();
  const result = el("span", "avatar tone" + (member.color % 5) + (mini ? " mini" : ""), letters);
  result.title = title;
  return result;
}
export function bytes(size) {
  const units = ["B", "KiB", "MiB", "GiB", "TiB"];
  let i = 0;
  while (size >= 1024 && i < units.length - 1) {
    i++;
    size /= 1024;
  }
  return Number(size.toFixed(1)) + " " + units[i];
}
let dismissal;
export function toast(text) {
  $("toast").textContent = text;
  $("toast").hidden = false;
  clearTimeout(dismissal);
  dismissal = setTimeout(() => ($("toast").hidden = true), 4800);
}
export function tagged(name) {
  const wrap = el("span", "hero-icon");
  wrap.append(icon(name));
  return wrap;
}
export function empty(name, heading, desc) {
  const wrap = el("div", "empty");
  wrap.append(tagged(name), el("strong", "", heading), el("p", "", desc));
  return wrap;
}
export function field(label, type = "text", options = {}, target = $("fields")) {
  const wrap = el("label", "", label);
  const node = el(type === "textarea" ? "textarea" : type === "select" ? "select" : "input");
  if (node.tagName === "INPUT") node.type = type;
  Object.assign(node, options);
  wrap.append(node);
  target.append(wrap);
  return node;
}
export function modal(title, submit, action) {
  const dialog = $("modal");
  $("fields").replaceChildren();
  $("modalTitle").textContent = title;
  $("formError").textContent = "";
  $("submit").textContent = submit;
  $("submit").hidden = !submit;
  $("modalForm").onsubmit = async (e) => {
    e.preventDefault();
    if (!action || $("submit").disabled) return;
    $("submit").disabled = true;
    try {
      if ((await action()) !== false) dialog.close();
    } catch (error) {
      $("formError").textContent = error.message;
    } finally {
      $("submit").disabled = false;
    }
  };
  if (!dialog.open) dialog.showModal();
  return $("fields");
}
$("close").onclick = () => $("modal").close();
$("modal").addEventListener("close", () => {
  if (!$("modal").open) {
    $("fields").replaceChildren();
    $("modalForm").onsubmit = null;
  }
});
export function copyField(label, value, { concealed = false } = {}) {
  const input = field(label, concealed ? "password" : "text", {
    readOnly: true,
    value,
    autocomplete: "off",
  });
  input.onclick = () => input.select();
  const actions = el("div", "copy-actions");
  actions.append(
    button(concealed ? t("Copy {label}", { label: label.toLowerCase() }) : t("Copy"), async () => {
      input.select();
      if (navigator.clipboard) await navigator.clipboard.writeText(value);
      else if (!document.execCommand("copy"))
        throw new Error(t("Select the text and copy it manually."));
      $("formError").textContent = "";
      $("modal").close();
      toast(t("Copied to clipboard"));
    }),
  );
  if (concealed) {
    const reveal = button(
      t("Show"),
      () => {
        const hidden = input.type === "password";
        input.type = hidden ? "text" : "password";
        reveal.textContent = hidden ? t("Hide") : t("Show");
        reveal.setAttribute(
          "aria-label",
          t(hidden ? "Hide {label}" : "Show {label}", { label: label.toLowerCase() }),
        );
      },
      "text",
    );
    reveal.setAttribute("aria-label", t("Show {label}", { label: label.toLowerCase() }));
    actions.append(reveal);
  }
  $("fields").append(actions);
}

// The command contains the server origin only. Tokens belong in the CLI's hidden prompt.
export const connectCommand = /^https?:\/\/(?:[a-z0-9.-]+|\[::1\])(?::\d+)?$/i.test(location.origin)
  ? "angysync connect --server " + location.origin
  : "angysync connect --server https://your-provider.example";

export function commandRow(command) {
  const row = el("div", "command guide-row");
  const copy = button(
    "",
    async () => {
      if (!navigator.clipboard) throw new Error(t("Select the command and copy it manually."));
      await navigator.clipboard.writeText(command);
      copy.replaceChildren(icon("check"));
      copy.setAttribute("aria-label", t("Copied"));
    },
    "bare",
  );
  copy.setAttribute("aria-label", t("Copy {label}", { label: command }));
  copy.title = t("Copy command");
  copy.append(icon("copy"));
  row.append(el("code", "", command), copy);
  return row;
}
