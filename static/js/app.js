// 超星学习通 作业/考试看板 前端逻辑

const DEFAULT_SORT = "remaining";

const defaultFilters = () => ({
  title: "", course: "", status: "", dateFrom: "", dateTo: "", sort: DEFAULT_SORT, quick: "",
});

const state = {
  tab: "overview",
  courses: [],
  homework: null,
  exam: null,
  listErrors: {},
  filters: defaultFilters(),
  scope: "",
  meta: null,
  pageError: "",
};

const API_BASE = "api";

// ---------- 工具函数 ----------

function $(sel) {
  return document.querySelector(sel);
}

function parseTime(s) {
  if (!s) return null;
  const d = new Date(s.replace(" ", "T"));
  return isNaN(d.getTime()) ? null : d;
}

function formatDeadline(s) {
  return s || "未设置";
}

function effectiveStatus(item, now = Date.now()) {
  const rawStatus = item.rawStatus || "";
  if (["待批阅", "待批改", "已完成", "已提交", "已批阅", "已批改"].some((value) => rawStatus.includes(value))) {
    return "已交";
  }
  if (item.status === "已过期" && !item.deadlineExpired && !item.endTime && !item.rawTime) {
    // Correct ambiguous records produced by the previous missing-time heuristic.
    if (item.type === "homework" && item.rawTime === "" && rawStatus.trim() === "未交") return "待交";
    if (item.type === "exam" && ["未交", "未提交", "待做"].includes(rawStatus.trim())) return "待考";
  }
  if (!["待交", "待考", "未开始"].includes(item.status)) return item.status;
  const end = parseTime(item.endTime);
  if (end && end <= now) return "已过期";
  if (item.type === "exam") {
    const start = parseTime(item.startTime);
    if (start) return start > now ? "未开始" : "待考";
    // 旧缓存中官网的「未开始」曾被归为「待考」。
    if (/未开始|未开考|尚未开放/.test(rawStatus)) return "未开始";
  }
  return item.status;
}

function examOpening(item, status) {
  if (item.type !== "exam") return "";
  const start = item.startTime ? "开考 " + item.startTime : "";
  const hint = ["未开始", "待考"].includes(status) ? item.examHint : "";
  return [start, hint].filter(Boolean).join(" · ");
}

function formatRemaining(item, now) {
  const status = effectiveStatus(item, now);
  if (status === "已交") return { text: "已提交", cls: "" };
  if (status === "未开始") {
    const start = parseTime(item.startTime);
    if (!start) return { text: "开考时间未公布", cls: "upcoming" };
    const mins = Math.floor((start - now) / 60000);
    const hours = Math.floor(mins / 60);
    const duration = hours >= 24 ? `${Math.floor(hours / 24)} 天 ${hours % 24} 小时`
      : hours ? `${hours} 小时 ${mins % 60} 分钟` : mins ? `${mins} 分钟` : "不足 1 分钟";
    return { text: "距开考 " + duration, cls: "upcoming" };
  }
  if (!item.endTime) {
    return { text: status === "已过期" ? "已过期" : "无截止时间", cls: status === "已过期" ? "late" : "" };
  }
  const endTime = item.endTime;
  const end = parseTime(endTime);
  if (!end) return { text: endTime, cls: "" };
  const diff = end.getTime() - now;
  const abs = Math.abs(diff);
  if (abs < 60000) return diff > 0 ? { text: "不足 1 分钟", cls: "soon" } : { text: "刚刚过期", cls: "late" };
  const days = Math.floor(abs / 86400000);
  const hours = Math.floor((abs % 86400000) / 3600000);
  const minutes = Math.floor((abs % 3600000) / 60000);

  if (diff <= 0) {
    // 已过期
    if (days > 0) return { text: `已过期 ${days} 天`, cls: "late" };
    if (hours > 0) return { text: `已过期 ${hours} 小时`, cls: "late" };
    return { text: `已过期 ${minutes} 分钟`, cls: "late" };
  }

  if (days > 7) return { text: `剩余 ${days} 天`, cls: "" };
  if (days > 0) return { text: `剩余 ${days} 天 ${hours} 小时`, cls: "soon" };
  if (hours > 0) return { text: `剩余 ${hours} 小时`, cls: "soon" };
  return { text: `剩余 ${minutes} 分钟`, cls: "soon" };
}

