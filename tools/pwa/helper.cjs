const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");
const { chromium } = require("playwright");

async function check(host, options, profile) {
  const dir = path.join(profile, "reader");
  const zip = path.join(profile, "reader.zip");
  const browser = await chromium.launch(options);
  try {
    const pwa = await browser.newPage({ acceptDownloads: true });
    await pwa.goto(host.base);
    await pwa.click("#online");
    await pwa.click("#helper-guide summary");
    const download = pwa.waitForEvent("download");
    await pwa.click("#get-helper");
    await (await download).saveAs(zip);
  } finally { await browser.close(); }
  execFileSync(process.env.PYTHON || "python", ["-m", "zipfile", "-e", zip, dir]);
  assert.deepEqual(fs.readdirSync(dir).sort(), ["app-page.js", "manifest.json", "web-helper.js", "web-source.js"]);
  const manifestPath = path.join(dir, "manifest.json");
  const helperPath = path.join(dir, "web-helper.js");
  const manifest = JSON.parse(fs.readFileSync(manifestPath));
  assert.deepEqual(manifest.permissions, ["activeTab", "scripting"]);
  for (const file of ["web-helper.js", "web-source.js"]) {
    assert.deepEqual(fs.readFileSync(path.join(dir, file)), fs.readFileSync(path.join("web", file)));
  }
  // The headless browser has no toolbar. Grant this temporary copy access to
  // the loopback test page and invoke the same callback as a toolbar click.
  manifest.host_permissions.push("https://127.0.0.1/*");
  fs.writeFileSync(manifestPath, JSON.stringify(manifest));
  const helper = fs.readFileSync(helperPath, "utf8");
  fs.writeFileSync(helperPath, helper.replace("chrome.action.onClicked.addListener(", "globalThis.testClick = ("));
  const ctx = await chromium.launchPersistentContext(path.join(profile, "edge"), { ...options,
    channel: process.env.PWA_HELPER_BROWSER || "msedge",
    args: [...options.args, "--disable-extensions-except=" + dir, "--load-extension=" + dir] });
  try {
    const isReader = w => w.url().endsWith("/web-helper.js");
    const worker = ctx.serviceWorkers().find(isReader) || await ctx.waitForEvent("serviceworker", { predicate: isReader });
    const fixtures = new Map([
      ["https://www.esjzone.cc/detail/1.html", '<h2>全站推荐</h2><div class="book-detail"><h1>航程 | 完结</h1></div>' +
        '<div id="chapterList"><details><summary>第2卷 下</summary><a href="/forum/1/11.html">海上</a></details></div>'],
      ["https://www.esjzone.cc/forum/1/11.html", '<div class="forum-content">海上日出。<form>排除表单</form></div>'],
      ["https://masiro.me/admin/novelView?novel_id=2", '<div class="n-h"><h1 class="novel-title">山路</h1></div>' +
        '<div class="episode-title">第2卷 下</div><ul class="episode-ul"><a href="/admin/novelReading?cid=7">' +
        '<li class="episode-box"><span>路口</span></li></a></ul>'],
      ["https://masiro.me/admin/novelReading?cid=78", '<div class="nvl-content">排除另一章</div>'],
      ["https://masiro.me/admin/novelReading?cid=7", '<div class="nvl-content">山路蜿蜒。<span style="display:none">排除隐藏内容</span></div>'],
    ]);
    await ctx.route("**/*", async route => {
      const url = route.request().url();
      if (url.startsWith(host.base)) return route.continue();
      if (!fixtures.has(url)) return route.abort();
      return route.fulfill({ contentType: "text/html; charset=utf-8", body: "<nav>排除导航</nav>" + fixtures.get(url) });
    });
    for (const url of fixtures.keys()) {
      const site = await ctx.newPage();
      await site.goto(url);
    }
    const pwa = await ctx.newPage();
    await pwa.goto(host.base);
    await pwa.click("#online");
    assert.ok(await pwa.isHidden("#use-tabs"));
    await worker.evaluate(async url => {
      const [tab] = await chrome.tabs.query({ url });
      await globalThis.testClick(tab);
    }, host.base);
    await pwa.waitForSelector("#use-tabs:visible");
    assert.equal(await pwa.isChecked("#use-tabs"), false);
    await pwa.check("#use-tabs");
    const ready = () => pwa.waitForSelector("#web-progress[hidden]", { state: "attached", timeout: 45000 });
    for (const [url, title, text] of [["https://www.esjzone.cc/detail/1.html", "航程", "海上日出。"],
      ["https://masiro.me/admin/novelView?novel_id=2", "山路", "山路蜿蜒。"]]) {
      await pwa.fill("#source-url", url);
      await pwa.click("#read-catalog");
      await ready();
      assert.equal(await pwa.inputValue("#web-name"), title, await pwa.innerText("#web-status"));
      assert.equal(await pwa.inputValue("#volume-names input:not([type=checkbox])"), "02 下");
      await pwa.click("#web-prepare");
      await ready();
      assert.ok(await pwa.isVisible("#web-preview"), await pwa.innerText("#web-status"));
      await pwa.click("#web-preview");
      await pwa.waitForFunction(value => document.querySelector("#page-body").textContent.includes(value), text);
      const body = await pwa.innerText("#page-body");
      assert.ok(body.includes(text) && !body.includes("排除"), body);
      await pwa.click("#close-reader");
    }
    await pwa.reload();
    await pwa.click("#online");
    assert.ok(await pwa.isHidden("#use-tabs"));
    console.log(JSON.stringify({ readerZip: true, optIn: true, esjTab: true, masiroTab: true, detachedOnReload: true }));
  } finally { await ctx.close(); }
}

module.exports = { check };
