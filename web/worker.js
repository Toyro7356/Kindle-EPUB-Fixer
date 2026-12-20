import { loadPyodide } from "./runtime/pyodide.mjs";

const stage = message => self.postMessage({ type: "stage", message });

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
  runtime.runPython("import sys\nsys.path.insert(0, '/engine')\nfrom browser_engine import repair, compose");
  return runtime;
}

self.onmessage = async ({ data }) => {
  const start = performance.now();
  let ready = false;
  try {
    const runtime = await loadEngine();
    const loaded = performance.now();
    ready = true;
    const fs = runtime.FS;
    const mounted = fs.filesystems.WORKERFS;
    let blobs;
    if (data.draft) {
      const { title, author, text, cover, images } = data.draft;
      blobs = images.map((file, index) => ({ name: String(index), data: file }));
      if (cover) blobs.push({ name: "cover", data: cover });
      runtime.globals.set("payload", JSON.stringify({
        title, author, text, cover: Boolean(cover), images: images.map(file => file.name),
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
    let result;
    try {
      result = JSON.parse(runtime.runPython(data.draft ? "compose(payload, notify)" : "repair(notify)"));
    } finally {
      if (mounted) fs.unmount("/input");
      else for (const blob of blobs) fs.unlink("/input/" + blob.name);
    }
    const output = result.outputs.length ? runtime.FS.readFile("/book/output.epub").buffer : null;
    if (output) fs.unlink("/book/output.epub");
    const metrics = { readyMs: Math.round(loaded - start), taskMs: Math.round(performance.now() - loaded) };
    self.postMessage({ type: "done", result, output, metrics }, output ? [output] : []);
  } catch (error) {
    console.error(error);
    const message = ready ? "处理失败，请检查文件格式或改用桌面客户端。" : "无法加载本地引擎，请检查网络和浏览器支持。";
    self.postMessage({ type: "error", message });
  } finally {
    self.close();
  }
};
