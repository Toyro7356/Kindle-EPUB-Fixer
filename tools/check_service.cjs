const assert = require("node:assert/strict");
const { spawn } = require("node:child_process");
const { randomUUID, randomBytes } = require("node:crypto");
const { once } = require("node:events");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { chromium } = require("playwright");

async function check() {
  const keys = { first: randomBytes(32).toString("hex"), second: randomBytes(32).toString("hex") };
  const state = fs.mkdtempSync(path.join(os.tmpdir(), "epub-jobs-"));
  const python = process.argv[2] || (process.platform === "win32" ? ".venv/Scripts/python.exe" : "python3");
  const service = spawn(python, ["-m", "service", "--state", state, "--port", "0"],
    { env: { ...process.env, EPUB_SERVICE_USERS: JSON.stringify(keys) }, stdio: ["ignore", "pipe", "pipe"] });
  let output = "";
  service.stderr.on("data", data => { output += data; });
  let browser;
  try {
    const [address] = await Promise.race([once(service.stdout, "data"),
      once(service, "exit").then(() => { throw new Error("Unexpected supervisor exit"); })]);
    const base = address.toString().trim() + "/jobs";
    assert.match(base, /^http:\/\/127\.0\.0\.1:\d+\/jobs$/);
    const headers = key => ({ "Authorization": "Bearer " + key });
    const submit = async (key, text) => fetch(base, {
      method: "POST",
      headers: { ...headers(keys.first), "Content-Type": "application/json", "Idempotency-Key": key },
      body: JSON.stringify({ title: "Local", text }),
    });
    assert.equal((await fetch(base)).status, 401);
    const unauthorizedSource = await fetch(base, {
      method: "POST", headers: { ...headers(keys.first), "Content-Type": "application/json",
        "Idempotency-Key": randomUUID() }, body: JSON.stringify({ source: "esjzone", book_id: "7" }),
    });
    assert.equal(unauthorizedSource.status, 403);
    browser = await chromium.launch({ channel: "chrome" });
    const page = await browser.newPage();
    await page.setExtraHTTPHeaders(headers(keys.first));
    const key = randomUUID();
    const text = Array.from({ length: 100 }, (_, index) => "# 测试" + index + "\n离线阅读").join("\n");
    const created = await submit(key, text);
    assert.equal(created.status, 202);
    const { id } = await created.json();
    assert.equal((await (await submit(key, text)).json()).id, id);
    assert.equal((await submit(key, "# 其他\n正文")).status, 409);
    await page.goto(base);
    const items = await (await page.reload()).json();
    assert.equal(items[0].id, id);
    assert.ok(["starting", "reading", "writing", "success"].includes(items[0].phase));
    const job = base + "/" + id;
    let status = items[0].status;
    for (let attempt = 0; status === "running" && attempt < 100; attempt++) {
      await new Promise(resolve => setTimeout(resolve, 100));
      status = (await (await fetch(job, { headers: headers(keys.first) })).json()).status;
    }
    assert.equal(status, "success");
    assert.deepEqual(await (await fetch(base, { headers: headers(keys.second) })).json(), []);
    for (const url of [job, job + "/result"]) {
      assert.equal((await fetch(url, { headers: headers(keys.second) })).status, 404);
    }
    const download = await fetch(job + "/result", { headers: headers(keys.first) });
    assert.equal(download.headers.get("Content-Type"), "application/epub+zip");
    assert.equal(download.headers.get("Content-Disposition"), 'attachment; filename="result.epub"');
    assert.ok(!Object.values(keys).some(key => download.url.includes(key) || JSON.stringify(items).includes(key)));
    const database = fs.readFileSync(path.join(state, "jobs.db"));
    assert.ok(!Object.values(keys).some(key => database.includes(key)));
    assert.equal(Buffer.from(await download.arrayBuffer()).subarray(0, 2).toString(), "PK");
    const request = await submit(randomUUID(), text);
    const cancel = base + "/" + (await request.json()).id;
    const stopped = await fetch(cancel + "/cancel", { headers: headers(keys.first), method: "POST" });
    assert.equal((await stopped.json()).status, "cancelled");
    assert.equal((await fetch(cancel + "/result", { headers: headers(keys.first) })).status, 409);
    assert.equal((await fetch(job, { headers: headers(keys.first), method: "DELETE" })).status, 200);
    assert.equal((await fetch(job, { headers: headers(keys.first) })).status, 404);
    assert.equal(output, "");
    console.log(JSON.stringify({ browser: browser.version(), refresh: items[0].phase,
      users: 2, deduplicated: true, downloaded: true, cancelled: true, deleted: true }));
  } finally {
    await browser?.close();
    if (service.exitCode === null) {
      const exit = once(service, "exit");
      service.kill();
      await exit;
    }
    // Windows can keep the SQLite files locked briefly after the supervisor exits.
    fs.rmSync(state, { recursive: true, force: true, maxRetries: 6, retryDelay: 100 });
  }
}

check().catch(error => { console.error(error); process.exitCode = 1; });
