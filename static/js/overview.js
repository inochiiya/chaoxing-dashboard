// 日期筛选与分布图均按本地自然日计算，24 小时卡片使用滚动窗口。
function dayStart(now, offset) {
  const date = new Date(now);
  date.setDate(date.getDate() + offset);
  date.setHours(0, 0, 0, 0);
  return date;
}

function summarizeTasks(items, now) {
  const days = Array.from({ length: 7 }, (_, i) => ({
    date: dayStart(now, i), homework: 0, exam: 0,
  }));
  const courses = new Map();
  const counts = { homework: 0, exam: 0, upcoming: 0, soon: 0, late: 0 };
  const tasks = [];
  for (const item of items) {
    const status = effectiveStatus(item, now);
    const key = JSON.stringify([item.courseId ?? item.courseName, item.classId]);
    if (!courses.has(key)) {
      courses.set(key, { id: courses.size, name: item.courseName || "未命名课程", total: 0, done: 0, late: 0, tasks: [] });
    }
    const course = courses.get(key);
    course.total++;
    if (status === "已交") {
      course.done++;
      continue;
    }
    const end = parseTime(item.endTime);
    const late = status === "已过期";
    const soon = !late && end && end > now && end - now <= 86400000;
    const midnight = end && +dayStart(end, 0);
    const day = days.findIndex(d => +d.date === midnight);
    const upcoming = status === "未开始";
    const task = { item, status, end, day, late, soon, upcoming, courseId: key };
    tasks.push(task);
    if (late) {
      counts.late++;
      course.late++;
    } else {
      counts[upcoming ? "upcoming" : item.type]++;
      if (soon) counts.soon++;
      if (day >= 0) days[day][item.type]++;
    }
  }
  tasks.sort((a, b) => Number(a.late) - Number(b.late) ||
    (a.end ?? Infinity) - (b.end ?? Infinity));
  for (const task of tasks) courses.get(task.courseId).tasks.push(task);
  const progress = [...courses.values()].sort((a, b) =>
    b.tasks.length - a.tasks.length || a.name.localeCompare(b.name, "zh-CN"));
  return { counts, tasks, days, progress };
}

const metrics = {
  homework: "待交作业", exam: "待考考试", soon: "24 小时内截止", late: "已过期",
};

function taskRow({ item, end, status, upcoming }, now) {
  const remaining = formatRemaining(item, now);
  const estimate = item.type === "homework" || item.endTimeEstimated;
  const deadline = end ? ` · ${estimate ? "预计截止" : "截止"} ${item.endTime.slice(5, 16)}` : "";
  const opening = examOpening(item, status);
  return `<div class="task-row">
    <span class="kind ${item.type}">${item.type === "homework" ? "作业" : upcoming ? "未开始" : "考试"}</span>
    <div><a href="${escapeHtml(safeTaskUrl(item.url))}" target="_blank" rel="noopener noreferrer">${escapeHtml(item.title)}</a>
      <small>${escapeHtml(item.courseName + deadline)}</small>
      ${opening ? `<small>${escapeHtml(opening)}</small>` : ""}</div>
    <span class="remaining ${remaining.cls}">${escapeHtml(remaining.text)}</span>
  </div>`;
}

function disclosure(id, label, body, open = false) {
  return `<details id="${id}" ${open ? "open" : ""}><summary>${label}</summary>${body}</details>`;
}

function timeline(tasks, now) {
  const rows = list => list.map(task => taskRow(task, now)).join("");
  const scope = state.scope;
  if (scope) {
    const list = tasks.filter(task => task[scope]);
    return `<h2>${metrics[scope]} · ${list.length}<button data-scope="">返回近期任务</button></h2>
      ${rows(list) || '<p class="hint">没有符合条件的任务</p>'}`;
  }
  const groups = [[], [], [], [], []];
  const upcoming = [];
  for (const task of tasks) {
    if (task.late) continue;
    if (task.upcoming) {
      upcoming.push(task);
      continue;
    }
    const index = !task.end ? 4 : task.day < 0 ? 3 : Math.min(task.day, 2);
    groups[index].push(task);
  }
  const labels = ["今天", "明天", "后天至第 7 天", "更晚截止", "无截止时间"];
  const sections = groups.map((group, i) => group.length
    ? disclosure("period-" + i, `${labels[i]} · ${group.length}`, rows(group), i < 3)
    : "");
  if (upcoming.length) {
    upcoming.sort((a, b) => (parseTime(a.item.startTime) ?? Infinity) - (parseTime(b.item.startTime) ?? Infinity));
    sections.splice(2, 0, disclosure("upcoming", `即将开考 · ${upcoming.length}`, rows(upcoming), true));
  }
  return `<h2>近期任务</h2>${sections.join("") || '<p class="hint">暂无待交作业或待考考试</p>'}`;
}

function weekChart(days) {
  const peak = Math.max(1, ...days.map(d => d.homework + d.exam));
  return `<h2>未来 7 天截止分布</h2>
    <div class="legend"><span class="homework">作业</span><span class="exam">考试</span></div>
    <div class="week">${days.map(({ date, homework, exam }, i) => {
      const label = `${date.getMonth() + 1}/${date.getDate()}`;
      const detail = `${label} 作业 ${homework} 项，考试 ${exam} 项`;
      return `<div title="${detail}" role="img" aria-label="${detail}">
        <b>${homework + exam}</b>
        <svg width="22" height="${(homework + exam) / peak}em"
             viewBox="0 0 22 ${homework + exam || 1}" preserveAspectRatio="none" aria-hidden="true">
          <rect class="exam" width="22" height="${exam}"/>
          <rect class="homework" width="22" y="${exam}" height="${homework}"/>
        </svg>
        <small>${i ? label : "今天"}</small></div>`;
    }).join("")}</div>
    <p class="hint">含今天，按截止时间统计，包含未开始的考试。作业按预计截止时间计算。</p>`;
}

