
const $ = id => document.getElementById(id);
const dialog = $("transfer");
const progress = $("transfer-progress");
const status = $("transfer-status");
const pickAll = $("pick-all");
const choices = $("choices");

export function initBackup(library) {
  let entries, selected, pending, worker;
  let epoch = 0;
  let busy = false;
  let committing = false;

  function notice(message = "", failed = false) {
    status.textContent = message;
    status.classList.toggle("warning", failed);
  }

  function counts(records) {
    const books = records.filter(row => row.kind === "book").length;
    const size = library.sizeLabel(records.reduce((n, row) => n + row.bytes, 0));
    return books + " 本电子书 · " + (records.length - books) + " 份草稿 · " + size;
  }

  function summarize() {
    const selectedRows = entries.filter(row => selected.has(row.id));
    pickAll.checked = selected.size > 0 && selected.size === entries.length;
    pickAll.indeterminate = selected.size > 0 && !pickAll.checked;
    pickAll.disabled = !entries.length;
    $("chosen").textContent = entries.length ? "已选 " + counts(selectedRows) : "书架还是空的。";
    $("export-backup").disabled = busy || !selected.size;
    const books = selectedRows.filter(row => row.kind === "book").length;
    $("export-books").disabled = busy || !books;
    $("export-books").textContent = books ? "仅打包 EPUB（" + books + "）" : "仅打包 EPUB";
  }

  function label(meta, action) {
    const li = document.createElement("li");
    const line = document.createElement(action ? "div" : "label");
    if (!action) {
      const box = document.createElement("input");
      box.type = "checkbox";
      box.checked = selected.has(meta.id);
      box.onchange = () => {
        if (box.checked) selected.add(meta.id);
        else selected.delete(meta.id);
        notice();
        summarize();
      };
      line.append(box);
    }
    const text = document.createElement("span");
    text.textContent = meta.title;
    const detail = document.createElement("small");
    const type = meta.kind === "book" ? "EPUB" : "草稿";
    detail.textContent = [type, meta.author, library.sizeLabel(meta.bytes)].filter(Boolean).join(" · ");
    text.append(detail);
    line.append(text);
    if (action) {
      const mark = document.createElement("strong");
      mark.textContent = action;
      line.append(mark);
    }
    li.append(line);
    return li;
  }

  function choose(kind) {
    selected = new Set(entries.filter(row => kind === "all" || row.kind === kind).map(row => row.id));
    choices.replaceChildren(...entries.map(row => label(row)));
    choices.hidden = !entries.length;
    $("pick-books").disabled = !entries.some(row => row.kind === "book");
    $("pick-drafts").disabled = !entries.some(row => row.kind === "draft");
    notice();
    summarize();
  }

  function clearPlan() {
    pending = null;
    $("plan").hidden = true;
    $("restore-items").replaceChildren();
    $("backup-file").value = "";
  }

  function showRestore(restore) {
    if (busy) return;
    clearPlan();
    $("export-tab").setAttribute("aria-pressed", String(!restore));
    $("restore-tab").setAttribute("aria-pressed", String(restore));
    $("export-panel").hidden = restore;
    $("restore-panel").hidden = !restore;
    notice();
  }

  function setBusy(value) {
    busy = value;
    $("export-tab").disabled = $("restore-tab").disabled = value;
    $("export-panel").inert = $("restore-panel").inert = value;
    $("close-transfer").disabled = committing;
    progress.hidden = !value;
    progress.removeAttribute("value");
    summarize();
  }

  function finish() {
    worker?.terminate();
    worker = null;
    committing = false;
    setBusy(false);
  }

  function fail(error) {
    finish();
    clearPlan();
    notice(typeof error === "string" ? error : library.storageMessage(error), true);
  }

  async function showPlan(rows) {
    const token = epoch;
    const plan = await library.restore(rows);
    if (token !== epoch) return;
    const skipped = plan.filter(action => action === "跳过").length;
    const copies = plan.filter(action => action === "另存副本").length;
    const added = rows.length - skipped;
    pending = { rows, plan, added };
    $("restore-items").replaceChildren(...rows.map((row, i) => label(row.meta, plan[i])));
    $("restore-summary").textContent = "新增 " + (added - copies) + " 项 · 另存副本 " + copies + " 项 · 跳过 " + skipped + " 项";
    $("apply-backup").disabled = !added;
    $("plan").hidden = false;
    notice(added ? "已校验 " + counts(rows.map(row => row.meta)) + "。确认后写入本机。" : "这些版本都已在书架中，无需恢复。");
  }

  async function run(file, booksOnly = false) {
    if (busy) return;
    clearPlan();
    setBusy(true);
    const token = ++epoch;
    try {
      const records = entries.filter(row => selected.has(row.id) && (!booksOnly || row.kind === "book"));
      if (!file && (records.length > 4096 || records.reduce((n, row) => n + row.bytes, 0) > 512 * 1024 ** 2)) {
        return fail("一次最多 512 MiB、4,096 项。请减少勾选数量，分批导出。");
      }
      notice(file ? "正在校验备份…" : "正在读取所选内容…");
      const task = file ? { file } : { rows: await library.snapshot(records), booksOnly };
      if (token !== epoch) return;
      worker = new Worker(new URL("./backup-worker.js", import.meta.url), { type: "module" });
      worker.onerror = () => fail("无法启动备份工具，请检查离线资源。");
      worker.onmessage = async ({ data }) => {
        if (token !== epoch) return;
        if (data.error) return fail(data.error);
        if (data.current) {
          progress.max = data.total;
          progress.value = data.current;
          notice((file ? "正在校验" : "正在打包") + "第 " + data.current + " / " + data.total + " 项…");
          return;
        }
        try {
          if (data.rows) await showPlan(data.rows);
          else {
            const prefix = booksOnly ? "Kindle-EPUB-合集-" : "Kindle-书架备份-";
            const name = prefix + new Date().toISOString().slice(0, 10) + ".zip";
            library.sendDownload({ name }, data.archive);
            notice((booksOnly ? "电子书合集" : "书架备份") + "已生成，共 " + records.length + " 项，请检查下载文件。");
          }
          if (token === epoch) finish();
        } catch (error) {
          if (token === epoch) fail(error);
        }
      };
      worker.postMessage(task);
    } catch (error) {
      if (token === epoch) fail(error);
    }
  }

  $("apply-backup").onclick = async () => {
    if (!pending?.added || busy) return;
    committing = true;
    setBusy(true);
    notice("正在写入当前浏览器…");
    try {
      const { rows, plan, added } = pending;
      await library.restore(rows, plan);
      clearPlan();
      await library.refreshed();
      entries = library.entries();
      choose("all");
      notice("已恢复 " + added + " 项，跳过 " + (rows.length - added) + " 项。关闭后可在书架查看。");
      finish();
    } catch (error) {
      fail(error);
    }
  };

  $("backup").onclick = () => {
    entries = library.entries();
    choose("all");
    showRestore(!entries.length);
    dialog.showModal();
  };
  $("export-tab").onclick = () => showRestore(false);
  $("restore-tab").onclick = () => showRestore(true);
  pickAll.onchange = () => choose(pickAll.checked ? "all" : "none");
  $("pick-books").onclick = () => choose("book");
  $("pick-drafts").onclick = () => choose("draft");
  $("export-backup").onclick = () => run();
  $("export-books").onclick = () => run(null, true);
  $("choose-backup").onclick = () => $("backup-file").click();
  $("backup-file").onchange = event => {
    const file = event.target.files[0];
    if (file) run(file);
  };
  $("close-transfer").onclick = () => dialog.close();
  dialog.oncancel = event => { if (committing) event.preventDefault(); };
  dialog.onclose = () => {
    epoch++;
    finish();
    clearPlan();
    choices.replaceChildren();
  };
}
