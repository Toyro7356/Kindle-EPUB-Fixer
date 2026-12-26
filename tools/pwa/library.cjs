
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const book = '#items li[data-kind="book"]';
const draft = '#items li[data-kind="draft"]';

async function check(host, launch, sample, download) {
  let context = await launch();
  let page = context.pages()[0];
  const errors = [];
  const monitor = () => {
    page.on("pageerror", error => errors.push(error.message));
    page.on("console", message => { if (message.type() === "error") console.error(message.text()); });
  };
  const saved = async () => {
    await page.click("#save-draft");
    await page.waitForFunction(() => document.querySelector("#draft-state").textContent.includes("草稿已保存"));
  };
  const keep = async count => {
    await page.click("#keep");
    await page.waitForFunction(n => document.querySelector("#save-feedback").textContent.includes("保存 " + n + " 本"), count);
    assert.ok(await page.isDisabled("#keep"));
  };
  const count = n => page.waitForFunction(total => document.querySelectorAll("#items li").length === total, n);
  const hasImage = () => page.waitForFunction(() => document.querySelector("#page-body img")?.naturalWidth > 0);
  monitor();
  await page.goto(host.base);
  await page.click("#prepare");
  await page.waitForSelector('#offline[data-state="ready"]');
  await context.setOffline(true);
  const text = "# 第一章\n<em>初夏</em>的阅读室\n[[art.png]]\n# 第二章\n新书与旧书";
  await page.click("#compose");
  await page.fill("#book-title", "初夏");
  await page.fill("#author", "离线作者");
  await page.fill("#chapters", text + "\n[[missing.png]]");
  await page.setInputFiles("#cover", path.join(sample, "cover.png"));
  await page.setInputFiles("#art", path.join(sample, "art.png"));
  await page.click("#preview-draft");
  await hasImage();
  await page.click("#next");
  await hasImage();
  assert.match(await page.innerText("#page-body"), /<em>初夏<\/em>/);
  assert.equal(await page.locator("#page-body em").count(), 0);
  await page.click("#next");
  assert.match(await page.innerText("#page-body"), /缺少插图：missing\.png/);
  await page.click("#close-reader");
  assert.equal(await page.evaluate(async () => (await indexedDB.databases()).length), 0);
  await page.fill("#chapters", text);
  await saved();
  await page.click("#run");
  await page.waitForSelector("#download:visible");
  const original = await download(page, "before-shelf.epub");
  await keep(1);
  await context.close();

  // Restart the whole browser without network access, including the original tab.
  context = await launch();
  await context.setOffline(true);
  page = context.pages()[0];
  monitor();
  await page.setViewportSize({ width: 320, height: 680 });
  await page.goto(host.base);
  await page.click("#shelf");
  await count(2);
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  assert.equal(await page.innerText(book + " .item-name"), "初夏");
  assert.match(await page.innerText(book + " .item-origin"), /离线作者/);
  await page.waitForFunction(() => document.querySelector(".book-cover img")?.naturalWidth > 0);
  await page.fill("#find", "未找到");
  await count(0);
  await page.fill("#find", "离线作者");
  await count(2);
  await page.click('#filters [data-kind="book"]');
  await count(1);
  const copy = await download(page, "from-shelf.epub", book + " .open-item");
  assert.ok(fs.readFileSync(original).equals(fs.readFileSync(copy)));
  await page.click(book + " .read-item");
  await hasImage();
  assert.deepEqual(await page.locator("#page-list option").allTextContents(), ["封面", "书籍信息", "第一章", "第二章"]);
  await page.selectOption("#page-list", { label: "第一章" });
  await hasImage();
  assert.match(await page.innerText("#page-body"), /<em>初夏<\/em>的阅读室/);
  assert.match(await page.getAttribute("#page-body img", "src"), /^data:image\/jpeg;base64,/);
  await page.click("#larger");
  assert.equal(await page.getAttribute("#page-body", "data-zoom"), "2");
  await page.click("#next");
  await page.waitForFunction(() => document.querySelector("#page-body").textContent.includes("新书与旧书"));
  assert.ok(await page.isDisabled("#next"));
  await page.click("#previous");
  await hasImage();
  await page.keyboard.press("Escape");
  await page.click('#filters [data-kind="draft"]');
  await page.click(draft + " .open-item");
  await page.waitForSelector("#chapters:visible");
  assert.equal(await page.inputValue("#chapters"), text);
  assert.equal(await page.inputValue("#book-title"), "初夏");
  assert.equal(await page.inputValue("#author"), "离线作者");
  for (const id of ["cover", "art"]) {
    assert.equal(await page.locator("#" + id).evaluate(el => el.files[0].name), id + ".png");
  }
  const other = await context.newPage();
  await other.goto(host.base);
  await other.click("#shelf");
  await other.click(draft + " .open-item");
  await other.waitForSelector("#chapters:visible");
  await page.fill("#book-title", "初夏修订版");
  await saved();
  await page.click("#run");
  await page.waitForSelector("#download:visible");
  await page.click("#preview-result");
  await hasImage();
  await page.click("#close-reader");
  await page.click("#remove-cover");
  await page.click("#remove-art");
  assert.ok(await page.isHidden("#download"));
  assert.equal(await page.locator("#art").evaluate(el => el.files.length), 0);
  assert.equal(await page.locator("#cover").evaluate(el => el.files.length), 0);
  await other.fill("#book-title", "另一个版本");
  await other.click("#save-draft");
  await other.waitForFunction(() => document.querySelector("#draft-state").textContent.includes("新建副本"));
  await other.close();
  await page.click("#shelf");
  await page.waitForFunction(() => document.querySelector("#items .item-name")?.textContent === "初夏修订版");
  await page.fill("#find", "");
  await page.click('#filters [data-kind="all"]');
  await count(2);
  for (const selector of [draft, book]) {
    page.once("dialog", dialog => dialog.accept());
    await page.click(selector + " .delete-item");
    await page.waitForSelector(selector, { state: "detached" });
  }
  await page.waitForSelector("#no-items:visible");
  await page.click("#repair");
  await page.check("#container");
  await page.setInputFiles("#file", ["local-canary", "broken", "local-canary"].map(name => path.join(sample, name + ".epub")));
  await page.click("#run");
  await page.waitForSelector("#zip:visible");
  await page.click(".peek:visible");
  await page.waitForSelector("#page-list:enabled");
  await page.click("#close-reader");
  await keep(2);
  await page.click("#shelf");
  await count(2);
  assert.equal(await page.locator(book).count(), 2);
  assert.ok((await page.locator(".item-origin").allTextContents()).every(line => line.includes("仅修复容器")));
  const restricted = await context.newPage();
  await restricted.addInitScript(() => {
    Object.defineProperty(window, "indexedDB", { get() { throw new DOMException("disabled", "SecurityError"); } });
  });
  await restricted.goto(host.base);
  await restricted.click("#shelf");
  await restricted.waitForFunction(() => document.querySelector("#library-message").textContent.includes("存储权限"));
  await restricted.click("#compose");
  await restricted.click("#example");
  await restricted.click("#save-draft");
  await restricted.waitForFunction(() => document.querySelector("#draft-state").textContent.includes("存储权限"));
  await restricted.click("#run");
  await restricted.waitForSelector("#download:visible");
  await restricted.click("#keep");
  await restricted.waitForFunction(() => document.querySelector("#save-feedback").textContent.includes("存储权限"));
  assert.ok(await restricted.isEnabled("#download"));
  assert.ok(await restricted.isEnabled("#keep"));
  await restricted.close();
  assert.deepEqual(errors, []);
  assert.ok(host.requests.every(req => req.method === "GET" && !req.name.includes("?") && req.bytes));
  console.log(JSON.stringify({ offlineRestart: true, attachments: true, manualSave: true, passivePreview: true,
    filterAndDelete: true, unchangedDownload: true, conflictDetected: true, batchSave: true, storageFallback: true }));
  await context.close();
}

module.exports = { check };
