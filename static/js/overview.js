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
      courses.set(key, { id: encodeURIComponent(key), name: item.courseName || "未命名课程", total: 0, done: 0, late: 0, tasks: [] });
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

const metricIcons = {
  homework: "M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z M14 3v6h6M8 13h8M8 17h5",
  exam: "M9 5H6a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7a2 2 0 0 0-2-2h-3 M9 3h6v4H9z M8 14l2.5 2.5 5.5-6",
  upcoming: "M5 5h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2z M7 3v4m10-4v4M3 10h18M10 14l4 2-4 2z",
  soon: "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0 M12 7v5l3 2",
  late: "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0 M12 7v6m0 4v-.2",
};

function metricButton(key, label, count) {
  const pressed = key === "soon" || key === "late" ? `aria-pressed="${state.scope === key}"` : "";
  return `<button type="button" class="metric ${key}" data-scope="${key}" ${pressed}>
    <span class="metric-icon" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="${metricIcons[key]}"/></svg></span>
    <span class="metric-label">${label}</span>
    <strong>${count}</strong>
  </button>`;
}

function overviewMetrics(counts) {
  const buttons = Object.entries(metrics).map(([key, label]) => {
    const button = metricButton(key, label, counts[key]);
    if (key !== "exam" || !counts.upcoming) return button;
    return `<div class="exam-metric">${button}${metricButton("upcoming", "未开始", counts.upcoming)}</div>`;
  });
  return `<div class="metrics" role="group" aria-label="任务统计">${buttons.join("")}</div>`;
}

function agendaDate(date) {
  const two = n => String(n).padStart(2, "0");
  return `${date.getMonth() + 1} 月 ${date.getDate()} 日 ${two(date.getHours())}:${two(date.getMinutes())}`;
}

function taskRow({ item, end, status, upcoming }, now) {
  const remaining = formatRemaining(item, now);
  const estimate = item.type === "homework" || item.endTimeEstimated;
  const start = item.type === "exam" ? parseTime(item.startTime) : null;
  const hint = item.type === "exam" ? examCondition(item, status) : "";
  const course = courseUrl(item);
  const name = escapeHtml(item.courseName || "未命名课程");
  return `<div class="task-row">
    <span class="kind ${item.type}">${item.type === "homework" ? "作业" : upcoming ? "未开考" : "考试"}</span>
    <div class="agenda-title">
      <a href="${escapeHtml(safeTaskUrl(item.url))}" target="_blank" rel="noopener noreferrer">${escapeHtml(item.title)}</a>
      <div class="agenda-course">${course ? `<a href="${escapeHtml(course)}" target="_blank" rel="noopener noreferrer">${name}</a>` : name}</div>
      ${hint ? `<small>${escapeHtml(hint)}</small>` : ""}${staleNote(item)}
    </div>
    <div class="agenda-time">
      <span class="remaining ${remaining.cls}">${escapeHtml(remaining.text)}</span>
      ${start ? `<small>开考 ${agendaDate(start)}</small>` : ""}
      ${end ? `<small>${estimate ? "预计截止" : "截止"} ${agendaDate(end)}</small>` : ""}
    </div>
  </div>`;
}

function disclosure(id, label, body, open = false) {
  return `<details id="${id}" ${open ? "open" : ""}><summary>${label}</summary>${body}</details>`;
}

const AGENDA_PREVIEW = 6;

function agendaOrder(task) {
  const start = task.upcoming ? parseTime(task.item.startTime) : null;
  return (start || task.end)?.getTime() ?? Infinity;
}

function agendaGroups(rows, now) {
  const tomorrow = dayStart(now, 1);
  const later = dayStart(now, 2);
  const nextWeek = dayStart(now, 7);
  const periods = ["今天", "明天", "未来 7 天内", "更晚", "时间待定", "无截止时间"];
  const groups = periods.map(() => []);
  for (const task of rows) {
    const date = agendaOrder(task);
    if (!Number.isFinite(date)) groups[task.upcoming ? 4 : 5].push(task);
    else if (date < tomorrow) groups[0].push(task);
    else if (date < later) groups[1].push(task);
    else if (date < nextWeek) groups[2].push(task);
    else groups[3].push(task);
  }
  return groups.map((group, i) => {
    if (!group.length) return "";
    const date = dayStart(now, i);
    const label = periods[i] + (i < 2 ? `<small>${date.getMonth() + 1} 月 ${date.getDate()} 日</small>` : "");
    return disclosure("period-" + i, label, group.map(task => taskRow(task, now)).join(""), true);
  }).join("");
}

