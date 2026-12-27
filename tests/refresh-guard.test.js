const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const source = fs.readFileSync(path.join(__dirname, "../static/js/refresh-guard.js"), "utf8");
const { guardTimes, guardCountdown } = vm.runInNewContext(source + "\n({ guardTimes, guardCountdown })");

test("部分更新时两个倒计时独立，后台暂停的计时器恢复后不会补跑", () => {
  const guard = { remaining: 60, retryRemaining: 30 };
  for (const [ms, full, retry] of [[0, 60, 30], [29999, 31, 1], [30000, 30, 0], [90000, 0, 0]]) {
    assert.deepEqual({ ...guardTimes(guard, ms) }, { full, retry });
  }
  assert.equal(guardCountdown(600), "10:00");
  assert.equal(guardCountdown(61), "1:01");
  assert.equal(guardCountdown(15), "15s");
});

test("倒计时结束不触发刷新，验证码状态必须手动复查", () => {
  const controls = new Map();
  const $ = selector => {
    if (!controls.has(selector)) controls.set(selector, { close() {} });
    return controls.get(selector);
  };
  let scheduled;
  let now = 0;
  const context = vm.createContext({
    $, refreshing: false, Date: { now: () => now },
    setTimeout(callback) { scheduled = callback; },
    clearTimeout() { scheduled = null; },
  });
  vm.runInContext(source, context);
  context.applyRefreshGuard({ code: "RATE_LIMITED", remaining: 600 });
  assert.equal($("#btnRefresh").disabled, true);
  assert.equal($("#guardBanner").hidden, false);
  now += 600000;
  scheduled();
  assert.equal($("#btnRefresh").disabled, false);
  assert.equal($("#guardBanner").hidden, true);
  assert.equal(scheduled, null);

  context.applyRefreshGuard({ code: "CAPTCHA_REQUIRED", manual: true, remaining: 15 });
  assert.equal($("#guardRecheck").disabled, true);
  now += 15000;
  scheduled();
  assert.equal($("#guardRecheck").disabled, false);
  assert.equal($("#guardBanner").hidden, false);
  assert.equal($("#retryFailed").disabled, true);
  assert.equal($("#btnRefresh").textContent, "查看限制");
  assert.equal(scheduled, null);
});
