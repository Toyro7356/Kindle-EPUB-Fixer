import { outputNames, zipBooks } from "./bundle.js";
import { initLibrary, refreshLibrary, saveBooks, saveDraft, sizeLabel, storageMessage } from "./library.js";
import { preview } from "./reader.js";
import { initWebImport } from "./web-import.js";

const $ = id => document.getElementById(id);
const file = $("file");
const drop = $("drop");
const run = $("run");
const cancel = $("cancel");
const download = $("download");
const status = $("status");
const details = $("details");
const repair = $("repair");
const compose = $("compose");
const draft = $("draft");
const title = $("book-title");
const chapters = $("chapters");
const MiB = 1024 ** 2;
const zip = $("zip");
const progress = $("progress");
let creating = false;
let books = [];
let remaining = [];
let active;
let worker;
let created;
let attempted = 0;
let total = 0;
let draftRecord;
let volumeLabel = "";
let dirty = false;
let saving = false;
let fetching = false;

function setTheme(dark) {
  document.documentElement.classList.toggle("dark", dark);
  $("theme").setAttribute("aria-label", dark ? "切换浅色模式" : "切换深色模式");
  document.querySelector('meta[name="theme-color"]').content = dark ? "#111420" : "#f5f7fc";
}

const preference = matchMedia("(prefers-color-scheme: dark)");
let theme;
try { theme = localStorage.getItem("epub-theme"); } catch { /* Storage may be disabled. */ }
setTheme(theme ? theme === "dark" : preference.matches);
preference.addEventListener("change", () => { if (!theme) setTheme(preference.matches); });
$("theme").onclick = () => {
  const dark = !document.documentElement.classList.contains("dark");
  setTheme(dark);
  theme = dark ? "dark" : "light";
  try { localStorage.setItem("epub-theme", theme); } catch { /* Keep the tab preference. */ }
};
$("help").onclick = () => $("help-dialog").showModal();
$("dismiss").onclick = () => $("help-dialog").close();

function release(book) {
  if (book?.url) URL.revokeObjectURL(book.url);
}

function clearZip() {
  if (zip.hasAttribute("href")) URL.revokeObjectURL(zip.href);
  zip.removeAttribute("href");
  zip.hidden = true;
}

function resetBooks(clearInput = true) {
  for (const book of books) release(book);
  books = [];
  clearZip();
  if (clearInput) file.value = "";
  $("books").replaceChildren();
}

function controls() {
  const busy = !!active;
  const batch = books.length > 1;
  const outputs = books.filter(book => book.blob);
  const pending = books.filter(book => book.state === "pending");
  const failed = books.filter(book => book.state === "failed");
  const single = creating ? created : (!batch && books[0]);
  draft.disabled = repair.disabled = compose.disabled = file.disabled = $("shelf").disabled =
    $("online").disabled = busy || saving || fetching;
  $("modes").disabled = busy || outputs.length > 0;
  $("add").hidden = busy || outputs.length > 0;
  cancel.hidden = !busy;
  cancel.textContent = !creating && batch ? "停止批量修复" : "取消处理";
  progress.hidden = creating || !batch || !busy;
  progress.max = total || 1;
  progress.value = attempted;
  run.hidden = busy || (creating ? !!created?.url : !pending.length && !failed.length);
  run.disabled = busy || (creating ? !title.value.trim() || !chapters.value.trim() : run.hidden);
  run.className = !creating && outputs.length ? "outline" : "primary";
  run.textContent = creating ? "生成 EPUB" : !batch ? "开始修复" : pending.length
    ? (outputs.length ? "继续修复" : "开始修复") + "（" + pending.length + "）"
    : "重试失败项（" + failed.length + "）";
  download.hidden = !single?.url;
  if (single?.url) {
    download.href = single.url;
    download.download = single.name;
  } else {
    download.removeAttribute("href");
    download.removeAttribute("download");
  }
  $("again").hidden = creating || busy || !outputs.length || !!pending.length || !!failed.length;
  $("again").textContent = batch ? "新建批次" : "修复下一本";
  $("example").disabled = !!chapters.value;
  $("preview-draft").disabled = !chapters.value.trim() && !$("cover").files.length;
  $("save-draft").disabled = !dirty;
  $("remove-cover").hidden = !$("cover").files.length;
  $("remove-art").hidden = !$("art").files.length;
  $("preview-result").hidden = !single?.blob;
  const ready = creating ? (created?.blob ? [created] : []) : outputs;
  const unsaved = ready.filter(book => !book.savedId);
  $("keep").hidden = busy || !ready.length;
  $("keep").disabled = saving || !unsaved.length;
  $("keep").textContent = !unsaved.length ? "已存入书架" : unsaved.length === 1
    ? "存入书架" : "存入书架（" + unsaved.length + "）";
  run.disabled ||= saving;
  $("again").disabled = saving;
  $("clear").disabled = busy || saving;
  for (const book of books) {
    book.row.querySelector(".remove").disabled = busy || saving;
    book.row.querySelector(".peek").disabled = busy;
  }

  zip.hidden = creating || busy || !batch || !outputs.length;
  if (!zip.hidden && !zip.hasAttribute("href")) {
    try {
      zip.href = URL.createObjectURL(zipBooks(outputs));
      zip.download = "Kindle-EPUB-" + outputs.length + "本.zip";
      zip.querySelector("span").textContent = "打包下载 ZIP（" + outputs.length + "）";
    } catch {
      zip.hidden = true;
      details.textContent = "无法打包，请逐本下载或分批处理。";
    }
  }
}

