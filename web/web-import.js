import { address, decodePage, fetchSource, imageAddress, imageHosts, labels, lightList, locked, sites } from "./web-source.js";
import { checksum, zipBooks } from "./bundle.js";
import { saveBooks, storageMessage } from "./library.js";
import { preview } from "./reader.js";

const $ = id => document.getElementById(id);
const MiB = 1024 ** 2;
const progress = $("web-progress");
const status = $("web-status");
const select = $("select-chapters");
let source = "url";
let book;
let output;
let generated = [];
let controller;
let worker;
let bridge = false;
let previousRequest = 0;

function tell(message, warning = false) {
  status.textContent = message;
  status.classList.toggle("warning", warning);
}

function warnings(issues = []) {
  const list = $("web-issues");
  list.hidden = !issues.length;
  list.replaceChildren(...issues.map(text => {
    const li = document.createElement("li");
    li.textContent = text;
    return li;
  }));
}

function clearResults() {
  for (const item of generated) URL.revokeObjectURL(item.url);
  generated = [];
  const zip = $("web-zip");
  if (zip.hasAttribute("href")) URL.revokeObjectURL(zip.href);
  zip.removeAttribute("href");
  zip.hidden = $("web-results").hidden = true;
  $("web-books").replaceChildren();
}

function invalidate() {
  clearResults();
  output = null;
  $("web-preview").hidden = $("web-edit").hidden = $("web-create").hidden = true;
  tell("");
  warnings();
}

function reset() {
  invalidate();
  book = null;
  $("web-catalog").hidden = true;
  $("web-list").replaceChildren();
  $("volume-list").replaceChildren();
  $("volume-names").replaceChildren();
  $("web-split").checked = false;
}

function observeSource() {
  let ref;
  try { ref = address($("source-url").value); } catch { /* Let the explicit read show validation errors. */ }
  $("source-site").textContent = ref ? labels[ref.source] : "自动识别书源";
  $("read-catalog").textContent = ref?.chapter ? "读取章节" : "读取目录";
}

// The optional extension is generated for this exact app origin and path.
// No content scripts run on the book sites, and the helper cannot make purchases.
async function downloadHelper() {
  const home = new URL("./", location.href).href;
  const manifest = {
    manifest_version: 3, name: "Kindle EPUB Fixer 书源助手", version: "1.1.0",
    description: "在指定的 Kindle EPUB Fixer 标签页中，按需读取轻之国度、ESJZone 和真白萌的作品与章节。",
    permissions: ["activeTab", "scripting"],
    host_permissions: [...Object.values(sites).flat(), ...Object.values(imageHosts)].map(host => "https://" + host + "/*"),
    action: { default_title: "连接当前 Kindle EPUB Fixer 页面" },
    background: { service_worker: "web-helper.js", type: "module" },
  };
  const files = [];
  for (const name of ["manifest.json", "app-page.js", "web-helper.js", "web-source.js"]) {
    let blob;
    if (name === "manifest.json") blob = new Blob([JSON.stringify(manifest, null, 2)]);
    else if (name === "app-page.js") blob = new Blob(["export const appPage = " + JSON.stringify(home) + ";\n"]);
    else {
      const response = await fetch("./" + name);
      if (!response.ok || !response.headers.get("Content-Type")?.includes("javascript")) throw new Error();
      blob = await response.blob();
    }
    files.push({ name, blob, crc: await checksum(blob) });
  }
  const link = document.createElement("a");
  link.href = URL.createObjectURL(zipBooks(files));
  link.download = "KindleEpubFixer-书源助手.zip";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 30000);
}

function viaHelper(spec, signal) {
  return new Promise((resolve, reject) => {
    const id = crypto.randomUUID();
    const cleanup = () => {
      window.removeEventListener("message", receive);
      signal.removeEventListener("abort", abort);
    };
    function abort() { cleanup(); reject(signal.reason); }
    function receive(event) {
      if (event.origin !== location.origin || event.source !== window ||
          event.data?.kind !== "epub-source-result" || event.data.id !== id) return;
      cleanup();
      const answer = event.data.result;
      if (!answer || answer.error) reject(new Error(answer?.error || "书源助手没有返回内容。"));
      else resolve(answer.value);
    }
    signal.addEventListener("abort", abort, { once: true });
    window.addEventListener("message", receive);
    window.postMessage({ kind: "epub-read-source", id, spec: { ...spec, preferTabs: $("use-tabs").checked } }, location.origin);
  });
}

