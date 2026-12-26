const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

async function matrix(page, folder, background, foreground, mobile = false) {
  const samples = [];
  await page.evaluate(() => {
    const create = URL.createObjectURL.bind(URL);
    const revoke = URL.revokeObjectURL.bind(URL);
    window.activeDownloads = new Map();
    URL.createObjectURL = blob => {
      const link = create(blob);
      window.activeDownloads.set(link, blob.size);
      return link;
    };
    URL.revokeObjectURL = link => {
      window.activeDownloads.delete(link);
      revoke(link);
    };
  });
  const size = name => fs.statSync(path.join(folder, name + ".epub")).size;
  const select = async name => {
    const file = path.join(folder, name + ".epub");
    const source = mobile ? { name: name + ".epub", mimeType: "application/epub+zip", buffer: fs.readFileSync(file) } : file;
    await page.setInputFiles("#file", source);
    await page.click("#run");
  };
  const finished = async (name, expected) => {
    await page.waitForFunction(() => !["idle", "running"].includes(document.querySelector("#status").dataset.state),
      null, { timeout: 120000 });
    const details = await page.innerText("#details");
    assert.equal(await page.getAttribute("#status", "data-state"), expected, (await page.innerText("#status")) + details);
    assert.equal(await page.isVisible("#download"), expected === "success");
    assert.ok(await page.isHidden("#cancel"));
    if (expected === "success") {
      const count = await page.evaluate(() => window.activeDownloads.get(document.querySelector("#download").href));
      assert.ok(count > 0);
      samples.push({ name, input: size(name), output: count, details });
    }
  };
  await select("local-canary");
  await finished("local-canary", "success");
  const previous = await page.getAttribute("#download", "href");
  await select("long-fonts");
  assert.ok(await page.evaluate(url => !window.activeDownloads.has(url), previous));
  await page.waitForFunction(() => document.querySelector("#status").textContent.includes("版式"), null, { timeout: 60000 });
  await page.click("#cancel");
  await finished("long-fonts", "cancelled");
  await page.click("#run");
  await page.waitForFunction(() => document.querySelector("#status").textContent.includes("版式"), null, { timeout: 60000 });
  await background();
  await new Promise(resolve => setTimeout(resolve, 1500));
  await foreground();
  await finished("long-fonts", "success");
  for (const name of ["comic", "illustrated", "local-canary"]) {
    await select(name);
    await finished(name, "success");
  }
  for (const name of ["too-many", "too-big"]) {
    await select(name);
    await finished(name, "failed");
    assert.match(await page.innerText("#details"), /客户端/);
  }
  if (!mobile) {
    await page.setInputFiles("#file", ["local-canary", "long-fonts", "broken", "local-canary"]
      .map(name => path.join(folder, name + ".epub")));
    await page.click("#run");
    await page.waitForFunction(() => document.querySelector("#progress").value === 1,
      null, { timeout: 60000 });
    await page.click("#cancel");
    assert.equal(await page.getAttribute("#status", "data-state"), "cancelled");
    const done = await page.getAttribute(".save-book", "href");
    assert.ok(done && await page.isVisible("#zip"));
    await page.click("#run");
    await page.waitForSelector("#zip:visible", { timeout: 60000 });
    assert.equal(await page.getAttribute(".save-book", "href"), done);
    assert.deepEqual(await page.locator("#books .state").allTextContents(), ["已完成", "已完成", "失败", "已完成"]);
    assert.equal(await page.evaluate(() => window.activeDownloads.size), 4);
    await page.click("#clear");
    assert.equal(await page.evaluate(() => window.activeDownloads.size), 0);
  }
  return { samples, cancelDuringRepair: true, retry: true, oversizedRejected: true, batchResume: !mobile };
}

module.exports = { matrix };