function report(state, message = "", notes = "") {
  $("save-feedback").textContent = "";
  status.dataset.state = state;
  status.textContent = message;
  details.textContent = notes;
  controls();
}

function updateRow(book) {
  const row = book.row;
  if (!row) return;
  row.dataset.state = book.state;
  row.querySelector(".state").textContent = {
    pending: "等待修复", invalid: "已跳过", running: "处理中",
    failed: "失败", success: "已完成", partial: "待检查",
  }[book.state];
  const size = sizeLabel(book.file.size);
  row.querySelector(".size").textContent = book.blob ? size + " · 输出 " + sizeLabel(book.blob.size) : size;
  const save = row.querySelector(".save-book");
  save.hidden = !book.url || books.length === 1;
  row.querySelector(".peek").hidden = save.hidden;
  if (book.url) {
    save.href = book.url;
    save.download = book.name;
    save.setAttribute("aria-label", "下载 " + book.name);
  }
  const info = row.querySelector("details");
  info.hidden = books.length === 1 || !book.notes;
  info.querySelector("div").textContent = book.notes || "";
  info.open = ["invalid", "failed", "partial"].includes(book.state);
}

function drawQueue() {
  const count = books.length;
  $("empty").hidden = !!count;
  $("selection").hidden = !count;
  drop.classList.toggle("filled", !!count);
  $("count").textContent = count + " 本 · " + sizeLabel(books.reduce((n, book) => n + book.file.size, 0));
  $("books").replaceChildren();
  for (const book of books) {
    const row = $("row").content.firstElementChild.cloneNode(true);
    const label = row.querySelector(".filename");
    label.textContent = book.file.name;
    const remove = row.querySelector(".remove");
    row.querySelector(".peek").onclick = () => preview(book.metadata?.title || book.name, book.blob);
    remove.setAttribute("aria-label", "移除 " + book.file.name);
    if (count === 1) {
      label.id = "filename";
      remove.id = "remove";
    }
    remove.onclick = () => {
      clearZip();
      release(book);
      books = books.filter(item => item !== book);
      file.value = "";
      drawQueue();
      summarize();
      if (!books.length) $("choose").focus();
    };
    $("books").append(row);
    book.row = row;
    updateRow(book);
  }
}

function summarize() {
  if (!books.length) return report("idle");
  if (books.length === 1) {
    const book = books[0];
    if (book.state === "pending") return report("idle", book.file.size > 16 * MiB ? "大书处理时请保持页面在前台。" : "");
    if (book.state === "invalid") return report("failed", book.notes);
    return report(book.state, book.message, book.notes);
  }
  const count = state => books.filter(book => book.state === state).length;
  const parts = [["success", "完成"], ["partial", "待检查"], ["failed", "失败"], ["invalid", "跳过"], ["pending", "等待"]];
  const summary = parts.filter(([key]) => count(key)).map(([key, label]) => label + " " + count(key) + " 本").join(" · ");
  const warning = count("partial") || count("failed") || count("invalid");
  const state = count("pending") ? "idle" : !books.some(b => b.blob) ? "failed" : warning ? "partial" : "success";
  const large = books.reduce((n, book) => n + book.file.size, 0) > 128 * MiB;
  report(state, summary, count("partial") ? "打包包含待检查的副本，请核对书籍详情。"
    : count("pending") && large ? "本批文件较大，手机建议分批处理。" : "");
}

