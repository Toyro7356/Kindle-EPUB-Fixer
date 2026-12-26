import { preview } from "./reader.js";
import { initBackup } from "./backup.js";

const $ = id => document.getElementById(id);
const dbName = "kindle-epub-fixer:" + new URL("./", document.baseURI).pathname;
const message = $("library-message");
const items = $("items");
const downloads = new Set();
let filter = "all";
let entries = [];
let generation = 0;
let callbacks;

export function sizeLabel(bytes) {
  if (bytes < 1024) return bytes + " B";
  return bytes < 1024 ** 2 ? (bytes / 1024).toFixed(1) + " KiB" : (bytes / 1024 ** 2).toFixed(2) + " MiB";
}

function open() {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(dbName, 1);
    request.onupgradeneeded = () => {
      request.result.createObjectStore("items", { keyPath: "id" });
      request.result.createObjectStore("payloads");
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

// Metadata and blobs commit together. Listing a shelf never reads the books' contents.
async function transaction(mode, action) {
  const db = await open();
  try {
    return await new Promise((resolve, reject) => {
      const tx = db.transaction(["items", "payloads"], mode);
      let result, conflict;
      tx.oncomplete = () => resolve(result?.result);
      tx.onabort = () => reject(conflict || tx.error || new Error("transaction aborted"));
      const abort = () => {
        conflict = new Error("该记录已在其他页面更改，请重新打开书架。");
        conflict.name = "LibraryConflict";
        tx.abort();
      };
      try {
        result = action(tx.objectStore("items"), tx.objectStore("payloads"), abort);
      } catch (error) {
        tx.abort();
        reject(error);
      }
    });
  } finally {
    db.close();
  }
}

export function storageMessage(error) {
  if (error.name === "LibraryConflict") return error.message;
  if (error.name === "QuotaExceededError") return "本机存储空间不足，请先下载结果，释放空间后再试。";
  return "无法访问本地书架，请检查站点存储权限和可用空间。仍可直接下载 EPUB。";
}

function put(rows, previous) {
  return transaction("readwrite", (index, payloads, abort) => {
    const write = () => {
      for (const { meta, payload } of rows) {
        index.put(meta);
        payloads.put(payload, meta.id);
      }
    };
    if (!previous) return write();
    const request = index.get(previous.id);
    request.onsuccess = () => {
      if (request.result?.revision !== previous.revision) return abort();
      write();
    };
  });
}

function entry(kind, title, author, bytes) {
  return { id: crypto.randomUUID(), kind, title, author, bytes, updated: Date.now(), revision: crypto.randomUUID() };
}

export async function saveBooks(books, mode) {
  const rows = books.map(book => {
    const { title, author, thumbnail } = book.metadata || {};
    const meta = entry("book", title || book.name.replace(/\.epub$/i, ""), author, book.blob.size);
    Object.assign(meta, { name: book.name, state: book.state, notes: book.notes, thumbnail, mode });
    return { meta, payload: book.blob };
  });
  await put(rows);
  books.forEach((book, i) => { book.savedId = rows[i].meta.id; });
}

export async function saveDraft(data, previous) {
  // Copy selected attachments so restoring a draft doesn't depend on the original paths.
  async function copy(file) {
    return new File([await file.arrayBuffer()], file.name, { type: file.type, lastModified: file.lastModified });
  }
  const cover = data.cover && await copy(data.cover);
  const images = [];
  for (const image of data.images) images.push(await copy(image));
  const bytes = new Blob([data.text]).size + (cover?.size || 0) + images.reduce((n, file) => n + file.size, 0);
  const meta = entry("draft", data.title.trim() || "未命名草稿", data.author.trim(), bytes);
  if (previous) meta.id = previous.id;
  meta.attachments = images.length + Number(!!cover);
  await put([{ meta, payload: { ...data, cover, images } }], previous);
  return meta;
}

function sendDownload(meta, blob) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = meta.name;
  downloads.add(link.href);
  link.click();
  setTimeout(() => {
    if (downloads.delete(link.href)) URL.revokeObjectURL(link.href);
  }, 30000);
}

function snapshot(selected) {
  return transaction("readonly", (index, payloads, abort) => {
    const rows = selected.map(meta => ({ meta }));
    for (const row of rows) {
      const current = index.get(row.meta.id);
      current.onsuccess = () => {
        if (current.result?.revision !== row.meta.revision) abort();
      };
      const request = payloads.get(row.meta.id);
      request.onsuccess = () => {
        if (!request.result) return abort();
        row.payload = request.result;
      };
    }
    return { result: rows };
  });
}

// Compare the entire shelf again inside the write transaction. A revision
// identifies a specific saved version, even if restored under another ID.
async function restore(rows, confirmed) {
  return transaction(confirmed ? "readwrite" : "readonly", (index, payloads, abort) => {
    const request = index.getAll();
    const plan = [];
    request.onsuccess = () => {
      const ids = new Set(request.result.map(meta => meta.id));
      const revisions = new Set(request.result.map(meta => meta.revision));
      for (const { meta } of rows) {
        plan.push(revisions.has(meta.revision) ? "跳过" : ids.has(meta.id) ? "另存副本" : "新增");
      }
      if (!confirmed) return;
      if (plan.some((action, i) => action !== confirmed[i])) return abort();
      rows.forEach(({ meta, payload }, i) => {
        if (plan[i] === "跳过") return;
        const id = plan[i] === "另存副本" ? crypto.randomUUID() : meta.id;
        index.add({ ...meta, id });
        payloads.add(payload, id);
      });
    };
    return { result: plan };
  });
}

window.addEventListener("pagehide", () => {
  for (const url of downloads) URL.revokeObjectURL(url);
  downloads.clear();
});

async function operate(meta, action, control) {
  if (action === "delete" && !confirm("从此浏览器删除「" + meta.title + "」？已下载的文件不受影响。")) return;
  control.disabled = true;
  const token = generation;
  try {
    if (action === "delete") {
      await transaction("readwrite", (index, payloads, abort) => {
        const request = index.get(meta.id);
        request.onsuccess = () => {
          if (request.result?.revision !== meta.revision) return abort();
          index.delete(meta.id);
          payloads.delete(meta.id);
        };
      });
      callbacks.deleted(meta.id);
      if (token === generation) await refreshLibrary();
      return;
    }
    const payload = await transaction("readonly", (_, payloads) => payloads.get(meta.id));
    if (token !== generation || $("library").hidden) return;
    if (!payload) return refreshLibrary();
    if (action === "preview") preview(meta.title, payload);
    else if (meta.kind === "draft") callbacks.resume(meta, payload);
    else sendDownload(meta, payload);
  } catch (error) {
    if (error.name === "LibraryConflict") await refreshLibrary();
    message.textContent = storageMessage(error);
  } finally {
    control.disabled = false;
  }
}

function draw() {
  const query = $("find").value.trim().toLowerCase();
  const list = entries.filter(meta => (filter === "all" || meta.kind === filter)
    && [meta.title, meta.author, meta.name].join(" ").toLowerCase().includes(query));
  $("no-items").hidden = entries.length > 0;
  message.textContent = entries.length && !list.length ? "未找到匹配的书籍或草稿。" : "";
  items.replaceChildren();
  for (const meta of list) {
    const row = $("item").content.firstElementChild.cloneNode(true);
    const draft = meta.kind === "draft";
    row.dataset.kind = meta.kind;
    row.querySelector(".item-name").textContent = meta.title;
    const origin = draft ? "草稿 · " + meta.attachments + " 张图片"
      : meta.mode + (meta.state === "partial" ? " · 待检查" : "");
    row.querySelector(".item-origin").textContent = [meta.author, origin].filter(Boolean).join(" · ");
    row.querySelector(".item-date").textContent = new Date(meta.updated).toLocaleString("zh-CN", {
      year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit",
    }) + " · " + sizeLabel(meta.bytes);
    if (meta.thumbnail) {
      const cover = new Image();
      cover.src = meta.thumbnail;
      cover.alt = "";
      row.querySelector(".book-cover").replaceChildren(cover);
    } else if (draft) {
      row.querySelector("use").setAttribute("href", "#pen");
    }
    if (meta.name) {
      row.querySelector("details").hidden = false;
      row.querySelector("details div").textContent = [meta.name, meta.notes].join("\n");
    }
    if (draft) row.querySelector(".open-item").textContent = "继续编辑";
    for (const [selector, action] of [["read", "preview"], ["open", "open"], ["delete", "delete"]]) {
      const button = row.querySelector("." + selector + "-item");
      button.setAttribute("aria-label", (button.textContent || "删除") + " " + meta.title);
      button.onclick = () => operate(meta, action, button);
    }
    items.append(row);
  }
}

export async function refreshLibrary() {
  const token = ++generation;
  $("backup").disabled = true;
  $("find").disabled = true;
  for (const button of $("filters").children) button.disabled = true;
  message.textContent = "正在读取本地书架…";
  try {
    const rows = await transaction("readonly", index => index.getAll());
    if (token !== generation) return;
    entries = rows.sort((a, b) => b.updated - a.updated);
    $("backup").disabled = false;
    $("find").disabled = false;
    for (const button of $("filters").children) button.disabled = false;
    $("usage").textContent = entries.length + " 项 · " + sizeLabel(entries.reduce((n, row) => n + row.bytes, 0));
    draw();
  } catch (error) {
    if (token !== generation) return;
    entries = [];
    $("usage").textContent = "";
    items.replaceChildren();
    $("no-items").hidden = true;
    message.textContent = storageMessage(error);
  }
}

export function initLibrary(handlers) {
  callbacks = handlers;
  initBackup({
    entries: () => entries, snapshot, restore, sendDownload, storageMessage, sizeLabel,
    async refreshed() {
      $("find").value = "";
      $("filters").firstElementChild.click();
      await refreshLibrary();
    },
  });
  $("find").oninput = draw;
  for (const button of $("filters").children) {
    button.onclick = () => {
      filter = button.dataset.kind;
      for (const other of $("filters").children) other.setAttribute("aria-pressed", String(button === other));
      draw();
    };
  }
}
