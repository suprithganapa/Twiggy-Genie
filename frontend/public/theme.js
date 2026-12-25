// Runs before first paint so the page never flashes the wrong theme. A file, not inline, because the CSP forbids inline scripts.
(function () {
  var saved = null;
  try { saved = localStorage.getItem("tg-theme"); } catch (e) { /* storage blocked */ }
  var theme = saved === "dark" || saved === "light" ? saved : matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  document.documentElement.dataset.theme = theme;
})();
