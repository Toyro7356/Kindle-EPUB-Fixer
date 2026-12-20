const file = document.querySelector("#file");
const run = document.querySelector("#run");
const cancel = document.querySelector("#cancel");
const download = document.querySelector("#download");
const status = document.querySelector("#status");
const details = document.querySelector("#details");
const repair = document.querySelector("#repair");
const compose = document.querySelector("#compose");
const draft = document.querySelector("#draft");
const title = document.querySelector("#book-title");
const chapters = document.querySelector("#chapters");
let creating = false;
let worker;
let url;
let releaseTimer;

function clearResult() {
  clearTimeout(releaseTimer);
  if (url) URL.revokeObjectURL(url);
  url = null;
  download.hidden = true;
  download.removeAttribute("href");
  details.textContent = "";
  status.dataset.state = "idle";
}

function stop() {
  if (worker) {
    worker.onmessage = worker.onerror = null;
    worker.terminate();
  }
  worker = null;
  cancel.hidden = true;
  run.disabled = creating ? !title.value.trim() || !chapters.value.trim() : !file.files.length;
  file.disabled = draft.disabled = repair.disabled = compose.disabled = false;
}

cancel.addEventListener("click", () => {
  stop();
  clearResult();
  status.dataset.state = "cancelled";
  status.textContent = "已取消。可以重新开始。";
});

download.addEventListener("click", () => {
  clearTimeout(releaseTimer);
  releaseTimer = setTimeout(() => {
    URL.revokeObjectURL(url);
    url = null;
    download.hidden = true;
    download.removeAttribute("href");
  }, 30000);
});

function failed(message) {
  stop();
  status.dataset.state = "failed";
  status.textContent = message;
}

function changeMode(create) {
  creating = create;
  draft.hidden = !create;
  document.querySelector("#existing").hidden = create;
  repair.setAttribute("aria-pressed", String(!create));
  compose.setAttribute("aria-pressed", String(create));
  document.querySelector("#title").textContent = create ? "制作 EPUB" : "修复 EPUB";
  run.textContent = create ? "生成 EPUB" : "开始修复";
  download.textContent = create ? "下载 EPUB" : "下载修复后的 EPUB";
  clearResult();
  stop();
  status.textContent = create ? "填写书名并粘贴章节正文。" : "选择一本 EPUB 开始。";
}

repair.addEventListener("click", () => changeMode(false));
compose.addEventListener("click", () => changeMode(true));
draft.addEventListener("input", () => {
  clearResult();
  run.disabled = !title.value.trim() || !chapters.value.trim();
  status.textContent = run.disabled ? "请补全书名和正文。" : "可以生成 EPUB。";
});

file.addEventListener("change", () => {
  clearResult();
  run.disabled = !file.files.length;
  status.textContent = run.disabled ? "选择一本 EPUB 开始。" : "准备就绪，可以开始修复。";
  if (file.files[0]?.size > 16 * 1024 ** 2) {
    details.textContent = "较大的书籍可能使浏览器退出，建议使用桌面或 Android 客户端。";
  }
});

run.addEventListener("click", () => {
  const selected = file.files[0];
  if (worker || (!creating && !selected)) return;
  clearResult();
  let request;
  let filename;
  if (creating) {
    const images = Array.from(document.querySelector("#art").files);
    const cover = document.querySelector("#cover").files[0];
    if (new Set(images.map(image => image.name)).size !== images.length) return failed("插图文件名重复。");
    const size = images.reduce((sum, image) => sum + image.size, cover?.size || 0);
    if (images.length > 100 || size > 32 * 1024 ** 2) return failed("最多 100 张插图，图片合计不得超过 32 MiB。");
    if (new Blob([chapters.value]).size > 2 * 1024 ** 2) return failed("正文超过 2 MiB，请分卷处理。");
    request = { draft: { title: title.value, author: document.querySelector("#author").value,
      text: chapters.value, cover, images } };
    filename = title.value.trim().replace(/[\\/:*?"<>|]/g, "_") + ".epub";
  } else {
    if (selected.size > 64 * 1024 ** 2) return failed("超过网页试用范围（64 MiB），请改用客户端。");
    request = { file: selected };
    filename = selected.name.replace(/\.epub$/i, "") + "-已修复.epub";
  }
  draft.disabled = repair.disabled = compose.disabled = file.disabled = run.disabled = true;
  cancel.hidden = false;
  status.textContent = "正在启动本地引擎";
  status.dataset.state = "running";
  try {
    worker = new Worker(new URL("./worker.js", import.meta.url), { type: "module" });
    worker.onerror = () => failed("浏览器无法启动修复引擎，请重新加载页面。");
    worker.onmessage = ({ data }) => {
      if (data.type === "stage") {
        status.textContent = data.message;
        return;
      }
      if (data.type === "error") return failed(data.message);
      stop();
      const { result, output, metrics } = data;
      status.dataset.state = result.status;
      status.textContent = { success: creating ? "制书完成" : "修复完成", partial: "部分完成，请查看以下问题", failed: creating ? "制书失败" : "修复失败" }[result.status];
      details.textContent = [...result.errors, ...result.warnings,
        "引擎就绪 " + metrics.readyMs + " ms · 处理 " + metrics.taskMs + " ms"].join("\n");
      if (output) {
        url = URL.createObjectURL(new Blob([output], { type: "application/epub+zip" }));
        download.href = url;
        download.download = filename;
        download.hidden = false;
      }
    };
    worker.postMessage(request);
  } catch {
    failed("当前浏览器不支持独立工作线程。");
  }
});

window.addEventListener("pagehide", () => {
  stop();
  clearResult();
  status.textContent = "请重新开始。";
});
