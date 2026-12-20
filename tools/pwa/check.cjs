const assert = require("node:assert/strict");
const fs = require("node:fs");
const https = require("node:https");
const { execFileSync } = require("node:child_process");
const { createHash } = require("node:crypto");
const path = require("node:path");
const os = require("node:os");
const { chromium } = require("playwright");

const site = path.resolve("build/pwa");
const sample = path.resolve("build/roadmap/pwa-sample");
const inspector = fs.readFileSync(path.join(__dirname, "inspect_book.py"), "utf8");
const expected = JSON.parse(fs.readFileSync(path.join(sample, "expected.json")));
const types = {
  ".js": "text/javascript", ".mjs": "text/javascript", ".wasm": "application/wasm",
  ".png": "image/png", ".webmanifest": "application/manifest+json",
  ".json": "application/json", ".html": "text/html; charset=utf-8", ".css": "text/css",
};

async function serve(emulated = false) {
  const paths = new Set(fs.readdirSync(site, { recursive: true, withFileTypes: true })
    .filter(entry => entry.isFile())
    .map(entry => "/" + path.relative(site, path.join(entry.parentPath, entry.name)).replaceAll("\\", "/")));
  const requests = [];
  const openssl = process.env.OPENSSL || (process.platform === "win32" ? "C:/Program Files/Git/usr/bin/openssl.exe" : "openssl");
  const pem = execFileSync(openssl, ["req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
    "-subj", "/CN=127.0.0.1", "-addext", "subjectAltName=IP:127.0.0.1", "-keyout", "-", "-out", "-"],
    { stdio: ["ignore", "pipe", "pipe"] }).toString();
  const cert = pem.slice(pem.indexOf("-----BEGIN CERTIFICATE"));
  const scenario = { next: false, interrupt: false, mismatch: false, offline: false };
  const index = fs.readFileSync(path.join(site, "index.html"), "utf8");
  const previous = index.match(/name="app-version" content="([0-9a-f]+)"/)[1];
  const next = "f".repeat(previous.length);
  const nextIndex = index.replace(previous, next);
  const digest = data => createHash("sha256").update(data).digest("hex");
  const server = emulated ? require("node:http").createServer() : https.createServer({ cert, key: pem });
  server.on("request", (request, response) => {
    const name = request.url === "/" ? "/index.html" : request.url;
    const record = { method: request.method, name, bytes: 0 };
    requests.push(record);
    if (!paths.has(name) || request.method !== "GET" || request.headers["content-length"] || request.headers["transfer-encoding"]) {
      response.writeHead(404).end();
      return;
    }
    if (scenario.offline || (scenario.interrupt && name === "/runtime/pyodide.asm.wasm")) {
      response.writeHead(503).end();
      return;
    }
    let bytes = fs.readFileSync(path.join(site, name));
    if (scenario.next && name === "/sw.js") {
      bytes = Buffer.from(bytes.toString().replace(previous, next).replace(digest(index), digest(nextIndex)));
    }
    if (scenario.next && name === "/index.html") bytes = Buffer.from(nextIndex);
    if (scenario.mismatch && name === "/engine.zip") bytes = Buffer.from("incompatible");
    record.bytes = bytes.length;
    response.writeHead(200, { "Content-Type": types[path.extname(name)] || "application/octet-stream",
      "Cache-Control": "no-store", "Content-Length": bytes.length });
    response.end(bytes);
  });
  await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
  const protocol = emulated ? "http" : "https";
  return { server, requests, scenario, previous, next, base: protocol + "://127.0.0.1:" + server.address().port + "/" };
}

async function repair(page, name = "local-canary.epub", state = "success") {
  await page.setInputFiles("#file", path.join(sample, name));
  await page.click("#run");
  await page.waitForFunction(() => !["idle", "running"].includes(document.querySelector("#status").dataset.state),
    null, { timeout: 120000 });
  const details = await page.innerText("#details");
  assert.equal(await page.getAttribute("#status", "data-state"), state, (await page.innerText("#status")) + details);
  return details;
}

