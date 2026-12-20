/* NEXORA storefront behaviour (vanilla JS, no build step) */
(function () {
    "use strict";

    var $ = function (sel, root) { return (root || document).querySelector(sel); };
    var $$ = function (sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); };
    var csrf = ($('meta[name="csrf-token"]') || {}).content || "";

    /* ---------- helpers ---------- */
    function api(url, data, method) {
        return fetch(url, {
            method: method || "POST",
            headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf, "X-Requested-With": "fetch" },
            body: data ? JSON.stringify(data) : undefined,
            credentials: "same-origin"
        }).then(function (r) { return r.json().then(function (j) { j.status = r.status; return j; }); });
    }

    function toast(message, type, link) {
        var stack = $("#toastStack");
        if (!stack) return;
        var icons = { success: "fa-check", error: "fa-xmark", info: "fa-info" };
        var el = document.createElement("div");
        el.className = "toast " + (type || "info");
        el.innerHTML = '<i class="t-icon fa-solid ' + (icons[type] || icons.info) + '"></i><span></span>' +
            (link ? '<a href="' + link.href + '">' + link.text + "</a>" : "") +
            '<button aria-label="Dismiss"><i class="fa-solid fa-xmark"></i></button>';
        el.querySelector("span").textContent = message;
        stack.appendChild(el);
        var close = function () { el.classList.add("leaving"); setTimeout(function () { el.remove(); }, 350); };
        el.querySelector("button").addEventListener("click", close);
        setTimeout(close, 4500);
    }
    window.NXToast = toast;

    /* server-side flash messages -> toasts */
    try {
        JSON.parse($("#flashData").textContent).forEach(function (m, i) {
            setTimeout(function () { toast(m[1], m[0] === "message" ? "info" : m[0]); }, i * 250);
        });
    } catch (e) {}

    /* ---------- theme ---------- */
    var themeBtn = $("#themeBtn");
    function syncThemeIcon() {
        var dark = document.documentElement.getAttribute("data-theme") === "dark";
        themeBtn.innerHTML = '<i class="fa-solid ' + (dark ? "fa-sun" : "fa-moon") + '"></i>';
    }
    if (themeBtn) {
        syncThemeIcon();
        themeBtn.addEventListener("click", function () {
            var next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
            document.documentElement.setAttribute("data-theme", next);
            try { localStorage.setItem("nexoraTheme", next); } catch (e) {}
            syncThemeIcon();
            document.dispatchEvent(new CustomEvent("themechange"));
        });
    }

    /* ---------- header, mobile nav, menus ---------- */
    var header = $("#header"), navbar = $("#navbar"), menuBtn = $("#menuBtn");
    window.addEventListener("scroll", function () {
        header && header.classList.toggle("scrolled", window.scrollY > 8);
        var top = $("#backToTop");
        top && top.classList.toggle("show", window.scrollY > 500);
    }, { passive: true });
    $("#backToTop") && $("#backToTop").addEventListener("click", function () { window.scrollTo({ top: 0, behavior: "smooth" }); });

    if (menuBtn) {
        menuBtn.addEventListener("click", function () {
            var open = navbar.classList.toggle("show");
            menuBtn.innerHTML = '<i class="fa-solid ' + (open ? "fa-xmark" : "fa-bars") + '"></i>';
        });
        $$("#navbar a").forEach(function (a) {
            a.addEventListener("click", function (e) {
                var drop = a.closest(".nav-drop");
                if (drop && a.parentElement === drop && window.innerWidth <= 1020 && !drop.classList.contains("open")) {
                    e.preventDefault(); drop.classList.add("open"); return;
                }
                navbar.classList.remove("show");
                menuBtn.innerHTML = '<i class="fa-solid fa-bars"></i>';
            });
        });
    }
    var userMenu = $(".user-menu");
    if (userMenu) {
        $("#userBtn").addEventListener("click", function (e) { e.stopPropagation(); userMenu.classList.toggle("open"); });
        document.addEventListener("click", function (e) { if (!userMenu.contains(e.target)) userMenu.classList.remove("open"); });
    }
    $$("[data-dismiss]").forEach(function (b) {
        b.addEventListener("click", function () {
            var t = document.getElementById(b.dataset.dismiss);
            t && t.classList.add("hidden");
            try { sessionStorage.setItem("nx-dismiss-" + b.dataset.dismiss, "1"); } catch (e) {}
        });
        try { if (sessionStorage.getItem("nx-dismiss-" + b.dataset.dismiss)) document.getElementById(b.dataset.dismiss).classList.add("hidden"); } catch (e) {}
    });

    /* ---------- live search suggestions ---------- */
    var searchForm = $("#navSearchForm"), searchInput = $("#navSearch"), suggest = $("#suggest");
    $("#searchToggle") && $("#searchToggle").addEventListener("click", function () {
        searchForm.classList.toggle("open");
        if (searchForm.classList.contains("open")) searchInput.focus();
    });
    if (searchInput) {
        var timer, focusIdx = -1;
        var render = function (items, q) {
            if (!items.length) { suggest.innerHTML = '<div class="none">No matches for “' + q.replace(/[<>&]/g, "") + '”. Press Enter to search anyway.</div>'; }
            else {
                suggest.innerHTML = items.map(function (p) {
                    return '<a href="' + p.url + '"><span class="s-icon"><i class="fa-solid ' + p.icon + '"></i></span>' +
                        "<span><b></b><small>" + p.category + "</small></span><em>" + p.price + "</em></a>";
                }).join("");
                $$("a b", suggest).forEach(function (b, i) { b.textContent = items[i].name; });
            }
            suggest.hidden = false; focusIdx = -1;
        };
        searchInput.addEventListener("input", function () {
            clearTimeout(timer);
            var q = searchInput.value.trim();
            if (q.length < 2) { suggest.hidden = true; return; }
            timer = setTimeout(function () {
                fetch("/api/suggest?q=" + encodeURIComponent(q)).then(function (r) { return r.json(); })
                    .then(function (d) { render(d.results, q); }).catch(function () {});
            }, 180);
        });
        searchInput.addEventListener("keydown", function (e) {
            var links = $$("a", suggest);
            if (suggest.hidden || !links.length) return;
            if (e.key === "ArrowDown" || e.key === "ArrowUp") {
                e.preventDefault();
                focusIdx = (focusIdx + (e.key === "ArrowDown" ? 1 : -1) + links.length) % links.length;
                links.forEach(function (l, i) { l.classList.toggle("focus", i === focusIdx); });
            } else if (e.key === "Enter" && focusIdx > -1) { e.preventDefault(); links[focusIdx].click(); }
            else if (e.key === "Escape") suggest.hidden = true;
        });
        document.addEventListener("click", function (e) { if (!searchForm.contains(e.target)) suggest.hidden = true; });
    }

    /* ---------- cart & wishlist (AJAX) ---------- */
    function bumpCart(count) {
        var el = $("#cartCount");
        if (!el) return;
        el.textContent = count;
        el.classList.toggle("is-empty", !count);
        el.classList.remove("bump"); void el.offsetWidth; el.classList.add("bump");
    }
    document.addEventListener("click", function (e) {
        var add = e.target.closest("[data-add-cart]");
        if (add) {
            e.preventDefault();
            var qtyInput = add.dataset.qtyInput && $(add.dataset.qtyInput);
            var qty = qtyInput ? parseInt(qtyInput.value, 10) || 1 : 1;
            api("/cart/add", { product_id: add.dataset.addCart, qty: qty }).then(function (r) {
                if (r.status === 401 && r.login) { window.location.href = r.login; return; }
                if (r.ok) {
                    bumpCart(r.count);
                    toast(r.message, "success", { href: "/cart", text: "View cart" });
                    if (add.classList.contains("add-btn")) {
                        var old = add.innerHTML; add.classList.add("done"); add.innerHTML = '<i class="fa-solid fa-check"></i>';
                        setTimeout(function () { add.classList.remove("done"); add.innerHTML = old; }, 1100);
                    }
                } else toast(r.message || "Couldn't add that item.", "error");
            }).catch(function () { toast("Network problem - please try again.", "error"); });
            return;
        }
        var wish = e.target.closest("[data-wish]");
        if (wish) {
            e.preventDefault();
            fetch("/wishlist/toggle/" + wish.dataset.wish, {
                method: "POST", credentials: "same-origin",
                headers: { "X-CSRF-Token": csrf, "X-Requested-With": "fetch" }
            }).then(function (r) { return r.json().then(function (j) { j.status = r.status; return j; }); }).then(function (r) {
                if (r.status === 401 && r.login) { window.location.href = r.login; return; }
                if (r.ok) {
                    wish.classList.toggle("active", r.active);
                    var icon = wish.querySelector("i");
                    icon.className = (r.active ? "fa-solid" : "fa-regular") + " fa-heart";
                    wish.classList.remove("pop"); void wish.offsetWidth; wish.classList.add("pop");
                    toast(r.message, "success");
                }
            });
            return;
        }
        var copy = e.target.closest("[data-copy]");
        if (copy && navigator.clipboard) {
            navigator.clipboard.writeText(copy.dataset.copy).then(function () { toast("Coupon " + copy.dataset.copy + " copied!", "success"); });
        }
    });

    /* ---------- qty steppers, auto-submit, confirm ---------- */
    $$(".qty-stepper").forEach(function (box) {
        var input = $("input", box), max = parseInt(box.dataset.max, 10) || 10;
        $$("[data-step]", box).forEach(function (btn) {
            btn.addEventListener("click", function () {
                var min = parseInt(input.min, 10); if (isNaN(min)) min = 1;
                var v = (parseInt(input.value, 10) || min) + parseInt(btn.dataset.step, 10);
                input.value = Math.max(min, Math.min(max, v));
                input.dispatchEvent(new Event("change", { bubbles: true }));
            });
        });
    });
    $$("[data-autosubmit]").forEach(function (el) {
        el.addEventListener("change", function () { el.form && el.form.submit(); });
    });
    $$("form[data-confirm]").forEach(function (f) {
        f.addEventListener("submit", function (e) { if (!window.confirm(f.dataset.confirm)) e.preventDefault(); });
    });

    /* ---------- auth forms ---------- */
    $$("[data-toggle-pw]").forEach(function (b) {
        b.addEventListener("click", function () {
            var input = $("input", b.parentElement), show = input.type === "password";
            input.type = show ? "text" : "password";
            b.innerHTML = '<i class="fa-regular ' + (show ? "fa-eye-slash" : "fa-eye") + '"></i>';
        });
    });
    $$("[data-fill]").forEach(function (b) {
        b.addEventListener("click", function () {
            var parts = b.dataset.fill.split("|");
            $("#email").value = parts[0]; $("#password").value = parts[1];
            $("#email").closest("form").submit();
        });
    });
    var pw = $("[data-strength]"), meter = $("#strength");
    if (pw && meter) {
        pw.addEventListener("input", function () {
            var v = pw.value, s = 0;
            if (v.length >= 8) s++; if (/[A-Z]/.test(v) && /[a-z]/.test(v)) s++; if (/\d/.test(v)) s++; if (/[^A-Za-z0-9]/.test(v) || v.length >= 12) s++;
            meter.dataset.level = v ? s : 0;
        });
    }

    /* ---------- shop filters ---------- */
    $$("[data-toggle-filters]").forEach(function (b) {
        b.addEventListener("click", function () {
            $("#filters").classList.toggle("open");
            $(".filters-backdrop").classList.toggle("open");
        });
    });
    $$(".quick-prices button").forEach(function (b) {
        b.addEventListener("click", function () {
            var r = b.dataset.price.split("-"), f = $("#filterForm");
            f.min_price.value = r[0]; f.max_price.value = r[1]; f.submit();
        });
    });

    /* ---------- product tabs ---------- */
    $$("[data-tabs]").forEach(function (box) {
        var tabs = $$(".tab", box), panels = $$(".tab-panel", box);
        function open(name) {
            tabs.forEach(function (t) { t.classList.toggle("active", t.dataset.tab === name); });
            panels.forEach(function (p) { p.classList.toggle("active", p.dataset.panel === name); });
        }
        tabs.forEach(function (t) { t.addEventListener("click", function () { open(t.dataset.tab); }); });
        if (location.hash === "#reviews") open("reviews");
        $$('a[href="#reviews"]').forEach(function (a) { a.addEventListener("click", function () { open("reviews"); }); });
    });

    /* ---------- reveal on scroll, count-up, tilt, ripple ---------- */
    var reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if ("IntersectionObserver" in window) {
        var io = new IntersectionObserver(function (entries) {
            entries.forEach(function (en) {
                if (!en.isIntersecting) return;
                en.target.classList.add("visible"); io.unobserve(en.target);
            });
        }, { threshold: 0.12, rootMargin: "0px 0px -40px 0px" });
        $$(".reveal").forEach(function (el) { io.observe(el); });

        var cio = new IntersectionObserver(function (entries) {
            entries.forEach(function (en) {
                if (!en.isIntersecting) return;
                cio.unobserve(en.target);
                var end = parseInt(en.target.dataset.count, 10), t0 = null;
                if (reduce || isNaN(end)) return;
                (function step(ts) {
                    t0 = t0 || ts;
                    var p = Math.min((ts - t0) / 1400, 1), eased = 1 - Math.pow(1 - p, 3);
                    en.target.textContent = Math.round(end * eased).toLocaleString();
                    if (p < 1) requestAnimationFrame(step);
                })(performance.now());
            });
        }, { threshold: 0.4 });
        $$("[data-count]").forEach(function (el) { cio.observe(el); });
    } else { $$(".reveal").forEach(function (el) { el.classList.add("visible"); }); }

    if (!reduce && window.matchMedia("(hover: hover)").matches) {
        $$(".tilt").forEach(function (card) {
            card.addEventListener("mousemove", function (e) {
                var r = card.getBoundingClientRect(), x = (e.clientX - r.left) / r.width - .5, y = (e.clientY - r.top) / r.height - .5;
                card.classList.add("tilting");
                card.style.setProperty("--ry", (x * 7).toFixed(2) + "deg");
                card.style.setProperty("--rx", (-y * 7).toFixed(2) + "deg");
            });
            card.addEventListener("mouseleave", function () {
                card.classList.remove("tilting");
                card.style.setProperty("--ry", "0deg"); card.style.setProperty("--rx", "0deg");
            });
        });
    }
    document.addEventListener("click", function (e) {
        var b = e.target.closest(".btn");
        if (!b || reduce) return;
        var r = b.getBoundingClientRect(), s = document.createElement("span"), d = Math.max(r.width, r.height);
        s.className = "ripple"; s.style.width = s.style.height = d + "px";
        s.style.left = e.clientX - r.left - d / 2 + "px"; s.style.top = e.clientY - r.top - d / 2 + "px";
        b.appendChild(s); setTimeout(function () { s.remove(); }, 650);
    });

    /* ---------- countdown to end of today ---------- */
    $$("[data-countdown]").forEach(function (box) {
        var h = $('[data-cd="h"]', box), m = $('[data-cd="m"]', box), s = $('[data-cd="s"]', box);
        function tick() {
            var now = new Date(), end = new Date(now); end.setHours(23, 59, 59, 999);
            var left = Math.max(0, Math.floor((end - now) / 1000)), pad = function (n) { return String(n).padStart(2, "0"); };
            h.textContent = pad(Math.floor(left / 3600)); m.textContent = pad(Math.floor(left % 3600 / 60)); s.textContent = pad(left % 60);
        }
        tick(); setInterval(tick, 1000);
    });

    /* ---------- behaviour tracking (stored in the document store) ---------- */
    document.addEventListener("click", function (e) {
        var t = e.target.closest("[data-track-click]");
        if (t) api("/api/track", { type: "click", product_id: parseInt(t.dataset.trackClick, 10), path: location.pathname }).catch(function () {});
    });
    var started = Date.now(), sent = false, productEl = $("[data-page-product]");
    function sendTime() {
        if (sent) return;
        var secs = Math.round((Date.now() - started) / 1000);
        if (secs < 2) return;
        sent = true;
        fetch("/api/track", {
            method: "POST", keepalive: true, credentials: "same-origin",
            headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
            body: JSON.stringify({ type: "time_spent", duration: secs, path: location.pathname,
                product_id: productEl ? parseInt(productEl.dataset.pageProduct, 10) : null })
        }).catch(function () {});
    }
    document.addEventListener("visibilitychange", function () { if (document.visibilityState === "hidden") sendTime(); });
    window.addEventListener("pagehide", sendTime);
})();
