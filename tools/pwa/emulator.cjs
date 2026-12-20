const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const { _android } = require("playwright");
const { matrix } = require("./limits.cjs");

async function emulator(host, sample) {
  const serial = process.env.ANDROID_SERIAL;
  assert.match(serial, /^emulator-\d+$/);
  const query = (...args) => execFileSync("adb", ["-s", serial, ...args], { encoding: "utf8" }).trim();
  assert.equal(query("emu", "avd", "name").split(/\r?\n/)[0].trim(), "Roadmap372");
  assert.equal(query("shell", "getprop", "ro.kernel.qemu"), "1");
  const devices = await _android.devices({ omitDriverInstall: true });
  const device = devices.find(candidate => candidate.serial() === serial);
  assert.ok(device);
  device.setDefaultTimeout(30000);
  const url = new URL(host.base);
  const port = "tcp:" + url.port;
  const android = query("shell", "getprop", "ro.build.version.release");
  const version = query("shell", "dumpsys", "package", "com.android.chrome").match(/versionName=([\d.]+)/)[1];
  query("reverse", "--no-rebind", port, port);
  try {
    const context = await device.launchBrowser({ pkg: "com.android.chrome" });
    try {
      const page = await context.newPage();
      await page.goto(host.base, { timeout: 30000 });
      async function foregroundMatches(chrome) {
        for (let attempt = 0; attempt < 30; attempt++) {
          const activities = query("shell", "dumpsys", "activity", "activities");
          const resumed = activities.split("\n").find(line => /topResumedActivity|mResumedActivity/.test(line));
          if (resumed && resumed.includes("com.android.chrome") === chrome) return;
          await new Promise(resolve => setTimeout(resolve, 250));
        }
        throw new Error("Unable to confirm app foreground transition");
      }
      await foregroundMatches(true);
      const result = await matrix(page, sample,
        async () => {
          await device.shell("input keyevent KEYCODE_HOME");
          await foregroundMatches(false);
        },
        async () => {
          await device.shell("am start -a android.intent.action.MAIN -c android.intent.category.LAUNCHER -p com.android.chrome");
          await page.bringToFront();
          await foregroundMatches(true);
        }, true);
      console.log(JSON.stringify({ emulator: true, android, version, ...result }));
    } finally {
      await context.close();
    }
  } finally {
    query("reverse", "--remove", port);
    await device.close();
  }
}

module.exports = { emulator };