async function download(page, filename) {
  const saved = path.join(sample, filename);
  const pending = page.waitForEvent("download");
  await page.click("#download");
  await (await pending).saveAs(saved);
  return saved;
}

async function reopen(page, filename) {
  await page.click("#repair");
  await page.setInputFiles("#file", filename);
  return page.evaluate(async source => {
    const { loadPyodide } = await import("./runtime/pyodide.mjs");
    const runtime = await loadPyodide({ indexURL: new URL("./runtime/", location.href).href });
    await runtime.loadPackage(["lxml", "fonttools"]);
    const book = document.querySelector("#file").files[0];
    runtime.FS.writeFile("download.epub", new Uint8Array(await book.arrayBuffer()));
    return JSON.parse(runtime.runPython(source + '\nimport json\njson.dumps(contents("download.epub"))'));
  }, inspector);
}

async function composeOffline(page) {
  await page.click("#compose");
  await page.fill("#book-title", "初夏");
  await page.fill("#author", "离线作者");
  await page.fill("#chapters", "# 第一章\n初夏的阅读室\n[[art.png]]\n# 第二章\n新书与旧书");
  await page.setInputFiles("#cover", path.join(sample, "cover.png"));
  await page.setInputFiles("#art", path.join(sample, "art.png"));
  await page.click("#run");
  await page.waitForSelector("#download:visible", { timeout: 30000 });
  assert.equal(await page.getAttribute("#status", "data-state"), "success");
  const actual = await reopen(page, await download(page, "created.epub"));
  assert.deepEqual(actual.nav.slice(-2), ["第一章", "第二章"]);
  assert.equal(actual.chapters.length, 2);
  assert.match(actual.chapters[0], /初夏的阅读室/);
  assert.match(actual.chapters[1], /新书与旧书/);
  const art = createHash("sha256").update(fs.readFileSync(path.join(sample, "art.png"))).digest("hex");
  assert.deepEqual(actual.images, [expected.cover, art]);
}

async function check({ base, requests }, browser) {
  const context = await browser.newContext({ acceptDownloads: true, ignoreHTTPSErrors: true });
  const unexpected = [];
  context.on("request", request => {
    if (!request.url().startsWith(base) || request.method() !== "GET" || request.postData() ||
        request.url().includes("?") || /local-canary|broken\.epub|\.epub$/i.test(request.url())) {
      unexpected.push(request.method());
    }
  });
  const page = await context.newPage();
  page.on("console", message => { if (message.type() === "error") console.error(message.text().slice(-1000)); });
  page.on("pageerror", error => console.error(error.message));
  await page.goto(base);
  assert.ok(requests.every(item => !item.name.includes("runtime") && !item.name.includes("engine.zip")));
  const timing = await repair(page);
  const saved = await download(page, "download.epub");
  const firstLoad = requests.reduce((total, request) => total + request.bytes, 0);
  assert.deepEqual(await reopen(page, saved), expected);
  await repair(page, "broken.epub", "failed");
  assert.ok(await page.isHidden("#download"));
  assert.deepEqual(unexpected, []);
  assert.ok(requests.every(record => record.bytes > 0 && !record.name.includes("?")));
  console.log(JSON.stringify({ version: browser.version(), firstLoad, timing,
    requests: requests.length, writes: unexpected.length, matchesDesktop: true }));
  await context.close();
}

async function state(page, name) {
  await page.waitForSelector('#offline[data-state="' + name + '"]', { timeout: 20000 }).catch(async error => {
    throw new Error(error.message + " " + await page.innerText("#offline"));
  });
}

async function cacheKeys(page) {
  return await page.evaluate(async () => {
    const result = {};
    for (const name of await caches.keys()) {
      result[name] = (await (await caches.open(name)).keys()).map(request => new URL(request.url).pathname);
    }
    return result;
  });
}

