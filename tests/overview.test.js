// node --test tests/overview.test.js
const { test } = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const path = require("node:path");

const dashboard = vm.createContext({});
for (const name of ["overview.js", "app.js"]) {
  vm.runInContext(fs.readFileSync(path.join(__dirname, "../static/js", name), "utf8"), dashboard);
}
const { summarizeTasks, applyFilters, quickFields, inferQuick } = dashboard;
function filtered(items, quick) {
  return ["homework", "exam"].flatMap(tab =>
    applyFilters(items.filter(item => item.type === tab), now, {
      title: "", quick, ...quickFields(quick, tab, now),
    }));
}

const now = +new Date("2026-12-28T23:30");
const homework = { courseId: 1, classId: 1, courseName: "课程", type: "homework", status: "待交" };
const exam = { ...homework, type: "exam", status: "待考" };

test("同一概览区分无期限、明确过期和旧缓存的未交记录", () => {
  const old = { status: "已过期", rawTime: "", rawStatus: "未交" };
  const items = [
    { ...homework, ...old }, { ...exam, ...old },
    { ...homework, ...old, deadlineExpired: true },
    { ...homework, rawStatus: "待批阅" },
  ];
  const { counts, progress } = summarizeTasks(items, now);
  assert.deepEqual({ ...counts }, { homework: 1, exam: 1, soon: 0, late: 1 });
  assert.equal(progress[0].done, 1);
  assert.equal(progress[0].late, 1);
  assert.equal(progress[0].tasks.length, 3);
  assert.deepEqual(filtered(items, "undated"), items.slice(0, 2));
});

test("跨年自然日与滚动 24 小时窗口分别计算", () => {
  const items = [
    { ...exam, endTime: "2026-12-28 23:31" },
    { ...homework, endTime: "2026-12-29 23:30" },
    { ...exam, endTime: "2026-12-29 23:31" },
    { ...exam, endTime: "2027-01-03 23:59" },
    { ...exam, endTime: "2027-01-04 00:00" },
    { ...homework, endTime: "2026-12-28 23:32", status: "已交" },
  ];
  const { counts, days, tasks } = summarizeTasks(items, now);
  assert.equal(counts.soon, 2);
  assert.equal(days[1].exam, 1);
  assert.equal(days[1].homework, 1);
  assert.equal(days[6].exam, 1);
  assert.equal(tasks[0].item, items[0]);
  for (const [key, expected] of [["today", 1], ["week", 4], ["pending", 5]]) {
    assert.equal(filtered(items, key).length, expected);
  }
  assert.equal(summarizeTasks(items, now + 60000).counts.late, 1);
});

test("同名不同班级的课程分开统计，未完成数量多的排在前面", () => {
  const { progress } = summarizeTasks([{ ...homework, status: "已交" }, { ...exam, classId: 2 }], now);
  assert.equal(progress.length, 2);
  assert.equal(progress[0].done, 0);
  assert.equal(progress[1].done, 1);
});

test("快捷筛选和手动条件双向同步，自定义条件不高亮全部", () => {
  for (const [tab, status] of [["homework", "待交"], ["exam", "待考"]]) {
    for (const quick of ["", "pending", "today", "week"]) {
      const fields = quickFields(quick, tab, now);
      assert.equal(fields.status, quick ? status : "");
      assert.equal(inferQuick(fields, tab, now), quick);
    }
    assert.equal(quickFields("week", tab, now).dateTo, "2027-01-03");
    assert.equal(quickFields("today", tab, now + 3600000).dateFrom, "2026-12-29");
    assert.equal(inferQuick({ status: "已交", dateFrom: "", dateTo: "" }, tab, now), null);
    assert.equal(inferQuick({ status, dateFrom: "2026-12-28", dateTo: "" }, tab, now), null);
  }
});
