// The server decides whether a request may run. The browser only displays its remaining time.
let refreshGuard = {};
let guardReceivedAt = 0;
let guardTimer;
let refreshChannel;
let statusSequence = 0;

const guardLabels = {
  SELECTION_CANCELLED: "课程选择已取消或超时",
  OK: "更新完成", PARTIAL: "部分更新", CAPTCHA_REQUIRED: "需要完成安全验证",
  RATE_LIMITED: "学习通暂时限制了访问", ACCESS_DENIED: "学习通拒绝了访问",
  NETWORK_ERROR: "网络连接失败", LOGIN_REQUIRED: "需要重新登录",
  STATE_ERROR: "无法读取刷新保护记录", INTERRUPTED: "上次刷新中断",
};

function guardCountdown(seconds) {
  if (seconds < 60) return seconds + "s";
  if (seconds >= 86400) return Math.ceil(seconds / 86400) + "天";
  if (seconds >= 3600) return Math.floor(seconds / 3600) + "h" + Math.floor(seconds % 3600 / 60) + "m";
  return Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0");
}

function guardTimes(guard, elapsedMs) {
  const left = seconds => Math.max(0, Math.ceil((seconds || 0) - Math.max(0, elapsedMs) / 1000));
  return { full: left(guard.remaining), retry: left(guard.retryRemaining ?? guard.remaining) };
}

function showGuardDialog() {
  if (!refreshGuard.manual || $("#setupModal").open) return;
  const dialog = $("#guardDialog");
  $("#refreshReport").close();
  $("#guardHeading").textContent = guardLabels[refreshGuard.code];
  $("#guardExplanation").textContent = refreshGuard.code === "CAPTCHA_REQUIRED"
    ? "学习通要求额外验证。请在官网完成验证，再回到这里重新检查。"
    : "请在学习通官网确认当前账号可以查看相关课程、作业和考试，再重新检查。";
  if (!dialog.open) dialog.showModal();
}

function applyRefreshGuard(guard) {
  if (!guard) return;
  refreshGuard = guard;
  guardReceivedAt = Date.now();
  const { code, manual } = guard;
  if (!manual) $("#guardDialog").close();
  $("#guardDetails").hidden = !manual;
  $("#guardTitle").textContent = guardLabels[code] || "";
  $("#guardText").textContent = ({
    CAPTCHA_REQUIRED: "刷新已暂停，请先前往学习通完成验证。已保留原有缓存。",
    ACCESS_DENIED: "刷新已暂停，请检查账号及课程访问权限。已保留原有缓存。",
    RATE_LIMITED: "已停止刷新并保留原有缓存。倒计时结束后可手动刷新。",
    STATE_ERROR: "请检查 data/refresh_state.json 及数据目录的读写权限。",
    INTERRUPTED: "已保留本地数据，请稍后手动刷新。",
  })[code] || "";
  updateRefreshControls();
}

function updateRefreshControls() {
  clearTimeout(guardTimer);
  const { code, manual } = refreshGuard;
  const { full, retry } = guardTimes(refreshGuard, Date.now() - guardReceivedAt);
  const limited = code === "RATE_LIMITED";
  const unavailable = code === "STATE_ERROR";
  const banner = manual || unavailable || (full && (limited || code === "INTERRUPTED"));
  $("#guardBanner").hidden = refreshing || !banner;
  $("#guardTimer").textContent = full && !manual ? "剩余 " + guardCountdown(full) : "";
  const btn = $("#btnRefresh");
  const retryBtn = $("#retryFailed");
  btn.disabled = refreshing || unavailable || (!manual && full > 0);
  if (!refreshing) {
    btn.textContent = manual ? "查看限制" : full ? (full < 3600 ? "刷新 " : "") + guardCountdown(full) : "刷新数据";
    btn.title = manual || unavailable ? guardLabels[code] : full
      ? "为避免频繁访问学习通，请在 " + full + " 秒后刷新" : "刷新学习通数据";
  }
  retryBtn.disabled = refreshing || manual || unavailable || retry > 0;
  retryBtn.textContent = "仅重试失败项" + (retry && !manual ? " · " + guardCountdown(retry) : "");
  const recheck = $("#guardRecheck");
  recheck.disabled = refreshing || full > 0;
  recheck.textContent = (code === "CAPTCHA_REQUIRED" ? "我已完成验证，重新检查" : "我已检查权限，重新检查")
    + (full ? " · " + guardCountdown(full) : "");
  if (!refreshing && (full || retry)) guardTimer = setTimeout(updateRefreshControls, 1000);
}

async function syncRefreshStatus() {
  if (refreshing) return;
  const sequence = ++statusSequence;
  try {
    const job = await api(API_BASE + "/refresh/status", { cache: "no-store" });
    if (sequence !== statusSequence || refreshing) return;
    if (job.running) {
      doRefresh(false, job);
      return;
    }
    applyRefreshGuard(job.guard);
  } catch {
    // Keep the last known countdown. The server still validates every request.
  } finally {
    if (!refreshing) updateRefreshControls();
  }
}

function bindRefreshGuard() {
  $("#guardDetails").addEventListener("click", showGuardDialog);
  $("#guardRecheck").addEventListener("click", () => {
    $("#guardDialog").close();
    doRefresh(false, null, true);
  });
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) syncRefreshStatus();
  });
  if (typeof BroadcastChannel !== "undefined") {
    refreshChannel = new BroadcastChannel("chaoxing-refresh:" + location.pathname);
    refreshChannel.onmessage = event => {
      if (document.hidden) return;
      if (event.data === "courses") {
        Promise.allSettled([loadCourses(), loadData("homework"), loadData("exam"), loadMeta()]);
        return;
      }
      syncRefreshStatus();
    };
  }
}

function showRefreshStats(meta) {
  const stats = $("#reportStats");
  const guard = refreshGuard;
  const saved = meta.coursesUpdatedAt;
  const hasAttempt = !!guard.finishedAt;
  const elapsed = hasAttempt ? guard.elapsed : meta.elapsed;
  const requests = hasAttempt ? guard.requestCount : meta.requestCount;
  const outcome = guardLabels[guard.code] || "刷新失败";
  const title = refreshing ? "正在刷新" : hasAttempt ? (guard.retry ? "重试 · " : "") + outcome : "上次更新";
  const time = hasAttempt ? guard.finishedAt : saved;
  const measures = [];
  if (!refreshing && time) {
    if (Number.isFinite(elapsed)) measures.push(["耗时", elapsed + " 秒"]);
    if (Number.isInteger(requests)) measures.push(["学习通请求", requests + " 次"]);
    if (Number.isInteger(guard.courseCount)) measures.push(["处理课程", guard.courseCount + " 门"]);
    else if (meta.sync?.length && !hasAttempt) measures.push(["课程", meta.sync.length + " 门"]);
  }
  stats.replaceChildren();
  const heading = document.createElement("p");
  heading.textContent = title + (time && !refreshing ? " · " + shortTime(time) : "");
  stats.append(heading);
  const values = document.createElement("div");
  values.className = "attempt-stats";
  for (const [name, value] of measures) {
    const item = document.createElement("span");
    const amount = document.createElement("b");
    amount.textContent = value;
    item.append(name + " ", amount);
    values.append(item);
  }
  stats.append(values);
  if (refreshing || (hasAttempt && !["OK", "PARTIAL"].includes(guard.code))) {
    const note = document.createElement("small");
    note.textContent = saved ? "下方为 " + shortTime(saved) + " 的缓存记录。" : "暂无成功更新的记录。";
    stats.append(note);
  }
}
