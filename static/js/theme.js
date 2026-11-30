// Theme: light / dark / system. The <head> inline script applies it before paint;
// this file wires the toggle and remembers the choice (server for signed-in users).
(function () {
  var root = document.documentElement;
  var mq = window.matchMedia("(prefers-color-scheme: dark)");

  function resolve(mode) {
    return mode === "dark" || (mode !== "light" && mq.matches) ? "dark" : "light";
  }
  function apply(mode) {
    var dark = resolve(mode) === "dark";
    root.classList.toggle("dark", dark);
    root.dataset.theme = mode;
    document.querySelectorAll("[data-theme-icon]").forEach(function (el) {
      el.textContent = dark ? "light_mode" : "dark_mode";
    });
    document.dispatchEvent(new CustomEvent("themechange", { detail: { dark: dark } }));
  }
  function save(mode) {
    try { localStorage.setItem("theme", mode); } catch (e) {}
    var meta = document.querySelector('meta[name="theme-url"]');
    var token = document.querySelector('meta[name="csrf-token"]');
    if (meta && token) {
      fetch(meta.content, {
        method: "POST",
        headers: { "X-CSRFToken": token.content, "Content-Type": "application/x-www-form-urlencoded" },
        body: "theme=" + encodeURIComponent(mode),
        credentials: "same-origin",
      });
    }
  }

  document.addEventListener("click", function (e) {
    var btn = e.target.closest("[data-theme-toggle]");
    if (!btn) return;
    var next = root.classList.contains("dark") ? "light" : "dark";
    apply(next);
    save(next);
  });
  mq.addEventListener("change", function () {
    if (root.dataset.theme === "system") apply("system");
  });
  apply(root.dataset.theme || "system");
})();