async function request(spec) {
  const wait = previousRequest + 650 - Date.now();
  if (wait > 0) await new Promise(resolve => setTimeout(resolve, wait));
  controller.signal.throwIfAborted();
  previousRequest = Date.now();
  const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(24000)]);
  try {
    return await (bridge ? viaHelper(spec, signal) : fetchSource(spec, signal));
  } catch (error) {
    if (signal.aborted) throw new Error("书源请求超时，请稍后重试。");
    throw error;
  }
}

function parse(webpage) {
  return runWorker({ webpage }).then(data => data.result);
}

function runWorker(request) {
  const signal = controller.signal;
  signal.throwIfAborted();
  return new Promise((resolve, reject) => {
    worker ??= new Worker(new URL("./worker.js", import.meta.url), { type: "module" });
    const abort = () => reject(signal.reason);
    signal.addEventListener("abort", abort, { once: true });
    worker.onerror = () => {
      signal.removeEventListener("abort", abort);
      reject(new Error("无法启动解析引擎，请检查离线资源。"));
    };
    worker.onmessage = ({ data }) => {
      if (data.type === "stage") return;
      signal.removeEventListener("abort", abort);
      if (data.type === "error" || data.result?.error) reject(new Error(data.result?.error || data.message || "网页解析失败。"));
      else resolve(data);
    };
    worker.postMessage(request);
  });
}

function selection() {
  return book?.chapters.filter(ch => ch.checked) || [];
}

function summarize() {
  const selected = selection().length;
  const available = book.chapters.filter(ch => !ch.locked).length;
  select.checked = selected > 0 && selected === available;
  select.indeterminate = selected > 0 && selected !== available;
  select.disabled = !available;
  $("web-count").textContent = "已选 " + selected + " / " + book.chapters.length + " 章";
  const counts = new Map();
  for (const chapter of book.chapters) {
    if (chapter.checked) counts.set(chapter.volume_id, (counts.get(chapter.volume_id) || 0) + 1);
  }
  const names = [];
  for (const { volume, check, field, available } of book.rows) {
    const count = counts.get(volume.id) || 0;
    check.checked = !!count && count === available;
    check.indeterminate = !!count && count !== available;
    field.disabled = !count;
    if (count) {
      const name = volume.label.trim();
      names.push(name && [...volume.ancestors.map(p => p.title), name].join(" ").toLowerCase());
    }
  }
  const empty = names.length > 1 && names.includes("");
  $("volume-hint").textContent = empty ? "同时选择多卷时，请填写每卷的卷名。"
    : names.length !== new Set(names).size ? "所选卷名重复，将按目录顺序追加 (2)、(3) 等序号。"
    : names.length > 1 ? ($("web-split").checked ? "范围分别应用到每卷。编辑草稿会保留合并目录。" : "合并为一本 EPUB，卷名将显示在目录中。")
    : names.length === 1 ? "选择一卷时，卷名会附在书名后。留空则只用书名。" : "";
  $("web-prepare").disabled = !selected || selected > 1000 || empty;
  $("web-create").disabled = $("web-edit").disabled = empty;
  $("web-prepare").textContent = selected > 1000 ? "每次最多 1,000 章" : "提取所选章节（" + selected + "）";
}

