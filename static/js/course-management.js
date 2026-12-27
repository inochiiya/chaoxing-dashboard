// The server owns the roster snapshot and accepts only one decision per refresh.
let courseDialogState = null;

function selectedCourseCount() {
  const count = courseDialogState.selected.size;
  const mode = courseDialogState.mode;
  $("#courseDialogSubmit").textContent = mode === "manage" || mode === "term" ? "保存课程范围"
    : mode === "replace" ? "切换范围并刷新" : "导入 " + count + " 门并继续";
  const excluded = courseDialogState.rows.length - count;
  const { selected, info } = courseDialogState;
  const pending = mode === "add" ? 0 : info.courses.reduce((total, row) =>
    total + (row.included && !selected.has(row.key) ? row.cachedPending || 0 : 0), 0);
  $("#courseSelectionCount").textContent = "已选 " + count + " 门 · 未选 " + excluded + " 门"
    + (pending ? " · 未选旧课的缓存中有 " + pending + " 项待办" : "");
}

function renderCourseChoices() {
  const { rows, selected, mode } = courseDialogState;
  const query = $("#courseSearch").value.trim().toLocaleLowerCase();
  const list = $("#courseChoices");
  list.replaceChildren();
  for (const row of rows) {
    if (query && !row.name.toLocaleLowerCase().includes(query)) continue;
    const label = document.createElement("label");
    const checkbox = document.createElement("input");
    checkbox.type = "checkbox";
    checkbox.checked = selected.has(row.key);
    checkbox.dataset.courseKey = row.key;
    const name = document.createElement("span");
    name.textContent = row.name;
    label.append(checkbox, name);
    const tags = [];
    if (mode !== "add") {
      if (!row.listed) tags.push("已移出学习通根目录");
      if (!row.included && !row.isNew) tags.push("已忽略");
      else if (row.listed) tags.push(row.isNew ? "新课程" : "已纳入");
    }
    if (row.ended) tags.push("官网已结束");
    if (tags.length) {
      const status = document.createElement("small");
      status.textContent = tags.join(" · ");
      label.append(status);
    }
    list.append(label);
  }
  $("#courseEmpty").hidden = !!list.children.length;
  $("#courseEmpty").textContent = rows.length ? "没有匹配的课程。" : "暂无课程，先点击「刷新数据」读取名单。";
  $("#courseSelectAll").disabled = !list.children.length;
  $("#courseClearAll").disabled = !list.children.length;
  selectedCourseCount();
}

function showCourseDialog(info, mode, jobId = null) {
  const dialog = $("#courseDialog");
  const newKeys = new Set(info.newKeys || []);
  const entries = info.courses.map(row => ({ ...row, isNew: newKeys.has(row.key) }));
  const rows = entries.filter(row => mode === "manage" || (row.listed && (mode !== "add" || row.isNew)));
  const selected = new Set(rows.filter(row => row.included).map(row => row.key));
  courseDialogState = { info, mode, jobId, rows, selected, saving: false };
  $("#courseDialogTitle").textContent = mode === "manage" ? "课程管理"
    : info.replaced ? "官网课程名单已全部变化"
      : mode === "replace" || mode === "term" ? "切换本期课程" : "发现 " + newKeys.size + " 门新课程";
  const advice = "建议先在学习通把已结束或过往学期课程移到任意文件夹。仍有待办的课请保留。";
  $("#courseDialogAdvice").textContent = mode === "manage"
    ? "看板只扫描学习通官网「课程」页的根目录。挪到任意课程文件夹后，下次刷新会跳过该课。勾选要纳入看板的课程，未勾选的课程会被忽略。缓存会保留，课程移回根目录后沿用这里的选择。"
    : mode === "term" ? "勾选本期需要的课程。其他课程会设为忽略，包括已移出学习通根目录的旧课。保存后点击「刷新数据」。"
    : (info.replaced ? "原名单 " + info.previousCount + " 门课均已移出，当前 " + rows.length + " 门。请核对学习通账号后再确认。"
      : mode === "replace" ? "确认后，未选的旧课也会设为忽略。" : "确认后，未勾选的新课程会记为已忽略。") + advice;
  $("#courseSwitchMode").hidden = !jobId || !!info.replaced;
  $("#courseSwitchMode").textContent = mode === "replace" ? "返回添加新课程" : "切换本期课程";
  $("#courseDialogCancel").textContent = jobId ? "稍后决定" : "取消";
  $("#courseDialogError").textContent = "";
  $("#courseSearch").value = "";
  renderCourseChoices();
  if (!dialog.open) dialog.showModal();
  $("#courseDialogTitle").focus();
}

