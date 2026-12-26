import { checksum, outputNames, zipBooks, zipLayout } from "./bundle.js";

// Only read this app's versioned, uncompressed ZIP layout. No general archive
// extraction, path handling, decompression, or Python runtime is needed.
const MiB = 1024 ** 2;
const maxData = 512 * MiB;
const maxIndex = 16 * MiB;
const format = "kindle-epub-fixer/shelf/1";
const encode = new TextEncoder();
const decode = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true });
const uuid = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/;
const tooLarge = "一次备份最多 512 MiB，最多 4,096 项。请分批导出。";
const invalid = "备份格式不符或文件损坏。请选择本应用导出的原始书架备份 ZIP。";

function requireValid(ok, message = invalid) {
  if (!ok) throw new Error(message);
}

function string(value, limit) {
  requireValid(typeof value === "string" && value.length <= limit);
  return value;
}

function record(raw) {
  const { id, revision, updated, kind } = raw;
  requireValid(uuid.test(string(id, 36)) && uuid.test(string(revision, 36)));
  requireValid(Number.isSafeInteger(updated) && updated >= 0 && updated <= 8640000000000000);
  requireValid(kind === "book" || kind === "draft");
  const meta = { id, revision, updated, kind };
  if (kind === "book") {
    const { name, mode, state, thumbnail } = raw;
    requireValid(/\.epub$/i.test(string(name, 1024)) && !/[\\/\x00-\x1f]/.test(name));
    requireValid(["本地制书", "网页转制", "完整修复", "仅修复容器"].includes(mode) && ["success", "partial"].includes(state));
    if (thumbnail) {
      requireValid(/^data:image\/jpeg;base64,[a-zA-Z0-9+/]+=*$/.test(string(thumbnail, 128 * 1024)));
      meta.thumbnail = thumbnail;
    }
    Object.assign(meta, { name, mode, state, title: string(raw.title, 1024),
      author: string(raw.author ?? "", 1024), notes: string(raw.notes ?? "", maxIndex) });
  }
  return meta;
}

function attachment(file) {
  const name = string(file.name, 1024);
  requireValid(name && !/[\x00-\x1f/\\]/.test(name));
  requireValid(Number.isSafeInteger(file.lastModified));
  return { name, lastModified: file.lastModified, type: file.type === "image/png" ? "image/png" : "image/jpeg" };
}

function assetName(folder, tag, file) {
  return folder + tag + (file.type === "image/png" ? ".png" : ".jpg");
}

async function checkPicture(blob, info) {
  const bytes = new Uint8Array(await blob.slice(0, 8).arrayBuffer());
  const signature = info.type === "image/png" ? [137, 80, 78, 71, 13, 10, 26, 10] : [255, 216, 255];
  requireValid(signature.every((byte, i) => bytes[i] === byte), "草稿图片格式有误，请检查 PNG 或 JPEG 附件。");
}

async function pack(rows, booksOnly) {
  requireValid(rows.length && rows.length <= 4096, tooLarge);
  const names = booksOnly ? outputNames(rows.map(row => row.meta), null) : null;
  const records = [];
  const parts = [];
  let total = 0;
  async function add(name, blob) {
    total += blob.size;
    requireValid(total <= maxData, tooLarge);
    parts.push({ name, blob, crc: await checksum(blob) });
  }
  for (const [i, { meta, payload }] of rows.entries()) {
    self.postMessage({ current: i + 1, total: rows.length });
    const item = record(meta);
    records.push(item);
    if (item.kind === "book") {
      await add(booksOnly ? names[i] : "books/" + (i + 1) + ".epub", payload);
      continue;
    }
    const dir = "drafts/" + (i + 1) + "/";
    const { title, author, text, cover, images } = payload;
    Object.assign(item, { title, author, cover: cover && attachment(cover), images: images.map(attachment) });
    if (payload.volumeSyntax) item.volumeSyntax = true;
    if (payload.volumeLabel) item.volumeLabel = payload.volumeLabel;
    await add(dir + "chapters.txt", new Blob([text]));
    async function addImage(tag, image, info) {
      await checkPicture(image, info);
      await add(assetName(dir, tag, info), image);
    }
    if (cover) await addImage("cover", cover, item.cover);
    for (const [j, image] of images.entries()) await addImage("image-" + (j + 1), image, item.images[j]);
  }
  if (!booksOnly) {
    const index = new Blob([JSON.stringify({ format, records })]);
    requireValid(index.size <= maxIndex, "备份目录过大，请分批导出。");
    parts.unshift({ name: "shelf.json", blob: index, crc: await checksum(index) });
  }
  return { archive: zipBooks(parts) };
}

