// 超星学习通 作业/考试看板 前端逻辑

const DEFAULT_SORT = "remaining";

const state = {
  tab: "homework",
  courses: [],
  homework: null,
  exam: null,
  listErrors: {},
  filters: {
    title: "",
    course: "",
    status: "",
    dateFrom: "",
    dateTo: "",
    sort: DEFAULT_SORT,
  },
};

const API_BASE = "api";

// ---------- 工具函数 ----------

function $(sel) {
  return document.querySelector(sel);
}

function parseTime(s) {
  if (!s) return null;
  const d = new Date(s.replace(/-/g, "/"));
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
    if (state.tab === "homework" && item.rawTime === "" && rawStatus.trim() === "未交") return "待交";
    if (state.tab === "exam" && ["未交", "未提交", "待做"].includes(rawStatus.trim())) return "待考";
  }
  if (!["待交", "待考"].includes(item.status) || !item.endTime) return item.status;
  const end = parseTime(item.endTime);
  return end && end.getTime() < now ? "已过期" : item.status;
}

function formatRemaining(item) {
  const status = effectiveStatus(item);
  if (status === "已交") return { text: "已提交", cls: "" };
  if (!item.endTime) {
    return { text: status === "已过期" ? "已过期" : "无截止时间", cls: status === "已过期" ? "late" : "" };
  }
  const endTime = item.endTime;
  const end = parseTime(endTime);
  if (!end) return { text: endTime, cls: "" };
  const diff = end.getTime() - Date.now();
  const abs = Math.abs(diff);
  const days = Math.floor(abs / 86400000);
  const hours = Math.floor((abs % 86400000) / 3600000);
  const minutes = Math.floor((abs % 3600000) / 60000);

  if (diff < 0) {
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
    throw new Error(`服务返回了非 JSON 响应（HTTP ${resp.status}）`);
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
    state[tab] = items;
    delete state.listErrors[tab];
  } catch (error) {
    state.listErrors[tab] = error.message;
  }
  if (state.tab === tab) {
    render();
  } else {
    renderCourseFilter();
  }
}

async function loadMeta() {
  const meta = await api(`${API_BASE}/meta`);
  const ts = meta.homeworkUpdatedAt || meta.examUpdatedAt;
  if (ts) {
    const prefix = meta.partial ? "部分更新：" : "最后更新：";
    $("#lastUpdate").textContent = prefix + ts.replace("T", " ").slice(0, 16);
    $("#lastUpdate").title = meta.partial ? (meta.errors || []).join("\n") : "";
  }
}

// ---------- 渲染 ----------

function renderCourseFilter() {
  const names = new Set();
  [...(state.homework ?? []), ...(state.exam ?? [])].forEach((it) => names.add(it.courseName));
  const sel = $("#filterCourse");
  const cur = sel.value;
  sel.innerHTML = '<option value="">全部课程</option>';
  [...names].sort().forEach((n) => {
    const opt = document.createElement("option");
    opt.value = n;
    opt.textContent = n;
    sel.appendChild(opt);
  });
  sel.value = cur;
}

function renderStatusFilter() {
  const statuses = state.tab === "homework"
    ? [["待交", "待交"], ["已交", "已交"], ["已过期", "已过期"]]
    : [["待考", "待考"], ["已交", "已交"], ["已过期", "已过期"]];
  const select = $("#filterStatus");
  const allowed = new Set(statuses.map(([value]) => value));
  if (state.filters.status && !allowed.has(state.filters.status)) {
    state.filters.status = "";
  }
  select.innerHTML = '<option value="">全部状态</option>';
  statuses.forEach(([value, label]) => {
    const option = document.createElement("option");
    option.value = value;
    option.textContent = label;
    select.appendChild(option);
  });
  select.value = state.filters.status;
}

function getCurrentList() {
  return state.tab === "homework" ? state.homework : state.exam;
}

function urgencyGroup(item, now) {
  const status = effectiveStatus(item, now);
  if (status === "已交") return 3;
  if (status === "已过期") return 2;
  return parseTime(item.endTime) ? 0 : 1;
}