async function offlineCheck(host, launch) {
  const { base, scenario, previous, next } = host;
  let context = await launch();
  let page = context.pages()[0];
  page.on("console", message => { if (message.type() !== "log") console.error(message.text()); });
  page.on("requestfailed", request => console.error(request.url(), request.failure()));
  await page.goto(base);
  scenario.interrupt = true;
  await page.click("#prepare");
  await state(page, "incomplete");
  assert.deepEqual(await cacheKeys(page), {});
  assert.ok(host.requests.some(request => request.name === "/runtime/pyodide.asm.wasm" && !request.bytes));
  scenario.interrupt = false;
  await page.click("#prepare");
  await state(page, "ready");
  const first = await cacheKeys(page);
  const prefix = "kindle-epub-fixer:" + base + ":";
  assert.deepEqual(Object.keys(first), [prefix + previous]);
  const resources = first[prefix + previous];
  assert.ok(resources.includes("/engine.zip") && resources.includes("/runtime/pyodide.asm.wasm"));
  await page.evaluate(async key => (await caches.open(key)).delete("./engine.zip"), prefix + previous);
  await page.reload();
  await state(page, "incomplete");
  await page.click("#prepare");
  await state(page, "ready");
  assert.ok((await cacheKeys(page))[prefix + previous].includes("/engine.zip"));
  const session = await context.newCDPSession(page);
  const install = await session.send("Page.getInstallabilityErrors");
  assert.deepEqual(install.installabilityErrors, []);
  await context.close();
  scenario.offline = true;
  context = await launch();
  await context.setOffline(true);
  page = context.pages()[0];
  await page.goto(base);
  await state(page, "ready");
  const timing = await repair(page);
  assert.deepEqual(await reopen(page, await download(page, "offline.epub")), expected);
  assert.deepEqual((await cacheKeys(page))[prefix + previous].sort(), [...resources].sort());
  scenario.offline = false;
  await context.setOffline(false);
  scenario.next = scenario.mismatch = true;
  await page.click("#prepare");
  await state(page, "incomplete");
  assert.deepEqual(Object.keys(await cacheKeys(page)), [prefix + previous]);
  assert.deepEqual((await cacheKeys(page))[prefix + previous].sort(), [...resources].sort());
  await repair(page);
  scenario.mismatch = false;
  await page.click("#prepare");
  await state(page, "waiting");
  assert.equal(await page.getAttribute('meta[name="app-version"]', "content"), previous);
  await repair(page);
  await context.close();
  context = await launch();
  page = context.pages()[0];
  await page.goto(base);
  await state(page, "ready");
  assert.equal(await page.getAttribute('meta[name="app-version"]', "content"), next);
  assert.deepEqual(Object.keys(await cacheKeys(page)), [prefix + next]);
  await context.setOffline(true);
  await repair(page);
  await composeOffline(page);
  assert.ok(resources.every(name => !/canary|\.epub$/.test(name)));
  console.log(JSON.stringify({ version: context.browser().version(), https: true, installable: true, timing,
    interrupted: true, mixedVersionRejected: true, switched: true, cached: resources.length, composedOffline: true }));
  await context.close();
}

async function main() {
  const host = await serve(process.argv[2] === "emulator");
  const profile = fs.mkdtempDisposableSync(path.join(os.tmpdir(), "epub-web-"));
  const options = { channel: process.env.PWA_BROWSER || "chrome", headless: true,
    args: ["--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1", "--ignore-certificate-errors"] };
  let browser;
  let context;
  const launch = async () => {
    context = await chromium.launchPersistentContext(profile.path, { ...options, acceptDownloads: true });
    return context;
  };
  try {
    if (process.argv[2] === "emulator") await require("./emulator.cjs").emulator(host, sample);
    else if (process.argv[2] === "offline") await offlineCheck(host, launch);
    else {
      browser = await chromium.launch(options);
      if (process.argv[2] === "limits") {
        const context = await browser.newContext();
        const page = await context.newPage();
        const other = await context.newPage();
        await page.goto(host.base);
        await page.bringToFront();
        const result = await require("./limits.cjs").matrix(page, sample,
          () => other.bringToFront(), () => page.bringToFront());
        console.log(JSON.stringify({ version: browser.version(), ...result }));
      } else await check(host, browser);
    }
  } finally {
    await context?.close();
    await browser?.close();
    profile.remove();
    host.server.close();
  }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
