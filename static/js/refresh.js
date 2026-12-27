// Refresh progress and reports use the dashboard API only.
let refreshToastTimer;
let refreshing = false;

function shortTime(value) {
  return value ? value.replace("T", " ").slice(0, 19) : "暂无成功记录";
}

function staleNote(item) {
  const row = state.meta?.sync?.find(r =>
    String(r.courseId) === String(item.courseId) && String(r.classId) === String(item.classId));
  const info = row?.[item.type];
  if (!info || info.ok) return "";
  return `<small class="stale-note">沿用缓存 · ${escapeHtml(shortTime(info.updatedAt))}</small>`;
}

function changeSummary(summary = {}) {
  return [[summary.new, "新增"], [summary.deadline, "截止变化"], [summary.status, "状态变化"]]
    .filter(([count]) => count).map(([count, label]) => `${label} ${count}`).join(" · ");
}

function changeRows(changes) {
  return changes.map(event => {
    const detail = event.before ? `${event.estimated ? "预计 " : ""}${event.before} → ${event.after}` : "";
    return `<li>
      <span class="change-tag change-${escapeHtml(event.type)}">${escapeHtml(event.label)}</span>
      <div><b>${escapeHtml(event.title)}</b>
        <small>${escapeHtml(event.course)} · ${event.kind === "exam" ? "考试" : "作业"}</small>
        ${detail ? `<small>${escapeHtml(detail)}</small>` : ""}
      </div>
      <time>${escapeHtml(shortTime(event.at).slice(5, 16))}</time>
    </li>`;
  }).join("");
}

function recentChanges(meta) {
  if (!meta?.changes?.length) return "";
  return `<section class="panel recent-changes">
    <h2>近期变化<button data-report="changes">查看全部（${meta.changes.length}）</button></h2>
    <ul class="change-list">${changeRows(meta.changes.slice(0, 3))}</ul>
  </section>`;
}

function showReport(section = "results") {
  const meta = state.meta || {};
  const dialog = $("#refreshReport");
  const changes = meta.changes || [];
  const rows = meta.sync || [];
  const failed = rows.some(row => !row.homework.ok || !row.exam.ok);
  const cell = info => `<td>
    <b class="${info.ok ? "sync-ok" : "sync-failed"}">${info.ok ? "成功" : "失败"} · ${Number(info.count)} 项</b>
    ${info.error ? `<small>${escapeHtml(info.error)}</small>` : ""}
    <small>${escapeHtml(shortTime(info.updatedAt))}</small></td>`;
  const report = rows.length ? `<p class="hint">时间为各项最后成功更新时间。失败项显示保留的任务数。</p>
    ${failed ? '<p class="sync-failed">部分课程未能更新，统计可能包含旧数据。</p>' : ""}
    <table><thead><tr><th>课程</th><th>作业</th><th>考试</th></tr></thead>
    <tbody>${rows.map(row => `<tr><th scope="row">${escapeHtml(row.name)}</th>${cell(row.homework)}${cell(row.exam)}</tr>`).join("")}</tbody></table>`
    : `<p>${escapeHtml(meta.errors?.join("；") || "下次刷新后可查看分课程结果。")}</p>`;
  const history = `<p class="hint">按发现时间排序，最多保留最近 100 条。作业截止时间可能为估算值。</p>
    <ul class="change-list">${changeRows(changes)}</ul>`;
  showRefreshStats(meta);
  $("#reportBody").innerHTML = `
    ${meta.removedCourseCount ? `<p class="hint">${Number(meta.removedCourseCount)} 门课已移出学习通根目录，旧缓存已保留。
      <button class="btn btn-ghost btn-small" type="button" data-course-management>查看课程管理</button></p>` : ""}
    <p>${escapeHtml(changeSummary(meta.summary) || (rows.length ? "本次未检测到变化" : ""))}</p>
    <div class="tabs">
      <button class="tab ${section === "results" ? "active" : ""}" data-report="results">课程结果</button>
      <button class="tab ${section === "changes" ? "active" : ""}" data-report="changes">变化记录</button>
    </div>
    ${section === "changes" ? (changes.length ? history : "暂无变化记录") : report}`;
  $("#retryFailed").hidden = !failed || section !== "results";
  updateRefreshControls();
  if (!dialog.open) dialog.showModal();
  else dialog.querySelector(`[data-report="${section}"]`).focus({preventScroll: true});
  dialog.scrollTop = 0;
}

function bindRefresh() {
  $("#lastUpdate").addEventListener("click", () => showReport());
  bindRefreshGuard();
  $("#btnRefresh").addEventListener("click", () => {
    if (refreshGuard.manual) showGuardDialog();
    else doRefresh();
  });
  $("#retryFailed").addEventListener("click", () => {
    $("#refreshReport").close();
    doRefresh(true);
  });
  document.addEventListener("click", event => {
    const button = event.target.closest("[data-report]");
    if (button) showReport(button.dataset.report);
  });
}

function displayProgress({ stage, done, total, course }) {
  const bar = $("#syncProgress");
  if (total) {
    bar.setAttribute("aria-valuenow", String(Math.floor(100 * done / total)));
    bar.firstElementChild.style.transform = `scaleX(${done / total})`;
  } else {
    bar.removeAttribute("aria-valuenow");
    bar.firstElementChild.style.transform = "scaleX(0)";
  }
  $("#syncStage").textContent = [stage, course].filter(Boolean).join(" · ");
  $("#syncCount").textContent = total ? `${done} / ${total} 门 · ${Math.floor(100 * done / total)}%` : "准备中";
}

