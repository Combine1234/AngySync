import { messages } from "./messages.js";

const preference = "angysync.language";
const languages = { en: "English", "zh-CN": "简体中文", th: "ไทย", ja: "日本語" };

function preferredLanguage() {
  try {
    const saved = localStorage.getItem(preference);
    if (Object.hasOwn(languages, saved)) return saved;
  } catch {
    // The dashboard can still change language if persistent storage is disabled.
  }
  for (const tag of navigator.languages || [navigator.language]) {
    const code = tag.toLowerCase().split("-")[0];
    if (code === "zh") return "zh-CN";
    if (Object.hasOwn(languages, code)) return code;
  }
  return "en";
}

export let locale = preferredLanguage();
const column = { "zh-CN": 0, th: 1, ja: 2 };

export function t(source, values) {
  const translation = messages[source]?.[column[locale]] ?? source;
  if (!values) return translation;
  return translation.replace(/\{(\w+)\}/g, (match, key) =>
    Object.hasOwn(values, key) ? String(values[key]) : match,
  );
}

export function quantity(count, one, many) {
  return t(count === 1 ? one : many, { count });
}

// Capture the original HTML once, before any untrusted names, messages or files are rendered.
// Dynamic controls explicitly call t() on their UI labels only.
const staticLabels = [];
const nodes = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
while (nodes.nextNode()) {
  const node = nodes.currentNode;
  const key = node.data.trim().replace(/\s+/g, " ");
  if (Object.hasOwn(messages, key) && !node.parentElement.closest("code, script, noscript"))
    staticLabels.push(() => {
      if (node.isConnected) node.data = t(key);
    });
}
for (const node of document.querySelectorAll("[aria-label], [title], [placeholder]")) {
  for (const name of ["aria-label", "title", "placeholder"]) {
    const key = node.getAttribute(name);
    if (Object.hasOwn(messages, key)) staticLabels.push(() => node.setAttribute(name, t(key)));
  }
}

const selectors = document.querySelectorAll(".locale-select");
function applyLanguage() {
  document.documentElement.lang = locale;
  document.title = t("AngySync · Workspace");
  for (const update of staticLabels) update();
  for (const select of selectors) select.value = locale;
}

export function setupLanguages(onChange) {
  for (const select of selectors) {
    for (const [code, name] of Object.entries(languages)) {
      const option = new Option(name, code);
      option.lang = code;
      select.add(option);
    }
    select.value = locale;
    select.onchange = () => {
      if (!Object.hasOwn(languages, select.value) || select.value === locale) return;
      locale = select.value;
      try {
        localStorage.setItem(preference, locale);
      } catch {
        // Keep the current tab usable in private mode.
      }
      applyLanguage();
      onChange();
    };
  }
}

applyLanguage();
