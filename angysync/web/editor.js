import { api, post } from "./api.js";
import { $, el, modal, field, button, bytes, empty, icon, toast } from "./ui.js";
import { action, imagePath, local as t, timestamp, previews } from "./artifacts.js";
import { download } from "./transfers.js";

const limit = 256 * 1024;

function operationOptions(name) {
  if (imagePath(name))
    return [
      ["thumbnail", t("Make a PNG thumbnail", "สร้างภาพย่อ PNG"), ".thumb.png"],
      ["webp", t("Convert to WebP", "แปลงเป็น WebP"), ".webp"],
    ];
  const json = ["format-json", t("Format JSON", "จัดรูปแบบ JSON"), ".formatted.json"];
  const csv = ["csv-json", t("Convert CSV to JSON", "แปลง CSV เป็น JSON"), ".json"];
  return [
    ...(/\.csv$/i.test(name) ? [csv, json] : [json, csv]),
    ["normalize", t("Normalize line endings to LF", "เปลี่ยนตัวจบบรรทัดเป็น LF"), ".lf"],
  ];
}

function outputName(path, suffix) {
  const ext = path.match(/\.[^/.]+$/)?.[0] || "";
  const stem = path.slice(0, path.length - ext.length);
  const name = stem + suffix + (suffix === ".lf" ? ext : "");
  return name === path ? stem + ".output" + suffix : name;
}

