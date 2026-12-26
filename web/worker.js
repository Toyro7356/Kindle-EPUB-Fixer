import { loadPyodide } from "./runtime/pyodide.mjs";

const stage = message => self.postMessage({ type: "stage", message });
let engine;

async function loadEngine() {
  const runtime = await loadPyodide({ indexURL: new URL("./runtime/", self.location.href).href });
  stage("正在加载图片、字体和排版组件");
  const [response] = await Promise.all([
    fetch("./engine.zip"),
    runtime.loadPackage(["lxml", "pillow", "fonttools", "brotli"]),
  ]);
  if (!response.ok) throw new Error("引擎文件不可用");
  runtime.unpackArchive(await response.arrayBuffer(), "zip", { extractDir: "/engine" });
  runtime.FS.mkdir("/book");
  runtime.FS.mkdir("/input");
  runtime.globals.set("notify", stage);
  runtime.runPython("import sys\nsys.path.insert(0, '/engine')\nfrom browser_engine import repair, compose, output_crc, preflight");
  return runtime;
}

self.onmessage = async ({ data }) => {
  const start = performance.now();
  let ready = false;
  try {
    // The page sends one input at a time and terminates this worker after the batch.
    const runtime = await (engine ??= loadEngine());
    const loaded = performance.now();
    ready = true;
    if (data.webpage) {
      runtime.globals.set("web_input", JSON.stringify(data.webpage));
      try {
        const result = runtime.runPython("from webpage import parse_json\nparse_json(web_input)");
        self.postMessage({ type: "webpage", result: JSON.parse(result) });
      } finally {
        runtime.globals.delete("web_input");
      }
      return;
    }
    const fs = runtime.FS;
    const mounted = fs.filesystems.WORKERFS;
    let blobs;
    if (data.draft) {
      const { title, author, text, cover, images, volumeSyntax, volumeLabel } = data.draft;
      blobs = images.map((file, index) => ({ name: String(index), data: file }));
      if (cover) blobs.push({ name: "cover", data: cover });
      runtime.globals.set("payload", JSON.stringify({
        title, author, text, volumeSyntax, volumeLabel,
        cover: Boolean(cover), images: images.map(file => file.name), fonts: data.fonts,
      }));
    } else {
      stage("正在读取并检查 EPUB");
      blobs = [{ name: "input.epub", data: data.file }];
    }
    if (mounted) {
      fs.mount(mounted, { blobs }, "/input");
    } else {
      for (const blob of blobs) {
        fs.writeFile("/input/" + blob.name, new Uint8Array(await blob.data.arrayBuffer()), { canOwn: true });
      }
    }
    let result, output, crc, metadata;
    const path = "/book/output.epub";
    try {
      if (Number.isInteger(data.page)) {
        runtime.globals.set("page_index", data.page);
        const page = runtime.runPython("from preview import preview\npreflight('/input/input.epub')\npreview(page_index)");
        self.postMessage({ type: "page", page: JSON.parse(page) });
        return;
      }
      const task = data.draft ? "compose(payload, notify)"
        : data.containerOnly ? "repair(notify, True)" : "repair(notify)";
      result = JSON.parse(runtime.runPython(task));
      if (result.outputs.length) {
        metadata = JSON.parse(runtime.runPython("from preview import metadata\nmetadata()"));
        if (data.batch) crc = runtime.runPython("output_crc()");
        output = fs.readFile(path).buffer;
      }
    } finally {
      if (fs.analyzePath(path).exists) fs.unlink(path);
      if (mounted) fs.unmount("/input");
      else for (const blob of blobs) fs.unlink("/input/" + blob.name);
    }
    const metrics = { readyMs: Math.round(loaded - start), taskMs: Math.round(performance.now() - loaded) };
    self.postMessage({ type: "done", result, output, crc, metadata, metrics }, output ? [output] : []);
  } catch (error) {
    console.error(error);
    const message = ready ? "处理失败，请检查文件格式或改用桌面客户端。" : "无法加载本地引擎，请检查网络和浏览器支持。";
    self.postMessage({ type: "error", message, fatal: !ready });
  }
};
