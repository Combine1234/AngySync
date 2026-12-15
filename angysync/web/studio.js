import { api, post } from "./api.js";
import { $, el, modal, field, button, bytes, empty, icon, toast } from "./ui.js";
import { action, imagePath, local as t, options, selector } from "./artifacts.js";
import { createEditor } from "./editor.js";
import { uploadDialog } from "./transfers.js";

export function createStudio(ctx) {
  const root = $("studioView");
  const content = el("div", "studio-content");
  let mounted = false,
    selected,
    source = null,
    git = false,
    importing = false;
  let skip = 0,
    maxSize = 0,
    read = 0,
    changed = 0,
    lastCheck = 0,
    timer,
    lastList,
    lastSource;
  const head = el("div", "studio-head");
  const name = el("div", "studio-title");
  name.append(
    el("h2", "", t("Workspace studio", "สตูดิโอไฟล์")),
    el("p", "", t("Edit and process files on the host.", "แก้ไขและประมวลผลไฟล์บนโฮสต์")),
  );
  const task = selector(t("Link saves to my task", "เชื่อมการบันทึกกับงานของฉัน"));
  task.className = "studio-job";
  const tools = el("div", "studio-actions");
  const upload = action("upload", t("Upload", "อัปโหลด"), () =>
    uploadDialog(
      () => switchTab(false),
      async () => {
        await ctx.refresh();
        await refresh(true);
      },
    ),
  );
  tools.append(
    task,
    upload,
    action("plus", t("New file", "สร้างไฟล์"), () => editor.create(), "primary"),
  );
  head.append(name, tools);
  const banner = el("div", "studio-source");
  const error = el("p", "studio-error");
  error.setAttribute("role", "status");
  error.hidden = true;
  const layout = el("div", "studio-layout");
  const pane = el("div", "studio-pane");
  const tabs = el("div", "studio-tabs");
  const local = action(
    "folder",
    t("Workspace", "พื้นที่ทำงาน"),
    () => switchTab(false),
    "studio-tab",
  );
  const github = action("network", "GitHub", () => switchTab(true), "studio-tab");
  tabs.append(local, github);
  const filter = el("input", "studio-search");
  filter.type = "search";
  filter.maxLength = 180;
  filter.placeholder = t("Find a file…", "ค้นหาไฟล์…");
  filter.setAttribute("aria-label", t("Find a file", "ค้นหาไฟล์"));
  const directory = el("div", "studio-directory");
  const list = el("div", "studio-list");
  const pages = el("div", "studio-pages");
  const prev = button(
    t("Previous", "ก่อนหน้า"),
    () => {
      skip = Math.max(0, skip - 100);
      return loadList();
    },
    "text",
  );
  const page = el("span");
  const next = button(
    t("Next", "ถัดไป"),
    () => {
      skip += 100;
      return loadList();
    },
    "text",
  );
  pages.append(prev, page, next);
  directory.append(list, pages);
  pane.append(tabs, filter, directory);
  const sheet = el("div", "studio-editor");
  layout.append(pane, sheet);
  content.append(head, banner, error, layout);
  root.append(content);
  const editor = createEditor(sheet, {
    selected: (id) => {
      selected = id;
      highlight();
    },
    task: () => task.value,
    git: () => switchTab(true),
    written: async () => {
      await switchTab(false);
      await ctx.refresh().catch((err) => toast(err.message));
    },
  });
  const owner = () => ctx.getState().role === "owner";
  function jobs() {
    const state = ctx.getState();
    const mine = state.jobs.filter((j) => j.member === state.me && !j.ended);
    options(
      task,
      t("No linked task", "ไม่ระบุงาน"),
      mine.map((j) => [j.id, "#" + j.seq + " · " + j.title]),
    );
    task.hidden = !mine.length;
  }
  function highlight() {
    for (const node of list.querySelectorAll("[data-version]")) {
      node.setAttribute("aria-current", String(!!selected && node.dataset.version === selected));
    }
  }
  function linkDialog() {
    const prior = source;
    const area = modal(
      prior ? t("Change GitHub source", "เปลี่ยนต้นทาง GitHub") : t("Link GitHub", "เชื่อม GitHub"),
      t("Read repository", "อ่านรีโพซิทอรี"),
      async () => {
        await link(repo.value.trim(), branch.value.trim(), prior);
      },
    );
    area.append(
      el(
        "p",
        "",
        t(
          "Use a public GitHub repository. Everyone here can browse the pinned commit and import files. The host keeps edits in this workspace.",
          "ใช้รีโพซิทอรีสาธารณะบน GitHub ทุกคนในพื้นที่เปิดดู commit ที่เลือกและนำเข้าไฟล์ได้ การแก้ไขจะเก็บที่โฮสต์",
        ),
      ),
    );
    const repo = field(
      t("GitHub URL or owner/repository", "ลิงก์ GitHub หรือ ชื่อเจ้าของ/ชื่อรีโป"),
      "text",
      {
        required: true,
        maxLength: 170,
        placeholder: "https://github.com/owner/project",
        value: prior?.repo || "",
      },
    );
    const branch = field(t("Branch (optional)", "สาขา (ไม่จำเป็น)"), "text", {
      maxLength: 160,
      placeholder: t("Default branch", "ใช้สาขาเริ่มต้น"),
      value: prior?.branch || "",
    });
    area.append(
      el(
        "p",
        "",
        t(
          "No access tokens. Up to 5,000 entries and 8 MiB per import. Use Upload for larger files.",
          "ไม่ต้องใส่คีย์ รองรับไม่เกิน 5,000 รายการและนำเข้าได้สูงสุด 8 MiB ต่อไฟล์ ไฟล์ใหญ่ให้ใช้อัปโหลด",
        ),
      ),
    );
  }
  async function link(repo, branch, prior) {
    const result = await post("/repository", { repo, branch, previous: prior?.head || null });
    changed++;
    source = result.repository;
    displaySource();
    await switchTab(true);
    toast(
      (prior?.head === source.head
        ? t("Already current", "เป็นเวอร์ชันล่าสุดแล้ว")
        : t("Pinned GitHub commit", "เลือก GitHub commit แล้ว")) +
        " · " +
        source.head.slice(0, 8),
    );
  }
  function unlink() {
    const prior = source;
    const area = modal(
      t("Disconnect GitHub?", "ยกเลิกการเชื่อม GitHub หรือไม่"),
      t("Disconnect", "ยกเลิกการเชื่อม"),
      async () => {
        await api("/repository?head=" + prior.head, "DELETE");
        changed++;
        source = null;
        displaySource();
        await switchTab(false);
      },
    );
    area.append(
      el("p", "mono", prior.repo + " @ " + prior.head.slice(0, 8)),
      el(
        "p",
        "",
        t(
          "This removes the repository browser for everyone. Imported versions remain in this workspace.",
          "ทุกคนจะไม่เห็นรายการไฟล์จากรีโป ไฟล์ที่นำเข้าแล้วจะยังอยู่ครบ",
        ),
      ),
    );
  }
  function displaySource() {
    const sig = JSON.stringify([source, owner()]);
    if (lastSource === sig) return;
    lastSource = sig;
    const controls = el("div", "studio-repo-buttons");
    const text = el("div", "studio-description");
    const badge = el("span", "studio-git");
    badge.append(icon("network"));
    if (!source) {
      text.append(
        el("strong", "", t("GitHub source", "ต้นทาง GitHub")),
        el(
          "span",
          "",
          owner()
            ? t("Import files from a public repository.", "นำเข้าไฟล์จากรีโพซิทอรีสาธารณะ")
            : t(
                "The owner can link a public repository.",
                "เจ้าของพื้นที่สามารถเชื่อมรีโพซิทอรีสาธารณะ",
              ),
        ),
      );
      if (owner()) controls.append(button(t("Link GitHub", "เชื่อม GitHub"), linkDialog));
    } else {
      const repo = source;
      const title = el("a", "", repo.repo);
      title.href = "https://github.com/" + repo.repo + "/tree/" + repo.head;
      title.target = "_blank";
      title.rel = "noopener noreferrer";
      const rev = el("code", "", repo.branch + " @ " + repo.head.slice(0, 8));
      rev.title = repo.head;
      const tag = el("span", "", repo.files + t(" files · Read only", " ไฟล์ · อ่านอย่างเดียว"));
      tag.title = t("Checked ", "ตรวจเมื่อ ") + new Date(repo.checked * 1000).toLocaleString();
      text.append(title, rev, tag);
      if (owner())
        controls.append(
          button(t("Check for updates", "ตรวจอัปเดต"), async () => {
            if (
              confirm(
                t(
                  "Pin the latest commit on this branch? Saved workspace versions will be kept.",
                  "ใช้ commit ล่าสุดของสาขานี้หรือไม่ เวอร์ชันในพื้นที่ทำงานจะยังอยู่ครบ",
                ),
              )
            )
              await link(repo.repo, repo.branch, repo);
          }),
          button(t("Change", "เปลี่ยน"), linkDialog, "text"),
          button(t("Disconnect", "ยกเลิกการเชื่อม"), unlink, "text"),
        );
    }
    banner.replaceChildren(badge, text, controls);
  }
  function row(entry, repo) {
    const big = repo && entry.size > maxSize;
    const item = button(
      "",
      async () => {
        if (importing) return;
        if (!repo || entry.imported) return editor.open({ id: entry.file_id || entry.id });
        if (big)
          return toast(t("Use Upload for files over 8 MiB.", "ไฟล์เกิน 8 MiB ให้อัปโหลดเอง"));
        const fields = modal(
          t("Import to workspace", "นำเข้าไฟล์"),
          t("Import file", "นำเข้าไฟล์"),
          async () => {
            if (importing || !editor.guard()) return false;
            importing = true;
            try {
              const version = await post("/repository/import", {
                head: repo.head,
                path: entry.path,
                base: entry.base,
                job: task.value || null,
              });
              await editor.open(version, true);
              await switchTab(false);
              await ctx.refresh().catch((err) => toast(err.message));
              toast(t("Imported ", "นำเข้าแล้ว ") + version.path + " · v" + version.version);
            } finally {
              importing = false;
            }
          },
        );
        fields.append(
          el("p", "mono", entry.path),
          el("p", "", repo.repo + " @ " + repo.head.slice(0, 8) + " · " + bytes(entry.size)),
          el(
            "p",
            "",
            entry.base
              ? t("This adds a new version after v", "จะเพิ่มเวอร์ชันใหม่ต่อจาก v") +
                  entry.base +
                  t(". Your previous versions remain available.", " เวอร์ชันเดิมจะยังอยู่ครบ")
              : t(
                  "A copy will be saved here for all members. Your edits will stay on the host.",
                  "บันทึกสำเนาสำหรับสมาชิกทุกคนในพื้นที่ การแก้ไขจะอยู่บนโฮสต์",
                ),
          ),
        );
      },
      "studio-entry",
    );
    const file = el("div", "studio-path");
    const index = entry.path.lastIndexOf("/");
    file.append(el("strong", "", entry.path.slice(index + 1)));
    const extra = repo
      ? big
        ? t("Upload instead", "ต้องอัปโหลด")
        : entry.imported
          ? t("Open v", "เปิด v") + entry.base
          : entry.base
            ? t("Import over v", "นำเข้าต่อจาก v") + entry.base
            : t("Import", "นำเข้า")
      : "v" + entry.version;
    const detail = el("span", "", extra + " · " + bytes(entry.size));
    if (index >= 0) file.append(el("span", "studio-dirname", entry.path.slice(0, index + 1)));
    file.append(detail);
    if (repo && !entry.imported && !big) detail.classList.add("studio-import");
    item.dataset.version = entry.file_id || entry.id || "";
    item.title = entry.path;
    item.append(
      icon(imagePath(entry.path) ? "spark" : repo && !entry.imported ? "download" : "file"),
      file,
    );
    return item;
  }
  async function loadList() {
    if (!mounted) return;
    const current = ++read;
    const repo = git ? source : null;
    local.setAttribute("aria-pressed", String(!git));
    github.setAttribute("aria-pressed", String(git));
    filter.disabled = git && !repo;
    if (git && !repo) {
      lastList = null;
      const call = empty(
        "network",
        t("No source linked", "ยังไม่เชื่อมรีโป"),
        owner()
          ? t(
              "Link a public GitHub repository to browse its files.",
              "เชื่อมรีโปสาธารณะบน GitHub เพื่อเปิดดูไฟล์",
            )
          : t("Ask the workspace owner to connect GitHub.", "ให้เจ้าของพื้นที่เชื่อม GitHub"),
      );
      if (owner()) call.append(button(t("Link repository", "เชื่อมรีโป"), linkDialog));
      list.replaceChildren(call);
      pages.hidden = true;
      return;
    }
    const query = new URLSearchParams({ q: filter.value, skip: String(skip) });
    directory.setAttribute("aria-busy", "true");
    try {
      const data = await api((repo ? "/repository/tree?" : "/studio/files?") + query);
      if (current !== read || !mounted) return;
      error.hidden = true;
      if (repo) {
        source = data.repository;
        displaySource();
      }
      const sig = JSON.stringify([git, query.toString(), source?.head, data.files, data.more]);
      if (sig === lastList) return;
      lastList = sig;
      list.replaceChildren(...data.files.map((entry) => row(entry, repo ? data.repository : null)));
      if (!data.files.length)
        list.append(
          el(
            "p",
            "studio-nothing",
            filter.value
              ? t("No matching files.", "ไม่พบไฟล์ที่ค้นหา")
              : t("No files here yet.", "ยังไม่มีไฟล์"),
          ),
        );
      prev.hidden = skip === 0;
      next.hidden = !data.more;
      page.textContent = skip + 1 + "–" + (skip + data.files.length);
      pages.hidden = !skip && !data.more;
      highlight();
    } catch (err) {
      if (current === read) showError(err);
    } finally {
      if (current === read) directory.removeAttribute("aria-busy");
    }
  }
  function showError(err) {
    error.hidden = false;
    error.textContent = err.message;
  }
  function switchTab(remote) {
    git = remote;
    skip = 0;
    filter.value = "";
    directory.scrollTop = 0;
    clearTimeout(timer);
    return loadList();
  }
  filter.oninput = () => {
    skip = 0;
    clearTimeout(timer);
    timer = setTimeout(() => void loadList(), 175);
  };
  async function refresh(force = false) {
    if (!mounted || (!force && Date.now() - lastCheck < 6000)) return;
    lastCheck = Date.now();
    const current = ++changed;
    try {
      const details = await api("/repository");
      if (current !== changed || !mounted) return;
      source = details.repository;
      maxSize = details.max_bytes;
      displaySource();
      await Promise.all([loadList(), editor.checkCurrent()]);
    } catch (err) {
      if (current === changed) showError(err);
    }
  }
  function show(visible) {
    root.hidden = !visible;
    if (visible) jobs();
    if (visible === mounted) return;
    mounted = visible;
    if (mounted) void refresh(true);
    else {
      clearTimeout(timer);
      ++changed;
      ++read;
      editor.hide();
    }
  }
  function openFile(target) {
    ctx.navigate("studio");
    if (mounted) return editor.open(target);
  }
  return { show, refresh, openFile, modified: editor.modified };
}