function showChapters(chapters) {
  invalidate();
  book.chapters = chapters;
  const n = chapters.length;
  const groups = new Map();
  const visible = $("volume-list").value === "all" ? book.volumes : (book.volume ? [book.volume] : []);
  $("web-mode").hidden = visible.length < 2;
  if (visible.length < 2) $("web-split").checked = false;
  for (const chapter of chapters) {
    if (!groups.has(chapter.volume_id)) groups.set(chapter.volume_id, []);
    const group = groups.get(chapter.volume_id);
    group.push(chapter);
    chapter.number = $("web-split").checked ? group.length : 0;
  }
  const max = $("web-split").checked ? Math.max(0, ...Array.from(groups.values(), group => group.length)) : n;
  $("web-from").max = $("web-to").max = max;
  $("web-from").value = 1;
  $("web-to").value = Math.min(max, 1000);
  $("web-list").replaceChildren(...chapters.map((chapter, i) => {
    const li = document.createElement("li");
    const label = document.createElement("label");
    const check = document.createElement("input");
    check.type = "checkbox";
    check.disabled = !!chapter.locked;
    chapter.check = check;
    chapter.number ||= i + 1;
    check.checked = chapter.checked = !check.disabled && (chapter.checked ?? i < 1000);
    check.onchange = () => {
      invalidate();
      chapter.checked = check.checked;
      summarize();
    };
    const text = document.createElement("span");
    const volume = book.byId.get(chapter.volume_id);
    text.textContent = chapter.number + ". " + (volume && visible.length > 1 ? volume.path + " · " : "") + chapter.title;
    const hint = document.createElement("small");
    hint.textContent = chapter.locked ? "访问受限" : chapter.cost > 0 ? "需已有权限" : "";
    label.append(check, text, hint);
    li.append(label);
    return li;
  }));
  book.rows = [];
  $("volume-names").replaceChildren(...visible.map(volume => {
    const members = groups.get(volume.id) || [];
    const available = members.filter(ch => !ch.locked).length;
    const row = document.createElement("div");
    const label = document.createElement("label");
    const check = document.createElement("input");
    check.type = "checkbox";
    check.disabled = !available;
    check.onchange = () => {
      invalidate();
      for (const ch of members) ch.check.checked = ch.checked = !ch.locked && check.checked;
      summarize();
    };
    label.append(check, volume.path + " · " + members.length + " 章");
    const field = document.createElement("input");
    field.value = volume.label;
    field.maxLength = 200;
    field.placeholder = "导出卷名";
    field.setAttribute("aria-label", volume.path + " 的导出卷名");
    field.oninput = () => {
      clearResults();
      volume.label = field.value;
      summarize();
    };
    const hint = document.createElement("small");
    hint.textContent = "建议 " + (volume.export_label || "留空") + " · " + volume.recognition.summary;
    row.append(label, field, hint);
    book.rows.push({ volume, check, field, available });
    return row;
  }));
  summarize();
  if (!n) tell("该卷没有可读取的章节，请选择其他卷。", true);
  else if (chapters.some(ch => ch.locked || ch.cost > 0)) tell("标记受限的章节不会读取。收费章仅尝试读取已有权限的内容，不会购买。", true);
}

function setRange(start, end) {
  invalidate();
  $("web-list").querySelectorAll("input").forEach((input, i) => {
    input.checked = book.chapters[i].checked = !input.disabled && book.chapters[i].number >= start && book.chapters[i].number <= end;
  });
  summarize();
}

function openBook(data) {
  const volumes = data.volumes || [];
  for (const vol of volumes) {
    vol.path = [...vol.ancestors.map(p => p.title), vol.title].join(" › ");
    vol.label = vol.export_label;
  }
  book = { ...data, volumes, byId: new Map(volumes.map(vol => [vol.id, vol])), all: data.chapters || [] };
  $("web-name").value = data.title || "";
  $("web-author").value = data.author?.slice(0, 200) || "";
  $("web-evidence").hidden = !data.recognition;
  $("web-evidence").textContent = data.recognition
    ? ["原书名 · " + data.original_title, "建议书名 · " + data.title, data.recognition.summary, ...data.conflicts].join("\n")
    : "";
  $("web-catalog").hidden = false;
  $("web-volumes").hidden = !volumes.length;
  if (volumes.length) {
    const picker = $("volume-list");
    picker.replaceChildren(...volumes.map((vol, i) =>
      new Option(vol.path + (vol.chapter_count ? " · " + vol.chapter_count + " 章" : ""), String(i))));
    if (volumes.length > 1) {
      picker.add(new Option("全部卷（可多选）", "all"));
      if (data.ref.source !== "lightnovel") picker.value = "all";
    }
    book.volume = picker.value === "all" ? null : volumes[0];
  }
  if (data.ref?.source !== "lightnovel" || data.ref.chapter) showChapters(book.all);
}