async function unpack(file) {
  requireValid(file.size <= maxData + maxIndex + 12 * MiB, tooLarge);
  let offset = 0;
  const parts = [];
  const headers = [];
  async function take(name, limit, type) {
    const filename = encode.encode(name);
    const headerSize = 30 + filename.length;
    const header = new Uint8Array(await file.slice(offset, offset + headerSize).arrayBuffer());
    requireValid(header.length === headerSize);
    const view = new DataView(header.buffer);
    const size = view.getUint32(18, true);
    requireValid(view.getUint32(0, true) === 0x04034b50 && size <= limit && parts.length < 65534);
    requireValid(view.getUint16(8, true) === 0 && view.getUint32(22, true) === size &&
      view.getUint16(26, true) === filename.length && view.getUint16(28, true) === 0 &&
      filename.every((byte, i) => header[i + 30] === byte));
    offset += headerSize;
    requireValid(offset + size <= file.size);
    const chunks = [];
    const crc = await checksum(file.slice(offset, offset + size), chunks);
    requireValid(crc === view.getUint32(14, true), "备份校验未通过，文件可能已损坏。请重新导出。");
    const blob = new Blob(chunks, { type });
    parts.push({ name, blob, crc });
    headers.push(header);
    offset += size;
    return blob;
  }
  const index = await take("shelf.json", maxIndex, "application/json");
  const manifest = JSON.parse(decode.decode(await index.arrayBuffer()));
  requireValid(manifest.format === format && Array.isArray(manifest.records) && manifest.records.length);
  requireValid(manifest.records.length <= 4096, tooLarge);
  const ids = new Set();
  const revisions = new Set();
  const rows = [];
  let total = 0;
  for (const [i, raw] of manifest.records.entries()) {
    self.postMessage({ current: i + 1, total: manifest.records.length });
    const meta = record(raw);
    requireValid(!ids.has(meta.id) && !revisions.has(meta.revision));
    ids.add(meta.id);
    revisions.add(meta.revision);
    let payload;
    if (meta.kind === "book") {
      payload = await take("books/" + (i + 1) + ".epub", maxData - total, "application/epub+zip");
      requireValid(payload.size >= 4 && new DataView(await payload.slice(0, 4).arrayBuffer()).getUint32(0, true) === 0x04034b50);
      meta.bytes = payload.size;
    } else {
      const dir = "drafts/" + (i + 1) + "/";
      const volumeLabel = raw.volumeLabel ? string(raw.volumeLabel, 1024) : "";
      const title = string(raw.title, volumeLabel ? 1024 : 200);
      const author = string(raw.author, 200);
      const source = await take(dir + "chapters.txt", 2 * MiB, "text/plain");
      const text = decode.decode(await source.arrayBuffer());
      requireValid(Array.isArray(raw.images) && raw.images.length <= 100);
      let bytes = 0;
      async function readImage(tag, entry) {
        const info = attachment(entry);
        const blob = await take(assetName(dir, tag, info), 32 * MiB - bytes, info.type);
        await checkPicture(blob, info);
        bytes += blob.size;
        return new File([blob], info.name, { type: info.type, lastModified: info.lastModified });
      }
      const cover = raw.cover ? await readImage("cover", raw.cover) : undefined;
      const images = [];
      for (const [j, info] of raw.images.entries()) images.push(await readImage("image-" + (j + 1), info));
      requireValid(new Set(images.map(image => image.name)).size === images.length);
      payload = { title, author, text, cover, images, volumeSyntax: raw.volumeSyntax === true, volumeLabel };
      Object.assign(meta, { title: title.trim() || "未命名草稿", author: author.trim(),
        bytes: source.size + bytes, attachments: images.length + Number(!!cover) });
    }
    total += meta.bytes;
    requireValid(total <= maxData, tooLarge);
    rows.push({ meta, payload });
  }
  // The canonical layout verifies names, flags, sizes, offsets and the entire
  // central directory without trusting any paths or offsets supplied by the ZIP.
  const { files, directory } = zipLayout(parts);
  for (const [i, { local }] of files.entries()) {
    const bytes = new Uint8Array(local.buffer);
    requireValid(bytes.every((b, j) => b === headers[i][j]));
  }
  requireValid(offset + directory.size === file.size);
  const tail = new Uint8Array(await file.slice(offset).arrayBuffer());
  requireValid(new Uint8Array(await directory.arrayBuffer()).every((b, i) => b === tail[i]));
  return { rows };
}

self.onmessage = async ({ data }) => {
  try {
    self.postMessage(data.file ? await unpack(data.file) : await pack(data.rows, data.booksOnly));
  } catch (error) {
    const message = error.constructor === Error ? error.message
      : data.file ? invalid : "无法导出，请检查附件或分批重试。";
    self.postMessage({ error: message });
  }
};