function timeline(tasks, now) {
  const { scope, overviewAllTasks } = state;
  const matching = tasks.filter(task => scope ? task[scope] : !task.late);
  matching.sort((a, b) => scope === "late"
    ? (b.end?.getTime() ?? -Infinity) - (a.end?.getTime() ?? -Infinity)
    : agendaOrder(a) - agendaOrder(b));
  const rows = overviewAllTasks ? matching : matching.slice(0, AGENDA_PREVIEW);
  const more = matching.length - AGENDA_PREVIEW;
  const heading = scope ? metrics[scope] : "近期任务";
  const content = scope ? rows.map(task => taskRow(task, now)).join("") : agendaGroups(rows, now);
  return `<header class="overview-heading">
      <h2>${heading} <span class="overview-count">${matching.length} 项</span></h2>
      ${scope ? '<button type="button" class="overview-link" data-scope="">清除筛选</button>'
        : '<button type="button" class="overview-link agenda-courses-link" data-overview-view="progress">课程进度</button>'}
    </header>
    <div id="agenda-rows" class="agenda-rows">
      ${content || `<p class="overview-empty">${scope ? "没有符合条件的任务" : "暂无待交作业或待考考试"}</p>`}
    </div>
    ${more > 0 ? `<button type="button" class="agenda-more" data-overview-more
      aria-expanded="${overviewAllTasks}" aria-controls="agenda-rows">${overviewAllTasks ? "收起任务" : `显示其余 ${more} 项`}</button>` : ""}`;
}

function weekChart(days) {
  const peak = Math.max(0, ...days.map(d => d.homework + d.exam));
  return `<header class="overview-heading"><h2>7 天截止分布</h2>
      <div class="legend"><span class="homework">作业</span><span class="exam">考试</span></div>
    </header>
    ${peak ? "" : `<div class="week-empty">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
        <rect x="3" y="5" width="18" height="16" rx="3"/><path d="M7 3v4m10-4v4M3 10h18m-12 5 2 2 4-4"/>
      </svg>
      未来 7 天暂无任务截止
    </div>`}
    <div class="week">${days.map(({ date, homework, exam }, i) => {
      const label = `${date.getMonth() + 1}/${date.getDate()}`;
      const detail = `${label} 作业 ${homework} 项，考试 ${exam} 项`;
      const total = homework + exam;
      return `<div title="${detail}" role="img" aria-label="${detail}">
        <b>${total}</b>
        <svg width="20" height="${peak ? total / peak : 0}em"
             viewBox="0 0 20 ${total || 1}" preserveAspectRatio="none" aria-hidden="true">
          <rect class="exam" width="20" height="${exam}"/>
          <rect class="homework" width="20" y="${exam}" height="${homework}"/>
        </svg>
        <small>${i ? label : "今天"}</small></div>`;
    }).join("")}</div>
    <p class="hint">含未开始的考试，作业按预计截止时间统计。</p>`;
}

