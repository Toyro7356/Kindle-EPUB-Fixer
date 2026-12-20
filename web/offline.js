const prepare = document.querySelector("#prepare");
const info = document.querySelector("#offline");
const version = document.querySelector('meta[name="app-version"]').content;

function readState(active, action) {
  return new Promise((resolve, reject) => {
    const channel = new MessageChannel();
    const timeout = setTimeout(() => reject(new Error("No response")), 60000);
    channel.port1.onmessage = event => {
      clearTimeout(timeout);
      channel.port1.close();
      resolve(event.data);
    };
    active.postMessage(action, [channel.port2]);
  });
}

function show(state, message) {
  info.dataset.state = state;
  info.textContent = message;
  prepare.textContent = state === "ready" ? "检查更新" : "准备离线使用";
}

function installed(worker) {
  return new Promise((resolve, reject) => {
    function changed() {
      if (worker.state === "redundant") reject(new Error("Cache preparation failed"));
      if (["installed", "activating", "activated"].includes(worker.state)) resolve();
    }
    worker.addEventListener("statechange", changed);
    changed();
  });
}

async function refresh(install) {
  prepare.disabled = true;
  try {
    let registration = await navigator.serviceWorker.getRegistration("./");
    if (install) {
      show("preparing", "正在核对离线文件，请保持页面打开。");
      if (!registration) {
        registration = await navigator.serviceWorker.register("./sw.js", { updateViaCache: "none" });
      } else if (!registration.waiting && !registration.installing) {
        await registration.update();
      }
    }
    if (!registration) return;
    if (registration.installing) await installed(registration.installing);
    if (registration.waiting && registration.active) {
      show("waiting", "新版已备妥。关闭所有此应用页面再打开即可切换。");
      return;
    }
    const active = (await navigator.serviceWorker.ready).active;
    const result = await readState(active, install ? "restore" : "status");
    if (!result.ready) show("incomplete", "离线文件不完整，请联网重新准备。");
    else if (result.version !== version) show("waiting", "版本已切换，请重新打开页面。");
    else show("ready", "离线就绪。可从浏览器菜单安装或添加到主屏幕。");
  } catch (error) {
    console.warn("Offline installation", error.message);
    show("incomplete", "准备或更新未完成。请检查网络和可用空间后重试。");
  } finally {
    prepare.disabled = false;
  }
}

if (window.isSecureContext && "serviceWorker" in navigator) {
  prepare.addEventListener("click", () => refresh(true));
  refresh(false);
} else {
  prepare.hidden = true;
  show("unavailable", "当前浏览器或连接不支持离线安装。");
}
