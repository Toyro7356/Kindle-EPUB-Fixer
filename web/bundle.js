// EPUB files are already compressed. Compose ZIP32 headers around the existing
// blobs so packaging never needs a second contiguous buffer of all the books.
const encoder = new TextEncoder();

export function outputNames(files, containerOnly) {
  const used = new Set();
  return files.map(file => {
    let stem = file.name.replace(/\.epub$/i, "").normalize("NFC")
      .replace(/[\x00-\x1f<>:"/\\|?*]/g, "_").trim().replace(/[. ]+$/, "") || "book";
    while (encoder.encode(stem).length > 210) stem = Array.from(stem).slice(0, -1).join("");
    const suffix = containerOnly === null ? "" : containerOnly ? "-容器已修复" : "-已修复";
    let name = stem + suffix + ".epub";
    let i = 2;
    while (used.has(name.toLowerCase())) name = stem + suffix + " (" + i++ + ").epub";
    used.add(name.toLowerCase());
    return name;
  });
}

function header(length, signature) {
  const view = new DataView(new ArrayBuffer(length));
  view.setUint32(0, signature, true);
  return view;
}

export function zipLayout(books) {
  const files = [];
  const directory = [];
  let offset = 0;
  let directorySize = 0;
  for (const { name, blob, crc } of books) {
    const filename = encoder.encode(name);
    const local = header(30, 0x04034b50);
    local.setUint16(4, 20, true);       // ZIP 2.0
    local.setUint16(6, 0x800, true);    // UTF-8, stored without compression
    local.setUint16(12, 0x21, true);    // DOS date 1980-01-01
    local.setUint32(14, crc, true);
    local.setUint32(18, blob.size, true);
    local.setUint32(22, blob.size, true);
    local.setUint16(26, filename.length, true);
    files.push({ local, filename, blob });

    const central = header(46, 0x02014b50);
    central.setUint16(4, 20, true);
    new Uint8Array(central.buffer, 6, 26).set(new Uint8Array(local.buffer, 4));
    central.setUint32(42, offset, true);
    directory.push(central, filename);
    offset += local.byteLength + filename.length + blob.size;
    directorySize += central.byteLength + filename.length;
  }

  if (books.length >= 0xffff || offset + directorySize + 22 >= 0xffffffff) {
    throw new RangeError("文件超出普通 ZIP 容量，请逐本下载或分批处理。");
  }
  const end = header(22, 0x06054b50);
  end.setUint16(8, books.length, true);
  end.setUint16(10, books.length, true);
  end.setUint32(12, directorySize, true);
  end.setUint32(16, offset, true);
  return { files, directory: new Blob([...directory, end]) };
}

export function zipBooks(books) {
  const { files, directory } = zipLayout(books);
  const parts = files.flatMap(({ local, filename, blob }) => [local, filename, blob]);
  return new Blob([...parts, directory], { type: "application/zip" });
}

const chunkSize = 1024 ** 2;
const table = Uint32Array.from({ length: 256 }, (_, value) => {
  for (let i = 0; i < 8; i++) value = (value >>> 1) ^ (value & 1 ? 0xedb88320 : 0);
  return value;
});

export async function checksum(blob, copy) {
  let value = 0xffffffff;
  for (let i = 0; i < blob.size; i += chunkSize) {
    const bytes = new Uint8Array(await blob.slice(i, i + chunkSize).arrayBuffer());
    for (let j = 0; j < bytes.length; j++) value = (value >>> 8) ^ table[(value ^ bytes[j]) & 255];
    // Detach restored files from the source ZIP before committing to IndexedDB.
    if (copy) copy.push(bytes);
  }
  return (value ^ 0xffffffff) >>> 0;
}