async function waitForRefresh(jobId) {
  let failures = 0;
  while (true) {
    await new Promise(resolve => setTimeout(resolve, 650));
    let progress;
    try {
      progress = await api(`${API_BASE}/refresh/status`, {cache: "no-store"});
      failures = 0;
    } catch (error) {
      if (++failures >= 3) throw error;
      continue;
    }
    if (progress.jobId !== jobId) throw new Error("刷新任务已切换或服务已重启，请重新加载页面");
    displayProgress(progress);
    syncCourseSelection(jobId, progress.selection);
    if (!progress.running) return { ...progress.result, guard: progress.guard || progress.result?.guard };
  }
}

function showRefreshToast(res) {
  const toast = $("#refreshToast");
  const summary = changeSummary(res.summary);
  toast.classList.toggle("partial", !!res.partial);
  toast.innerHTML = `<b>${res.partial ? "部分课程未更新" : "✓ 更新完成"}</b>
    ${summary ? `<span>${escapeHtml(summary)}</span>` : ""}
    <button data-report="${res.partial || !summary ? "results" : "changes"}">查看详情</button>`;
  toast.inert = false;
  toast.classList.add("is-visible");
  refreshToastTimer = setTimeout(() => {
    toast.classList.remove("is-visible");
    toast.inert = true;
  }, summary || res.partial ? 6500 : 3500);
}

function showCourseRefreshNotice(message) {
  $("#courseRefreshNoticeText").textContent = message;
  $("#courseRefreshNotice").hidden = !message;
}

async function doRefresh(retry = false, activeJob = null, recheck = false) {
  if (refreshing) return;
  refreshing = true;
  statusSequence++;
  const btn = $("#btnRefresh");
  const error = $("#refreshError");
  const toast = $("#refreshToast");
  clearTimeout(refreshToastTimer);
  toast.classList.remove("is-visible");
  toast.inert = true;
  error.hidden = true;
  showCourseRefreshNotice("");
  updateRefreshControls();
  btn.textContent = retry ? "重试中…" : recheck ? "复查中…" : "正在抓取…";
  btn.title = btn.textContent;
  displayProgress({stage: "验证登录并读取课程"});
  $("#syncPanel").hidden = false;
  try {
    let res = activeJob || await api(`${API_BASE}/refresh`, {
      method: "POST", body: JSON.stringify({background: true, retry, recheck}),
    });
    // A second device can join the running job without starting another crawl.
    if (res.code === "REFRESH_RUNNING") activeJob = res;
    if (!res.jobId && res.error?.startsWith("已有刷新任务")) {
      // Older servers return only the message on a conflict.
      const current = await api(API_BASE + "/refresh/status", {cache: "no-store"});
      if (current.running) activeJob = res = current;
      else if (current.result) res = { ...current.result, guard: current.guard };
    }
    if (res.jobId) {
      $("#refreshNotice").hidden = !activeJob;
      if (!activeJob) refreshChannel?.postMessage("started");
      res = await waitForRefresh(res.jobId);
    }
    applyRefreshGuard(res.guard);
    if (!res.ok) {
      if (res.code === "SELECTION_CANCELLED") return;
      if (res.code === "COURSE_EMPTY" || res.code === "NO_RETRY_ITEMS" || res.code === "COURSES_MISSING") {
        showCourseRefreshNotice(res.code === "NO_RETRY_ITEMS"
          ? "当前纳入的课程没有可重试的失败项。移出学习通根目录的课程可在课程管理中查看；如要继续刷新，请先移回根目录。"
          : (res.error || "未读取到根目录课程。") + " 看板只扫描学习通「课程」页根目录。");
        return;
      }
      if (state.meta && res.guard?.finishedAt) {
        state.meta.guard = res.guard;
        render();
      }
      if (res.guard?.manual) {
        if (!activeJob) showGuardDialog();
        return;
      }
      if (res.guard?.code === "RATE_LIMITED" && res.guard.remaining) return;
      if (res.code === "COOLDOWN" || res.guard?.code === "STATE_ERROR") return;
      error.hidden = false;
      error.textContent = res.error || "刷新失败";
      if (res.code === "LOGIN_REQUIRED" || res.loginValid === false) {
        $("#refreshReport").close();
        openSetup(error.textContent);
      }
      return;
    }
    const results = await Promise.allSettled([loadData("homework"), loadData("exam"), loadCourses(), loadMeta()]);
    if (results.some(r => r.status === "rejected") || Object.keys(state.listErrors).length) {
      state.pageError = "数据已抓取，部分页面信息加载失败";
      updateAge();
    } else {
      if (res.code === "NO_INCLUDED_COURSES") {
        showCourseRefreshNotice("根目录中没有纳入看板的课程。可以在课程管理中恢复已忽略的课程；放在学习通文件夹里的课需先移回根目录。");
      } else {
        if (res.movedOutCount > 0) {
          showCourseRefreshNotice(res.movedOutCount + " 门课已移出学习通「课程」页根目录，本次已跳过，旧缓存已保留。");
        }
        showRefreshToast(res);
      }
    }
  } catch (e) {
    error.hidden = false;
    error.textContent = "请求失败：" + e.message;
  } finally {
    if (courseDialogState?.jobId) $("#courseDialog").close();
    refreshing = false;
    $("#refreshNotice").hidden = true;
    $("#syncPanel").hidden = true;
    updateRefreshControls();
    if (!activeJob) refreshChannel?.postMessage("finished");
    if ($("#refreshReport").open) showReport();
  }
}
