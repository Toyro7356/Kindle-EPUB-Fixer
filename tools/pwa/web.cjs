const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

async function check(host, browser, sample, download) {
  const ctx = await browser.newContext({ acceptDownloads: true, viewport: { width: 390, height: 845 } });
  const page = await ctx.newPage();
  const errors = [], reads = [], unexpected = [];
  const image = name => fs.readFileSync(path.join(sample, name + ".png"));
  const font = fs.readFileSync(path.join(sample, "chapter.woff2")).toString("base64");
  const esj = "https://www.esjzone.cc", masiro = "https://masiro.me", light = "https://www.lightnovel.fun";
  page.on("pageerror", error => { errors.push(error.message); console.log(error.message); });
  page.on("console", item => { if (item.type() === "error") console.log(item.text().slice(0, 280)); });
  page.on("dialog", dialog => dialog.accept());
  await ctx.addCookies([{ name: "test", value: "not-shared", url: esj }]);
  await ctx.route("**/*", async route => {
    const request = route.request();
    const target = new URL(request.url());
    if (target.origin + "/" === host.base) return route.continue();
    const { origin, pathname, search } = target;
    const headers = { "Access-Control-Allow-Origin": "*", "Access-Control-Allow-Headers": "content-type",
      "Access-Control-Allow-Methods": "GET, POST, OPTIONS" };
    const reply = (body, contentType = "text/html; charset=utf-8") => route.fulfill({ body, contentType, headers });
    if (request.method() === "OPTIONS") return reply("");
    const sent = await request.allHeaders();
    if (sent.cookie || sent.authorization || sent.referer) unexpected.push("credentials");
    reads.push(pathname + search);
    if (origin === esj) {
      if (pathname === "/detail/118.html") return reply(
        '<div class="book-detail"><h2>山谷 | 完结</h2></div><div id="chapterList">' +
        '<details><summary>第2卷 上</summary><a href="/forum/118/1.html">序章</a></details>' +
        '<details><summary>第2卷 下</summary><a href="/forum/118/2.html">序章</a></details></div>');
      if (pathname === "/forum/118/1.html") return reply('<div class="forum-content"><p>山上。</p><img src="/art.png"></div>');
      if (pathname === "/forum/118/2.html") return reply('<style>@font-face{font-family: Test;src:url(data:font/woff2;base64,' +
        font + ')}</style><div class="forum-content"><p>山下。中文</p></div>');
      if (pathname === "/detail/114.html") return reply(
        '<div class="book-detail"><h2>离岸</h2></div><div class="col-md-3"><img src="/cover.png"></div>' +
        '<ul class="book-detail"><li>作者：<a>林初</a></li></ul><div id="chapterList">' +
        [1, 2, 3].map(n => '<a href="/forum/114/' + n + '.html">章节 ' + n + '</a>').join("") +
        '<a href="/forum/114/2.html">重复</a><a href="https://example.invalid/forum/114/3.html">外部</a></div>');
      if (pathname === "/forum/114/2.html") return reply('<style>@font-face{font-family: Test;src:url(data:font/woff2;base64,' +
        font + ')}</style><div class="forum-content mt-3"><p>海岸边的钟。中文</p>' +
        '<script>danger()</script><img data-src="/art.png"><iframe src="https://example.invalid/"></iframe></div>');
      if (pathname === "/forum/114/3.html") return reply('<div class="forum-content">尾声<br>一路平安。</div>');
      if (pathname === "/art.png" || pathname === "/cover.png") return reply(image(pathname.slice(1, -4)), "image/png");
    }
    if (origin === masiro) {
      if (pathname === "/admin/novelView") return reply('<div class="n-h"><div class="novel-title">海风</div></div>' +
        '<script id="chapters-json" type="application/json">[{"id":7,"title":"海风 1"},{"id":8,"title":"海风 2","cost":1}]</script>');
      if (search === "?cid=7") return reply('<div class="nvl-content"><p>七月。</p></div>');
      if (search === "?cid=8") return reply("<p>请先购买</p>");
    }
    if (origin === light && pathname.startsWith("/api/pc-proxy/api/new-content-read/")) {
      const body = request.postDataJSON();
      if (body.security_key || body.book_id !== "12") unexpected.push("body");
      const json = data => reply(JSON.stringify({ code: 0, data }), "application/json");
      if (pathname.endsWith("get-book-detail")) return json({ title: "远山".repeat(101), author_name: "离线作者" });
      if (pathname.endsWith("get-book-volumes")) return json({ list: [{ volume_id: body.page, title: body.page === 1 ? "" : "卷 2" }],
        pagination: { page_count: 2 } });
      if (pathname.endsWith("get-volume-chapters")) return json({ list: [
        { chapter_id: body.volume_id + "1", title: "风声 " + body.volume_id },
        { chapter_id: body.volume_id + "2", title: "受限章节", locked: 1 },
      ] });
      if (pathname.endsWith("get-chapter-detail") && body.chapter_id === "21") {
        return json({ body_snapshot: { body_html: "<p>风声渐近。</p>" } });
      }
    }
    unexpected.push(request.method() + " " + pathname);
    return route.abort();
  });
  const ready = async () => {
    await page.waitForSelector("#web-progress[hidden]", { state: "attached", timeout: 60000 });
    if (await page.isVisible("#web-status")) console.log(await page.innerText("#web-status"));
  };
  const url = async value => {
    await page.fill("#source-url", value);
    await page.click("#read-catalog");
    await ready();
  };
  const extract = async () => {
    await page.click("#web-prepare");
    await ready();
    assert.ok(await page.isVisible("#web-preview"), await page.innerText("#web-status"));
  };
  const create = async name => {
    await page.click("#web-create");
    await page.waitForSelector("#download:visible", { timeout: 30000 });
    assert.equal(await page.getAttribute("#status", "data-state"), "success");
    await download(page, name + ".epub");
  };
  const fits = () => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth);
  await page.goto(host.base);
  await page.click("#online");
  assert.ok(await fits());
  await url("https://www.esjzone.cc.example.invalid/detail/114.html");
  assert.equal(reads.length, 0);
  await url(esj + "/detail/114.html?token=ignored");
  assert.equal(await page.locator("#web-list li").count(), 3, await page.innerText("#web-status"));
  assert.equal(await page.inputValue("#web-author"), "林初");
  await page.fill("#web-from", "2");
  await page.click("#set-range");
  await extract();
  assert.ok(await fits());
  assert.match(await page.innerText("#web-status"), /保留章节字体/);
  await page.click("#web-preview");
  await page.click("#next");
  assert.match(await page.innerText("#page-body"), /海岸边的钟/);
  assert.equal(await page.locator("#page-body img").count(), 1);
  await page.click("#close-reader");
  await create("web-esj");
  await page.click("#keep");
  await page.waitForFunction(() => document.querySelector("#save-feedback").textContent.includes("保存 1 本"));
  await page.click("#shelf");
  await page.waitForSelector("#items .item-origin");
  assert.match(await page.innerText("#items .item-origin"), /网页转制/);
  assert.ok(!reads.includes("/forum/114/1.html"));
  await page.click("#online");
  await url(masiro + "/admin/novelView?novel_id=18");
  await extract();
  assert.match(await page.innerText("#web-issues"), /海风 2/);
  await create("web-masiro");
  await page.click("#online");
  await url(light + "/cn/book/12");
  assert.equal(await page.locator("#volume-list option").count(), 3);
  await page.selectOption("#volume-list", "all");
  await ready();
  assert.deepEqual(await page.locator("#web-list span").allTextContents(), [
    "1. 未命名卷 · 风声 1", "2. 未命名卷 · 受限章节", "3. 卷 2 · 风声 2", "4. 卷 2 · 受限章节",
  ]);
  assert.equal(await page.locator("#volume-names input:not([type=checkbox])").first().inputValue(), "未命名卷");
  await page.selectOption("#volume-list", "1");
  await ready();
  assert.equal(await page.locator("#web-list input:disabled").count(), 1);
  await extract();
  assert.equal(await page.inputValue("#web-name"), "远山".repeat(101));
  await page.click("#web-create");
  assert.match(await page.innerText("#web-status"), /书名超过 200/);
  await page.fill("#web-name", "远山");
  await create("web-light");
  assert.equal(await page.getAttribute("#download", "download"), "远山 02.epub");
  await page.click("#online");
  await url(esj + "/detail/118.html");
  assert.equal(await page.inputValue("#web-name"), "山谷");
  assert.match(await page.innerText("#web-evidence"), /置信度高/);
  const names = page.locator("#volume-names input:not([type=checkbox])");
  assert.equal(await names.nth(0).inputValue(), "02 上");
  assert.equal(await names.nth(1).inputValue(), "02 下");
  await names.nth(1).fill("02 上");
  assert.match(await page.innerText("#volume-hint"), /重复/);
  await names.nth(1).fill("02 下 台版");
  await page.fill("#web-name", "【完结】自定");
  await page.check("#web-split");
  assert.ok(await fits());
  await extract();
  await page.click("#web-create");
  await ready();
  assert.deepEqual(await page.locator("#web-books a").allTextContents(), ["【完结】自定 02 上.epub", "【完结】自定 02 下 台版.epub"]);
  await download(page, "web-split.zip", "#web-zip");
  await page.click("#web-keep");
  await page.waitForFunction(() => document.querySelector("#web-status").textContent.includes("已保存 2 本"));
  await page.uncheck("#web-split");
  await extract();
  await create("web-grouped");
  assert.equal(await page.getAttribute("#download", "download"), "【完结】自定.epub");
  assert.equal(await page.isChecked("#volume-syntax"), true);
  assert.match(await page.inputValue("#chapters"), /^## 02 上\n# 序章[\s\S]*## 02 下 台版\n# 序章/);
  await page.click("#save-draft");
  await page.waitForFunction(() => document.querySelector("#draft-state").textContent.includes("草稿已保存"));
  await page.click("#new-draft");
  await page.click("#shelf");
  await page.locator('#items [data-kind="draft"] .open-item').first().click();
  await page.waitForSelector("#draft:visible");
  assert.equal(await page.inputValue("#book-title"), "【完结】自定");
  assert.equal(await page.isChecked("#volume-syntax"), true);
  await page.click("#run");
  await page.waitForSelector("#download:visible", { timeout: 30000 });
  await download(page, "web-grouped-draft.epub");
  await page.click("#online");
  await page.click("#helper-guide summary");
  await download(page, "web-helper.zip", "#get-helper");

  await page.click("#prepare");
  await page.waitForSelector('#offline[data-state="ready"]');
  await ctx.setOffline(true);
  await page.reload();
  await page.setViewportSize({ width: 320, height: 680 });
  await page.click("#online");
  await page.click('[data-source="files"]');
  const html = (n, body) => ({ name: n + ".html", mimeType: "text/html", buffer:
    Buffer.from("<article><h1>第 " + n + " 章</h1>" + body + "</article>") });
  await page.setInputFiles("#web-files-input", [
    html(10, "<p>十月。</p>"), html(2, '<p>二月。</p><img src="images/art.png"><img src="https://example.invalid/none.png">'),
    { name: "art.png", mimeType: "image/png", buffer: image("art") },
  ]);
  await page.click("#scan-pages");
  await ready();
  assert.deepEqual(await page.locator("#web-list span").allTextContents(), ["1. 第 2 章", "2. 第 10 章"]);
  await page.fill("#web-name", "四季");
  await extract();
  assert.ok(await fits());
  assert.match(await page.innerText("#web-status"), /缺少 1 张/);
  await page.click("#web-edit");
  assert.match(await page.inputValue("#chapters"), /二月。[\s\S]*\[\[web-1.png\]\][\s\S]*十月。/);
  await page.click("#save-draft");
  await page.waitForFunction(() => document.querySelector("#draft-state").textContent.includes("草稿已保存"));
  await page.click("#online");
  await page.click('[data-source="paste"]');
  await page.fill("#web-raw", "# 开篇\n初见。\n# 结尾\n再会。");
  await page.click("#scan-paste");
  await page.fill("#web-name", "再会");
  await extract();
  await create("web-paste");
  assert.deepEqual(errors, []);
  assert.deepEqual(unexpected, []);
  console.log(JSON.stringify({ esjRange: true, masiroPartial: true, lightVolumes: true, groupedDraft: true,
    splitDownload: true, offlineHtml: true,
    offlineDraft: true, paste: true, blockedUnrelatedRequests: true, readCount: reads.length }));
  await ctx.close();
}
module.exports = { check };
