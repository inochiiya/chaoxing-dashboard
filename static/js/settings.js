// 两个页面保留各自的 DOM 和滚动位置，返回时不重建 Cookie 表单。
function showSettingsPage(updates) {
  const dialog = $("#setupModal");
  dialog.classList.toggle("show-updates", updates);
  $("#settingsPage").inert = updates;
  $("#releasePage").inert = !updates;
  $("#setupTitle").textContent = updates ? "更新内容" : "学习通设置";
  $("#backToSettings").hidden = !updates;
  if (dialog.open) {
    const target = updates ? $("#backToSettings") : $("#viewReleases");
    target.focus({ preventScroll: true });
  }
}

function openSetup(message = "") {
  const dialog = $("#setupModal");
  $("#loginNotice").hidden = !message;
  $("#loginNotice").textContent = message;
  showSettingsPage(false);
  if (!dialog.open) dialog.showModal();
  $("#settingsPage").scrollTop = 0;
  $("#btnCloseModal").focus({ preventScroll: true });
}

function bindSettings() {
  const dialog = $("#setupModal");
  $("#btnSettings").addEventListener("click", () => openSetup());
  $("#btnGoSetup").addEventListener("click", () => openSetup());
  $("#btnSaveCookie").addEventListener("click", saveCookie);
  $("#checkUpdates").addEventListener("click", checkUpdates);
  $("#viewReleases").addEventListener("click", () => showSettingsPage(true));
  $("#backToSettings").addEventListener("click", () => showSettingsPage(false));
  $("#btnCloseModal").addEventListener("click", () => dialog.close());
  dialog.addEventListener("cancel", event => {
    if (!dialog.classList.contains("show-updates")) return;
    event.preventDefault();
    showSettingsPage(false);
  });
  dialog.addEventListener("close", () => {
    $("#cookieInput").value = "";
    showSettingsPage(false);
  });
}

function releaseEntry(release, latest) {
  const entry = document.createElement("details");
  const header = document.createElement("summary");
  const version = document.createElement("strong");
  version.textContent = "v" + release.version;
  header.append(version);
  if (latest) {
    const badge = document.createElement("span");
    badge.textContent = "最新";
    header.append(badge);
  }
  if (release.published) {
    const date = document.createElement("time");
    date.textContent = release.published;
    header.append(date);
  }
  entry.append(header);

  // 历史版本只在第一次展开时解析，长日志不会阻塞初次显示。
  function renderBody() {
    if (!entry.open) return;
    const body = document.createElement("div");
    body.className = "release-body";
    const notes = release.notes?.trim();
    body.append(notes ? renderReleaseMarkdown(notes) : "此版本没有附带更新说明。");
    entry.append(body);
    entry.removeEventListener("toggle", renderBody);
  }
  entry.open = latest;
  if (latest) renderBody();
  else entry.addEventListener("toggle", renderBody);
  return entry;
}

// v1.0.0 的接口只返回最新版，更新静态文件后旧服务仍可能在运行。
function updateHistory(result) {
  if (result?.error) throw new Error(result.error);
  if (typeof result?.newer !== "boolean") throw new Error("无法识别更新信息，请稍后重试。");
  const latestOnly = result.releases === undefined;
  const releases = latestOnly ? (result.newer ? [result] : []) : result.releases;
  if (!Array.isArray(releases) || result.newer !== (releases.length > 0)) {
    throw new Error("版本记录不完整，请稍后重试。");
  }
  if (result.newer && !result.url?.startsWith("https://github.com/")) {
    throw new Error("未获取到有效的 GitHub 下载地址，请稍后重试。");
  }
  return { latestOnly, releases };
}

async function checkUpdates() {
  const button = $("#checkUpdates");
  const status = $("#updateStatus");
  const link = $("#viewReleases");
  button.disabled = true;
  link.hidden = true;
  $("#releaseNotes").replaceChildren();
  $("#downloadRelease").removeAttribute("href");
  status.className = "hint";
  status.textContent = "正在检查更新…";
  try {
    const result = await api(API_BASE + "/updates/check", { method: "POST" });
    const { releases, latestOnly } = updateHistory(result);
    status.className = "sync-ok";
    if (!releases.length) {
      status.textContent = "已是最新版本";
      return;
    }

    const current = $("#localVersion").textContent;
    const summary = latestOnly ? "仅显示最新版说明" : "共 " + releases.length + " 个新版本";
    $("#releaseSummary").textContent = [current, summary].filter(Boolean).join(" · ");
    $("#releaseNotes").replaceChildren(...releases.map((item, i) => releaseEntry(item, i === 0)));
    $("#downloadRelease").href = result.url;
    $("#releaseScroll").scrollTop = 0;
    status.textContent = "发现新版本 v" + result.version;
    link.hidden = false;
  } catch (error) {
    status.className = "sync-failed";
    status.textContent = error.message || "检查失败，请稍后重试。";
  } finally {
    button.disabled = false;
    if ($("#setupModal").open && !$("#settingsPage").inert) {
      if (document.activeElement === document.body) button.focus({ preventScroll: true });
      status.parentElement.scrollIntoView({ block: "nearest" });
    }
  }
}

async function loadConfigStatus() {
  const cfg = await api(`${API_BASE}/config`);
  $("#localVersion").textContent = "当前版本 v" + cfg.version;
  $("#repoLink").href = cfg.repository;
  $("#homeLink").href = cfg.homeUrl || "./";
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
    if (res.guard) {
      applyRefreshGuard(res.guard);
      refreshChannel?.postMessage("account");
    }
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
