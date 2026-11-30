// Modals use the native <dialog> element (focus trap + Esc come for free).
(function () {
  function open(id) {
    var d = document.getElementById(id);
    if (d && !d.open) d.showModal();
  }
  document.addEventListener("click", function (e) {
    var o = e.target.closest("[data-modal-open]");
    if (o) { e.preventDefault(); open(o.dataset.modalOpen); return; }
    var c = e.target.closest("[data-modal-close]");
    if (c) { var d = c.closest("dialog"); if (d) d.close(); return; }
    if (e.target.tagName === "DIALOG" && e.target.open) e.target.close(); // backdrop click
  });
  // htmx loads a <dialog> into #modal-root: open it as soon as it lands.
  document.body.addEventListener("htmx:afterSwap", function (e) {
    var root = document.getElementById("modal-root");
    if (root && root.contains(e.target)) {
      var d = root.querySelector("dialog");
      if (d && !d.open) d.showModal();
    }
  });
  // Dropdowns (More menu etc.)
  document.addEventListener("click", function (e) {
    var t = e.target.closest("[data-dropdown]");
    document.querySelectorAll("[data-dropdown-menu]").forEach(function (m) {
      var own = t && t.dataset.dropdown === m.id;
      if (own) m.classList.toggle("hidden"); else if (!m.contains(e.target)) m.classList.add("hidden");
    });
  });
  // Toasts auto-dismiss.
  document.querySelectorAll("[data-toast]").forEach(function (t) {
    setTimeout(function () { t.remove(); }, 5000);
  });
  document.addEventListener("click", function (e) {
    var b = e.target.closest("[data-toast-close]");
    if (b) b.closest("[data-toast]").remove();
  });
  // Password show/hide
  document.addEventListener("click", function (e) {
    var b = e.target.closest("[data-toggle-password]");
    if (!b) return;
    var i = document.getElementById(b.dataset.togglePassword);
    var show = i.type === "password";
    i.type = show ? "text" : "password";
    b.querySelector(".material-symbols-outlined").textContent = show ? "visibility_off" : "visibility";
  });
})();

// Close the global search dropdown on outside click / Escape.
(function () {
  var box = document.getElementById("search-results");
  if (!box) return;
  function clear() { box.innerHTML = ""; }
  document.addEventListener("click", function (e) { if (!e.target.closest("#global-search")) clear(); });
  document.addEventListener("keydown", function (e) { if (e.key === "Escape") clear(); });
})();
