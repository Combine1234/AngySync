import { t, locale } from "./i18n.js";
import { sha256 } from "./vendor/sha256.js";
import { api, request, post } from "./api.js";
import { $, el, toast, field, modal, bytes, button, copyField } from "./ui.js";

let busy = false;
function progress(text, done, total) {
  $("transfer").hidden = false;
  $("transfer").querySelector("p").textContent = text;
  $("transfer").querySelector("progress").value = total ? (100 * done) / total : 100;
}
async function transfer(action, reportError = false) {
  if (busy) throw Error(t("A transfer is already in progress."));
  busy = true;
  try {
    await action();
  } catch (error) {
    if (reportError) throw error;
    toast(error.message);
  } finally {
    busy = false;
    $("transfer").hidden = true;
  }
}
async function checksum(file, path) {
  const hash = sha256.create();
  const readSize = 2 * 1024 * 1024;
  for (let offset = 0; offset < file.size; offset += readSize) {
    progress(t("Checking {path}", { path: path }), offset, file.size);
    hash.update(new Uint8Array(await file.slice(offset, offset + readSize).arrayBuffer()));
  }
  return hex(hash.digest());
}

export function publishFile(file, path, base, revision, refresh, reportError = false) {
  return transfer(async () => {
    const sum = file.sha256 || (await checksum(file, path));
    const info = await post("/uploads", {
      path,
      size: file.size,
      sha256: sum,
      base,
      revision,
    });
    let offset = info.offset;
    const url = "/uploads/" + info.id;
    while (offset < file.size) {
      progress(
        t("Sending {path}", { path: path }) +
          " · " +
          t("{done} of {total}", { done: bytes(offset), total: bytes(file.size) }),
        offset,
        file.size,
      );
      const part = await file.slice(offset, Math.min(file.size, offset + info.chunk_bytes));
      const res = await api(url, "PATCH", part, undefined, { "Upload-Offset": String(offset) });
      if (!part.size || res.offset !== offset + part.size)
        throw Error(t("Unexpected offset. Retry to resume."));
      offset = res.offset;
    }
    progress(t("Verifying {path}", { path: path }), 1, 1);
    const result = await post(url + "/complete");
    await refresh();
    toast(t("{path} · version {version} shared", { path, version: result.version }));
  }, reportError);
}

export function uploadDialog(openFiles, refresh, existing = null) {
  if (busy) return toast(t("A transfer is already in progress."));
  const fields = modal(
    existing ? t("Share a new version") : t("Share a file"),
    t("Upload to workspace"),
    async () => {
      const file = input.files[0],
        path = name.value.trim();
      if (!file || !path) throw Error(t("Choose a file and a shared path."));
      $("modal").close();
      openFiles();
      await publishFile(file, path, existing?.version || 0, rev.value.trim() || null, refresh);
    },
  );
  fields.append(
    el(
      "p",
      "",
      t(
        "Everyone in this workspace can download this file. Select the same file and path to resume an interrupted upload.",
      ),
    ),
  );
  const input = field(t("Local file"), "file", { required: true });
  const name = field(t("Shared path"), "text", {
    required: true,
    placeholder: "assets/scene.blend",
    value: existing?.path || "",
    readOnly: !!existing,
  });
  const rev = field(t("Git revision (optional)"), "text", {
    placeholder: t("Commit hash"),
    pattern: "[a-fA-F0-9]{7,64}",
  });
  input.onchange = () => {
    if (!existing && !name.value && input.files[0]) name.value = input.files[0].name;
  };
  if (existing)
    fields.append(
      el(
        "p",
        "",
        t("You are updating version {version}. All previous versions will remain available.", {
          version: existing.version,
        }),
      ),
    );
}
const hex = (arr) => Array.from(arr, (n) => n.toString(16).padStart(2, "0")).join("");

export async function download(file) {
  const filename = file.path.split("/").pop();
  const large = file.size > 128 * 1024 * 1024;
  if (large && !window.showSaveFilePicker) {
    modal(t("Download with the CLI"), "", null).append(
      el(
        "p",
        "",
        t(
          "This browser cannot stream a large download directly to disk. In your connected folder, choose a new output filename.",
        ),
      ),
    );
    copyField(t("Terminal command"), "angysync get " + file.id + " downloaded-file");
    return;
  }
  await transfer(async () => {
    let stream;
    try {
      if (large) {
        const target = await window.showSaveFilePicker({ suggestedName: filename });
        stream = await target.createWritable();
      }
      const response = await request("/files/" + file.id);
      const reader = response.body.getReader(),
        hash = sha256.create(),
        parts = [];
      let size = 0;
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        size += value.byteLength;
        hash.update(value);
        if (stream) await stream.write(value);
        else parts.push(value);
        progress(t("Receiving {path}", { path: filename }), size, file.size);
      }
      if (size !== file.size || hex(hash.digest()) !== file.sha256)
        throw Error(t("Checksum mismatch. Download discarded."));
      if (stream) await stream.close();
      else {
        const link = el("a");
        link.href = URL.createObjectURL(new Blob(parts, { type: "application/octet-stream" }));
        link.download = filename;
        link.click();
        setTimeout(() => URL.revokeObjectURL(link.href), 30000);
      }
      toast(t("SHA-256 verified") + " · " + filename);
    } catch (error) {
      if (stream) await stream.abort().catch(() => {});
      if (error.name !== "AbortError") throw error;
    }
  });
}
export async function history(file, openFiles, refresh) {
  const data = await api("/files?limit=500&path=" + encodeURIComponent(file.path));
  const fields = modal(t("Version history"), "", null);
  fields.append(el("p", "mono", file.path));
  for (const version of data.files) {
    const card = el("div", "notice");
    card.append(
      el(
        "strong",
        "",
        "v" + version.version + " · " + bytes(version.size) + " · " + version.author,
      ),
      el("p", "small", new Date(version.created * 1000).toLocaleString(locale)),
      el("p", "mono", "SHA-256 " + version.sha256),
    );
    if (version.revision) card.append(el("p", "mono", "Git " + version.revision));
    card.append(
      button(t("Download v") + version.version, () => {
        $("modal").close();
        openFiles();
        return download(version);
      }),
    );
    fields.append(card);
  }
  fields.append(
    button(t("Upload a new version"), () => uploadDialog(openFiles, refresh, data.files[0])),
  );
}