function selectBooks(files, append = false) {
  if (active || creating || saving) return;
  const incoming = Array.from(files);
  if (!incoming.length) return;
  if (!append) resetBooks(false);
  for (const source of incoming) {
    let notes;
    if (!/\.epub$/i.test(source.name)) notes = "请选择扩展名为 .epub 的电子书。";
    else if (!source.size) notes = "文件为空，请重新选择。";
    else if (source.size > 64 * MiB) notes = "文件超过 64 MiB，请改用桌面客户端。";
    books.push({ file: source, state: notes ? "invalid" : "pending", notes });
  }
  drawQueue();
  summarize();
}

$("choose").onclick = () => file.click();
file.onchange = () => selectBooks(file.files);
$("add").onclick = () => $("more").click();
$("more").onchange = event => {
  selectBooks(event.target.files, true);
  event.target.value = "";
};
$("clear").onclick = $("again").onclick = () => {
  resetBooks();
  drawQueue();
  report("idle");
  $("choose").focus();
};

for (const type of ["dragover", "drop"]) {
  window.addEventListener(type, event => {
    if (!event.dataTransfer.types.includes("Files")) return;
    event.preventDefault();
    if (creating || active || books.some(b => b.blob) || !drop.contains(event.target)) {
      event.dataTransfer.dropEffect = "none";
      return;
    }
    if (type === "dragover") {
      event.dataTransfer.dropEffect = "copy";
      drop.classList.add("drag");
    } else {
      drop.classList.remove("drag");
      file.value = "";
      selectBooks(event.dataTransfer.files, true);
    }
  });
}
drop.ondragleave = event => {
  if (!drop.contains(event.relatedTarget)) drop.classList.remove("drag");
};

function changeMode(create, library = false, web = false) {
  if (active || saving || fetching) return;
  if (!$("editor").hidden && !library && !web && creating === create) return;
  $("library").hidden = !library;
  $("web").hidden = !web;
  $("editor").hidden = library || web;
  $("online").setAttribute("aria-pressed", String(web));
  $("shelf").setAttribute("aria-pressed", String(library));
  repair.setAttribute("aria-pressed", String(!library && !web && !create));
  compose.setAttribute("aria-pressed", String(!library && !web && create));
  if (web) return;
  if (library) return refreshLibrary();
  creating = create;
  draft.hidden = !create;
  $("existing").hidden = create;
  $("title").textContent = create ? "制作 EPUB" : "修复 EPUB";
  if (!create) return summarize();
  report(created?.state || "idle", created?.message, created?.notes);
}

repair.onclick = () => changeMode(false);
compose.onclick = () => changeMode(true);
$("online").onclick = () => changeMode(false, false, true);
$("shelf").onclick = () => changeMode(false, true);
$("start-book").onclick = () => changeMode(true);

function draftData() {
  const images = Array.from($("art").files);
  const cover = $("cover").files[0];
  if (new Set(images.map(image => image.name)).size !== images.length) throw new Error("插图文件名重复。");
  const size = images.reduce((sum, image) => sum + image.size, cover?.size || 0);
  if (images.length > 100 || size > 32 * MiB) throw new Error("最多 100 张插图，图片合计不得超过 32 MiB。");
  if (new Blob([chapters.value]).size > 2 * MiB) throw new Error("正文超过 2 MiB，请分卷处理。");
  return { title: title.value, author: $("author").value, text: chapters.value, cover, images,
    volumeSyntax: $("volume-syntax").checked, volumeLabel };
}

