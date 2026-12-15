import { t } from "./i18n.js";
import { api, currentAccess, projectAccess, request } from "./api.js";
import { openProject, projectList } from "./projects.js";
import { publishFile } from "./transfers.js";
import { $, button, bytes, el, field, modal } from "./ui.js";
import { sha256 } from "./vendor/sha256.js";

// Remote sources are immutable file IDs. Keep memory bounded for large binaries.
function remoteFile(file, token) {
  return {
    ...file,
    async slice(start, end) {
      if (start === end) return new Blob();
      const response = await request("/files/" + file.id, "GET", null, token, {
        Range: "bytes=" + start + "-" + (end - 1),
      });
      if (response.status !== 206 || Number(response.headers.get("Content-Length")) !== end - start)
        throw Error(t("Unexpected source range. Reopen the file and retry."));
      return response.blob();
    },
  };
}

async function preview(file) {
  if (file.size > 512 * 1024) return null;
  const part = await file.slice(0, file.size);
  const data = new Uint8Array(await part.arrayBuffer());
  const hash = Array.from(sha256.create().update(data).digest(), (n) =>
    n.toString(16).padStart(2, "0"),
  ).join("");
  if (file.sha256 && file.sha256 !== hash) throw Error(t("Source checksum mismatch."));
  if (data.includes(0)) return null;
  try {
    return new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(data);
  } catch {
    return null;
  }
}

// Treat each side's edits as one contiguous range. This deliberately falls
// back to manual review for interleaved edits or competing insertions.
function changedRange(base, lines) {
  let start = 0,
    tail = 0;
  const length = Math.min(base.length, lines.length);
  while (start < length && base[start] === lines[start]) start++;
  while (tail < length - start && base.at(-1 - tail) === lines.at(-1 - tail)) tail++;
  return { start, end: base.length - tail, replacement: lines.slice(start, lines.length - tail) };
}

async function suggest(current, incoming, before, after, token) {
  if (current.version === 1 && incoming.version === 1) return null;
  const history = async (file, key) => {
    if (file.version === 1) return [file];
    const page = await api(
      "/files?limit=50&path=" + encodeURIComponent(file.path),
      "GET",
      null,
      key,
    );
    return page.files.filter((v) => v.version <= file.version);
  };
  const [ours, theirs] = await Promise.all([
    history(current, currentAccess()),
    history(incoming, token),
  ]);
  const common = ours.find((v) => theirs.some((t) => v.sha256 === t.sha256));
  if (!common || common.sha256 === incoming.sha256) return null;
  const note =
    t("Based on matching content in destination v{version}.", { version: common.version }) + " ";
  if (common.sha256 === current.sha256)
    return { text: after, note: note + t("Review the incoming changes below.") };
  const ancestor = await preview(remoteFile(common, currentAccess()));
  if (ancestor === null) return null;
  const lines = (text) => text.replace(/\r\n?/g, "\n").split("\n");
  const base = lines(ancestor);
  const [a, b] = [changedRange(base, lines(before)), changedRange(base, lines(after))].sort(
    (x, y) => x.start - y.start,
  );
  if (
    a.end > b.start ||
    a.start === b.start ||
    (a.end === b.start && (a.start === a.end || b.start === b.end))
  )
    return { note: note + t("Changes overlap. Resolve them in Merged result before publishing.") };
  const text = base
    .slice(0, a.start)
    .concat(a.replacement, base.slice(a.end, b.start), b.replacement, base.slice(b.end))
    .join("\n");
  return {
    text,
    note: note + t("Combined non-overlapping changes. Review the result before publishing."),
  };
}

export async function mergeDialog(state, refresh) {
  const fields = modal(t("Merge into shared files"), t("Review merge"), async () => {
    const local = !project.value;
    const file = local ? upload.files[0] : items[Number(source.value)];
    if (!file || (!local && !source.value)) throw Error(t("Choose a source file."));
    const path = destination.value.trim();
    if (!path) throw Error(t("Enter a destination path."));
    const sourceToken = token;
    const incoming = local ? file : remoteFile(file, sourceToken);
    const origin = local
      ? file.name
      : project.selectedOptions[0].text + " / " + file.path + " · v" + file.version;
    const [current] = (await api("/files?limit=1&path=" + encodeURIComponent(path))).files;
    if (current && current.sha256 === incoming.sha256)
      throw Error(t("The destination already contains this exact file. Choose another path."));
    const [before, after] = await Promise.all([
      current ? preview(remoteFile(current, currentAccess())) : null,
      preview(incoming),
    ]);
    const proposal =
      !local && before !== null && after !== null
        ? await suggest(current, incoming, before, after, sourceToken)
        : null;
    if (
      destination.isConnected &&
      destination.value.trim() === path &&
      file === (!project.value ? upload.files[0] : items[source.value])
    )
      review(state, refresh, { path, origin, current, incoming, before, after, proposal });
    return false;
  });
  fields.append(el("p", "", t("Destination · {room} / Shared files", { room: state.room.name })));
  const project = field(t("Source project"), "select");
  project.add(new Option(t("Local file"), ""));
  const upload = field(t("Local file"), "file", { required: true });
  const source = field(t("Shared file"), "select");
  const more = button(t("Load more files"), () => load(false), "text");
  fields.append(more);
  source.parentElement.hidden = more.hidden = true;
  const destination = field(t("Destination path"), "text", {
    required: true,
    placeholder: "src/main.py",
  });
  fields.append(
    el("p", "small", t("Use an existing path to combine work or a new path to keep both files.")),
  );
  let items = [],
    token,
    sequence = 0;
  upload.onchange = () => {
    destination.value = upload.files[0]?.name || "";
  };
  source.onchange = () => {
    destination.value = items[source.value]?.path || "";
  };
  async function load(reset) {
    const seq = ++sequence;
    const room = project.value;
    more.hidden = true;
    if (reset) {
      items = [];
      destination.value = "";
      source.replaceChildren(new Option(t("Loading…"), ""));
      source.parentElement.hidden = !room;
      source.required = !!room;
      upload.parentElement.hidden = !!room;
      upload.required = !room;
      upload.value = "";
      $("formError").textContent = "";
    }
    if (!room) return;
    try {
      const key = room === state.room.id ? currentAccess() : projectAccess(await openProject(room));
      const { files } = await api("/files?limit=100&skip=" + items.length, "GET", null, key);
      if (seq !== sequence || !source.isConnected) return;
      token = key;
      if (reset)
        source.replaceChildren(
          new Option(files.length ? t("Choose a file") : t("No shared files"), ""),
        );
      for (const file of files) {
        source.add(
          new Option(file.path + " · v" + file.version + " · " + file.author, String(items.length)),
        );
        items.push(file);
      }
      more.hidden = files.length < 100;
    } catch (error) {
      if (seq !== sequence || !source.isConnected) return;
      if (reset) source.replaceChildren(new Option(t("Unavailable"), ""));
      $("formError").textContent = error.message;
    }
  }
  project.onchange = () => load(true);
  try {
    const projects = await projectList();
    for (const p of projects)
      project.add(
        new Option(p.name + (p.room === state.room.id ? " " + t("(current)") : ""), p.room),
      );
  } catch (error) {
    if (project.isConnected) $("formError").textContent = error.message;
  }
}

