// Packaged as an optional Manifest V3 extension by web-import.js.
import { address, fetchSource } from "./web-source.js";
import { appPage } from "./app-page.js";

function matches(page) {
  if (!page) return false;
  const url = new URL(page);
  return !url.search && url.origin + url.pathname.replace(/index\.html$/, "") === appPage;
}

// This isolated script runs only after the user clicks the extension on the PWA.
function attach(expected) {
  if (location.origin + location.pathname.replace(/index\.html$/, "") !== expected || location.search) return;
  if (!globalThis.kindleReaderAttached) {
    globalThis.kindleReaderAttached = true;
    window.addEventListener("message", async event => {
      const request = event.data;
      if (event.source !== window || event.origin !== location.origin || request?.kind !== "epub-read-source") return;
      let result;
      try {
        result = await chrome.runtime.sendMessage(request.spec);
      } catch {
        result = { error: "书源助手连接已断开，请刷新并重新连接。" };
      }
      window.postMessage({ kind: "epub-source-result", id: request.id, result }, location.origin);
    });
  }
  window.postMessage({ kind: "epub-reader-ready" }, location.origin);
}

chrome.action.onClicked.addListener(async tab => {
  if (!matches(tab.url)) return;
  await chrome.scripting.executeScript({ target: { tabId: tab.id }, func: attach, args: [appPage] });
});

// Runs in an isolated world on an already open, matching book or chapter.
// Copy just the fragments needed by the parsers into an inert document.
function readRendered(expectedURL, source, chapter) {
  if (location.href !== expectedURL) return null;
  const esj = source === "esjzone";
  const content = chapter
    ? (esj ? ".forum-content, .d_post_content.j_d_post_content" : ".nvl-content")
    : (esj ? '#chapterList a[href], a[href*="/forum/"]' : ".episode-ul a[href], #chapters-json");
  if (!document.querySelector(content)) return null;
  const doc = document.implementation.createHTMLDocument("");
  doc.title = document.title;
  const copy = node => {
    const clone = doc.importNode(node, true);
    doc.body.append(clone);
    return clone;
  };
  if (chapter) {
    const heading = document.querySelector("h1, .chapter-title, .nvl-title");
    if (heading) copy(heading);
    copy(document.querySelector(content));
    if (esj) {
      for (const item of document.querySelectorAll('link[href^="data:text/css"], style')) {
        if (item.tagName === "LINK" || item.textContent.includes("@font-face")) copy(item);
      }
    }
  } else {
    const selector = esj
      ? 'h1, h2, ul.book-detail, div.col-md-3, ' + (document.querySelector("#chapterList") ? "#chapterList" : content)
      : ".n-h, .n-detail, .episode-ul, #chapters-json, #f-chapters-json";
    for (const item of document.querySelectorAll(selector)) {
      if (item.parentElement?.closest(selector)) continue;
      // Keep the same title and folder context as the original page without copying the whole site.
      if (!esj && item.matches(".episode-ul") &&
          item.previousElementSibling?.matches(".episode-title, .episode-h, .volume-title, .chapter-title, .folder-title")) {
        copy(item.previousElementSibling);
      }
      const clone = copy(item);
      if (esj && item.matches("h1, h2") && item.closest(".book-detail")) clone.classList.add("book-detail");
    }
  }
  const remove = 'script:not(#chapters-json):not(#f-chapters-json), form, input, textarea, select, button, iframe, object, embed, meta, template, noscript';
  for (const node of doc.querySelectorAll(remove)) node.remove();
  const attrs = new Set(["id", "class", "data-title", "data-volume-title", "hidden", "aria-hidden", "src", "data-src",
    "data-original", "data-lazy-src", "srcset", "data-srcset"]);
  for (const node of doc.body.querySelectorAll("*")) {
    for (const attr of node.getAttributeNames()) {
      if (attrs.has(attr) || (attr === "href" && (node.tagName === "LINK" || !chapter))) continue;
      if (attr === "style" && (node.style.display === "none" || node.style.visibility === "hidden")) node.hidden = true;
      node.removeAttribute(attr);
    }
  }
  const markup = doc.documentElement.outerHTML;
  return new Blob([markup]).size <= 8 * 1024 ** 2 ? markup : null;
}

async function readSource(spec, signal) {
  const ref = address(spec.url);
  if (spec.preferTabs === true && !spec.image && ref.source !== "lightnovel") {
    const url = new URL(ref.url);
    const tabs = await chrome.tabs.query({ url: url.origin + url.pathname + "*" });
    for (const tab of tabs) {
      signal.throwIfAborted();
      if (!tab.url || tab.discarded || tab.status !== "complete") continue;
      try {
        if (address(tab.url).url !== ref.url) continue;
        const [frame] = await chrome.scripting.executeScript({
          target: { tabId: tab.id }, func: readRendered, args: [tab.url, ref.source, !!ref.chapter],
        });
        if (frame?.result) return frame.result;
      } catch { /* A tab may have navigated or closed in the meantime. */ }
    }
  }
  return fetchSource(spec, signal, true);
}

chrome.runtime.onMessage.addListener((spec, sender, respond) => {
  if (sender.id !== chrome.runtime.id || sender.frameId !== 0 || !matches(sender.url)) return false;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 20000);
  readSource(spec, controller.signal)
    .then(value => respond({ value }), error => respond({ error: controller.signal.aborted ? "书源请求超时。" : error.message }))
    .finally(() => clearTimeout(timer));
  return true;
});
