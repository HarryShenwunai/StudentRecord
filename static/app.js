/* 乐学 Joy · 共享前端交互层（无框架，服务端渲染页面通用） */
(function () {
  "use strict";

  function ready(fn) {
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", fn);
    } else {
      fn();
    }
  }

  /* ——— 统一表单提交反馈：busy / 禁用重复提交 / 处理中文案 ——— */
  var pendingEntries = [];

  function restorePending() {
    while (pendingEntries.length) {
      var entry = pendingEntries.pop();
      entry.buttons.forEach(function (item) {
        item.btn.classList.remove("is-loading");
        item.btn.removeAttribute("aria-busy");
        item.btn.textContent = item.text;
        item.btn.disabled = item.wasDisabled;
      });
      if (entry.note) {
        entry.note.hidden = true;
      }
    }
  }

  function initFormLoading() {
    document.querySelectorAll("form").forEach(function (form) {
      if (form.hasAttribute("data-no-loading")) return;
      form.addEventListener("submit", function (ev) {
        if (ev.defaultPrevented) return;
        var submitter = ev.submitter || form.querySelector('[type="submit"]');
        if (!submitter || submitter.disabled) return;
        var entry = { buttons: [], note: null };
        form.querySelectorAll('[type="submit"]').forEach(function (btn) {
          entry.buttons.push({
            btn: btn,
            text: btn.textContent,
            wasDisabled: btn.disabled
          });
          if (btn === submitter) {
            btn.classList.add("is-loading");
            btn.setAttribute("aria-busy", "true");
            if (btn.dataset.loadingText) {
              btn.textContent = btn.dataset.loadingText;
            }
          }
          btn.disabled = true;
        });
        if (form.dataset.loadingNote) {
          var note = document.querySelector(form.dataset.loadingNote);
          if (note) {
            note.hidden = false;
            entry.note = note;
          }
        }
        pendingEntries.push(entry);
      });
    });

    window.addEventListener("pageshow", function (ev) {
      if (ev.persisted) {
        restorePending();
      }
    });
  }

  /* ——— 文件选择预览：缩略图或文件名列表 ——— */
  function formatSize(bytes) {
    if (bytes >= 1048576) return (bytes / 1048576).toFixed(1) + " MB";
    if (bytes >= 1024) return Math.round(bytes / 1024) + " KB";
    return bytes + " B";
  }

  function initFilePreview() {
    document
      .querySelectorAll('input[type="file"][data-file-preview]')
      .forEach(function (input) {
        var mode = input.dataset.filePreview;
        var unit = input.dataset.filePreviewUnit || "个文件";
        var box = document.createElement("div");
        box.className = "file-preview";
        box.setAttribute("aria-live", "polite");
        box.hidden = true;
        // 部分输入框包在 <label> 里，点击预览区不应再次触发文件选择
        box.addEventListener("click", function (ev) {
          ev.preventDefault();
        });
        input.insertAdjacentElement("afterend", box);
        var objectUrls = [];

        input.addEventListener("change", function () {
          objectUrls.forEach(function (url) {
            URL.revokeObjectURL(url);
          });
          objectUrls = [];
          box.innerHTML = "";
          var files = Array.prototype.slice.call(input.files || []);
          if (!files.length) {
            box.hidden = true;
            return;
          }
          var count = document.createElement("p");
          count.className = "file-preview-count";
          count.textContent = "已选 " + files.length + " " + unit;
          box.appendChild(count);
          var list = document.createElement("ul");
          list.className = "file-preview-list";
          files.forEach(function (file) {
            var item = document.createElement("li");
            item.className = "file-preview-item";
            if (mode === "thumbs" && /^image\//.test(file.type)) {
              var img = document.createElement("img");
              img.className = "file-preview-thumb";
              img.alt = "";
              var url = URL.createObjectURL(file);
              objectUrls.push(url);
              img.src = url;
              item.appendChild(img);
            }
            var name = document.createElement("span");
            name.className = "file-preview-name";
            name.textContent = file.name;
            var size = document.createElement("span");
            size.className = "file-preview-size";
            size.textContent = formatSize(file.size);
            item.appendChild(name);
            item.appendChild(size);
            list.appendChild(item);
          });
          box.appendChild(list);
          box.hidden = false;
        });
      });
  }

  /* ——— 拍照判卷：分张 / 汇总标签切换（保持 aria 语义） ——— */
  function initPhotoGradeTabs() {
    var root = document.getElementById("photo-grade-results");
    if (!root) return;
    var tabs = Array.prototype.slice.call(root.querySelectorAll(".photo-grade-tab"));
    var per = document.getElementById("photo-grade-per");
    var agg = document.getElementById("photo-grade-agg");
    if (!tabs.length || !per || !agg) return;

    function animate(panel) {
      panel.classList.remove("view-enter");
      void panel.offsetWidth;
      panel.classList.add("view-enter");
    }

    function showView(name, focusTab) {
      var showPer = name !== "agg";
      per.classList.toggle("is-hidden", !showPer);
      if (showPer) {
        per.removeAttribute("hidden");
      } else {
        per.setAttribute("hidden", "");
      }
      agg.classList.toggle("is-hidden", showPer);
      if (showPer) {
        agg.setAttribute("hidden", "");
      } else {
        agg.removeAttribute("hidden");
      }
      animate(showPer ? per : agg);
      tabs.forEach(function (tab) {
        var active = tab.getAttribute("data-view") === name;
        tab.classList.toggle("is-active", active);
        tab.setAttribute("aria-selected", active ? "true" : "false");
        tab.setAttribute("tabindex", active ? "0" : "-1");
        if (active && focusTab) {
          tab.focus();
        }
      });
    }

    tabs.forEach(function (tab) {
      tab.addEventListener("click", function () {
        showView(tab.getAttribute("data-view") || "per", false);
      });
      tab.addEventListener("keydown", function (ev) {
        var key = ev.key;
        var idx = tabs.indexOf(tab);
        if (idx < 0) return;
        var next = -1;
        if (key === "ArrowRight" || key === "ArrowDown") {
          next = (idx + 1) % tabs.length;
        } else if (key === "ArrowLeft" || key === "ArrowUp") {
          next = (idx - 1 + tabs.length) % tabs.length;
        } else if (key === "Home") {
          next = 0;
        } else if (key === "End") {
          next = tabs.length - 1;
        } else {
          return;
        }
        ev.preventDefault();
        showView(tabs[next].getAttribute("data-view") || "per", true);
      });
    });
  }

  /* ——— 用户表单：角色联动家长绑定与权限默认值 ——— */
  function initRoleForms() {
    document.querySelectorAll("[data-role-select]").forEach(function (select) {
      var form = select.form || document;
      var bind = select.dataset.parentBind
        ? document.querySelector(select.dataset.parentBind)
        : null;
      var defaults = null;
      if (select.dataset.permDefaults) {
        var defaultsEl = document.querySelector(select.dataset.permDefaults);
        if (defaultsEl) {
          try {
            defaults = JSON.parse(defaultsEl.textContent || "{}");
          } catch (e) {
            defaults = null;
          }
        }
      }

      function applyRole() {
        var role = select.value;
        if (bind) {
          bind.style.display = role === "parent" ? "block" : "none";
        }
        if (defaults) {
          var set = {};
          (defaults[role] || []).forEach(function (code) {
            set[code] = true;
          });
          form.querySelectorAll(".perm-box").forEach(function (box) {
            if (box.disabled) return;
            box.checked = !!set[box.value];
          });
        }
      }

      select.addEventListener("change", applyRole);
      applyRole();
    });
  }

  /* ——— 教师通行 Key 倒计时与自动刷新 ——— */
  function initTeacherKey() {
    var wrap = document.querySelector("[data-teacher-key]");
    if (!wrap) return;
    var url = wrap.dataset.url;
    var codeEl = wrap.querySelector("[data-key-code]");
    var secEl = wrap.querySelector("[data-key-seconds]");
    var ringEl = wrap.querySelector("[data-key-ring]");
    if (!url || !codeEl || !secEl) return;
    var remaining = parseInt(secEl.textContent, 10) || 60;
    var RING_MAX = 60;
    var RING_CIRC = ringEl
      ? parseFloat(ringEl.getAttribute("stroke-dasharray")) || 2 * Math.PI * 14
      : 0;
    var reduceMotion =
      window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    function setRing(secs) {
      if (!ringEl || !RING_CIRC) return;
      var ratio = Math.max(0, Math.min(1, secs / RING_MAX));
      var offset = RING_CIRC * (1 - ratio);
      if (reduceMotion) {
        ringEl.style.transition = "none";
      }
      ringEl.style.strokeDashoffset = String(offset);
    }

    function applyPayload(data) {
      if (!data || !data.code) return;
      codeEl.textContent = data.code;
      remaining = parseInt(data.seconds_remaining, 10) || 60;
      secEl.textContent = String(remaining);
      setRing(remaining);
    }

    function tick() {
      remaining -= 1;
      if (remaining <= 0) {
        fetch(url, { credentials: "same-origin" })
          .then(function (r) {
            return r.ok ? r.json() : null;
          })
          .then(applyPayload)
          .catch(function () {
            remaining = 1;
            setRing(remaining);
          });
      } else {
        secEl.textContent = String(remaining);
        setRing(remaining);
      }
    }

    setRing(remaining);
    setInterval(tick, 1000);
  }

  /* ——— 首页概览数字跳动 ——— */
  function initCountUp() {
    var nodes = document.querySelectorAll("[data-count-to]");
    if (!nodes.length) return;
    var reduceMotion =
      window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    var DURATION = 700;

    function easeOutCubic(t) {
      return 1 - Math.pow(1 - t, 3);
    }

    function animate(el, target) {
      if (reduceMotion || target === 0) {
        el.textContent = String(target);
        return;
      }
      var start = null;
      function frame(ts) {
        if (start === null) start = ts;
        var t = Math.min(1, (ts - start) / DURATION);
        var value = Math.round(target * easeOutCubic(t));
        el.textContent = String(value);
        if (t < 1) {
          requestAnimationFrame(frame);
        } else {
          el.textContent = String(target);
        }
      }
      el.textContent = "0";
      requestAnimationFrame(frame);
    }

    function run(el) {
      if (el.getAttribute("data-count-done") === "1") return;
      el.setAttribute("data-count-done", "1");
      var raw = el.getAttribute("data-count-to");
      var target = parseInt(raw, 10);
      if (isNaN(target)) {
        el.textContent = raw || "0";
        return;
      }
      animate(el, target);
    }

    if (!("IntersectionObserver" in window)) {
      Array.prototype.forEach.call(nodes, run);
      return;
    }

    var observer = new IntersectionObserver(
      function (entries) {
        entries.forEach(function (entry) {
          if (!entry.isIntersecting) return;
          run(entry.target);
          observer.unobserve(entry.target);
        });
      },
      { threshold: 0.35 }
    );

    Array.prototype.forEach.call(nodes, function (el) {
      observer.observe(el);
    });
  }

  /* ——— Landing 克制墨晕（fine pointer only；非青绿跟随） ——— */
  function initLandingGlow() {
    var hero = document.querySelector("[data-landing-glow]");
    if (!hero) return;
    var reduceMotion =
      window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (reduceMotion) return;
    var finePointer =
      window.matchMedia && window.matchMedia("(pointer: fine)").matches;
    if (!finePointer) return;

    var root = document.body;
    root.classList.add("is-glow-follow");
    var pending = false;
    var nextX = 0;
    var nextY = 0;

    function apply() {
      pending = false;
      /* Low-amplitude ink wash drift (±3) — not teal pointer chase */
      root.style.setProperty("--glow-x", String(nextX));
      root.style.setProperty("--glow-y", String(nextY));
    }

    function onMove(e) {
      var w = window.innerWidth || 1;
      var h = window.innerHeight || 1;
      nextX = ((e.clientX / w) * 2 - 1) * 3;
      nextY = ((e.clientY / h) * 2 - 1) * 3;
      if (!pending) {
        pending = true;
        requestAnimationFrame(apply);
      }
    }

    window.addEventListener("pointermove", onMove, { passive: true });
  }

  /* ——— 学习总结图表（页面已加载 Chart.js 时启用） ——— */
  function initSummaryCharts() {
    var el = document.getElementById("summary-chart-data");
    if (!el || typeof Chart === "undefined") return;
    var payloads;
    try {
      payloads = JSON.parse(el.textContent || "[]");
    } catch (e) {
      return;
    }
    var pctTick = function (v) {
      return v * 100 + "%";
    };
    payloads.forEach(function (s, i) {
      var series = s.accuracy_series || [];
      if (series.length) {
        var lineCtx = document.getElementById("chart-line-" + i);
        if (lineCtx) {
          new Chart(lineCtx, {
            type: "line",
            data: {
              labels: series.map(function (p) {
                return p.date || "#" + (p.id || "");
              }),
              datasets: [
                {
                  label: "正确率",
                  data: series.map(function (p) {
                    return p.accuracy;
                  }),
                  borderColor: "#0A0A0A",
                  backgroundColor: "rgba(184,149,44,0.18)",
                  tension: 0.25,
                  fill: true
                }
              ]
            },
            options: {
              responsive: true,
              scales: {
                y: { min: 0, max: 1, ticks: { callback: pctTick } }
              }
            }
          });
        }
      }
      var c = s.cohort || {};
      if (
        c.cohort_status === "ok" &&
        s.average_accuracy != null &&
        c.cohort_avg_accuracy != null
      ) {
        var barCtx = document.getElementById("chart-bar-" + i);
        if (barCtx) {
          new Chart(barCtx, {
            type: "bar",
            data: {
              labels: ["该生均值", "年级均值"],
              datasets: [
                {
                  label: "正确率",
                  data: [s.average_accuracy, c.cohort_avg_accuracy],
                  backgroundColor: ["#0A0A0A", "#B8952C"]
                }
              ]
            },
            options: {
              responsive: true,
              scales: {
                y: { min: 0, max: 1, ticks: { callback: pctTick } }
              },
              plugins: { legend: { display: false } }
            }
          });
        }
      }
      var dist = s.progress_distribution || {};
      var defectCount = s.defect_count || 0;
      if (defectCount > 0) {
        var doughCtx = document.getElementById("chart-doughnut-" + i);
        if (doughCtx) {
          new Chart(doughCtx, {
            type: "doughnut",
            data: {
              labels: ["未开始", "改进中", "已掌握"],
              datasets: [
                {
                  data: [
                    dist["Not started"] || 0,
                    dist["Improving"] || 0,
                    dist["Mastered"] || 0
                  ],
                  backgroundColor: ["#5a5e66", "#c4842d", "#2f6b4f"]
                }
              ]
            },
            options: { responsive: true }
          });
        }
      }
    });
  }

  /* ——— 手机导航抽屉：复用同一套 nav/user-bar DOM（无重复链接、无第二登出表单） ——— */
  function initMobileNav() {
    var header = document.querySelector("[data-mobile-nav]");
    if (!header) return;
    var toggle = header.querySelector("[data-mobile-nav-toggle]");
    var panel = header.querySelector("[data-mobile-nav-panel]");
    var backdrop = header.querySelector("[data-mobile-nav-backdrop]");
    if (!toggle || !panel) return;

    var mq = window.matchMedia("(max-width: 640px)");

    function setOpen(open) {
      if (!mq.matches) {
        open = false;
      }
      header.classList.toggle("is-nav-open", open);
      document.body.classList.toggle("is-nav-locked", open);
      toggle.setAttribute("aria-expanded", open ? "true" : "false");
      if (backdrop) {
        backdrop.hidden = !open;
      }
    }

    function isOpen() {
      return header.classList.contains("is-nav-open");
    }

    toggle.addEventListener("click", function () {
      setOpen(!isOpen());
    });

    if (backdrop) {
      backdrop.addEventListener("click", function () {
        setOpen(false);
      });
    }

    panel.querySelectorAll("a").forEach(function (link) {
      link.addEventListener("click", function () {
        setOpen(false);
      });
    });

    document.addEventListener("keydown", function (ev) {
      if (ev.key === "Escape" && isOpen()) {
        setOpen(false);
        toggle.focus();
      }
    });

    function onViewportChange() {
      if (!mq.matches) {
        setOpen(false);
      }
    }

    if (typeof mq.addEventListener === "function") {
      mq.addEventListener("change", onViewportChange);
    } else if (typeof mq.addListener === "function") {
      mq.addListener(onViewportChange);
    }

    setOpen(false);
  }

  /* ——— Material nav menus (desktop) ——— */
  function initNavMenus() {
    var nav = document.querySelector("[data-md-nav]");
    if (!nav) return;
    var menus = Array.prototype.slice.call(nav.querySelectorAll("[data-md-menu]"));
    if (!menus.length) return;
    var mq = window.matchMedia("(max-width: 640px)");
    var reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)");

    function isMobile() {
      return mq.matches;
    }

    function closeAll(except) {
      menus.forEach(function (menu) {
        if (except && menu === except) return;
        var trigger = menu.querySelector("[data-md-menu-trigger]");
        var panel = menu.querySelector("[data-md-menu-panel]");
        menu.classList.remove("is-open");
        if (trigger) trigger.setAttribute("aria-expanded", "false");
        if (panel && !isMobile()) panel.hidden = true;
      });
    }

    function openMenu(menu) {
      if (isMobile()) return;
      closeAll(menu);
      var trigger = menu.querySelector("[data-md-menu-trigger]");
      var panel = menu.querySelector("[data-md-menu-panel]");
      menu.classList.add("is-open");
      if (trigger) trigger.setAttribute("aria-expanded", "true");
      if (panel) panel.hidden = false;
      if (!reduceMotion.matches && panel) {
        panel.style.opacity = "0";
        panel.style.transform = "translateY(-4px)";
        requestAnimationFrame(function () {
          panel.style.transition = "opacity 0.14s ease, transform 0.14s ease";
          panel.style.opacity = "1";
          panel.style.transform = "translateY(0)";
        });
      }
    }

    function syncMobile() {
      menus.forEach(function (menu) {
        var panel = menu.querySelector("[data-md-menu-panel]");
        var trigger = menu.querySelector("[data-md-menu-trigger]");
        menu.classList.remove("is-open");
        if (trigger) trigger.setAttribute("aria-expanded", "false");
        if (!panel) return;
        if (isMobile()) {
          panel.hidden = false;
          panel.style.opacity = "";
          panel.style.transform = "";
          panel.style.transition = "";
        } else {
          panel.hidden = true;
        }
      });
    }

    menus.forEach(function (menu) {
      var trigger = menu.querySelector("[data-md-menu-trigger]");
      var panel = menu.querySelector("[data-md-menu-panel]");
      if (!trigger || !panel) return;

      trigger.addEventListener("click", function (ev) {
        if (isMobile()) return;
        ev.preventDefault();
        ev.stopPropagation();
        if (menu.classList.contains("is-open")) {
          closeAll();
        } else {
          openMenu(menu);
        }
      });

      trigger.addEventListener("keydown", function (ev) {
        if (isMobile()) return;
        if (ev.key === "ArrowDown" || ev.key === "Enter" || ev.key === " ") {
          ev.preventDefault();
          openMenu(menu);
          var first = panel.querySelector('[role="menuitem"], a, button');
          if (first) first.focus();
        }
      });

      panel.addEventListener("keydown", function (ev) {
        if (isMobile()) return;
        var items = Array.prototype.slice.call(
          panel.querySelectorAll('[role="menuitem"], a.md-menu-foot, button.md-menu-foot, a[href]')
        );
        if (!items.length) return;
        var idx = items.indexOf(document.activeElement);
        if (ev.key === "Escape") {
          ev.preventDefault();
          closeAll();
          trigger.focus();
        } else if (ev.key === "ArrowDown") {
          ev.preventDefault();
          items[(idx + 1) % items.length].focus();
        } else if (ev.key === "ArrowUp") {
          ev.preventDefault();
          items[(idx - 1 + items.length) % items.length].focus();
        } else if (ev.key === "Home") {
          ev.preventDefault();
          items[0].focus();
        } else if (ev.key === "End") {
          ev.preventDefault();
          items[items.length - 1].focus();
        }
      });
    });

    nav.querySelectorAll("[data-md-menu-open]").forEach(function (btn) {
      btn.addEventListener("click", function (ev) {
        if (isMobile()) return;
        ev.preventDefault();
        ev.stopPropagation();
        var id = btn.getAttribute("data-md-menu-open");
        var target = nav.querySelector('[data-md-menu-id="' + id + '"]');
        if (target) openMenu(target);
      });
    });

    document.addEventListener("click", function (ev) {
      if (isMobile()) return;
      if (!nav.contains(ev.target)) closeAll();
    });

    document.addEventListener("keydown", function (ev) {
      if (ev.key === "Escape" && !isMobile()) closeAll();
    });

    if (typeof mq.addEventListener === "function") {
      mq.addEventListener("change", syncMobile);
    } else if (typeof mq.addListener === "function") {
      mq.addListener(syncMobile);
    }

    syncMobile();
  }

  /* ——— Pedagogy book cover + bay slider ——— */
  function initBookHero() {
    var hero = document.querySelector("[data-book-hero]");
    if (!hero) return;
    var cover = hero.querySelector("[data-book-cover]");
    if (!cover) return;
    var reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)");

    function setOpen(open) {
      if (reduceMotion.matches) {
        hero.classList.add("is-open");
        cover.setAttribute("aria-expanded", "true");
        return;
      }
      hero.classList.toggle("is-open", open);
      cover.setAttribute("aria-expanded", open ? "true" : "false");
    }

    if (reduceMotion.matches) {
      setOpen(true);
    }

    cover.addEventListener("click", function () {
      if (reduceMotion.matches) return;
      setOpen(!hero.classList.contains("is-open"));
    });

    cover.addEventListener("keydown", function (ev) {
      if (ev.key === "Enter" || ev.key === " ") {
        ev.preventDefault();
        if (reduceMotion.matches) return;
        setOpen(!hero.classList.contains("is-open"));
      }
    });
  }

  function initBaySlider() {
    var slider = document.querySelector("[data-bay-slider]");
    if (!slider) return;
    var prev = document.querySelector("[data-bay-prev]");
    var next = document.querySelector("[data-bay-next]");

    function slideBy(dir) {
      var slide = slider.querySelector(".bay-slide");
      var amount = slide ? slide.getBoundingClientRect().width + 16 : slider.clientWidth * 0.85;
      slider.scrollBy({ left: dir * amount, behavior: "smooth" });
    }

    if (prev) {
      prev.addEventListener("click", function () {
        slideBy(-1);
      });
    }
    if (next) {
      next.addEventListener("click", function () {
        slideBy(1);
      });
    }
  }

  ready(function () {
    initFormLoading();
    initFilePreview();
    initPhotoGradeTabs();
    initRoleForms();
    initTeacherKey();
    initCountUp();
    initLandingGlow();
    initSummaryCharts();
    initMobileNav();
    initNavMenus();
    initBookHero();
    initBaySlider();
  });
})();
