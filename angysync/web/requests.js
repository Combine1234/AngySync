import { t, locale } from "./i18n.js";
import { api } from "./api.js";
import { button, el, modal } from "./ui.js";

const topics = { sponsor: "Sponsorship", project: "Project", other: "General" };

export async function inquiries(closed = false, offset = 0) {
  const fields = modal(t("Partnership inquiries"), "", null);
  const box = el("section", "partnership-inbox");
  const status = el("p", "small", t("Checking inbox…"));
  box.append(status);
  fields.append(box);
  try {
    const page = await api("/contact/inbox?closed=" + closed + "&skip=" + offset);
    if (!box.isConnected) return;
    if (offset > 0 && !page.items.length) return inquiries(closed, Math.max(0, offset - 15));
    const tabs = el("div", "inquiry-tabs");
    for (const done of [false, true]) {
      const name = done ? "Closed" : "Open";
      const tab = button(
        t(name) + " (" + page[name.toLowerCase()] + ")",
        () => inquiries(done),
        closed === done ? "secondary" : "text",
      );
      tab.setAttribute("aria-pressed", String(done === closed));
      tabs.append(tab);
    }
    status.replaceWith(tabs);
    if (!page.items.length)
      box.append(el("p", "small", closed ? t("No closed inquiries.") : t("No open inquiries.")));
    for (const item of page.items) {
      const row = el("details");
      const head = el("summary");
      head.append(
        el("span", "", item.name + (item.organization ? " · " + item.organization : "")),
        el(
          "small",
          "",
          t(topics[item.topic]) + " · " + new Date(item.created * 1000).toLocaleString(locale),
        ),
      );
      const link = el("a", "team-email", item.email);
      link.href =
        "mailto:" +
        item.email +
        "?subject=" +
        encodeURIComponent("AngySync · " + topics[item.topic] + " #" + item.id);
      const actions = el("div", "inquiry-tabs");
      actions.append(
        button(closed ? t("Reopen") : t("Mark closed"), async () => {
          await api("/contact/inbox/" + item.id, "POST", { closed: !closed });
          return inquiries(closed, offset);
        }),
        button(
          t("Delete"),
          async () => {
            if (!confirm(t("Permanently delete this inquiry and the sender’s contact details?")))
              return;
            await api("/contact/inbox/" + item.id, "DELETE");
            return inquiries(closed, offset);
          },
          "text",
        ),
      );
      row.append(
        head,
        link,
        el("p", "inquiry-message", item.message),
        el("code", "", "#" + item.id),
        actions,
      );
      box.append(row);
    }
    const pages = el("div", "inquiry-tabs");
    if (offset) pages.append(button(t("Newer"), () => inquiries(closed, offset - 15)));
    if (page[closed ? "closed" : "open"] > offset + 15)
      pages.append(button(t("Older"), () => inquiries(closed, offset + 15)));
    if (pages.childElementCount) box.append(pages);
    fields.closest("dialog").scrollTop = 0;
  } catch (e) {
    status.textContent = e.message;
  }
}