function statusTextToBadge(status) {
  const safeStatus = escapeHtml(status);
  return `<span class="badge badge-${safeStatus}">${safeStatus}</span>`;
}

function escapeHtml(s) {
  return String(s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function safeTaskUrl(value) {
  try {
    const url = new URL(value, window.location.origin);
    return ["http:", "https:"].includes(url.protocol) ? url.href : "#";
  } catch {
    return "#";
  }
}

function courseUrl(item) {
  const course = state.courses.find((entry) =>
    String(entry.courseId) === String(item.courseId) &&
    String(entry.classId) === String(item.classId)
  );
  const courseId = String(course?.courseId ?? "");
  const classId = String(course?.classId ?? "");
  const cpi = String(course?.cpi ?? "");
  if (![courseId, classId, cpi].every((value) => /^\d+$/.test(value))) return "";

  const url = new URL("https://mooc1.chaoxing.com/mooc-ans/visit/stucoursemiddle");
  url.search = new URLSearchParams({
    courseid: courseId, clazzid: classId, vc: "1", cpi, ismooc2: "1", v: "2",
  });
  return url.href;
}

// ---------- API ----------

async function api(path, options = {}) {
  const resp = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const contentType = resp.headers.get("content-type") || "";
  if (!contentType.includes("application/json")) {
    const reason = {
      401: "主站需要重新登录，请刷新页面后登录",
      403: "当前入口没有访问权限，请通过主站登录",
      502: "网关未收到看板服务的有效响应，请检查服务是否运行或稍后重试",
      503: "看板服务暂时不可用，请稍后重试",
      504: "网关等待超时，请稍后查看更新时间",
    }[resp.status] || "服务响应异常，请刷新页面后重试";
    throw new Error(`${reason}（HTTP ${resp.status}）`);
  }
  return resp.json();
}

async function loadCourses() {
  state.courses = await api(`${API_BASE}/courses`);
  if (getCurrentList()?.length) render();
}

async function loadData(tab) {
  try {
    const items = await api(`${API_BASE}/${tab}`);
    if (!Array.isArray(items)) throw new Error(items?.error || "服务返回的列表格式不正确");
    state[tab] = items.map(item => ({ ...item, type: tab }));
    delete state.listErrors[tab];
  } catch (error) {
    state.listErrors[tab] = error.message;
  }
  renderCourseFilter();
  if (state.tab === tab || state.tab === "overview") render();
}

async function loadMeta() {
  state.meta = await api(`${API_BASE}/meta`);
  state.pageError = "";
  updateAge();
  if (state.tab === "overview") render();
}

function updateAge() {
  const meta = state.meta;
  const ts = meta?.homeworkUpdatedAt || meta?.examUpdatedAt;
  const button = $("#lastUpdate");
  const minutes = Math.max(0, Math.floor((Date.now() - Date.parse(ts)) / 60000));
  const age = !Number.isFinite(minutes) ? "尚未抓取数据" : minutes < 1 ? "刚刚更新"
    : minutes < 60 ? `${minutes} 分钟前更新`
    : minutes < 1440 ? `${Math.floor(minutes / 60)} 小时前更新`
    : `${Math.floor(minutes / 1440)} 天前更新`;
  const warning = meta?.partial ? "部分课程未更新" : minutes >= 720 ? "数据可能已过时" : "";
  button.textContent = state.pageError || [age, warning].filter(Boolean).join(" · ");
  button.title = [state.pageError, ts?.replace("T", " ").slice(0, 19), ...(meta?.errors || [])]
    .filter(Boolean).join("\n") || age;
}

// ---------- 渲染 ----------

function renderCourseFilter() {
  const names = new Set();
  [...(state.homework ?? []), ...(state.exam ?? [])].forEach((it) => names.add(it.courseName));
  const sel = $("#filterCourse");
  const cur = state.filters.course;
  sel.innerHTML = '<option value="">全部课程</option>';
  [...names].sort().forEach((n) => {
    const opt = document.createElement("option");
    opt.value = n;
    opt.textContent = n;
    sel.appendChild(opt);
  });
  if (cur && names.has(cur)) sel.value = cur;
  else if (state.homework && state.exam) state.filters.course = "";
}

function localDate(now, offset) {
  const date = dayStart(now, offset);
  const two = n => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${two(date.getMonth() + 1)}-${two(date.getDate())}`;
}

const OPEN_OR_UPCOMING = "待考及未开始";

function quickFields(quick, tab, now) {
  const dated = quick === "today" || quick === "week";
  let status = "";
  if (quick && tab === "homework") status = "待交";
  if (quick && tab === "exam") {
    status = quick === "upcoming" ? "未开始" : quick === "pending" ? "待考" : OPEN_OR_UPCOMING;
  }
  return {
    status,
    dateFrom: dated ? localDate(now, 0) : "",
    dateTo: dated ? localDate(now, quick === "week" ? 6 : 0) : "",
  };
}

// null 表示自定义条件。无截止时间还需检查任务本身，不能由两个空日期推断。
function inferQuick(filters, tab, now) {
  if (tab === "exam" && filters.status === "未开始" && !filters.dateFrom && !filters.dateTo) return "upcoming";
  for (const quick of ["", "pending", "today", "week"]) {
    const fields = quickFields(quick, tab, now);
    if (Object.keys(fields).every(key => filters[key] === fields[key])) return quick;
  }
  return null;
}

function filterControl(key) {
  return $("#filter" + key[0].toUpperCase() + key.slice(1));
}

function syncQuickFilters(now) {
  const f = state.filters;
  if (f.quick !== null) Object.assign(f, quickFields(f.quick, state.tab, now));
  for (const key of ["status", "dateFrom", "dateTo"]) {
    const field = filterControl(key);
    if (field.value !== f[key]) field.value = f[key];
  }
  document.querySelectorAll("[data-quick]").forEach(button => {
    button.setAttribute("aria-pressed", String(f.quick === button.dataset.quick));
  });
}

function renderStatusFilter() {
  const exam = state.tab === "exam";
  const statuses = exam ? ["待考", "未开始", OPEN_OR_UPCOMING, "已交", "已过期"] : ["待交", "已交", "已过期"];
  $('[data-quick="upcoming"]').hidden = !exam;
  $('[data-quick="pending"]').textContent = exam ? "待考" : "未完成";
  const select = $("#filterStatus");
  const f = state.filters;
  if (!exam && (f.quick === "upcoming" || f.status === "未开始")) {
    f.status = "";
    f.quick = inferQuick(f, state.tab, Date.now());
  } else if (f.status && !statuses.includes(f.status)) {
    f.status = exam ? "待考" : "待交";
  }
  select.innerHTML = '<option value="">全部状态</option>';
  statuses.forEach(value => {
    const option = document.createElement("option");
    option.value = value;
    option.textContent = value;
    select.appendChild(option);
  });
  select.value = state.filters.status;
}

function getCurrentList() {
  return state[state.tab];
}

function urgencyGroup(item, now) {
  const status = effectiveStatus(item, now);
  if (status === "已交") return 4;
  if (status === "已过期") return 3;
  if (status === "未开始") return 2;
  return parseTime(item.endTime) ? 0 : 1;
}

function applyFilters(list, now, f = state.filters) {
  const titleQuery = f.title.trim().toLowerCase();
  return list.filter((it) => {
    if (f.course && it.courseName !== f.course) return false;
    const status = effectiveStatus(it, now);
    if (f.status === OPEN_OR_UPCOMING) {
      if (status !== "待考" && status !== "未开始") return false;
    } else if (f.status && status !== f.status) return false;
    if (f.quick === "undated" && parseTime(it.endTime)) return false;
    if (f.dateFrom) {
      const t = parseTime(it.endTime);
      if (!t || t < new Date(f.dateFrom + "T00:00:00")) return false;
    }
    if (f.dateTo) {
      const t = parseTime(it.endTime);
      if (!t || t > new Date(f.dateTo + "T23:59:59")) return false;
    }
    return !titleQuery || String(it.title ?? "").toLowerCase().includes(titleQuery);
  }).sort((a, b) => {
    if (f.sort === "course") return (a.courseName || "").localeCompare(b.courseName || "");
    if (f.sort === "remaining") {
      const group = urgencyGroup(a, now);
      const difference = group - urgencyGroup(b, now);
      if (difference) return difference;
      if (group === 2) {
        const opening = (parseTime(a.startTime) ?? Infinity) - (parseTime(b.startTime) ?? Infinity);
        if (opening) return opening;
      }
    }
    const ta = parseTime(a.endTime);
    const tb = parseTime(b.endTime);
    if (!ta && !tb) return 0;
    if (!ta) return 1;
    if (!tb) return -1;
    return ta - tb;
  });
}

function render() {
  const now = Date.now();
  const container = $("#listContainer");
  if (state.tab === "overview") return renderOverview(container, now);
  syncQuickFilters(now);
  const items = getCurrentList();
  const loadError = state.listErrors[state.tab];
  if (loadError) {
    container.innerHTML = `<div class="empty-state">列表加载失败：${escapeHtml(loadError)}。请重新加载页面。</div>`;
    return;
  }
  if (items === null) {
    container.innerHTML = '<div class="loading-tip">正在加载列表…</div>';
    return;
  }
  const list = applyFilters(items, now);

  if (list.length === 0) {
    let message = "没有符合筛选条件的任务 🎉";
    if (items.length === 0) {
      message = "暂无数据。点击右上角「刷新数据」抓取，或先完成配置。";
    } else if (state.filters.title.trim()) {
      message = "没有匹配的标题。试试其他关键词，或调整筛选条件。";
    }
    container.innerHTML = `<div class="empty-state">${message}</div>`;
    return;
  }

  const focused = container.contains(document.activeElement) ? document.activeElement.href : null;
  container.innerHTML = list
    .map((it) => {
      const rem = formatRemaining(it, now);
      const status = effectiveStatus(it, now);
      const opening = examOpening(it, status);
      const deadlineLabel = it.endTimeEstimated || (state.tab === "homework" && it.endTime)
        ? "预计截止"
        : "截止";
      const taskUrl = safeTaskUrl(it.url);
      const courseLink = courseUrl(it);
      const courseName = escapeHtml(it.courseName);
      return `
        <div class="item">
          <div class="item-main">
            <div class="item-title">
              <a href="${escapeHtml(taskUrl)}" target="_blank" rel="noopener noreferrer">${escapeHtml(it.title)}</a>
            </div>
            <div class="item-course">📖 ${courseLink ? `<a href="${escapeHtml(courseLink)}" target="_blank" rel="noopener noreferrer" title="打开学习通课程">${courseName}</a>` : courseName}</div>
            <div class="item-time">
              <span class="remaining ${rem.cls}">${escapeHtml(rem.text)}</span>
              ${opening ? `<span class="deadline">${escapeHtml(opening)}</span>` : ""}
              <span class="deadline">${deadlineLabel}：${status === "已过期" && !it.endTime ? "时间未提供" : formatDeadline(it.endTime ? escapeHtml(it.endTime) : "")}</span>
            </div>
          </div>
          ${statusTextToBadge(status)}
        </div>
      `;
    })
    .join("");
  if (focused) {
    [...container.querySelectorAll("a")].find(a => a.href === focused)?.focus({ preventScroll: true });
  }
}

// ---------- 刷新 ----------

let refreshToastTimer;

async function doRefresh() {
  const btn = $("#btnRefresh");
  const error = $("#refreshError");
  error.hidden = true;
  const toast = $("#refreshToast");
  clearTimeout(refreshToastTimer);
  toast.classList.remove("is-visible");
  toast.textContent = "";
  btn.disabled = true;
  btn.textContent = "正在抓取…";

  try {
    const res = await api(`${API_BASE}/refresh`, { method: "POST" });
    if (!res.ok) {
      error.hidden = false;
      error.textContent = res.error || "刷新失败";
      if (res.code === "LOGIN_REQUIRED" || res.loginValid === false) openSetup(error.textContent);
    } else {
      if (res.errors && res.errors.length) {
        alert("部分课程抓取失败：\n" + res.errors.join("\n"));
      }
      const results = await Promise.allSettled([
        loadData("homework"),
        loadData("exam"),
        loadCourses(),
        loadMeta(),
      ]);
      if (results.some((result) => result.status === "rejected") || Object.keys(state.listErrors).length) {
        state.pageError = "数据已抓取，部分页面信息加载失败";
        updateAge();
      } else if (!res.partial && !res.errors?.length) {
        toast.textContent = "✓ 更新完成";
        toast.classList.add("is-visible");
        refreshToastTimer = setTimeout(() => toast.classList.remove("is-visible"), 3000);
      }
    }
  } catch (e) {
    error.hidden = false;
    error.textContent = "请求失败：" + e.message;
  } finally {
    btn.disabled = false;
    btn.textContent = "刷新数据";
  }
}

// ---------- 配置向导 ----------

let setupTrigger;

function openSetup(message = "") {
  setupTrigger = document.activeElement;
  $("#loginNotice").hidden = !message;
  $("#loginNotice").textContent = message;
  $("#setupModal").classList.remove("hidden");
  $("#btnCloseModal").focus();
}

function closeSetup() {
  $("#cookieInput").value = "";
  $("#setupModal").classList.add("hidden");
  setupTrigger?.focus();
}

async function loadConfigStatus() {
  const cfg = await api(`${API_BASE}/config`);
  $("#onboardBanner").classList.toggle("hidden", cfg.hasCookie);
  $("#cookieStatus").textContent = cfg.hasCookie ? "已保存 Cookie" : "尚未配置 Cookie";
}

async function saveCookie() {
  const cookie = $("#cookieInput").value.trim();
  if (!cookie) {
    $("#cookieStatus").textContent = "⚠️ 请先粘贴 Cookie";
    return;
  }
  const button = $("#btnSaveCookie");
  const status = $("#cookieStatus");
  button.disabled = true;
  $("#cookieInput").disabled = true;
  status.textContent = "正在验证课程访问权限…";
  try {
    const res = await api(`${API_BASE}/config/cookie`, {
      method: "POST",
      body: JSON.stringify({ cookie }),
    });
    if (!res.ok) {
      status.textContent = res.error || "保存失败，请重试";
      return;
    }
    $("#cookieInput").value = "";
    $("#onboardBanner").classList.add("hidden");
    $("#refreshError").hidden = true;
    $("#loginNotice").hidden = true;
    status.textContent = "已验证并保存。关闭设置后请刷新数据。";
  } catch (error) {
    status.textContent = error.message;
  } finally {
    button.disabled = false;
    $("#cookieInput").disabled = false;
  }
}

// ---------- 事件绑定 ----------

function bindFloatingFilters() {
  const mobile = window.matchMedia("(max-width: 720px)");
  const slot = $("#filterSlot");
  const fields = $("#filters");
  const floating = $("#floatingFilters");
  const panel = $("#filterPanel");
  const trigger = $("#btnFloatingFilters");
  const close = $("#btnCloseFilters");
  let frame = 0;
  let isFloating = false;

  function setOpen(open) {
    panel.inert = !open;
    floating.classList.toggle("is-open", open);
    trigger.setAttribute("aria-expanded", String(open));
  }

  function update() {
    frame = 0;
    const box = slot.getBoundingClientRect();
    const shouldFloat = mobile.matches && box.height > 0 && box.bottom <= 0;
    if (shouldFloat === isFloating) return;
    isFloating = shouldFloat;

    if (isFloating) {
      slot.style.height = `${box.height}px`;
      slot.classList.remove("is-returning");
      const hadFocus = fields.contains(document.activeElement);
      panel.append(fields);
      trigger.inert = false;
      floating.classList.add("is-active");
      if (hadFocus) trigger.focus({ preventScroll: true });
    } else {
      const focusWasFloating = floating.contains(document.activeElement);
      setOpen(false);
      if (focusWasFloating) slot.focus({ preventScroll: true });
      trigger.inert = true;
      floating.classList.remove("is-active");
      slot.append(fields);
      slot.style.height = "";
      if (mobile.matches) slot.classList.add("is-returning");
    }
  }

  function scheduleUpdate() {
    if (!frame) frame = window.requestAnimationFrame(update);
  }

  function closePanel() {
    setOpen(false);
    trigger.focus({ preventScroll: true });
  }

  trigger.addEventListener("click", () => {
    if (panel.inert) {
      setOpen(true);
      close.focus({ preventScroll: true });
    } else {
      closePanel();
    }
  });
  close.addEventListener("click", closePanel);
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !panel.inert) closePanel();
  });
  window.addEventListener("scroll", scheduleUpdate, { passive: true });
  window.addEventListener("resize", scheduleUpdate);
  mobile.addEventListener("change", scheduleUpdate);
  const observer = new ResizeObserver(scheduleUpdate);
  observer.observe(slot);
  observer.observe(document.body);
  scheduleUpdate();
}

function resetFilters(quick = "") {
  state.filters = defaultFilters();
  state.filters.quick = quick;
  for (const [key, value] of Object.entries(state.filters)) {
    if (key === "quick") continue;
    const field = filterControl(key);
    field.value = value;
  }
}

function selectTab(tab) {
  state.tab = tab;
  state.scope = "";
  document.querySelectorAll(".tab").forEach(button => {
    const active = button.dataset.tab === tab;
    button.classList.toggle("active", active);
    button.setAttribute("aria-pressed", String(active));
  });
  $("#filterSlot").hidden = tab === "overview";
  if (tab !== "overview") renderStatusFilter();
  render();
}

function bindEvents() {
  bindFloatingFilters();
  $("#btnTheme").addEventListener("click", toggleTheme);
  $("#lastUpdate").addEventListener("click", e => alert(e.currentTarget.title));
  document.querySelectorAll(".tab").forEach(tab => {
    tab.addEventListener("click", () => selectTab(tab.dataset.tab));
  });
  $(".quick").addEventListener("click", e => {
    const button = e.target.closest("[data-quick]");
    if (!button) return;
    const f = state.filters;
    f.quick = f.quick === button.dataset.quick ? "" : button.dataset.quick;
    render();
  });
  $("#listContainer").addEventListener("click", handleOverviewClick);

  $("#btnRefresh").addEventListener("click", doRefresh);
  $("#btnGoSetup").addEventListener("click", () => openSetup());
  $("#btnSettings").addEventListener("click", () => openSetup());
  document.addEventListener("keydown", event => {
    if (event.key === "Escape" && !$("#setupModal").classList.contains("hidden")) closeSetup();
  });
  $("#btnCloseModal").addEventListener("click", closeSetup);
  $("#btnSaveCookie").addEventListener("click", saveCookie);

  $("#filterTitle").addEventListener("input", (e) => {
    state.filters.title = e.target.value;
    render();
  });
  $("#filterCourse").addEventListener("change", (e) => {
    state.filters.course = e.target.value;
    render();
  });
  for (const key of ["status", "dateFrom", "dateTo"]) {
    const field = filterControl(key);
    field.addEventListener("change", () => {
      state.filters[key] = field.value;
      state.filters.quick = inferQuick(state.filters, state.tab, Date.now());
      render();
    });
  }
  $("#filterSort").addEventListener("change", (e) => {
    state.filters.sort = e.target.value;
    render();
  });
  $("#btnClearFilter").addEventListener("click", () => {
    resetFilters();
    render();
  });
}

function applyTheme(theme) {
  const value = theme === "dark" ? "dark" : "light";
  document.documentElement.dataset.theme = value;
  const themeButton = $("#btnTheme");
  const label = value === "dark" ? "切换到浅色主题" : "切换到深色主题";
  themeButton.title = label;
  themeButton.setAttribute("aria-label", label);
}

function toggleTheme() {
  const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  localStorage.setItem("theme", next);
  applyTheme(next);
}

// ---------- 初始化 ----------

async function init() {
  const savedTheme = localStorage.getItem("theme");
  const preferredTheme = window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  applyTheme(savedTheme || preferredTheme);
  bindEvents();
  $("#filterSort").value = state.filters.sort;
  function tick() {
    if (document.hidden) return;
    updateAge();
    render();
  }
  setInterval(tick, 60000);
  document.addEventListener("visibilitychange", tick);
  const refreshButton = $("#btnRefresh");
  refreshButton.disabled = true;
  const results = await Promise.allSettled([
    loadData("homework"),
    loadData("exam"),
    loadCourses(),
    loadConfigStatus(),
    loadMeta(),
  ]);
  refreshButton.disabled = false;
  if (results.some((result) => result.status === "rejected")) {
    state.pageError = "部分页面信息加载失败";
    updateAge();
  }
}

if (typeof document !== "undefined") init();