async function readVolume() {
  const all = $("volume-list").value === "all";
  book.volume = all ? null : book.volumes[$("volume-list").selectedIndex];
  if (book.ref.source !== "lightnovel") {
    showChapters(all ? book.all : book.all.filter(ch => ch.volume_id === book.volume.id));
    return;
  }
  showChapters([]);
  const volumes = all ? book.volumes : [book.volume];
  const chapters = [];
  for (const [i, volume] of volumes.entries()) {
    step(i + 1, volumes.length, "读取卷目录 · " + volume.title);
    const entries = await lightList(request, book.ref, volume.id);
    chapters.push(...entries);
    if (chapters.length > 10000) throw new Error("合并目录超过 10,000 章，请分卷读取。");
  }
  showChapters(chapters);
}

async function remoteChapter(ref, title) {
  const data = await request({ url: ref.url });
  if (ref.source !== "lightnovel") {
    return parse({ markup: data, source: ref.source, fallback: title || "" });
  }
  if (locked(data)) throw new Error("本章需要登录或额外阅读权限，未导入。");
  const body = data.body_snapshot;
  const heading = String(title || data.title || data.chapter_title || "正文").slice(0, 200);
  if (body?.body_html?.trim()) return parse({ markup: body.body_html, source: "lightnovel", fallback: heading });
  if (body?.body_text?.trim()) return { title: heading, blocks: body.body_text.split(/\r?\n/).filter(line => line.trim()) };
  throw new Error("轻之国度未返回正文。");
}

async function readCatalog() {
  reset();
  const ref = address($("source-url").value);
  tell("正在读取" + labels[ref.source] + "…");
  if (ref.chapter) {
    const chapter = await remoteChapter(ref);
    openBook({ ...chapter, ref, chapters: [{ ...chapter, url: ref.url }] });
  } else if (ref.source === "lightnovel") {
    const details = await request({ url: ref.url });
    if (details.work_type?.code === "epub") throw new Error("该作品是 EPUB 资源帖，请在原站下载文件后使用「书籍修复」。");
    const volumes = await lightList(request, ref);
    if (!volumes.length) throw new Error("轻之国度没有返回卷目录。");
    const info = await parse({ mode: "light_catalog", title: details.title || "", volumes });
    info.volumes.forEach((vol, i) => { vol.cover = volumes[i].cover; });
    openBook({ ...info, ref, author: details.author_name, cover: details.cover_url });
    await readVolume();
  } else {
    const markup = await request({ url: ref.url });
    const data = await parse({ markup, mode: "catalog", source: ref.source, base: ref.url });
    data.chapters = data.chapters.filter(item => {
      try {
        const link = address(item.url);
        return link.source === ref.source && link.chapter && (!link.book || link.book === ref.book);
      } catch { return false; }
    });
    if (!data.chapters.length) throw new Error("没有识别到本书的有效章节链接。");
    const ids = new Set(data.chapters.map(ch => ch.volume_id));
    data.volumes = data.volumes.filter(vol => ids.has(vol.id));
    openBook({ ...data, ref });
  }
}

function step(i, n, text) {
  progress.max = n;
  progress.value = i;
  tell("第 " + i + " / " + n + " 项 · " + text);
}

async function readFiles() {
  reset();
  const files = Array.from($("web-files-input").files);
  const pages = files.filter(file => /\.x?html?$/i.test(file.name)).sort((a, b) =>
    a.name.localeCompare(b.name, "zh-CN", { numeric: true }));
  if (!pages.length || pages.length > 1000) throw new Error("请选择 1 至 1,000 个 HTML 章节文件。");
  if (pages.reduce((n, page) => n + page.size, 0) > 64 * MiB) throw new Error("网页文件合计超过 64 MiB，请分批提取。");
  const images = new Map();
  for (const file of files.filter(item => /\.(png|jpe?g)$/i.test(item.name))) {
    if (images.has(file.name)) throw new Error("图片文件名重复，请分开导入。");
    images.set(file.name, file);
  }
  const chapters = [];
  const issues = [];
  for (const [i, file] of pages.entries()) {
    controller.signal.throwIfAborted();
    step(i + 1, pages.length, file.name);
    try {
      if (file.size > 8 * MiB) throw new Error("文件超过 8 MiB。");
      const chapter = await parse({ markup: await decodePage(file) });
      if (chapter.title === "正文") chapter.title = file.name.replace(/\.[^.]+$/, "").slice(0, 200);
      chapters.push(chapter);
    } catch (error) { issues.push(file.name + " · " + error.message); }
  }
  controller.signal.throwIfAborted();
  if (!chapters.length) throw new Error(issues[0] || "没有可用的章节。");
  openBook({ title: chapters.length === 1 ? chapters[0].title : "", author: chapters[0].author, images, chapters, issues });
  warnings(issues);
  if (issues.length) tell(issues.length + " 个网页提取失败，请核对清单。", true);
}

