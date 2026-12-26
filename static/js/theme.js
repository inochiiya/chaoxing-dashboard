// 在首屏绘制前确定主题，只有手动切换才播放过渡。
(() => {
  const root = document.documentElement;
  const preferred = matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  let theme = preferred;
  try {
    const saved = localStorage.getItem("theme");
    if (saved === "light" || saved === "dark") theme = saved;
  } catch { /* 浏览器可能禁止访问本地存储。 */ }
  root.dataset.theme = theme;

  document.addEventListener("DOMContentLoaded", () => {
    const button = document.getElementById("btnTheme");
    function apply() {
      root.dataset.theme = theme;
      button.title = theme === "dark" ? "切换到浅色主题" : "切换到深色主题";
      button.setAttribute("aria-label", button.title);
    }
    apply();

    let switching = false;
    button.addEventListener("click", async () => {
      theme = theme === "dark" ? "light" : "dark";
      try { localStorage.setItem("theme", theme); } catch { /* 仍可在当前页面切换。 */ }
      if (switching) return;
      if (matchMedia("(prefers-reduced-motion: reduce)").matches) return apply();
      if (!document.startViewTransition) {
        root.classList.add("theme-fade");
        return apply();
      }

      // 连续点击时合并为最后一次选择，避免打断当前渐变造成闪烁。
      switching = true;
      try {
        while (root.dataset.theme !== theme) {
          await document.startViewTransition(apply).finished;
        }
      } finally {
        switching = false;
      }
    });
  });
})();
