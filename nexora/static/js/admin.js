/* NEXORA admin: Chart.js helpers and small UI bits */
(function () {
    "use strict";
    var PALETTE = ["#ff5a1f", "#12b886", "#3b82f6", "#f5a623", "#8b5cf6", "#ec4899", "#14b8a6", "#64748b"];
    var STATUS = { Pending: "#f5a623", Processing: "#3b82f6", Shipped: "#8b5cf6", Delivered: "#12b886", Cancelled: "#e5484d" };
    var charts = [];

    function css(name) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim(); }

    window.NX = {
        /* NX.chart(canvasId, type, labels, datasets, extraOptions) */
        chart: function (id, type, labels, datasets, extra) {
            var el = document.getElementById(id);
            if (!el || !window.Chart) return;
            extra = extra || {};
            var round = type === "doughnut" || type === "pie";
            var sets = datasets.map(function (d, i) {
                var color = d.color || PALETTE[i % PALETTE.length];
                if (round) {
                    var bg = extra.statusColors ? labels.map(function (l) { return STATUS[l] || "#64748b"; }) : PALETTE;
                    return Object.assign({ backgroundColor: bg, borderWidth: 0, hoverOffset: 8 }, d);
                }
                return Object.assign({
                    borderColor: color, backgroundColor: d.fill ? color + "26" : color, borderWidth: 2.5,
                    pointRadius: 0, pointHoverRadius: 5, borderRadius: d.radius || 0, maxBarThickness: 26
                }, d);
            });
            var opts = {
                responsive: true, maintainAspectRatio: false, interaction: { mode: "index", intersect: false },
                animation: { duration: 900, easing: "easeOutQuart" },
                plugins: { legend: { display: round || datasets.length > 1, position: round ? "bottom" : "top",
                    labels: { usePointStyle: true, boxWidth: 8, color: css("--muted") } },
                    tooltip: { backgroundColor: css("--ink"), titleColor: css("--bg"), bodyColor: css("--bg"), padding: 12, cornerRadius: 10 } }
            };
            if (round) { opts.cutout = "64%"; opts.interaction = { mode: "nearest" }; }
            else {
                opts.scales = {
                    x: { grid: { display: false }, ticks: { color: css("--muted"), maxTicksLimit: 8 } },
                    y: { beginAtZero: true, grid: { color: css("--line") }, ticks: { color: css("--muted"), maxTicksLimit: 6 } }
                };
                if (extra.scales) {
                    Object.keys(extra.scales).forEach(function (k) {
                        opts.scales[k] = Object.assign({ ticks: { color: css("--muted") } }, extra.scales[k]);
                    });
                }
            }
            charts.push(new Chart(el, { type: type, data: { labels: labels, datasets: sets }, options: opts }));
        }
    };

    /* re-colour charts when the theme flips */
    document.addEventListener("themechange", function () {
        charts.forEach(function (c) {
            if (c.options.scales) {
                Object.keys(c.options.scales).forEach(function (k) {
                    var s = c.options.scales[k];
                    if (s.ticks) s.ticks.color = css("--muted");
                    if (s.grid && s.grid.color) s.grid.color = css("--line");
                });
            }
            if (c.options.plugins.legend.labels) c.options.plugins.legend.labels.color = css("--muted");
            c.update();
        });
    });

    var toggle = document.getElementById("sideToggle"), side = document.getElementById("adminSide");
    toggle && toggle.addEventListener("click", function () { side.classList.toggle("open"); });

    document.querySelectorAll("[data-range-output]").forEach(function (r) {
        r.addEventListener("input", function () { r.parentElement.querySelector("output").textContent = r.value; });
    });
})();