async function readPaste() {
  reset();
  const text = $("web-raw").value.trim();
  if (!text) throw new Error("请粘贴正文或网页源码。");
  if (new Blob([text]).size > 8 * MiB) throw new Error("粘贴内容超过 8 MiB。");
  tell("正在提取正文…");
  if (/<(?:html|body|article|section|main|p|div|h[1-6]|br|img|script|style|iframe|form)\b/i.test(text)) {
    const chapter = await parse({ markup: text });
    openBook({ title: chapter.title === "正文" ? "" : chapter.title, author: chapter.author, chapters: [chapter] });
    return;
  }
  const chapters = [];
  for (const line of text.split(/\r?\n/).map(x => x.trim()).filter(Boolean)) {
    if (line.startsWith("# ")) {
      if (chapters.length >= 1000) throw new Error("最多 1,000 章，请分卷转制。");
      chapters.push({ title: line.slice(2).trim().slice(0, 200), blocks: [] });
    } else {
      if (!chapters.length) chapters.push({ title: "正文", blocks: [] });
      chapters.at(-1).blocks.push(line);
    }
  }
  openBook({ title: "", chapters });
}

function safeText(text) {
  return String(text).replace(/[\x00-\x1f\x7f\ufffe\uffff]+/g, " ").trim();
}

