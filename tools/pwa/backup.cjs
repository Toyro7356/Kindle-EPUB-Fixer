
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

async function check(host, browser, sample, download) {
  const errors = [];
  const requests = [];
  async function profile(width) {
    const context = await browser.newContext({ acceptDownloads: true, viewport: { width, height: 784 },
      colorScheme: width < 500 ? "dark" : "light" });
    const page = await context.newPage();
    page.on("pageerror", e => errors.push(e.message));
    page.on("console", m => { if (m.type() === "error") console.error(m.text().slice(0, 200)); });
    context.on("request", request => {
      if (!request.url().startsWith(host.base) || request.method() !== "GET" || request.postData()) {
        requests.push(request.method() + " " + request.url().slice(0, 80));
      }
    });
    await page.goto(host.base);
    await page.click("#prepare");
    await page.waitForSelector('#offline[data-state="ready"]');
    await context.setOffline(true);
    await page.reload();
    return page;
  }
  const count = (page, n) => page.waitForFunction(total => document.querySelectorAll("#items li").length === total, n);
  const saved = async page => {
    await page.click("#save-draft");
    await page.waitForFunction(() => document.querySelector("#draft-state").textContent.includes("草稿已保存"));
  };
  const choose = async (page, file) => {
    await page.click("#restore-tab");
    await page.setInputFiles("#backup-file", file);
    await page.waitForFunction(() => !document.querySelector("#plan").hidden ||
      document.querySelector("#transfer-status").classList.contains("warning"));
  };
  const confirm = async page => {
    await page.click("#apply-backup");
    await page.waitForFunction(() => document.querySelector("#transfer-status").textContent.includes("已恢复"));
    await page.click("#close-transfer");
  };
  const fits = page => page.evaluate(() => {
    const dialog = document.querySelector("#transfer");
    return dialog.scrollWidth <= dialog.clientWidth && document.documentElement.scrollWidth <= innerWidth;
  });
  const a = await profile(1200);
  const body = "# 林间\n一行正文\n[[art.png]]\n# 尾声\n第二行正文";
  await a.click("#compose");
  await a.fill("#book-title", "山中");
  await a.fill("#author", "书架测试");
  await a.fill("#chapters", body);
  for (const id of ["cover", "art"]) await a.setInputFiles("#" + id, path.join(sample, id + ".png"));
  await saved(a);
  await a.click("#run");
  await a.waitForSelector("#download:visible");
  const before = await download(a, "backup-before.epub");
  await a.click("#keep");
  await a.waitForFunction(() => document.querySelector("#save-feedback").textContent.includes("保存 1 本"));
  await a.click("#shelf");
  await count(a, 2);
  await a.click("#backup");
  assert.ok(await fits(a));
  await a.click("#pick-all");
  assert.ok(await a.isDisabled("#export-backup"));
  await a.click("#pick-drafts");
  assert.ok(await a.isDisabled("#export-books"));
  const draftOnly = await download(a, "backup-draft.zip", "#export-backup");
  await a.click("#pick-all");
  assert.equal(await a.locator("#choices input:checked").count(), 2);
  const backup = await download(a, "backup-original.zip", "#export-backup");
  const books = await download(a, "backup-books.zip", "#export-books");
  await a.click("#close-transfer");
  // Change the draft after export. Restoring its old revision must not overwrite it.
  await a.click("#compose");
  await a.fill("#book-title", "山中修订版");
  await saved(a);
  await a.click("#shelf");
  await a.click("#backup");
  await choose(a, backup);
  assert.match(await a.innerText("#restore-summary"), /另存副本 1 项 · 跳过 1 项/);
  await count(a, 2);
  await confirm(a);
  await count(a, 3);
  assert.ok((await a.locator("#items .item-name").allTextContents()).includes("山中修订版"));
  await a.click("#backup");
  await choose(a, backup);
  assert.ok(await a.isDisabled("#apply-backup"));
  await a.click("#close-transfer");

  const b = await profile(320);
  await b.click("#shelf");
  await b.waitForSelector("#no-items:visible");
  await b.click("#backup");
  assert.ok(await b.isVisible("#restore-panel"));
  assert.ok(await fits(b));
  for (const file of [books, draftOnly]) {
    await choose(b, file);
    if (file === books) {
      assert.ok(await b.isHidden("#plan"));
      assert.match(await b.innerText("#transfer-status"), /格式不符/);
    } else {
      assert.equal(await b.locator("#restore-items li").count(), 1);
      assert.ok(await fits(b));
    }
  }
  await b.keyboard.press("Escape");
  await count(b, 0);
  await b.click("#backup");
  await choose(b, backup);
  assert.equal(await b.locator("#restore-items li").count(), 2);
  assert.ok(await fits(b));
  await confirm(b);
  await count(b, 2);
  await b.reload();
  await b.click("#shelf");
  await count(b, 2);
  const restored = await download(b, "backup-restored.epub", '#items [data-kind="book"] .open-item');
  assert.ok(fs.readFileSync(before).equals(fs.readFileSync(restored)));
  await b.click('#items [data-kind="draft"] .open-item');
  await b.waitForSelector("#chapters:visible");
  assert.equal(await b.inputValue("#chapters"), body);
  assert.equal(await b.inputValue("#book-title"), "山中");
  assert.equal(await b.inputValue("#author"), "书架测试");
  for (const id of ["cover", "art"]) {
    const file = await b.locator("#" + id).evaluate(async el => {
      const f = el.files[0];
      return { name: f.name, data: [...new Uint8Array(await f.arrayBuffer())] };
    });
    assert.equal(file.name, id + ".png");
    assert.ok(fs.readFileSync(path.join(sample, file.name)).equals(Buffer.from(file.data)));
  }
  await b.click("#run");
  await b.waitForSelector("#download:visible");
  await b.click("#shelf");
  await b.click("#backup");
  await choose(b, backup);
  assert.ok(await b.isDisabled("#apply-backup"));
  assert.ok(await fits(b));

  const data = fs.readFileSync(backup);
  const corrupted = Buffer.from(data);
  const start = corrupted.indexOf(Buffer.from("一行正文"));
  assert.ok(start > 0);
  corrupted[start] ^= 1;
  const renamed = Buffer.from(data);
  renamed[30] ^= 1;
  for (const buffer of [corrupted, renamed, data.subarray(0, data.length - 1)]) {
    await choose(b, { name: "invalid.zip", mimeType: "application/zip", buffer });
    assert.ok(await b.isHidden("#plan"));
    assert.match(await b.innerText("#transfer-status"), /校验未通过|格式不符/);
  }
  await b.click("#close-transfer");
  await count(b, 2);
  // A second tab changed the plan after validation. Require a fresh preview
  // rather than applying an operation the user has not confirmed.
  await b.click('#items [data-kind="draft"] .open-item');
  await b.fill("#book-title", "第二台设备编辑");
  await saved(b);
  await b.click("#shelf");
  await b.click("#backup");
  await choose(b, draftOnly);
  assert.ok(await b.isEnabled("#apply-backup"));
  const other = await b.context().newPage();
  await other.goto(host.base);
  await other.click("#shelf");
  await other.click("#backup");
  await choose(other, draftOnly);
  await confirm(other);
  await count(other, 3);
  await b.click("#apply-backup");
  await b.waitForSelector("#transfer-status.warning");
  assert.match(await b.innerText("#transfer-status"), /其他页面/);
  await b.click("#close-transfer");
  await b.click("#shelf");
  await count(b, 3);
  assert.ok((await b.locator("#items .item-name").allTextContents()).includes("第二台设备编辑"));
  await other.close();
  assert.deepEqual(errors, []);
  assert.deepEqual(requests, []);
  console.log(JSON.stringify({ crossProfileOffline: true, originalBytes: true, conflictCopy: true,
    restoredAttachments: true, skippedDuplicates: true, cancel: true, limitedExport: true,
    rejectedDamaged: true, staleConfirmationRejected: true, mobile: true, unexpectedRequests: requests.length }));
}

module.exports = { check };