function review(state, refresh, { path, origin, current, incoming, before, after, proposal }) {
  const editable = current && before !== null && after !== null;
  const fields = modal(
    t("Review merge"),
    current ? t("Publish new version") : t("Share file"),
    async () => {
      let result = incoming;
      if (editable && method.value === "edit") {
        if (editor.value === editor.defaultValue)
          throw Error(t("Edit the result or choose the incoming file."));
        const text = before.includes("\r\n") ? editor.value.replaceAll("\n", "\r\n") : editor.value;
        result = new Blob([text]);
      }
      const controls = fields.querySelectorAll("button, select, textarea");
      controls.forEach((node) => (node.disabled = true));
      try {
        await publishFile(result, path, current?.version || 0, null, refresh, true);
      } finally {
        controls.forEach((node) => (node.disabled = false));
      }
    },
  );
  fields.append(
    el("p", "small", t("From {name}", { name: origin }) + " · " + bytes(incoming.size)),
    el("strong", "merge-destination", state.room.name + " / " + path),
    el(
      "p",
      "",
      current
        ? t("Current v{version} by {author}. Previous versions stay available.", {
            version: current.version,
            author: current.author + " · " + bytes(current.size),
          })
        : t("This creates a new file. Everyone in this project can download it."),
    ),
  );
  let method, editor;
  if (current) {
    method = field(t("How to merge"), "select", { required: true });
    if (editable) method.add(new Option(t("Edit combined text"), "edit"));
    else method.add(new Option(t("Select an action"), ""));
    method.add(new Option(t("Use incoming file as the next version"), "replace"));
  }
  if (editable) {
    const panes = el("div", "merge-panes");
    fields.append(panes);
    const options = { readOnly: true, spellcheck: false, rows: 8 };
    field(t("Current"), "textarea", { ...options, value: before }, panes);
    const source = field(t("Incoming"), "textarea", { ...options, value: after }, panes);
    const edit = el("div", "merge-edit");
    fields.append(edit);
    edit.append(
      el(
        "p",
        "small",
        proposal?.note ||
          t(
            "Start with the current version. Insert selected lines from Incoming or edit the result directly.",
          ),
      ),
    );
    const insert = button(t("Insert selected text"), () => {
      const selection = source.value.slice(source.selectionStart, source.selectionEnd);
      if (!selection) throw Error(t("Select text in Incoming first."));
      editor.setRangeText(selection, editor.selectionStart, editor.selectionEnd, "end");
      editor.focus();
    });
    const append = button(t("Append incoming"), () => {
      editor.value += (editor.value && !editor.value.endsWith("\n") ? "\n" : "") + source.value;
      editor.focus();
      editor.scrollTop = editor.scrollHeight;
    });
    edit.append(
      insert,
      append,
      button(
        t("Reset"),
        () => {
          editor.value = before;
        },
        "text",
      ),
    );
    editor = field(
      t("Merged result"),
      "textarea",
      {
        rows: 10,
        spellcheck: false,
        defaultValue: before.replace(/\r\n?/g, "\n"),
      },
      edit,
    );
    if (proposal?.text !== undefined) editor.value = proposal.text;
    method.onchange = () => {
      edit.hidden = method.value !== "edit";
    };
  } else if (current) {
    fields.append(
      el(
        "p",
        "small",
        t(
          "Binary files and files over 512 KiB must be combined externally or published as a whole. Choose a different path to keep both.",
        ),
      ),
    );
  } else if (after !== null) {
    field(t("Incoming"), "textarea", { value: after, readOnly: true, rows: 7 });
  }
  fields.append(button(t("Change source or path"), () => mergeDialog(state, refresh), "text"));
  $("modal").scrollTop = 0;
}