function pictureKey(ref, base) {
  if (/^data:image\/(?:jpeg|jpg|png|webp|gif);base64,/i.test(ref)) return ref;
  if (!base) return decodeURIComponent(ref.split(/[?#]/)[0].split(/[\\/]/).pop());
  return imageAddress(ref, base);
}

async function picture(key, filename) {
  let data;
  if (key.startsWith("data:")) {
    const bytes = atob(key.slice(key.indexOf(",") + 1));
    data = new Blob([Uint8Array.from(bytes, char => char.charCodeAt(0))]);
  } else if (book.ref) {
    const value = await request({ url: book.ref.url, image: key });
    data = typeof value === "string" ? new Blob([Uint8Array.from(atob(value), char => char.charCodeAt(0))]) : value;
  } else {
    data = book.images?.get(key);
  }
  if (!data || data.size > 8 * MiB) throw new Error("缺少图片或单张超过 8 MiB");
  const bytes = new Uint8Array(await data.slice(0, 12).arrayBuffer());
  const png = bytes[0] === 137 && bytes[1] === 80 && bytes[2] === 78 && bytes[3] === 71;
  const jpeg = bytes[0] === 255 && bytes[1] === 216 && bytes[2] === 255;
  if (!png && !jpeg && !/^(GIF8|RIFF....WEBP)/s.test(String.fromCharCode(...bytes))) throw new Error("不支持此图像格式");
  const bitmap = await createImageBitmap(data);
  try {
    if (bitmap.width * bitmap.height > 16000000) throw new Error("图片尺寸过大");
    if (!png && !jpeg) {
      const canvas = document.createElement("canvas");
      canvas.width = bitmap.width;
      canvas.height = bitmap.height;
      canvas.getContext("2d").drawImage(bitmap, 0, 0);
      data = await new Promise(resolve => canvas.toBlob(resolve, "image/png"));
      if (!data) throw new Error("图片转码失败");
    }
    return new File([data], filename + (jpeg ? ".jpg" : ".png"), { type: jpeg ? "image/jpeg" : "image/png" });
  } finally {
    bitmap.close();
  }
}

async function prepare() {
  invalidate();
  const chosen = selection();
  if (!chosen.length || chosen.length > 1000) throw new Error("请选择 1 至 1,000 章。");
  const include = $("web-images").checked;
  const problems = [...(book.issues || [])];
  const chapters = [];
  const volumeIds = [];
  const art = new Map();
  const fonts = new Map();
  let fontBytes = 0;
  let total = 0;
  let bytes = 0;
  let cover;
  const coverUrl = book.volume?.cover || (!$("web-split").checked && book.byId.get(chosen[0].volume_id)?.cover) || book.cover;
  if (coverUrl && include && book.ref) {
    try {
      cover = await picture(pictureKey(coverUrl, book.ref.url), "cover");
      total += cover.size;
    } catch { problems.push("未能获取封面，可在编辑草稿时补充。"); }
  }
  let missing = 0;
  let requests = 0;
  for (const [i, chapter] of chosen.entries()) {
    controller.signal.throwIfAborted();
    step(i + 1, chosen.length, chapter.title);
    let data;
    try {
      data = chapter.blocks ? chapter : await remoteChapter(address(chapter.url), chapter.title);
    } catch (error) {
      controller.signal.throwIfAborted();
      problems.push(chapter.title + " · " + error.message);
      if (/过于频繁|原站拒绝|跨域限制|请求超时|未响应/.test(error.message)) {
        if (i + 1 < chosen.length) problems.push("已暂停后续 " + (chosen.length - i - 1) + " 章的读取。");
        break;
      }
      continue;
    }
    const lines = [];
    for (const block of data.blocks) {
      controller.signal.throwIfAborted();
      if (typeof block === "string") {
        const line = safeText(block);
        // Avoid interpreting prose as a draft heading or a file placeholder.
        if (line) lines.push(/^(?:#{1,33}(?: |$)|\[\[.+\]\]$)/.test(line) ? "\u200b" + line : line);
        continue;
      }
      if (!include) continue;
      try {
        const key = pictureKey(block.image, chapter.url);
        if (!art.has(key)) {
          if (art.size >= 100 || ++requests > 150) throw new Error();
          const file = await picture(key, "web-" + (art.size + 1));
          if (total + file.size > 32 * MiB) throw new Error();
          total += file.size;
          art.set(key, file);
        }
        lines.push("[[" + art.get(key).name + "]]");
      } catch {
        missing++;
        if (missing <= 30) problems.push(chapter.title + " · 插图 " + missing + " 未能读取，可在草稿中补图。");
      }
    }
    if (!lines.length) {
      problems.push(chapter.title + " · 没有可用的正文或图片，已跳过。");
      continue;
    }
    const text = "# " + safeText(chapter.title) + "\n" + lines.join("\n");
    bytes += new Blob([text]).size + (chapters.length ? 2 : 0);
    if (bytes > 2 * MiB) throw new Error("正文超过 2 MiB，请缩小章节范围后再试。");
    if (data.font) {
      if (!fonts.has(data.font.id)) {
        fontBytes += Math.floor(data.font.data.length * 3 / 4);
        if (fontBytes > 16 * MiB) throw new Error("章节字体合计超过 16 MiB，请分批转制。");
        fonts.set(data.font.id, { ...data.font, chapters: [] });
      }
      fonts.get(data.font.id).chapters.push(chapters.length);
    }
    chapters.push(text);
    volumeIds.push(chapter.volume_id);
  }
  controller.signal.throwIfAborted();
  warnings(problems);
  if (!chapters.length) throw new Error("未提取到可用章节，请检查下方提示。");
  output = { chapters, volumeIds, issues: problems, text: chapters.join("\n\n"), cover, images: [...art.values()], fonts: [...fonts.values()] };
  $("web-preview").hidden = $("web-edit").hidden = $("web-create").hidden = false;
  $("web-create").textContent = problems.length ? "生成已有章节 EPUB" : "生成 EPUB";
  const summary = "已提取 " + chapters.length + " / " + chosen.length + " 章 · " + art.size + " 张插图";
  const note = fonts.size ? "。直接生成 EPUB 可保留章节字体，预览和草稿仅显示普通文字。" : "。可预览或继续编辑。";
  tell(summary + (missing ? " · 缺少 " + missing + " 张插图" : "") + note + (problems.length ? "请核对下方提示。" : ""), !!problems.length);
}

async function drafts(title, author, split) {
  const { chapters, volumeIds, cover, images, fonts } = output;
  if (!book.volumes.length) return [{ title, author, text: output.text, cover, images, fonts }];
  const selected = new Set(volumeIds);
  const labels = Object.fromEntries(book.volumes.filter(vol => selected.has(vol.id) && vol.label !== vol.export_label)
    .map(vol => [vol.id, vol.label]));
  const { plans } = await parse({ mode: "plan", title, volumes: book.volumes, volume_ids: volumeIds, labels, split });
  return plans.map(plan => {
    const indices = new Map(plan.rows.map((row, index) => [row.index, index]));
    const text = plan.rows.map(row => [...row.headings, chapters[row.index]].join("\n")).join("\n\n");
    return {
      title: plan.title, volumeLabel: plan.volume_label, filename: plan.filename, author, text, cover,
      volumeSyntax: plan.rows.some(row => row.headings.length),
      volumeId: volumeIds[plan.rows[0].index],
      images: images.filter(image => text.includes("[[" + image.name + "]]")),
      fonts: fonts.map(font => ({
        ...font, chapters: font.chapters.filter(i => indices.has(i)).map(i => indices.get(i)),
      })).filter(font => font.chapters.length),
    };
  });
}

async function splitBooks(parts) {
  clearResults();
  const failures = [];
  let bytes = 0;
  try {
    for (const [i, part] of parts.entries()) {
      controller.signal.throwIfAborted();
      step(i + 1, parts.length, "生成 " + part.title);
      const { fonts, volumeId, filename: name, ...draft } = part;
      const cover = book.byId.get(volumeId)?.cover;
      if (cover && $("web-images").checked) {
        try {
          draft.cover = await picture(pictureKey(cover, book.ref.url), "cover");
        } catch {
          controller.signal.throwIfAborted();
          failures.push(part.title + " · 未能获取单卷封面，沿用书籍封面。");
        }
      }
      const data = await runWorker({ draft, fonts, batch: true });
      if (!data.output) {
        failures.push(part.title + " · " + data.result.errors.join("，"));
        continue;
      }
      const { result, crc, metadata } = data;
      const blob = new Blob([data.output], { type: "application/epub+zip" });
      bytes += blob.size;
      if (bytes > 512 * MiB) throw new Error("成书合计超过 512 MiB，请分批导出。");
      const notes = [...result.errors, ...result.warnings].join("\n");
      if (notes) failures.push(part.title + " · " + notes);
      const url = URL.createObjectURL(blob);
      generated.push({ name, blob, crc, metadata, url, state: result.status, notes });
      const row = document.createElement("li");
      const actions = document.createElement("div");
      const link = document.createElement("a");
      link.href = url;
      link.download = link.textContent = name;
      const button = document.createElement("button");
      button.textContent = "预览";
      const title = part.title;
      button.onclick = () => preview(title, blob);
      actions.append(link, button);
      row.append(actions);
      $("web-books").append(row);
    }
    tell("已生成 " + generated.length + " / " + parts.length + " 本 EPUB。", !!failures.length);
  } finally {
    if (failures.length) warnings([...output.issues, ...failures]);
    if (generated.length) {
      $("web-results").hidden = $("web-keep").disabled = false;
      $("web-keep").textContent = "存入书架（" + generated.length + "）";
      const zip = $("web-zip");
      zip.href = URL.createObjectURL(zipBooks(generated));
      zip.download = "Kindle-EPUB-" + generated.length + "本.zip";
      zip.hidden = false;
    }
  }
}

export function initWebImport(app) {
  async function perform(job) {
    if (controller) return;
    controller = new AbortController();
    app.busy(true);
    $("web-input").disabled = $("web-catalog").disabled = true;
    $("source-tabs").inert = $("web-results").inert = true;
    for (const id of ["web-create", "web-preview", "web-edit"]) $(id).disabled = true;
    $("web-stop").hidden = progress.hidden = false;
    progress.removeAttribute("value");
    try {
      return await job();
    } catch (error) {
      tell(controller.signal.aborted ? "已停止读取。" : error.message, true);
      if (/跨域|登录|权限/.test(error.message)) $("helper-guide").open = true;
    } finally {
      worker?.terminate();
      worker = null;
      controller = null;
      $("web-input").disabled = $("web-catalog").disabled = false;
      $("source-tabs").inert = $("web-results").inert = false;
      for (const id of ["web-create", "web-preview", "web-edit"]) $(id).disabled = false;
      if (book?.rows) summarize();
      $("web-stop").hidden = progress.hidden = true;
      app.busy(false);
    }
  }
  async function take(generate) {
    if (!output) return;
    const title = $("web-name").value.trim();
    if (!title || [...title].length > 200) {
      $("web-name").focus();
      tell(title ? "书名超过 200 个字符，请缩短后重试。" : "请填写书名。", true);
      return;
    }
    if (!generate && output.fonts.length && !confirm("纯文本草稿不保留章节专用字体，部分文字可能显示异常。确定继续编辑吗？")) return;
    const draft = await perform(async () => {
      const parts = await drafts(title, $("web-author").value.trim(), generate && $("web-split").checked);
      if (parts.length > 1) return splitBooks(parts);
      return parts[0];
    });
    if (draft) app.accept(draft, generate);
  }
  $("web-stop").onclick = () => controller?.abort();
  for (const tab of $("source-tabs").children) {
    tab.onclick = () => {
      if (source === tab.dataset.source || controller) return;
      reset();
      source = tab.dataset.source;
      for (const other of $("source-tabs").children) {
        other.setAttribute("aria-pressed", String(tab === other));
        $("web-" + other.dataset.source).hidden = tab !== other;
      }
    };
  }
  $("source-url").oninput = () => { reset(); observeSource(); };
  $("source-url").onkeydown = event => { if (event.key === "Enter") $("read-catalog").click(); };
  $("web-raw").oninput = $("web-files-input").onchange = reset;
  $("read-catalog").onclick = () => perform(readCatalog);
  $("scan-pages").onclick = () => perform(readFiles);
  $("scan-paste").onclick = () => perform(readPaste);
  $("volume-list").onchange = () => perform(readVolume);
  $("web-reset").onclick = reset;
  $("web-images").onchange = invalidate;
  $("web-split").onchange = () => showChapters(book.chapters);
  $("web-name").oninput = $("web-author").oninput = clearResults;
  select.onchange = () => setRange(1, select.checked ? book.chapters.length : 0);
  $("set-range").onclick = () => {
    const start = $("web-from").valueAsNumber;
    const end = $("web-to").valueAsNumber;
    if (!Number.isInteger(start) || !Number.isInteger(end) || start < 1 || start > end || end > Number($("web-to").max)) {
      return tell("请填写目录内有效的起止章号。", true);
    }
    setRange(start, end);
  };
  $("web-prepare").onclick = () => perform(prepare);
  $("web-preview").onclick = () => { if (output) preview($("web-name").value, output); };
  $("web-edit").onclick = () => take(false);
  $("web-create").onclick = () => take(true);
  $("web-keep").onclick = async () => {
    if (controller || !generated.length) return;
    $("web-keep").disabled = true;
    $("web-input").disabled = $("web-catalog").disabled = true;
    $("source-tabs").inert = true;
    app.busy(true);
    try {
      await saveBooks(generated, "网页转制");
      $("web-keep").textContent = "已存入书架";
      tell("已保存 " + generated.length + " 本到本地书架。");
    } catch (error) {
      $("web-keep").disabled = false;
      tell(storageMessage(error), true);
    } finally {
      $("source-tabs").inert = false;
      $("web-input").disabled = $("web-catalog").disabled = false;
      app.busy(false);
    }
  };
  $("get-helper").onclick = async () => {
    try {
      await downloadHelper();
      tell("助手已打包，请按上方说明加载扩展。");
    } catch { tell("助手文件不可用，请联网更新应用后再试。", true); }
  };
  window.addEventListener("message", event => {
    if (event.source !== window || event.origin !== location.origin || event.data?.kind !== "epub-reader-ready") return;
    bridge = true;
    $("prefer-tabs").hidden = false;
    $("source-session").textContent = "助手已连接 · 可使用原站登录状态";
    $("source-session").classList.add("connected");
  });
  window.addEventListener("pagehide", () => { controller?.abort(); clearResults(); });
}
