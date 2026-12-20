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
  assert.deepEqual({ ...counts }, { homework: 1, exam: 1, upcoming: 0, soon: 0, late: 1 });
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
      const datedExam = tab === "exam" && ["today", "week"].includes(quick);
      assert.equal(fields.status, datedExam ? "待考及未开始" : quick ? status : "");
      assert.equal(inferQuick(fields, tab, now), quick);
    }
    assert.equal(quickFields("week", tab, now).dateTo, "2027-01-03");
    assert.equal(quickFields("today", tab, now + 3600000).dateFrom, "2026-12-29");
    assert.equal(inferQuick({ status: "已交", dateFrom: "", dateTo: "" }, tab, now), null);
    assert.equal(inferQuick({ status, dateFrom: "2026-12-28", dateTo: "" }, tab, now), null);
  }
});

test("旧缓存中的未开始考试独立计数，仍计入截止分布和日期筛选", () => {
  const item = { ...exam, rawStatus: "未开始", endTime: "2026-12-28 23:59:59" };
  const { counts, days, progress } = summarizeTasks([item, exam], now);
  assert.equal(counts.upcoming, 1);
  assert.equal(counts.exam, 1);
  assert.equal(counts.soon, 1);
  assert.equal(days[0].exam, 1);
  assert.equal(progress[0].tasks.length, 2);
  assert.deepEqual(filtered([item, exam], "pending"), [exam]);
  assert.deepEqual(filtered([item, exam], "today"), [item]);
  assert.deepEqual(filtered([item, exam], "week"), [item]);
  assert.equal(inferQuick(quickFields("upcoming", "exam", now), "exam", now), "upcoming");
  assert.equal(dashboard.formatRemaining(item, now).text, "开考时间未公布");
  assert.equal(dashboard.effectiveStatus(item, now + 1800000), "已过期");
});

test("考试从未开始自动转为待考和已过期，已交不受影响", () => {
  const item = { ...exam, status: "未开始", rawStatus: "未开始",
    startTime: "2026-12-28 23:31", endTime: "2026-12-28 23:32" };
  assert.equal(dashboard.formatRemaining(item, now).text, "距开考 1 分钟");
  assert.equal(summarizeTasks([item], now + 60000).counts.exam, 1);
  assert.equal(summarizeTasks([item], now + 120000).counts.late, 1);
  assert.equal(dashboard.effectiveStatus({ ...item, status: "已交" }, now), "已交");
  assert.equal(dashboard.effectiveStatus({ ...item, rawStatus: "待批阅" }, now), "已交");
});

test("可参加的考试优先，未开始按开考时间排序，缺失时间排后", () => {
  const later = { ...exam, startTime: "2026-12-30 10:00" };
  const earlier = { ...exam, startTime: "2026-12-29 11:00" };
  const unknown = { ...exam, rawStatus: "未开始" };
  const items = [unknown, later, exam, earlier];
  const sorted = applyFilters(items, now, { title: "", sort: "remaining" });
  assert.deepEqual(sorted, [exam, earlier, later, unknown]);
  assert.deepEqual(filtered(items, "upcoming"), [unknown, later, earlier]);
});
