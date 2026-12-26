const $ = id => document.getElementById(id);
const reader = $("reader");
const list = $("page-list");
const body = $("page-body");
let source;
let worker;
let images = [];
let zoom = 1;

function releaseImages() {
  for (const url of images) URL.revokeObjectURL(url);
  images = [];
}

function close() {
  worker?.terminate();
  worker = null;
  source = null;
  releaseImages();
  list.replaceChildren();
  body.replaceChildren();
}

$("close-reader").onclick = () => reader.close();
reader.addEventListener("close", close);
window.addEventListener("pagehide", () => {
  if (reader.open) reader.close();
  close();
});

function fontSize(change) {
  zoom = Math.min(3, Math.max(0, zoom + change));
  body.dataset.zoom = zoom;
  $("smaller").disabled = zoom === 0;
  $("larger").disabled = zoom === 3;
}
$("smaller").onclick = () => fontSize(-1);
$("larger").onclick = () => fontSize(1);

function render({ index, titles, blocks }) {
  if (titles) list.replaceChildren(...titles.map((name, i) => new Option(name, String(i))));
  list.selectedIndex = index;
  list.disabled = false;
  $("previous").disabled = index <= 0;
  $("next").disabled = index >= list.length - 1;
  $("position").textContent = (index + 1) + " / " + list.length;
  body.replaceChildren();
  const heading = list.options[index]?.text;
  if (heading) {
    const h = document.createElement("h3");
    h.textContent = heading;
    body.append(h);
  }
  for (const [i, block] of blocks.entries()) {
    if (i === 0 && block.text === heading) continue;
    if (block.image || block.file) {
      const image = document.createElement("img");
      if (block.file) {
        const url = URL.createObjectURL(block.file);
        images.push(url);
        image.src = url;
      } else {
        image.src = block.image;
      }
      image.alt = block.file?.name || "书内插图";
      image.loading = "lazy";
      body.append(image);
    } else {
      const p = document.createElement("p");
      p.textContent = block.text;
      body.append(p);
    }
  }
  if (!blocks.length) body.append("此章节暂时没有可预览的内容。");
  body.scrollTop = 0;
}

function draftPages(draft) {
  const art = new Map(draft.images.map(image => [image.name, image]));
  const pages = [];
  if (draft.cover) pages.push({ title: "封面", blocks: [{ file: draft.cover }] });
  let page;
  let count = 0;
  for (let line of draft.text.split(/\r\n?|\n/)) {
    line = line.trim();
    if (!line) continue;
    if (draft.volumeSyntax && /^#{2,33}( |$)/.test(line)) {
      const title = line.replace(/^#+/, "").trim();
      page = undefined;
      if (title) pages.push({ title, blocks: [] });
      if (pages.length > 4000) throw new Error("卷标题数量过多。");
      continue;
    }
    if (line.startsWith("# ")) {
      page = { title: line.slice(2).trim(), blocks: [] };
      if (page.title.length > 200 || ++count > 1000) {
        throw new Error("章节最多 1,000 章，标题最多 200 个字符。");
      }
      pages.push(page);
      continue;
    }
    if (!page) throw new Error("请以 # 加空格和章节标题开始。");
    if (page.blocks.length >= 5000) {
      if (page.blocks.length === 5000) page.blocks.push({ text: "〔本章仅预览前 5,000 段〕" });
      continue;
    }
    const marker = line.match(/^\[\[(.+?)\]\]$/);
    if (!marker) page.blocks.push({ text: line });
    else if (art.has(marker[1])) page.blocks.push({ file: art.get(marker[1]) });
    else page.blocks.push({ text: "〔缺少插图：" + marker[1] + "〕" });
  }
  if (!pages.length) throw new Error("请先填写章节正文。");
  return pages;
}

function failure(message) {
  body.textContent = message;
  $("position").textContent = "预览失败";
  worker?.terminate();
  worker = null;
}

function navigate(index) {
  releaseImages();
  list.disabled = $("previous").disabled = $("next").disabled = true;
  $("position").textContent = "正在读取…";
  body.textContent = "正在读取章节…";
  if (source.pages) {
    const pages = source.pages;
    render({ index, titles: index === 0 ? pages.map(page => page.title) : null, blocks: pages[index].blocks });
  } else {
    worker.postMessage({ file: source.blob, page: index });
  }
}

list.onchange = () => navigate(list.selectedIndex);
$("previous").onclick = () => navigate(list.selectedIndex - 1);
$("next").onclick = () => navigate(list.selectedIndex + 1);

export function preview(title, data) {
  $("reading-title").textContent = title || "未命名草稿";
  if (reader.open) return;
  reader.showModal();
  fontSize(0);
  list.disabled = $("previous").disabled = $("next").disabled = true;
  if (data instanceof Blob) {
    source = { blob: data };
    try {
      worker = new Worker(new URL("./worker.js", import.meta.url), { type: "module" });
      worker.onerror = () => failure("无法启动预览引擎，请检查离线资源。");
      worker.onmessage = ({ data }) => {
        if (data.type === "page") render(data.page);
        if (data.type === "error") failure("无法预览此书，请下载后用阅读器查看。");
      };
    } catch {
      return failure("当前浏览器无法启动预览引擎。");
    }
  } else {
    try {
      source = { pages: draftPages(data) };
    } catch (error) {
      return failure(error.message);
    }
  }
  navigate(0);
}
