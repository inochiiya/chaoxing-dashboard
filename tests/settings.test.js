const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const path = require("node:path");

const settings = vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname, "../static/js/settings.js"), "utf8"), settings);
const { updateHistory } = settings;
const latest = {
  version: "1.3.0", published: "2026-12-27", notes: "## 新功能",
  url: "https://github.com/inochiiya/chaoxing-dashboard/releases/tag/v1.3.0",
};

test("v1.0.0 接口有新版时只展示最新版，保留说明和下载地址", () => {
  const { releases, latestOnly } = updateHistory({ ...latest, newer: true });
  assert.equal(latestOnly, true);
  assert.equal(releases.length, 1);
  assert.equal(releases[0].notes, latest.notes);
  assert.equal(releases[0].url, latest.url);
});

test("新旧接口都能识别已是最新版，接口错误不会被当作无更新", () => {
  for (const result of [{ newer: false }, { newer: false, releases: [] }]) {
    assert.equal(updateHistory({ ...latest, ...result }).releases.length, 0);
  }
  assert.throws(() => updateHistory({ error: "请求受限" }), /请求受限/);
  assert.throws(() => updateHistory({}), /无法识别/);
  assert.throws(() => updateHistory({ ...latest, newer: true, releases: [] }), /不完整/);
  assert.throws(() => updateHistory({ ...latest, newer: true, url: "javascript:alert(1)" }), /下载地址/);
});

test("新版接口直接使用按版本排序的列表，不重复插入最新版", () => {
  const releases = [latest, { version: "1.2.0", notes: "" }, { version: "1.1.0", notes: "修复" }];
  const result = updateHistory({ ...latest, newer: true, releases });
  assert.equal(result.latestOnly, false);
  assert.deepEqual(result.releases, releases);
});
