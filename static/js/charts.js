// Chart.js 4 charts. Colours come from the CSS variables at render time and the charts
// redraw when the theme changes. Series order: orange, purple, gold, grey.
(function () {
  if (!window.Chart) return;
  var dataEl = document.getElementById("chart-data");
  if (!dataEl) return;
  var configs = JSON.parse(dataEl.textContent);
  var charts = {};
  var lang = document.documentElement.lang || "en";

  function css(name) {
    var v = getComputedStyle(document.documentElement).getPropertyValue("--c-" + name).trim();
    return v ? "rgb(" + v.split(/\s+/).join(",") + ")" : "#888";
  }
  function alpha(name, a) {
    var v = getComputedStyle(document.documentElement).getPropertyValue("--c-" + name).trim();
    return "rgb(" + v.split(/\s+/).join(" ") + " / " + a + ")";
  }
  function fmt(n, money) {
    var s = new Intl.NumberFormat(lang === "az" ? "az-AZ" : "en-US", { maximumFractionDigits: money ? 0 : 0 }).format(Math.abs(n));
    return (n < 0 ? "−" : "") + (money ? "₼ " : "") + s;
  }

  function build(id, cfg) {
    var canvas = document.querySelector('canvas[data-chart="' + id + '"]');
    if (!canvas) return;
    var text = css("on-surface-variant"), grid = alpha("outline-variant", 0.35);
    var isDonut = cfg.type === "doughnut";
    var datasets = cfg.datasets.map(function (d) {
      var base = { label: d.label, data: d.data };
      if (isDonut) {
        base.backgroundColor = d.colors.map(css);
        base.borderColor = css("surface-container-lowest");
        base.borderWidth = 2;
      } else if (cfg.type === "line") {
        base.borderColor = css(d.color); base.backgroundColor = alpha(d.color, 0.15);
        base.fill = true; base.tension = 0.3; base.pointRadius = 3; base.pointBackgroundColor = css(d.color);
      } else {
        base.backgroundColor = css(d.color); base.borderRadius = 4; base.maxBarThickness = 28;
      }
      return base;
    });
    var options = {
      responsive: true, maintainAspectRatio: false,
      interaction: { mode: "index", intersect: false },
      plugins: {
        legend: { position: "bottom", labels: { color: text, usePointStyle: true, boxWidth: 8, font: { family: "Outfit" } } },
        tooltip: {
          backgroundColor: css("inverse-surface"), titleColor: css("inverse-on-surface"), bodyColor: css("inverse-on-surface"),
          padding: 10, cornerRadius: 10,
          callbacks: {
            label: function (ctx) { return " " + ctx.dataset.label + ": " + fmt(ctx.parsed.y !== undefined ? ctx.parsed.y : ctx.parsed, cfg.money); },
            // change vs the previous period (the point to the left)
            afterLabel: function (ctx) {
              if (isDonut || ctx.dataIndex === 0) return "";
              var prev = ctx.dataset.data[ctx.dataIndex - 1], cur = ctx.dataset.data[ctx.dataIndex];
              var diff = cur - prev;
              var pct = prev ? " (" + (diff >= 0 ? "+" : "−") + Math.abs(Math.round(diff * 100 / prev)) + "%)" : "";
              return "   " + (diff >= 0 ? "▲ +" : "▼ −") + fmt(Math.abs(diff), cfg.money).replace("−", "") + pct;
            },
          },
        },
      },
    };
    if (!isDonut) {
      options.scales = {
        x: { stacked: !!cfg.stacked, grid: { display: false }, ticks: { color: text } },
        y: { stacked: !!cfg.stacked, beginAtZero: true, grid: { color: grid }, border: { display: false },
             ticks: { color: text, precision: 0, callback: function (v) { return fmt(v, cfg.money); } } },
      };
    } else {
      options.cutout = "62%";
      options.interaction = { mode: "nearest", intersect: true };
    }
    if (charts[id]) charts[id].destroy();
    charts[id] = new Chart(canvas, { type: cfg.type, data: { labels: cfg.labels, datasets: datasets }, options: options });
  }

  // Screen-reader alternative: each canvas gets a hidden data table.
  function addTable(id, cfg) {
    var canvas = document.querySelector('canvas[data-chart="' + id + '"]');
    if (!canvas || canvas.parentNode.querySelector("table")) return;
    var t = document.createElement("table"); t.className = "sr-only";
    var cap = document.createElement("caption"); cap.textContent = canvas.getAttribute("aria-label"); t.appendChild(cap);
    var thead = t.createTHead().insertRow();
    thead.appendChild(document.createElement("th"));
    cfg.datasets.forEach(function (d) { var th = document.createElement("th"); th.scope = "col"; th.textContent = d.label; thead.appendChild(th); });
    var body = t.createTBody();
    cfg.labels.forEach(function (label, i) {
      var tr = body.insertRow(), th = document.createElement("th"); th.scope = "row"; th.textContent = label; tr.appendChild(th);
      cfg.datasets.forEach(function (d) { tr.insertCell().textContent = fmt(d.data[i], cfg.money); });
    });
    canvas.parentNode.appendChild(t);
  }
  Object.keys(configs).forEach(function (id) { addTable(id, configs[id]); });

  function buildAll() { Object.keys(configs).forEach(function (id) { build(id, configs[id]); }); }
  buildAll();
  document.addEventListener("themechange", buildAll);

  // Expand a chart to full screen.
  function setExpanded(card, on) {
    card.classList.toggle("chart-expanded", on);
    document.body.classList.toggle("overflow-hidden", on);
    var btn = card.querySelector("[data-chart-expand]");
    if (btn) btn.setAttribute("aria-expanded", String(on));
    var icon = btn && btn.querySelector(".material-symbols-outlined");
    if (icon) icon.textContent = on ? "close_fullscreen" : "open_in_full";
    var canvas = card.querySelector("canvas");
    if (canvas && charts[canvas.dataset.chart]) setTimeout(function () { charts[canvas.dataset.chart].resize(); }, 50);
  }
  document.addEventListener("click", function (e) {
    var btn = e.target.closest("[data-chart-expand]");
    if (!btn) return;
    var card = btn.closest("[data-chart-card]");
    setExpanded(card, !card.classList.contains("chart-expanded"));
  });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape") document.querySelectorAll(".chart-expanded").forEach(function (c) { setExpanded(c, false); });
  });
})();
