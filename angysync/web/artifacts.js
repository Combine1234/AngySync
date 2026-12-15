import { request } from "./api.js";
import { button, el, icon } from "./ui.js";

export const local = (en, th) => (document.documentElement.lang.startsWith("th") ? th : en);
export const imagePath = (name) => /\.(?:png|jpe?g|gif|webp)$/i.test(name || "");

export function action(name, title, run, cls = "secondary") {
  const node = button(title, run, cls);
  node.prepend(icon(name));
  return node;
}

export function timestamp(seconds) {
  const date = new Date(seconds * 1000);
  const time = el("time", "", date.toLocaleTimeString(undefined, { hour12: false }));
  time.dateTime = date.toISOString();
  time.title = date.toLocaleString();
  return time;
}

export function selector(label) {
  const node = el("select");
  node.setAttribute("aria-label", label);
  return node;
}

export function options(select, label, entries) {
  const sig = JSON.stringify([label, entries]);
  if (select.signature === sig) return;
  const previous = select.value;
  select.signature = sig;
  select.replaceChildren(new Option(label, ""));
  for (const [value, text] of entries) select.add(new Option(text, value));
  if (entries.some(([key]) => key === previous)) select.value = previous;
}

// The server checks workspace access, file type and pixel limits, and returns a PNG.
// Load only visible previews. Release object URLs as soon as their view goes away.
export function previews(root) {
  const urls = new Map();
  const pending = new Set();
  let busy = false;
  async function run() {
    if (busy) return;
    busy = true;
    while (pending.size) {
      const [node] = pending;
      pending.delete(node);
      if (!root.contains(node)) continue;
      try {
        const blob = await (await request("/studio/preview/" + node.dataset.preview)).blob();
        if (!root.contains(node)) continue;
        const image = el("img");
        image.alt = node.title;
        image.src = URL.createObjectURL(blob);
        urls.set(node, image.src);
        node.replaceChildren(image);
      } catch (error) {
        if (root.contains(node)) {
          node.textContent = local("Preview unavailable", "ดูตัวอย่างไม่ได้");
          node.title = error.message;
        }
      }
    }
    busy = false;
  }
  const observer = new IntersectionObserver(
    (records) => {
      for (const { target, isIntersecting } of records) {
        if (!isIntersecting) continue;
        observer.unobserve(target);
        pending.add(target);
      }
      void run();
    },
    { root, rootMargin: "120px" },
  );
  function add(id, path) {
    const holder = el("div", "artifact-preview", local("Loading preview…", "กำลังเปิดภาพ…"));
    holder.dataset.preview = id;
    holder.title = path;
    observer.observe(holder);
    return holder;
  }
  function clear(container = root) {
    for (const node of container.querySelectorAll("[data-preview]")) {
      observer.unobserve(node);
      pending.delete(node);
      if (urls.has(node)) URL.revokeObjectURL(urls.get(node));
      urls.delete(node);
    }
    if (container === root) observer.disconnect();
  }
  return { add, clear };
}