function courseProgress(progress, now) {
  const finished = [];
  const active = [];
  progress.forEach(({ id, name, total, done, tasks }) => {
    const label = `<span class="course-measure"><span class="course-name">${escapeHtml(name)}</span>
      <span class="ratio">${done}/${total} · ${Math.round(done / total * 100)}%</span>
      <progress value="${done}" max="${total}" aria-label="完成进度"></progress></span>`;
    if (!tasks.length) {
      finished.push(`<div class="finished" id="course-${id}" tabindex="-1">${label}</div>`);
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
  return `<header class="overview-heading"><h2>课程进度 <span class="overview-count">${progress.length} 门</span></h2>
      <button type="button" class="overview-link" data-overview-view="timeline">返回近期任务</button></header>
    <div class="course-details"><p class="progress-caption">已提交 / 总任务数</p>${active.join("")}</div>`;
}

const overviewExpanded = new Map();

function coursePreview(progress) {
  return `<section class="panel course-preview">
    <header class="overview-heading">
      <h2>课程进度 <span class="overview-count">${progress.length} 门</span></h2>
      <button type="button" class="overview-link" data-overview-view="progress">查看全部</button>
    </header>
    <ul class="course-preview-list">
      ${progress.slice(0, 4).map(({ id, name, done, total, tasks, late }) => {
        const pending = tasks.length - late;
        const detail = [pending ? `待处理 ${pending}` : "", late ? `过期 ${late}` : ""].filter(Boolean).join(" · ");
        return `<li>
          <button type="button" data-course-preview="${id}">
            <span class="preview-course-name">${escapeHtml(name)}</span>
            <span class="preview-course-ratio" aria-label="已交 ${done} 项，共 ${total} 项">${done} / ${total}</span>
            <progress value="${done}" max="${total}" aria-label="完成进度"></progress>
            <span class="preview-course-count">${detail || "已完成"}</span>
          </button>
        </li>`;
      }).join("")}
    </ul>
  </section>`;
}

function overviewWorkspace(tasks, progress, days, now) {
  const showProgress = state.overviewView === "progress";
  const visibleCount = tasks.filter(task => state.scope ? task[state.scope] : !task.late).length;
  const compactList = !showProgress && visibleCount < 4;
  const sidebar = showProgress ? "" : coursePreview(progress);
  return `<div class="overview-layout${compactList ? " short-agenda" : ""}">
    <section class="panel overview-workspace ${showProgress ? "progress" : "timeline"}" aria-label="${showProgress ? "课程详情" : "任务列表"}">
      ${showProgress ? courseProgress(progress, now) : timeline(tasks, now)}
    </section>
    <aside class="overview-sidebar" aria-label="概览统计">
      <section class="panel week-panel">${weekChart(days)}</section>
      ${sidebar}
    </aside>
  </div>`;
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
    container.innerHTML = `<div class="empty-state">暂无任务数据，请检查配置或点击「刷新数据」。</div>${recentChanges(state.meta)}`;
    return;
  }
  const { counts, tasks, days, progress } = summarizeTasks(items, now);
  const html = `${overviewMetrics(counts)}
    ${overviewWorkspace(tasks, progress, days, now)}
    ${recentChanges(state.meta)}`;
  // 定时更新时保留折叠状态和键盘焦点。
  for (const d of container.querySelectorAll("details[id]")) overviewExpanded.set(d.id, d.open);
  const focus = document.activeElement;
  const focusedLink = focus.closest(".task-row a");
  const linkGroup = focusedLink?.closest("details")?.id;
  const restore = focus.closest("summary")?.parentElement.id;
  container.innerHTML = html;
  for (const d of container.querySelectorAll("details")) {
    if (overviewExpanded.has(d.id)) d.open = overviewExpanded.get(d.id);
  }
  if (restore) document.getElementById(restore)?.querySelector("summary").focus({ preventScroll: true });
  if (focusedLink) {
    const group = document.getElementById(linkGroup) || container;
    [...group.querySelectorAll(".task-row a")].find(a => a.href === focusedLink.href)?.focus({ preventScroll: true });
  }
  if (focus.hasAttribute("data-overview-more")) {
    container.querySelector("[data-overview-more]")?.focus({ preventScroll: true });
  }
  if (focus.dataset.coursePreview !== undefined) {
    container.querySelector(`[data-course-preview="${focus.dataset.coursePreview}"]`)?.focus({ preventScroll: true });
  }
  if (focus.dataset.overviewView) {
    container.querySelector('[data-overview-view="' + focus.dataset.overviewView + '"]')?.focus({ preventScroll: true });
  }
  if (focus.dataset.report && !focus.isConnected) {
    container.querySelector("[data-report]")?.focus({ preventScroll: true });
  }
  if (focus.dataset.scope !== undefined) {
    container.querySelector(`[data-scope="${focus.dataset.scope || state.scope}"]`)?.focus({ preventScroll: true });
  }
}

function handleOverviewClick(event) {
  const course = event.target.closest("[data-course-preview]")?.dataset.coursePreview;
  const view = event.target.closest("[data-overview-view]")?.dataset.overviewView;
  if (course !== undefined || view) {
    state.overviewView = course !== undefined ? "progress" : view;
    state.scope = "";
    render();
    const detail = course !== undefined ? document.getElementById(`course-${course}`) : null;
    const workspace = document.querySelector(".overview-workspace");
    if (detail) detail.closest("details").open = true;
    const target = detail ? detail.querySelector("summary") || detail : workspace.querySelector(".overview-heading button");
    // 侧栏入口可能在屏幕下方，切换时让标题与选中的课程一起回到视野内。
    workspace.querySelector(".overview-heading").scrollIntoView({ block: "nearest" });
    target.focus();
    return;
  }
  if (event.target.closest("[data-overview-more]")) {
    state.overviewAllTasks = !state.overviewAllTasks;
    render();
    if (state.overviewAllTasks && event.detail === 0) {
      document.querySelectorAll(".agenda-title > a")[AGENDA_PREVIEW]?.focus();
    }
    return;
  }
  const button = event.target.closest("[data-scope]");
  if (!button) return;
  const scope = button.dataset.scope;
  if (scope === "homework" || scope === "exam" || scope === "upcoming") {
    resetFilters(scope === "upcoming" ? "upcoming" : "pending");
    selectTab(scope === "upcoming" ? "exam" : scope);
    document.querySelector(".tab.active").focus({ preventScroll: true });
  } else {
    const previous = state.scope;
    state.overviewView = "timeline";
    state.overviewAllTasks = false;
    state.scope = previous === scope ? "" : scope;
    render();
    if (!scope) document.querySelector(`.metric.${previous}`)?.focus({ preventScroll: true });
  }
}
