// Shared with the optional desktop reader. Every request is reconstructed from
// a known source operation and numeric IDs. The caller never supplies headers.
export const sites = {
  esjzone: ["www.esjzone.cc", "esjzone.cc", "www.esjzone.one", "esjzone.one"],
  masiro: ["masiro.me", "www.masiro.me", "masi.ro", "www.masi.ro"],
  lightnovel: ["www.lightnovel.fun", "lightnovel.fun"],
};
export const labels = { esjzone: "ESJZone", masiro: "真白萌", lightnovel: "轻之国度" };
export const imageHosts = { esjzone: "i.meee.com.tw", lightnovel: "api.lightnovel.fun" };
const lightOrigin = "https://www.lightnovel.fun";
const numeric = id => typeof id === "string" && /^\d{1,20}$/.test(id);
const invalid = "请输入轻之国度、ESJZone 或真白萌的作品详情页或章节地址。";

export function address(text) {
  let url;
  try { url = new URL(text.trim()); } catch { throw new Error(invalid); }
  if (!["https:", "http:"].includes(url.protocol) || url.port || url.username || url.password) throw new Error(invalid);
  const host = url.hostname;
  const origin = "https://" + host;
  const path = url.pathname;
  let match;
  if (sites.esjzone.includes(host)) {
    match = path.match(/^\/(detail|forum)\/(\d{1,20})(?:\/(\d{1,20}))?\.html$/);
    if (match && (match[1] === "forum") === !!match[3]) {
      return { source: "esjzone", book: match[2], chapter: match[3], url: origin + path };
    }
  }
  if (sites.masiro.includes(host)) {
    const book = url.searchParams.get("novel_id");
    const chapter = url.searchParams.get("cid");
    if (path === "/admin/novelView" && numeric(book)) return { source: "masiro", book, url: origin + path + "?novel_id=" + book };
    if (path === "/admin/novelReading" && numeric(chapter)) return { source: "masiro", chapter, url: origin + path + "?cid=" + chapter };
  }
  if (sites.lightnovel.includes(host)) {
    match = path.match(/^\/(?:cn\/)?(book|reader)\/(\d{1,20})(?:\/(\d{1,20}))?\/?$/);
    if (match && (match[1] === "reader") === !!match[3]) {
      return { source: "lightnovel", book: match[2], chapter: match[3],
        url: lightOrigin + "/cn/" + (match[3] ? "reader/" + match[2] + "/" + match[3] : "book/" + match[2]) };
    }
  }
  throw new Error(invalid);
}

function requestFor(spec) {
  const ref = address(spec.url);
  if (ref.source !== "lightnovel") return { url: ref.url };
  const payload = { book_id: ref.book };
  let operation;
  if (ref.chapter) {
    operation = "get-chapter-detail";
    Object.assign(payload, { chapter_id: ref.chapter, with_render_preview: 0, with_reader_metadata: 0 });
  } else if (spec.catalog) {
    operation = spec.volume ? "get-volume-chapters" : "get-book-volumes";
    if (spec.volume) {
      if (!numeric(spec.volume)) throw new Error("卷号无效。");
      payload.volume_id = spec.volume;
    }
    if (!Number.isInteger(spec.page) || spec.page < 1 || spec.page > 200) throw new Error("目录分页无效。");
    Object.assign(payload, { page: spec.page, pageSize: 50, page_size: 50 });
  } else {
    operation = "get-book-detail";
    payload.with_volumes = 0;
  }
  return { url: lightOrigin + "/api/pc-proxy/api/new-content-read/" + operation, payload };
}

export async function limited(response, limit) {
  if (!response.ok) {
    if ([401, 403].includes(response.status)) throw new Error("原站拒绝访问，请核对登录状态和阅读权限。");
    if (response.status === 429) throw new Error("原站访问过于频繁，请稍后重试。");
    throw new Error("原站返回 HTTP " + response.status + "。");
  }
  if (!response.body || Number(response.headers.get("Content-Length")) > limit) throw new Error("资源为空或超过大小限制。");
  const reader = response.body.getReader();
  const chunks = [];
  let size = 0;
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    size += value.length;
    if (size > limit) {
      await reader.cancel();
      throw new Error("资源超过大小限制。");
    }
    chunks.push(value);
  }
  return new Blob(chunks);
}