function applyFilters(list) {
  const f = state.filters;
  const now = Date.now();
  const titleQuery = f.title.trim().toLowerCase();
  return list.filter((it) => {
    if (f.course && it.courseName !== f.course) return false;
    if (f.status && effectiveStatus(it) !== f.status) return false;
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
      const difference = urgencyGroup(a, now) - urgencyGroup(b, now);
      if (difference) return difference;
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
  renderCourseFilter();
  const container = $("#listContainer");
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
  const list = applyFilters(items);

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

  container.innerHTML = list
    .map((it) => {
      const rem = formatRemaining(it);
      const status = effectiveStatus(it);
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
              <span class="remaining ${rem.cls}">${rem.text}</span>
              <span class="deadline">${deadlineLabel}：${status === "已过期" && !it.endTime ? "时间未提供" : formatDeadline(it.endTime ? escapeHtml(it.endTime) : "")}</span>
            </div>
          </div>
          ${statusTextToBadge(status)}
        </div>
      `;
    })
    .join("");
}

// ---------- 刷新 ----------

let refreshToastTimer;

async function doRefresh() {
  const btn = $("#btnRefresh");
  const container = $("#listContainer");
  const toast = $("#refreshToast");
  clearTimeout(refreshToastTimer);
  toast.classList.remove("is-visible");
  toast.textContent = "";
  btn.disabled = true;
  btn.textContent = "正在抓取…";

  try {
    const res = await api(`${API_BASE}/refresh`, { method: "POST" });
    if (!res.ok) {
      container.innerHTML = `<div class="empty-state">❌ ${escapeHtml(res.error)}</div>`;
      // 若是登录态失效，弹出配置
      if (res.error && res.error.includes("登录态")) {
        openSetup();
      }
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
        $("#lastUpdate").textContent = "数据已抓取，部分页面信息加载失败";
      } else if (!res.partial && !res.errors?.length) {
        toast.textContent = "✓ 更新完成";
        toast.classList.add("is-visible");
        refreshToastTimer = setTimeout(() => toast.classList.remove("is-visible"), 3000);
      }
    }
  } catch (e) {
    container.innerHTML = `<div class="empty-state">❌ 请求失败：${escapeHtml(e.message)}</div>`;
  } finally {
    btn.disabled = false;
    btn.textContent = "刷新数据";
  }
}

// ---------- 配置向导 ----------

function openSetup() {
  $("#setupModal").classList.remove("hidden");
  loadConfigStatus();
}

function closeSetup() {
  $("#setupModal").classList.add("hidden");
}

async function loadConfigStatus() {
  const cfg = await api(`${API_BASE}/config`);
  $("#onboardBanner").classList.toggle("hidden", cfg.hasCookie);
  $("#cookieStatus").textContent = cfg.hasCookie
    ? "✅ 已配置 Cookie"
    : "⚠️ 尚未配置 Cookie";
}

async function saveCookie() {
  const cookie = $("#cookieInput").value.trim();
  if (!cookie) {
    $("#cookieStatus").textContent = "⚠️ 请先粘贴 Cookie";
    return;
  }
  const res = await api(`${API_BASE}/config/cookie`, {
    method: "POST",
    body: JSON.stringify({ cookie }),
  });
  if (res.ok) {
    $("#cookieStatus").textContent = res.loginValid
      ? "✅ 保存成功，登录态有效"
      : "⚠️ 已保存，但登录态验证未通过，请检查 Cookie 是否完整";
    loadConfigStatus();
  } else {
    $("#cookieStatus").textContent = "❌ " + (res.error || "保存失败");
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

function bindEvents() {
  bindFloatingFilters();
  $("#btnTheme").addEventListener("click", toggleTheme);
  document.querySelectorAll(".tab").forEach((tab) => {
    tab.addEventListener("click", () => {
      state.tab = tab.dataset.tab;
      document.querySelectorAll(".tab").forEach((t) => t.classList.remove("active"));
      tab.classList.add("active");
      renderStatusFilter();
      render();
    });
  });

  $("#btnRefresh").addEventListener("click", doRefresh);
  $("#btnGoSetup").addEventListener("click", openSetup);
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
  $("#filterStatus").addEventListener("change", (e) => {
    state.filters.status = e.target.value;
    render();
  });
  $("#filterDateFrom").addEventListener("change", (e) => {
    state.filters.dateFrom = e.target.value;
    render();
  });
  $("#filterDateTo").addEventListener("change", (e) => {
    state.filters.dateTo = e.target.value;
    render();
  });
  $("#filterSort").addEventListener("change", (e) => {
    state.filters.sort = e.target.value;
    render();
  });
  $("#btnClearFilter").addEventListener("click", () => {
    state.filters = { title: "", course: "", status: "", dateFrom: "", dateTo: "", sort: DEFAULT_SORT };
    $("#filterTitle").value = "";
    $("#filterCourse").value = "";
    $("#filterStatus").value = "";
    $("#filterDateFrom").value = "";
    $("#filterDateTo").value = "";
    $("#filterSort").value = DEFAULT_SORT;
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
  const source = new URLSearchParams(window.location.hash.slice(1)).get("from");
  if (source === "inochi") {
    $("#homeLink").href = "https://inochi.top/";
  }

  const savedTheme = localStorage.getItem("theme");
  const preferredTheme = window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  applyTheme(savedTheme || preferredTheme);
  bindEvents();
  $("#filterSort").value = state.filters.sort;
  renderStatusFilter();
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
    $("#lastUpdate").textContent = "部分页面信息加载失败";
  }
}

init();
