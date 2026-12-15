import { t, quantity, locale } from "./i18n.js";
import { api, post } from "./api.js";
import { $, button, bytes, el, empty, icon, modal, toast } from "./ui.js";

async function restore(id, refresh) {
  await post("/trash/" + id + "/restore");
  toast(t("File and version history restored."));
  await refresh();
}

export function moveButton(file, refresh) {
  const move = button(
    "",
    async () => {
      const entry = await post("/files/" + file.id + "/trash");
      toast(t("Moved to Trash with all versions."));
      $("toast").append(button(t("Undo"), () => restore(entry.id, refresh), "text"));
      await refresh();
    },
    "bare move-trash",
  );
  move.title = t("Move to Trash");
  move.setAttribute("aria-label", move.title + " · " + file.path);
  move.append(icon("trash"));
  return move;
}

function confirmDeletion(file, refresh) {
  const fields = modal(t("Delete permanently?"), "", null);
  const cancel = button(t("Cancel"), () => $("modal").close());
  const remove = button(
    t("Delete permanently"),
    async () => {
      try {
        await api("/trash/" + file.id, "DELETE");
      } catch (error) {
        await refresh();
        throw error;
      }
      $("modal").close();
      toast(t("File permanently deleted."));
      await refresh();
    },
    "danger",
  );
  fields.append(
    el("strong", "trash-filename", file.path),
    el(
      "p",
      "small",
      quantity(file.versions, "{count} version", "{count} versions") + " · " + bytes(file.size),
    ),
    el(
      "p",
      "",
      t(
        "All versions will be permanently deleted for everyone in this project. This cannot be undone.",
      ),
    ),
    cancel,
    remove,
  );
  cancel.focus();
}

function trashRow(file, refresh) {
  const item = el("div", "file-row trash-row");
  const mark = el("span", "file-icon");
  mark.append(icon("file"));
  const desc = el("div");
  desc.append(
    el("strong", "", file.path),
    el(
      "small",
      "",
      quantity(file.versions, "{count} version", "{count} versions") + " · " + bytes(file.size),
    ),
    el(
      "small",
      "",
      t("Deleted by {name}", { name: file.deleted_by }) +
        " · " +
        new Date(file.deleted * 1000).toLocaleString(locale),
    ),
  );
  item.append(mark, desc);
  if (file.purging) desc.append(el("small", "purge-pending", t("Permanent deletion pending")));
  if (file.can_manage) {
    const actions = el("span", "file-actions");
    if (!file.purging) actions.append(button(t("Restore"), () => restore(file.id, refresh)));
    actions.append(
      button(
        file.purging ? t("Retry deletion") : t("Delete permanently"),
        () => confirmDeletion(file, refresh),
        "danger",
      ),
    );
    item.append(actions);
  } else
    desc.append(
      el(
        "small",
        "",
        t("Only the project owner or the author of every version can manage this file."),
      ),
    );
  return item;
}

export function renderTrash(cards, data, page, changePage, refresh) {
  if (!data) {
    cards.append(el("p", "small", t("Loading…")));
    return;
  }
  if (data.error) {
    cards.append(
      el("p", "error", data.error),
      button(t("Retry"), () => changePage(page)),
    );
    return;
  }
  const changed = () => (page && data.files.length === 1 ? changePage(page - 1) : refresh());
  cards.append(...data.files.map((file) => trashRow(file, changed)));
  if (!data.files.length)
    cards.append(
      empty(
        "trash",
        page ? t("No more files") : t("Trash is empty"),
        t("Files moved to Trash will appear here."),
      ),
    );
  if (page || data.more) {
    const controls = el("div", "controls");
    if (page) controls.append(button(t("Previous"), () => changePage(page - 1)));
    if (data.more) controls.append(button(t("Next"), () => changePage(page + 1)));
    cards.append(controls);
  }
}
