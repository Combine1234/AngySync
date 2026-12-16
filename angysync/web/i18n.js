import { messages } from "./messages.js";
import { languages, preferredLanguage, rememberLanguage, translate } from "./language.js";

export let locale = preferredLanguage();

export function t(source, values) {
  return translate(locale, source, values);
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
  document.title = t("AngySync · MCP workspace for coding agents");
  const guide = document.getElementById("mcpGuide");
  if (guide) guide.href = locale === "th" ? "/th/mcp/" : "/mcp/";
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
      rememberLanguage(locale);
      applyLanguage();
      onChange();
    };
  }
}

applyLanguage();