export function createEditor(root, hooks) {
  const media = previews($("studioView"));
  let file, latest, source, text, saved, path, submit, stats, warning, message, processButton;
  let reading = 0,
    saving = false,
    dirty = false,
    newline = "\n";
  const job = () => hooks.task() || null;
  const guard = () =>
    !saving &&
    (!dirty ||
      confirm(
        t(
          "Discard the unsaved changes in Studio?",
          "ทิ้งการแก้ไขใน Studio ที่ยังไม่ได้บันทึกหรือไม่",
        ),
      ));
  window.addEventListener("beforeunload", (event) => {
    if (!dirty && !saving) return;
    event.preventDefault();
    event.returnValue = true;
  });
  function begin(info) {
    media.clear(root);
    file = info?.file;
    latest = info?.latest;
    source = info?.source;
    text = saved = path = submit = stats = processButton = null;
    dirty = false;
    root.replaceChildren();
    root.removeAttribute("aria-busy");
    root.classList.remove("is-editing");
    warning = el("p", "studio-error");
    warning.hidden = true;
    warning.setAttribute("role", "alert");
    message = el("div", "editor-note");
    message.hidden = true;
    hooks.selected(file?.id);
  }
  function idle() {
    begin(null);
    const state = empty(
      "code",
      t("Open a workspace file", "เปิดไฟล์ในพื้นที่ทำงาน"),
      t(
        "Choose a saved version, import a GitHub file or create a new text file. Teammates see each version as you save.",
        "เลือกไฟล์ นำเข้าจาก GitHub หรือสร้างไฟล์ข้อความใหม่ ทุกคนจะเห็นเวอร์ชันที่คุณบันทึก",
      ),
    );
    const actions = el("div", "editor-empty-actions");
    actions.append(
      action("plus", t("New file", "สร้างไฟล์"), create),
      action("network", t("Browse GitHub", "ดูไฟล์ GitHub"), hooks.git, "text"),
    );
    state.append(actions);
    root.append(state);
  }
  function writeError(error) {
    warning.hidden = false;
    warning.textContent = error.message;
  }
  function changed() {
    if (!text) return;
    const value = text.value;
    dirty = file ? value !== saved : !!(value || path.value);
    const size = new TextEncoder().encode(value.replaceAll("\n", newline)).length;
    const lines = value.split("\n").length;
    stats.textContent = [
      dirty
        ? t("Unsaved", "ยังไม่บันทึก")
        : file
          ? t("Saved", "บันทึกแล้ว")
          : t("New file", "ไฟล์ใหม่"),
      lines + t(" lines", " บรรทัด"),
      bytes(size) + " / 256 KiB",
      newline === "\n" ? "LF" : "CRLF",
    ].join(" · ");
    stats.classList.toggle("oversize", size > limit);
    submit.disabled = saving || (file ? !dirty : !path.value.trim()) || size > limit;
    if (processButton) {
      processButton.disabled = dirty || saving;
      processButton.title = dirty ? t("Save changes before processing.", "บันทึกก่อนประมวลผล") : "";
    }
  }
  async function afterWrite(version) {
    dirty = false;
    toast(version.path + " · v" + version.version + t(" saved on host", " บันทึกบนโฮสต์แล้ว"));
    await open(version, true);
    await hooks.written(version);
  }
  async function save() {
    if (saving || submit.disabled) return;
    saving = true;
    warning.hidden = true;
    const area = text;
    const name = path;
    area.readOnly = true;
    if (name) name.readOnly = true;
    changed();
    try {
      const result = await post("/studio/save", {
        path: file?.path || name.value.trim(),
        text: area.value.replaceAll("\n", newline),
        base: file?.version || 0,
        job: job(),
      });
      await afterWrite(result);
    } catch (error) {
      writeError(error);
      if (file && area === text) void checkCurrent();
    } finally {
      saving = false;
      if (name) name.readOnly = false;
      if (area === text) area.readOnly = false;
      changed();
    }
  }
  function editor(raw) {
    root.classList.add("is-editing");
    newline = /\r\n/.test(raw) && !/(^|[^\r])\n/.test(raw) ? "\r\n" : "\n";
    text = el("textarea", "editor-text");
    text.setAttribute("aria-label", t("File contents", "เนื้อหาไฟล์"));
    text.setAttribute("autocapitalize", "off");
    text.spellcheck = false;
    text.wrap = "off";
    text.value = raw;
    saved = text.value;
    text.oninput = changed;
    text.onkeydown = (event) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
        event.preventDefault();
        void save();
      }
    };
    const footer = el("div", "editor-controls");
    stats = el("span", "editor-stats");
    // The editor owns the disabled state for both clicks and the save shortcut.
    submit = el(
      "button",
      "primary",
      file ? t("Save version", "บันทึกเวอร์ชัน") : t("Create file", "สร้างไฟล์"),
    );
    submit.type = "button";
    submit.prepend(icon("check"));
    submit.onclick = save;
    footer.append(stats, submit);
    root.append(text, footer);
    if (path) path.oninput = changed;
    changed();
  }
  function create(draft) {
    if (!guard()) return;
    reading++;
    begin(null);
    path = el("input", "editor-path");
    path.type = "text";
    path.placeholder = "src/example.json";
    path.setAttribute("aria-label", t("Workspace path", "พาธไฟล์ในพื้นที่"));
    const intro = el(
      "p",
      "editor-caption",
      t(
        "Choose a new relative path. All members can read saved versions.",
        "ระบุพาธใหม่ในพื้นที่ทำงาน สมาชิกทุกคนอ่านเวอร์ชันที่บันทึกได้",
      ),
    );
    root.append(path, intro, warning);
    editor(typeof draft === "string" ? draft : "");
    path.focus();
  }
  function saveCopy() {
    const original = text.value;
    const fields = modal(
      t("Save a copy", "บันทึกสำเนา"),
      t("Create copy", "สร้างสำเนา"),
      async () => {
        const result = await post("/studio/save", {
          path: name.value.trim(),
          text: original.replaceAll("\n", newline),
          base: 0,
          job: job(),
        });
        await afterWrite(result);
      },
    );
    fields.append(
      el(
        "p",
        "",
        t(
          "Keep this draft at a new path. Existing versions stay unchanged.",
          "เก็บร่างนี้ในพาธใหม่ เวอร์ชันเดิมจะยังอยู่ครบ",
        ),
      ),
    );
    const name = field(t("New path", "พาธใหม่"), "text", {
      required: true,
      placeholder: "drafts/" + file.path.split("/").pop(),
    });
  }
  async function history() {
    const target = file;
    const fields = modal(t("Version history", "ประวัติเวอร์ชัน"), "", null);
    fields.append(el("p", "mono", target.path));
    const container = el("div", "editor-history");
    const more = button(t("Older versions", "เวอร์ชันก่อนหน้า"), page, "text");
    fields.append(container, more);
    let skip = 0;
    async function page() {
      const query = new URLSearchParams({ path: target.path, skip: String(skip), limit: "40" });
      const result = await api("/files?" + query);
      if (!container.isConnected) return;
      for (const v of result.files) {
        const line = button(
          "",
          async () => {
            if (!guard()) return;
            $("modal").close();
            await open(v, true);
          },
          "editor-version",
        );
        const label = el("span", "", v.author + " · " + bytes(v.size));
        line.append(
          el("strong", "", "v" + v.version),
          label,
          el("small", "", new Date(v.created * 1000).toLocaleString()),
        );
        line.setAttribute("aria-current", String(v.id === target.id));
        container.append(line);
      }
      skip += result.files.length;
      more.hidden = result.files.length < 40;
    }
    more.hidden = true;
    await page();
  }
  function processFile() {
    const target = file;
    const choices = operationOptions(file.path);
    const task = job();
    const fields = modal(
      t("Process on host", "ประมวลผลบนโฮสต์"),
      t("Run and save", "เริ่มและบันทึก"),
      async () => {
        const dest = out.value.trim();
        const versions = await api("/files?limit=1&path=" + encodeURIComponent(dest));
        const base = versions.files[0]?.version || 0;
        if (
          base &&
          !confirm(
            dest +
              " · v" +
              base +
              "\n" +
              t(
                "Save the result as the next version here?",
                "บันทึกผลเป็นเวอร์ชันถัดไปที่นี่หรือไม่",
              ),
          )
        )
          return false;
        const result = await post("/studio/process", {
          source: target.id,
          operation: select.value,
          path: dest,
          base,
          job: task,
        });
        await afterWrite(result);
      },
    );
    fields.append(
      el("p", "mono", target.path + " · v" + target.version),
      el(
        "p",
        "",
        t(
          "The host writes a separate output. Both files count toward storage.",
          "โฮสต์จะเก็บผลลัพธ์แยกจากต้นฉบับ ทั้งสองไฟล์นับรวมในโควตา",
        ),
      ),
    );
    const select = field(t("Operation", "เลือกการแปลง"), "select");
    for (const [id, title] of choices) select.add(new Option(title, id));
    const out = field(t("Output path", "พาธผลลัพธ์"), "text", { required: true });
    select.onchange = () => {
      out.value = outputName(target.path, choices[select.selectedIndex][2]);
    };
    select.onchange();
  }
  function showNewer() {
    if (!file || latest?.id === file.id) {
      message.hidden = true;
      return;
    }
    message.hidden = false;
    message.replaceChildren(
      el(
        "span",
        "",
        latest
          ? t("A different version is current.", "มีเวอร์ชันใหม่กว่า")
          : t("This path is no longer available.", "พาธนี้ไม่มีอยู่แล้ว"),
      ),
    );
    if (latest)
      message.append(
        button(
          t("Open latest", "เปิดล่าสุด") + " · v" + latest.version,
          () => open(latest),
          "text",
        ),
      );
    if (text) message.append(button(t("Save a copy", "บันทึกสำเนา"), saveCopy, "text"));
  }
  async function checkCurrent() {
    if (!file) return;
    const current = file;
    const result = await api("/files?limit=1&path=" + encodeURIComponent(file.path)).catch(
      () => null,
    );
    if (file !== current || !result) return;
    latest = result.files[0];
    showNewer();
  }
  function bar() {
    const top = el("div", "editor-heading");
    const name = el("div", "editor-name");
    name.append(
      icon(imagePath(file.path) ? "spark" : "file"),
      el("h3", "", file.path),
      el("span", "", "v" + file.version),
    );
    const actions = el("div", "editor-buttons");
    actions.append(
      action("clock", t("Versions", "เวอร์ชัน"), history, "text"),
      action("download", t("Download", "ดาวน์โหลด"), () => download(file), "text"),
    );
    if (file.size <= (imagePath(file.path) ? 8 * 1024 ** 2 : limit)) {
      processButton = action("chip", t("Process", "ประมวลผล"), processFile);
      actions.append(processButton);
    }
    top.append(name, actions);
    const meta = el("div", "editor-meta");
    meta.append(el("span", "", file.author + " · " + bytes(file.size)), timestamp(file.created));
    if (source) {
      const link = el("a", "", source.repo + " @ " + source.head.slice(0, 8));
      link.href =
        "https://github.com/" +
        source.repo +
        "/blob/" +
        source.head +
        "/" +
        file.path.split("/").map(encodeURIComponent).join("/");
      link.target = "_blank";
      link.rel = "noreferrer noopener";
      link.title = t("Imported from GitHub in v", "นำเข้าจาก GitHub ใน v") + source.version;
      meta.append(link);
    } else if (file.revision) meta.append(el("span", "", "Git · " + file.revision.slice(0, 10)));
    root.append(top, meta, message, warning);
  }
  async function open(target, force = false) {
    if (!force && (!guard() || saving)) return;
    const rev = ++reading;
    root.setAttribute("aria-busy", "true");
    try {
      const info = await api("/studio/version/" + target.id);
      if (rev !== reading) return;
      begin(info);
      bar();
      if (imagePath(file.path) && file.size <= 8 * 1024 ** 2) {
        root.append(media.add(file.id, file.path));
      } else if (file.size <= limit) {
        try {
          const result = await api("/studio/text/" + file.id);
          if (rev !== reading) return;
          editor(result.text);
        } catch (error) {
          if (rev !== reading) return;
          writeError(error);
        }
      } else {
        root.append(
          empty(
            "download",
            t("Download this version", "ดาวน์โหลดเวอร์ชันนี้"),
            t(
              "The editor opens UTF-8 files up to 256 KiB and previews images up to 8 MiB.",
              "แก้ไขข้อความ UTF-8 ได้ถึง 256 KiB และดูภาพตัวอย่างได้ถึง 8 MiB",
            ),
          ),
        );
      }
      showNewer();
      if (root.clientWidth < 600 && root.isConnected) root.scrollIntoView({ block: "nearest" });
    } catch (error) {
      if (rev === reading) toast(error.message);
    } finally {
      if (rev === reading) root.removeAttribute("aria-busy");
    }
  }
  function hide() {
    media.clear(root);
    if (!dirty && !saving) {
      reading++;
      idle();
    }
  }
  idle();
  return { open, create, guard, hide, checkCurrent, modified: () => dirty || saving };
}