function courseProgress(progress, now) {
  const finished = [];
  const active = [];
  progress.forEach(({ id, name, total, done, late, tasks }) => {
    const label = `<span class="course-name">${escapeHtml(name)}</span>
      <span class="ratio">${done}/${total} · ${Math.round(done / total * 100)}%</span>
      <progress value="${done}" max="${total}" aria-label="完成进度"></progress>`;
    if (!tasks.length) {
      finished.push(`<div class="finished">${label}</div>`);
      return;
    }
    const note = ["待交", "待考", "未开始", "已过期"].map(status => {
      const count = tasks.filter(task => task.status === status).length;
      return count ? `${status} ${count}` : "";
    }).filter(Boolean).join(" · ");
    active.push(disclosure("course-" + id, label,
      `<p class="hint">${note}</p>` + tasks.map(task => taskRow(task, now)).join("")));
  });
  if (finished.length) active.push(disclosure("finished", "已全部完成 · " + finished.length, finished.join("")));
  // 固定分栏位置，展开课程时另一栏不会重新排版。窄屏仍按原顺序阅读。
  const middle = Math.ceil(active.length / 2);
  const columns = [active.slice(0, middle), active.slice(middle)]
    .filter(column => column.length)
    .map(column => `<div class="course-column">${column.join("")}</div>`);
  return `<h2>课程进度<small>已交 / 总数</small></h2>
    <div class="course-columns">${columns.join("")}</div>`;
}

function fitOverview(grid) {
  const timeline = grid.querySelector(".timeline");
  const chart = grid.querySelector(".week-panel");
  const rows = grid.querySelectorAll(".progress details").length;
  // 只测量布局切换前后宽度不变的两块，避免展开课程导致布局反复切换。
  // 两列能节省约一半的课程行高，每行约 64px。
  const savedHeight = Math.floor(rows / 2) * 64;
  const observer = new ResizeObserver(() => {
    if (!grid.isConnected) {
      observer.disconnect();
      return;
    }
    grid.classList.toggle("wide-progress", timeline.offsetHeight <= chart.offsetHeight + savedHeight);
  });
  observer.observe(timeline);
  observer.observe(chart);
}

function renderOverview(container, now) {
  const failed = Object.keys(state.listErrors);
  if (failed.length) {
    container.innerHTML = `<div class="empty-state">${failed.map(t => t === "exam" ? "考试" : "作业").join("、")}加载失败，无法汇总。请重新加载页面。</div>`;
    return;
  }
  if (!state.homework || !state.exam) {
    container.innerHTML = '<div class="loading-tip">正在加载概览…</div>';
    return;
  }
  const items = [...state.homework, ...state.exam];
  if (!items.length) {
    container.innerHTML = '<div class="empty-state">暂无任务数据，请检查配置或点击「刷新数据」。</div>';
    return;
  }
  const { counts, tasks, days, progress } = summarizeTasks(items, now);
  const cards = Object.entries(metrics).map(([key, label]) => {
    const button = `<button class="metric ${key}" data-scope="${key}" aria-pressed="${state.scope === key}">
      ${label}<strong>${counts[key]}</strong></button>`;
    if (key !== "exam" || !counts.upcoming) return button;
    return `<div class="exam-metric">${button}
      <button class="upcoming-link" data-scope="upcoming">未开始 ${counts.upcoming}</button></div>`;
  }).join("");
  const warning = state.meta?.partial
    ? '<div class="banner banner-warn">部分课程未能更新，统计可能包含旧数据。点击更新时间查看详情。</div>' : "";
  const html = `${warning}<div class="metrics">${cards}</div>
    <div class="overview-grid">
      <section class="panel timeline">${timeline(tasks, now)}</section>
      <div class="insights">
        <section class="panel week-panel">${weekChart(days)}</section>
        <section class="panel progress">${courseProgress(progress, now)}</section>
      </div>
    </div>`;
  // 定时更新时保留折叠状态和键盘焦点。
  const expanded = new Map([...container.querySelectorAll("details")].map(d => [d.id, d.open]));
  const focus = document.activeElement;
  const focusedLink = focus.closest(".task-row a");
  const linkGroup = focusedLink?.closest("details")?.id;
  const restore = focus.closest("summary")?.parentElement.id;
  container.innerHTML = html;
  for (const d of container.querySelectorAll("details")) {
    if (expanded.has(d.id)) d.open = expanded.get(d.id);
  }
  fitOverview(container.querySelector(".overview-grid"));
  if (restore) document.getElementById(restore)?.querySelector("summary").focus({ preventScroll: true });
  if (focusedLink) {
    const group = document.getElementById(linkGroup) || container;
    [...group.querySelectorAll(".task-row a")].find(a => a.href === focusedLink.href)?.focus({ preventScroll: true });
  }
  if (focus.dataset.scope !== undefined) {
    container.querySelector(`[data-scope="${focus.dataset.scope || state.scope}"]`)?.focus({ preventScroll: true });
  }
}

function handleOverviewClick(event) {
  const button = event.target.closest("[data-scope]");
  if (!button) return;
  const scope = button.dataset.scope;
  if (scope === "homework" || scope === "exam" || scope === "upcoming") {
    resetFilters(scope === "upcoming" ? "upcoming" : "pending");
    selectTab(scope === "upcoming" ? "exam" : scope);
    document.querySelector(".tab.active").focus({ preventScroll: true });
  } else {
    const previous = state.scope;
    state.scope = previous === scope ? "" : scope;
    render();
    if (!scope) document.querySelector(`.metric.${previous}`)?.focus({ preventScroll: true });
  }
}