export async function decodePage(blob) {
  const bytes = await blob.arrayBuffer();
  const initial = new TextDecoder().decode(bytes.slice(0, 3072));
  const declared = initial.match(/<meta[^>]*charset\s*=\s*["']?\s*(big5|gb18030|gbk|gb2312|utf-8)/i)?.[1];
  for (const encoding of [declared, "utf-8", "gb18030", "big5"]) {
    if (!encoding) continue;
    try { return new TextDecoder(encoding, { fatal: true }).decode(bytes); } catch { /* try the next charset */ }
  }
  throw new Error("页面编码无法识别，请保存为 UTF-8 后导入。");
}

export function imageAddress(ref, base) {
  const source = address(base);
  const url = new URL(ref, source.url);
  if (url.protocol !== "https:" || url.username || url.password || url.port ||
      (!sites[source.source].includes(url.hostname) && url.hostname !== imageHosts[source.source]) ||
      !/\.(?:jpe?g|png|webp|gif)$/i.test(url.pathname)) throw new Error("不支持的图片地址。");
  return url.href;
}

export async function fetchSource(spec, signal, session = false) {
  if (spec.image) {
    const url = imageAddress(spec.image, spec.url);
    const response = await fetch(url, {
      signal, credentials: "omit", redirect: "error", referrerPolicy: "no-referrer", cache: "no-store",
    });
    const blob = await limited(response, 8 * 1024 ** 2);
    const bytes = new Uint8Array(await blob.arrayBuffer());
    if (!/^(?:\x89PNG|\xff\xd8\xff|GIF8|RIFF....WEBP)/s.test(String.fromCharCode(...bytes.slice(0, 12)))) {
      throw new Error("图片响应无效。");
    }
    if (!session) return blob;
    // Chrome runtime messages are JSON. Encode each multiple-of-three chunk independently.
    const parts = [];
    for (let i = 0; i < bytes.length; i += 24576) {
      parts.push(btoa(String.fromCharCode(...bytes.subarray(i, i + 24576))));
    }
    return parts.join("");
  }
  const { url, payload } = requestFor(spec);
  let response;
  try {
    response = await fetch(url, {
      method: payload ? "POST" : "GET",
      ...(payload ? { headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) } : {}),
      cache: "no-store", credentials: session ? "include" : "omit", referrerPolicy: "no-referrer",
      redirect: "error", signal,
    });
  } catch (error) {
    if (signal.aborted) throw error;
    throw new Error(session ? "原站未响应或要求登录，请在原站打开后再试。"
      : "无法直接读取，可能是跨域限制、跳转或网络问题。可使用书源助手，或导入已保存的章节网页。");
  }
  const text = await decodePage(await limited(response, 8 * 1024 ** 2));
  if (!payload) return text;
  let result;
  try { result = JSON.parse(text); } catch { throw new Error("轻之国度没有返回可用的书籍数据。"); }
  if (result?.code !== 0 || !result.data) throw new Error("轻之国度未返回内容，请核对作品地址或阅读权限。");
  return result.data;
}

export function locked(item) {
  return [true, 1, "1"].includes(item.locked) || [false, 0, "0"].includes(item.unlocked);
}

export async function lightList(request, ref, volume) {
  const entries = [];
  for (let page = 1; page <= 200; page++) {
    const data = await request({ url: ref.url, volume, catalog: true, page });
    if (!Array.isArray(data.list)) throw new Error("轻之国度目录格式无效。");
    for (const item of data.list) {
      const id = String(volume ? item.chapter_id : item.volume_id);
      if (!numeric(id)) throw new Error("目录包含无效的卷号或章节号。");
      const raw = String(item.title || item.origin_title || "").trim();
      // A source ID is not a volume number. Keep the full label for the shared parser.
      const title = volume ? (raw || "章节 " + id).slice(0, 200) : raw || "未命名卷";
      entries.push(volume
        ? { id, volume_id: volume, title, url: lightOrigin + "/cn/reader/" + ref.book + "/" + id, locked: locked(item) }
        : { title, id, chapter_count: Number(item.chapter_count) || 0, cover: item.cover_url || item.cover || "" });
    }
    if (entries.length > 10000) throw new Error("目录过长，请改用单章链接。");
    if (page >= (data.pagination?.page_count ?? 1)) return entries;
    if (!data.list.length) break;
  }
  throw new Error("轻之国度目录分页不完整。");
}