function syncCourseSelection(jobId, selection) {
  const dialog = $("#courseDialog");
  if (selection) {
    if (courseDialogState?.jobId !== jobId || !dialog.open) {
      showCourseDialog(selection, selection.replaced ? "replace" : "add", jobId);
    }
  } else if (courseDialogState?.jobId === jobId) {
    dialog.close();
  }
}

async function openCourseManagement(mode) {
  $("#courseManagementStatus").textContent = "";
  try {
    const info = await api(API_BASE + "/courses/manage");
    if (info.error) throw new Error(info.error);
    if (info.running) throw new Error("刷新进行中，请等待刷新结束后再管理课程。");
    showCourseDialog(info, mode);
  } catch (error) {
    if ($("#setupModal").open) $("#courseManagementStatus").textContent = error.message;
    else {
      $("#refreshError").textContent = error.message;
      $("#refreshError").hidden = false;
    }
  }
}

async function submitCourseChoices(cancel = false) {
  const choice = courseDialogState;
  if (!choice || choice.saving) return;
  if (cancel && !choice.jobId) {
    $("#courseDialog").close();
    return;
  }
  choice.saving = true;
  $("#courseDialogForm").disabled = true;
  const selected = [...choice.selected];
  try {
    const result = await api(API_BASE + (choice.jobId ? "/refresh/selection" : "/courses/manage"), {
      method: "POST",
      body: JSON.stringify(choice.jobId
        ? { jobId: choice.jobId, mode: cancel ? "cancel" : choice.mode, selected }
        : { revision: choice.info.revision, selected }),
    });
    if (!result.ok) throw new Error(result.error || "无法保存课程范围。");
    $("#courseDialog").close();
    if (!choice.jobId) {
      await Promise.all([loadCourses(), loadData("homework"), loadData("exam"), loadMeta()]);
      refreshChannel?.postMessage("courses");
    }
  } catch (error) {
    const target = $("#courseDialog").open ? $("#courseDialogError") : $("#refreshError");
    target.hidden = false;
    target.textContent = error.message;
  } finally {
    choice.saving = false;
    $("#courseDialogForm").disabled = false;
  }
}

function bindCourseManagement() {
  const dialog = $("#courseDialog");
  $("#openCourseManagement").addEventListener("click", () => openCourseManagement("manage"));
  document.addEventListener("click", event => {
    if (!event.target.closest("[data-course-management]")) return;
    $("#refreshReport").close();
    openCourseManagement("manage");
  });
  $("#openTermSwitch").addEventListener("click", () => openCourseManagement("term"));
  $("#courseSearch").addEventListener("input", renderCourseChoices);
  $("#courseChoices").addEventListener("change", event => {
    const key = event.target.dataset.courseKey;
    if (!key) return;
    const selected = courseDialogState.selected;
    if (event.target.checked) selected.add(key);
    else selected.delete(key);
    selectedCourseCount();
  });
  for (const [selector, checked] of [["#courseSelectAll", true], ["#courseClearAll", false]]) {
    $(selector).addEventListener("click", () => {
      for (const input of $("#courseChoices").querySelectorAll("input")) {
        input.checked = checked;
        if (checked) courseDialogState.selected.add(input.dataset.courseKey);
        else courseDialogState.selected.delete(input.dataset.courseKey);
      }
      selectedCourseCount();
    });
  }
  $("#courseSwitchMode").addEventListener("click", () => {
    const { info, mode, jobId } = courseDialogState;
    showCourseDialog(info, mode === "add" ? "replace" : "add", jobId);
  });
  $("#courseDialogSubmit").addEventListener("click", () => submitCourseChoices());
  $("#courseDialogCancel").addEventListener("click", () => submitCourseChoices(true));
  $("#courseDialogClose").addEventListener("click", () => submitCourseChoices(true));
  dialog.addEventListener("cancel", event => {
    event.preventDefault();
    submitCourseChoices(true);
  });
  dialog.addEventListener("close", () => {
    if (!dialog.open) courseDialogState = null;
  });
}