function draftStatus() {
  const count = chapters.value.match(/^[ \t]*# [ \t]*\S/gm)?.length || 0;
  $("chapter-count").textContent = count + " 章 · " + chapters.value.replace(/\s/g, "").length + " 字";
  $("draft-state").textContent = dirty ? "有未保存的修改" : draftRecord ? "草稿已保存在本地书架" : "草稿仅在点击保存后写入本机";
}

draft.oninput = event => {
  if (event?.target === $("txt")) return;
  release(created);
  created = null;
  dirty = true;
  draftStatus();
  report("idle");
};

function restoreDraft(record, data, imported = false) {
  if (dirty && !confirm("当前草稿有未保存的修改，确定替换吗？")) return false;
  const attachments = files => {
    const transfer = new DataTransfer();
    files.forEach(item => transfer.items.add(item));
    return transfer.files;
  };
  const cover = attachments(data.cover ? [data.cover] : []);
  const art = attachments(data.images);
  changeMode(true);
  title.maxLength = data.volumeLabel ? 1024 : 200;
  title.value = data.title;
  $("author").value = data.author;
  chapters.value = data.text;
  $("volume-syntax").checked = !!data.volumeSyntax;
  volumeLabel = data.volumeLabel || "";
  $("cover").files = cover;
  $("art").files = art;
  release(created);
  created = null;
  draftRecord = record;
  dirty = imported;
  draftStatus();
  report("idle");
  title.focus();
  return true;
}

initWebImport({
  busy(value) {
    fetching = value;
    controls();
  },
  accept(data, generate) {
    if (!restoreDraft(null, data, true)) return;
    if (generate) {
      startJob(data.fonts);
      status.scrollIntoView({ block: "center" });
    }
  },
});

$("new-draft").onclick = () => restoreDraft(null, { title: "", author: "", text: "", images: [] });
for (const id of ["cover", "art"]) {
  $("remove-" + id).onclick = () => {
    $(id).value = "";
    draft.oninput();
    $(id).focus();
  };
}
$("preview-draft").onclick = () => {
  try {
    preview(title.value, draftData());
  } catch (error) {
    report("failed", error.message);
  }
};
$("preview-result").onclick = () => {
  const book = creating ? created : books[0];
  preview(book.metadata?.title || book.name, book.blob);
};

async function saveLocal(isDraft) {
  if (saving || active) return;
  let value;
  if (isDraft) {
    try {
      value = draftData();
    } catch (error) {
      return report("failed", error.message);
    }
  }
  saving = true;
  controls();
  const feedback = $(isDraft ? "draft-state" : "save-feedback");
  feedback.textContent = "正在写入当前浏览器…";
  try {
    if (isDraft) {
      draftRecord = await saveDraft(value, draftRecord);
      dirty = false;
      draftStatus();
    } else {
      const outputs = (creating ? [created] : books).filter(book => book.blob && !book.savedId);
      const mode = creating ? (created.fromWeb ? "网页转制" : "本地制书") : $("container").checked ? "仅修复容器" : "完整修复";
      await saveBooks(outputs, mode);
      feedback.textContent = "已在当前浏览器保存 " + outputs.length + " 本，可到「本地书架」查看。";
    }
  } catch (error) {
    feedback.textContent = storageMessage(error);
    if (isDraft && error.name === "LibraryConflict") {
      draftRecord = null;
      feedback.textContent += "再次保存将新建副本。";
    }
  } finally {
    saving = false;
    controls();
  }
}
$("save-draft").onclick = () => saveLocal(true);
$("keep").onclick = () => saveLocal(false);

initLibrary({
  resume: restoreDraft,
  deleted(id) {
    for (const book of [...books, created]) {
      if (book?.savedId === id) delete book.savedId;
    }
    if (draftRecord?.id === id) {
      draftRecord = null;
      dirty = true;
      draftStatus();
    }
    controls();
  },
});

$("example").onclick = () => {
  if (chapters.value) return;
  if (!title.value.trim()) title.value = "初夏的阅读室";
  chapters.value = "# 第一章 清晨\n阳光穿过书架，在木地板上投下一格格光斑。\n\n# 第二章 午后\n风吹过窗台，翻开了下一页。";
  draft.oninput();
  chapters.focus();
};

$("import").onclick = () => $("txt").click();
$("txt").onchange = async event => {
  const source = event.target.files[0];
  event.target.value = "";
  if (!source) return;
  const before = chapters.value;
  if (before && !confirm("导入将替换当前章节正文，继续吗？")) return;
  try {
    if (source.size > 2 * MiB) throw new Error();
    const text = new TextDecoder("utf-8", { fatal: true }).decode(await source.arrayBuffer()).trim();
    if (!creating || worker || saving || chapters.value !== before) return;
    if (!text || text.includes("\0")) throw new Error();
    const body = text.startsWith("# ") ? text : "# 正文\n" + text;
    if (new Blob([body]).size > 2 * MiB) throw new Error();
    if (!title.value.trim()) title.value = source.name.replace(/\.txt$/i, "").slice(0, 200);
    chapters.value = body;
    draft.oninput();
    chapters.focus();
  } catch {
    if (creating && !worker) report("failed", "无法导入。请选择非空的 UTF-8 文本，含章节标题最多 2 MiB。");
  }
};

function stopWorker() {
  if (worker) {
    worker.onmessage = worker.onerror = null;
    worker.terminate();
    worker = null;
  }
}

function endBatch() {
  stopWorker();
  active = null;
  remaining = [];
}

cancel.onclick = () => {
  if (!active) return;
  active.state = "pending";
  updateRow(active);
  endBatch();
  report("cancelled", "已取消，可以重新开始。", !creating && books.some(b => b.blob) ? "已完成的书籍仍可下载。" : "");
};

function finish(data) {
  const job = active;
  const { result, output, metrics } = data;
  job.state = result?.status || "failed";
  job.message = data.message || {
    success: creating ? "制书完成" : "修复完成",
    partial: "部分完成，请核对以下问题",
    failed: creating ? "制书失败" : "修复失败",
  }[job.state];
  job.notes = result ? [...result.errors, ...result.warnings, ...(result.recognition || []),
    "引擎就绪 " + metrics.readyMs + " ms · 处理 " + metrics.taskMs + " ms"].join("\n") : data.message;
  if (output) {
    if (creating && result.filename) job.name = result.filename;
    job.metadata = data.metadata;
    job.blob = new Blob([output], { type: "application/epub+zip" });
    job.crc = data.crc;
    job.url = URL.createObjectURL(job.blob);
    job.message += " · " + sizeLabel(job.blob.size);
  }
  updateRow(job);
  attempted++;
  if (data.type === "error") stopWorker();
  if (!data.fatal && remaining.length) return nextJob();
  endBatch();
  if (creating) {
    created = job.blob ? job : null;
    return report(job.state, job.message, result ? job.notes : "");
  }
  if (data.fatal) return report("failed", job.message, "已暂停队列，请检查网络后重试。");
  summarize();
}

function nextJob() {
  active = remaining.shift();
  active.state = "running";
  active.notes = "";
  updateRow(active);
  const prefix = total > 1 ? "第 " + (attempted + 1) + " / " + total + " 本 · " : "";
  report("running", prefix + (worker ? "正在读取文件" : "正在启动本地引擎，首次加载约 18 MB…"));
  try {
    worker ??= new Worker(new URL("./worker.js", import.meta.url), { type: "module" });
    worker.onerror = () => finish({ type: "error", fatal: true, message: "浏览器无法启动引擎，请检查网络或离线资源后重试。" });
    worker.onmessage = ({ data }) => {
      if (data.type === "stage") status.textContent = prefix + data.message;
      else finish(data);
    };
    worker.postMessage(creating ? active.request : {
      file: active.file, containerOnly: $("container").checked, batch: books.length > 1,
    });
  } catch {
    finish({ type: "error", fatal: true, message: "当前浏览器无法启动独立工作线程。" });
  }
}

run.onclick = () => startJob();

function startJob(fonts) {
  if (active || run.disabled) return;
  if (creating) {
    let request;
    try {
      request = { draft: draftData(), fonts };
    } catch (error) {
      return report("failed", error.message);
    }
    const name = title.value.trim().replace(/[\\/:*?"<>|]/g, "_") + ".epub";
    remaining = [{ request, name, fromWeb: Array.isArray(fonts) }];
  } else {
    clearZip();
    const names = outputNames(books.map(book => book.file), $("container").checked);
    books.forEach((book, i) => {
      book.name = names[i];
      if (book.blob) book.row.querySelector(".save-book").download = book.name;
    });
    remaining = books.filter(book => book.state === "pending");
    if (!remaining.length) remaining = books.filter(book => book.state === "failed");
  }
  total = remaining.length;
  attempted = 0;
  nextJob();
}

window.addEventListener("pagehide", () => {
  endBatch();
  resetBooks();
  release(created);
  created = null;
  drawQueue();
  report("idle");
});
