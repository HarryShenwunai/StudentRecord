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
  var uiI18n = {};

  function readUiI18n() {
    var el = document.getElementById("ui-feedback-i18n");
    if (!el) return;
    try {
      uiI18n = JSON.parse(el.textContent || "{}") || {};
    } catch (e) {
      uiI18n = {};
    }
  }

  function tUi(key, fallback) {
    return uiI18n[key] || fallback || key;
  }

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
      if (entry.form) {
        entry.form.removeAttribute("aria-busy");
        entry.form.classList.remove("is-submitting");
      }
      if (entry.results) {
        entry.results.removeAttribute("aria-busy");
        entry.results.classList.remove("block-loading");
      }
    }
  }

  function initFormLoading() {
    document.querySelectorAll("form").forEach(function (form) {
      if (form.hasAttribute("data-no-loading")) return;
      form.addEventListener("submit", function (ev) {
        if (ev.defaultPrevented) return;
        if (form.getAttribute("aria-busy") === "true") {
          ev.preventDefault();
          return;
        }
        var submitter = ev.submitter || form.querySelector('[type="submit"]');
        if (!submitter || submitter.disabled) return;
        var entry = { buttons: [], note: null, form: form, results: null };
        form.setAttribute("aria-busy", "true");
        form.classList.add("is-submitting");
        form.querySelectorAll('[type="submit"]').forEach(function (btn) {
          entry.buttons.push({
            btn: btn,
            text: btn.textContent,
            wasDisabled: btn.disabled
          });
          if (btn === submitter) {
            btn.classList.add("is-loading");
            btn.setAttribute("aria-busy", "true");
            var loadingText =
              btn.dataset.loadingText ||
              (form.method && form.method.toLowerCase() === "get"
                ? tUi("querying", "正在查询…")
                : tUi("processing", "正在处理…"));
            btn.textContent = loadingText;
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
        var resultsSel = form.getAttribute("data-results") || form.dataset.resultsTarget;
        if (resultsSel) {
          var results = document.querySelector(resultsSel);
          if (results) {
            results.setAttribute("aria-busy", "true");
            results.classList.add("block-loading");
            entry.results = results;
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

  /* ——— GET 筛选：结果区 busy（与表单提交共用 hooks） ——— */
  function initFilterBusy() {
    document.querySelectorAll("form.filter-bar, form[data-filter], .filter-bar form").forEach(function (form) {
      if (!form.getAttribute("data-results") && !form.dataset.resultsTarget) {
        var next = form.closest(".panel");
        var results =
          (next && next.parentElement && next.parentElement.querySelector("[data-results]")) ||
          document.querySelector("[data-results]");
        if (results && results.id) {
          form.setAttribute("data-results", "#" + results.id);
        }
      }
    });
  }

  /* ——— 删除确认：锁定行 + 返回页短 row-exit ——— */
  function initDeleteRows() {
    document.querySelectorAll("form[data-confirm-delete]").forEach(function (form) {
      form.addEventListener("submit", function (ev) {
        if (form.hasAttribute("data-delete-confirmed")) return;
        var msg =
          form.getAttribute("data-confirm-delete") ||
          tUi("confirmDelete", "确定删除？此操作不可撤销。");
        if (!window.confirm(msg)) {
          ev.preventDefault();
          restorePending();
          return;
        }
        form.setAttribute("data-delete-confirmed", "1");
        var row = form.closest("tr");
        if (row) {
          row.classList.add("is-deleting");
          row.setAttribute("aria-busy", "true");
          try {
            sessionStorage.setItem("lx-row-exit", row.getAttribute("data-row-id") || "1");
          } catch (e) {}
        }
      });
    });

    try {
      if (sessionStorage.getItem("lx-row-exit")) {
        sessionStorage.removeItem("lx-row-exit");
        var flashOk = document.querySelector(".flash-ok, .flash-success");
        if (flashOk && !prefersReducedMotion()) {
          document.documentElement.classList.add("had-delete-success");
        }
      }
    } catch (e) {}
  }

  /* ——— Flash：图标、关闭、错误聚焦、冲突恢复 ——— */
  function initFlashEnhance() {
    var list = document.querySelector("[data-flash-list]");
    if (!list) return;
    var flashes = Array.prototype.slice.call(list.querySelectorAll(".flash"));
    flashes.forEach(function (flash, idx) {
      if (flash.querySelector(".flash__body")) return;
      var text = flash.textContent;
      var isError = flash.classList.contains("flash-error");
      var isOk = flash.classList.contains("flash-ok") || flash.classList.contains("flash-success");
      flash.textContent = "";
      var icon = document.createElement("span");
      icon.className = "flash__icon";
      icon.setAttribute("aria-hidden", "true");
      icon.textContent = isError ? "!" : isOk ? "✓" : "·";
      var body = document.createElement("div");
      body.className = "flash__body";
      body.textContent = text;
      var dismiss = document.createElement("button");
      dismiss.type = "button";
      dismiss.className = "flash__dismiss";
      dismiss.setAttribute("aria-label", tUi("dismiss", "关闭"));
      dismiss.textContent = "×";
      dismiss.addEventListener("click", function () {
        flash.hidden = true;
      });
      flash.appendChild(icon);
      flash.appendChild(body);
      flash.appendChild(dismiss);
      if (isError && idx === 0) {
        flash.setAttribute("tabindex", "-1");
        try {
          flash.focus({ preventScroll: false });
        } catch (e) {
          flash.focus();
        }
      }
    });

    var conflict = document.querySelector("[data-conflict-banner]");
    if (conflict) {
      conflict.hidden = false;
    }
  }

  /* ——— Classic/Evidence tabs：方向键 + 保持筛选 ——— */
  function initAnalysisTabs() {
    var tablist = document.querySelector(".analysis-tabs[role='tablist']");
    if (!tablist) return;
    var tabs = Array.prototype.slice.call(tablist.querySelectorAll('[role="tab"]'));
    if (tabs.length < 2) return;

    tabs.forEach(function (tab, i) {
      tab.setAttribute("tabindex", tab.classList.contains("is-active") ? "0" : "-1");
      tab.addEventListener("keydown", function (ev) {
        var next = -1;
        if (ev.key === "Enter" || ev.key === " ") {
          ev.preventDefault();
          tab.click();
          return;
        }
        if (ev.key === "ArrowRight" || ev.key === "ArrowDown") {
          next = (i + 1) % tabs.length;
        } else if (ev.key === "ArrowLeft" || ev.key === "ArrowUp") {
          next = (i - 1 + tabs.length) % tabs.length;
        } else if (ev.key === "Home") {
          next = 0;
        } else if (ev.key === "End") {
          next = tabs.length - 1;
        }
        if (next < 0) return;
        ev.preventDefault();
        tabs[next].focus();
        if (ev.key === "Enter" || ev.key === " ") {
          /* focus only for arrows; activate on Enter handled by link */
        }
        if (ev.key.indexOf("Arrow") === 0 || ev.key === "Home" || ev.key === "End") {
          /* Move focus; activation is navigation via href click on Enter */
          tabs.forEach(function (t, j) {
            t.setAttribute("tabindex", j === next ? "0" : "-1");
          });
        }
      });
    });
  }

  /* ——— Login audience tabs: URL-backed, session-preserved, keyboard complete ——— */
  function initAuthAudienceTabs() {
    var tablist = document.querySelector("[data-auth-tabs][role='tablist']");
    if (!tablist) return;
    var tabs = Array.prototype.slice.call(tablist.querySelectorAll('[role="tab"]'));
    if (tabs.length < 2) return;

    tabs.forEach(function (tab, index) {
      tab.addEventListener("keydown", function (ev) {
        var next = -1;
        if (ev.key === "Enter" || ev.key === " ") {
          ev.preventDefault();
          tab.click();
          return;
        }
        if (ev.key === "ArrowRight" || ev.key === "ArrowDown") {
          next = (index + 1) % tabs.length;
        } else if (ev.key === "ArrowLeft" || ev.key === "ArrowUp") {
          next = (index - 1 + tabs.length) % tabs.length;
        } else if (ev.key === "Home") {
          next = 0;
        } else if (ev.key === "End") {
          next = tabs.length - 1;
        }
        if (next < 0) return;
        ev.preventDefault();
        tabs[next].focus();
        window.location.assign(tabs[next].href);
      });
    });
  }

  /* ——— 409 冲突恢复条 ——— */
  function initConflictRecovery() {
    var banner = document.querySelector("[data-conflict]");
    if (!banner) return;
    banner.classList.add("conflict-banner");
    var retry = banner.querySelector("[data-conflict-retry]");
    var view = banner.querySelector("[data-conflict-view]");
    if (retry) {
      retry.addEventListener("click", function () {
        var form = document.querySelector(retry.getAttribute("data-conflict-retry") || "form[data-version]");
        if (form) {
          var ver = form.querySelector('[name="expected_version"], [name="version"]');
          if (ver && banner.dataset.latestVersion) {
            ver.value = banner.dataset.latestVersion;
          }
          form.classList.add("is-dirty");
          var submit = form.querySelector('[type="submit"]');
          if (submit) submit.focus();
        }
      });
    }
    if (view && view.tagName === "BUTTON") {
      view.addEventListener("click", function () {
        window.location.reload();
      });
    }
  }

  /* ——— 共享状态轮询（供错题本 / 证据 / 拍照复用） ——— */
  function createStatusPoller(options) {
    var opts = options || {};
    var timer = null;
    var startedAt = 0;
    var attempt = 0;
    var stopped = false;
    var hiddenPaused = false;
    var baseMs = opts.baseMs || 1200;
    var maxMs = opts.maxMs || 12000;
    var tick = opts.tick || function () {};

    function schedule() {
      if (stopped || hiddenPaused) return;
      var elapsed = Date.now() - startedAt;
      var ms = Math.min(maxMs, baseMs * Math.pow(1.45, attempt));
      if (elapsed > (opts.maxDuration || 180000)) {
        stop();
        if (opts.onTimeout) opts.onTimeout();
        return;
      }
      timer = window.setTimeout(run, ms);
    }

    function run() {
      timer = null;
      if (stopped || document.hidden) {
        hiddenPaused = !!document.hidden;
        return;
      }
      attempt += 1;
      Promise.resolve(tick())
        .then(function (done) {
          if (done === true) {
            stop();
            if (opts.onDone) opts.onDone();
            return;
          }
          schedule();
        })
        .catch(function () {
          schedule();
        });
    }

    function start() {
      stopped = false;
      startedAt = Date.now();
      attempt = 0;
      if (timer) clearTimeout(timer);
      run();
    }

    function stop() {
      stopped = true;
      if (timer) {
        clearTimeout(timer);
        timer = null;
      }
    }

    function onVisibility() {
      if (document.hidden) {
        hiddenPaused = true;
        if (timer) {
          clearTimeout(timer);
          timer = null;
        }
      } else if (hiddenPaused && !stopped) {
        hiddenPaused = false;
        schedule();
      }
    }

    document.addEventListener("visibilitychange", onVisibility);

    return {
      start: start,
      stop: function () {
        stop();
        document.removeEventListener("visibilitychange", onVisibility);
      }
    };
  }

  function setLiveText(sel, text) {
    var el = typeof sel === "string" ? document.querySelector(sel) : sel;
    if (el) el.textContent = text || "";
  }

  window.LxFeedback = {
    createStatusPoller: createStatusPoller,
    setLiveText: setLiveText,
    tUi: tUi
  };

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
      ringEl.classList.toggle("is-urgent", secs > 0 && secs < 10);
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
    var reduceCharts =
      window.matchMedia &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    var pctTick = function (v) {
      return v * 100 + "%";
    };
    var noAnim = reduceCharts ? false : { duration: 0 };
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
                  borderColor: "#0A2540",
                  backgroundColor: "rgba(160,125,62,0.18)",
                  tension: 0.25,
                  fill: true
                }
              ]
            },
            options: {
              responsive: true,
              animation: noAnim,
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
                  backgroundColor: ["#0A2540", "#A07D3E"]
                }
              ]
            },
            options: {
              responsive: true,
              animation: noAnim,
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
                  backgroundColor: ["#5a5e66", "#A07D3E", "#2f6b4f"]
                }
              ]
            },
            options: { responsive: true, animation: noAnim }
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
          panel.style.transition =
            "opacity var(--motion-fast) var(--ease-out), transform var(--motion-fast) var(--ease-out)";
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

  /* ——— Pedagogy stories accordion (one open at a time, cinematic) ——— */
  function initStoryAccordion() {
    var root = document.querySelector("[data-story-accordion]");
    if (!root) return;
    var items = Array.prototype.slice.call(root.querySelectorAll("[data-story-item]"));
    if (!items.length) return;
    var reduce = prefersReducedMotion();
    var switching = false;

    function setOpen(item, open, immediate) {
      var row = item.querySelector("[data-story-toggle]");
      var btn = item.querySelector("[data-story-btn]");
      var panel = item.querySelector("[data-story-panel]");
      item.classList.toggle("is-open", open);
      if (row) row.setAttribute("aria-expanded", open ? "true" : "false");
      if (btn) btn.setAttribute("aria-expanded", open ? "true" : "false");
      if (!panel) return;
      if (open) {
        var wasHidden = panel.hidden;
        panel.hidden = false;
        panel.removeAttribute("hidden");
        if (wasHidden && !immediate && !reduce) {
          void panel.offsetHeight;
        }
      } else if (immediate || reduce) {
        panel.hidden = true;
        panel.setAttribute("hidden", "");
      } else {
        window.setTimeout(function () {
          if (!item.classList.contains("is-open")) {
            panel.hidden = true;
            panel.setAttribute("hidden", "");
          }
        }, 220);
      }
    }

    function openOnly(target) {
      if (switching) return;
      var current = items.filter(function (item) {
        return item.classList.contains("is-open") && item !== target;
      })[0];
      if (current && !reduce) {
        switching = true;
        setOpen(current, false, false);
        window.setTimeout(function () {
          items.forEach(function (item) {
            setOpen(item, item === target, false);
          });
          switching = false;
        }, 160);
        return;
      }
      items.forEach(function (item) {
        setOpen(item, item === target, reduce);
      });
    }

    function toggleItem(item) {
      if (item.classList.contains("is-open")) {
        setOpen(item, false, reduce);
      } else {
        openOnly(item);
      }
    }

    items.forEach(function (item) {
      var row = item.querySelector("[data-story-toggle]");
      var btn = item.querySelector("[data-story-btn]");
      if (!row) return;

      row.addEventListener("click", function (ev) {
        if (ev.target.closest("[data-story-read]")) return;
        if (ev.target.closest("[data-story-btn]")) return;
        toggleItem(item);
      });

      row.addEventListener("keydown", function (ev) {
        if (ev.target.closest("[data-story-read]")) return;
        if (ev.key === "Enter" || ev.key === " ") {
          ev.preventDefault();
          toggleItem(item);
        }
      });

      if (btn) {
        btn.addEventListener("click", function (ev) {
          ev.preventDefault();
          ev.stopPropagation();
          toggleItem(item);
        });
      }
    });
  }

  function prefersReducedMotion() {
    return !!(
      window.matchMedia &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches
    );
  }

  function isHomePage() {
    return !!(
      document.querySelector(".home-orient") ||
      document.querySelector(".home-links")
    );
  }

  function isLandingPage() {
    return !!document.querySelector("[data-landing-hero]");
  }

  /* ——— Layer 0: motion system ——— */
  function initMotionSystem() {
    document.documentElement.classList.toggle(
      "reduce-motion",
      prefersReducedMotion()
    );
  }

  /* ——— Landing reveal ——— */
  function initLandingReveal() {
    if (!isLandingPage() || isHomePage()) return;
    var hero = document.querySelector("[data-landing-hero]");
    if (!hero) return;
    var coarsePointer =
      window.matchMedia && window.matchMedia("(pointer: coarse)").matches;
    if (prefersReducedMotion() || coarsePointer || isLowEndDevice()) {
      hero.classList.add("is-ready");
      hero.classList.add("is-settled");
      return;
    }
    var settleTimer = 0;
    function settle() {
      if (settleTimer) window.clearTimeout(settleTimer);
      hero.classList.add("is-settled");
    }
    requestAnimationFrame(function () {
      hero.classList.add("is-ready");
      // The authored opening is finite; release compositor hints after its last frame.
      settleTimer = window.setTimeout(settle, 1960);
    });
  }

  /* ——— Landing presentation parallax (mesh + hero mark) ——— */
  function initLandingParallax() {
    if (!isLandingPage() || isHomePage() || prefersReducedMotion()) return;
    if (window.matchMedia && window.matchMedia("(pointer: coarse)").matches) {
      return;
    }
    if (isLowEndDevice()) return;
    var visual = document.querySelector("[data-landing-visual]");
    if (!visual) return;
    var mesh = visual.querySelector('[data-parallax="mesh"]');
    var mark = visual.querySelector('[data-parallax="mark"]');
    var raf = 0;
    var tx = 0;
    var ty = 0;

    function apply() {
      raf = 0;
      if (mesh) {
        mesh.style.transform =
          "perspective(900px) translate(" +
          tx * 2 +
          "px," +
          ty * 2 +
          "px) rotateX(" +
          -ty * 0.7 +
          "deg) rotateY(" +
          tx * 0.7 +
          "deg)";
        mesh.style.setProperty("--mesh-x", (tx + 0.5) * 100 + "%");
        mesh.style.setProperty("--mesh-y", (ty + 0.5) * 100 + "%");
      }
      if (mark) {
        mark.style.transform = "translate(" + tx * 5 + "px," + ty * 5 + "px)";
      }
    }

    visual.addEventListener("pointermove", function (ev) {
      var rect = visual.getBoundingClientRect();
      if (!rect.width || !rect.height) return;
      tx = (ev.clientX - rect.left) / rect.width - 0.5;
      ty = (ev.clientY - rect.top) / rect.height - 0.5;
      if (!raf) raf = requestAnimationFrame(apply);
    });

    visual.addEventListener("pointerleave", function () {
      tx = 0;
      ty = 0;
      if (!raf) raf = requestAnimationFrame(apply);
    });
  }

  /* ——— Persuade paper-field window light (pointer lag; landing only intensity) ——— */
  function initPaperField() {
    var field = document.querySelector("[data-paper-field]");
    if (!field) return;
    if (field.getAttribute("data-field-intensity") === "quiet") return;
    if (prefersReducedMotion()) return;
    if (isLowEndDevice()) return;
    if (window.matchMedia && window.matchMedia("(pointer: coarse)").matches) {
      return;
    }

    var curX = 0.62;
    var curY = 0.28;
    var targetX = curX;
    var targetY = curY;
    var raf = 0;
    var settling = false;

    function setLight(x, y) {
      field.style.setProperty("--light-x", (x * 100).toFixed(2) + "%");
      field.style.setProperty("--light-y", (y * 100).toFixed(2) + "%");
    }

    function tick() {
      curX += (targetX - curX) * 0.08;
      curY += (targetY - curY) * 0.08;
      setLight(curX, curY);
      if (
        Math.abs(targetX - curX) > 0.001 ||
        Math.abs(targetY - curY) > 0.001
      ) {
        raf = requestAnimationFrame(tick);
      } else {
        raf = 0;
        settling = false;
        field.style.removeProperty("will-change");
      }
    }

    function schedule() {
      if (document.hidden) return;
      if (!settling) {
        settling = true;
        field.style.willChange = "transform";
      }
      if (!raf) raf = requestAnimationFrame(tick);
    }

    window.addEventListener(
      "pointermove",
      function (ev) {
        var w = window.innerWidth || 1;
        var h = window.innerHeight || 1;
        targetX = Math.max(0, Math.min(1, ev.clientX / w));
        targetY = Math.max(0, Math.min(1, ev.clientY / h));
        schedule();
      },
      { passive: true }
    );

    document.addEventListener("visibilitychange", function () {
      if (document.hidden) {
        if (raf) {
          cancelAnimationFrame(raf);
          raf = 0;
        }
        settling = false;
        field.style.removeProperty("will-change");
      } else if (
        Math.abs(targetX - curX) > 0.001 ||
        Math.abs(targetY - curY) > 0.001
      ) {
        schedule();
      }
    });
  }

  function isLowEndDevice() {
    var mem = navigator.deviceMemory;
    var cores = navigator.hardwareConcurrency;
    var connection =
      navigator.connection || navigator.mozConnection || navigator.webkitConnection;
    if (connection && connection.saveData) return true;
    if (typeof mem === "number" && mem <= 4) return true;
    if (typeof cores === "number" && cores <= 4) return true;
    return false;
  }

  /* ——— Home hub: content-settling stagger (not marketing hero) ——— */
  function initHomeStagger() {
    if (!isHomePage()) return;
    var nodes = document.querySelectorAll(
      ".home-orient, .home-metrics, .home-links"
    );
    if (!nodes.length) return;
    if (prefersReducedMotion()) {
      nodes.forEach(function (el) {
        el.classList.add("is-ready");
      });
      return;
    }
    requestAnimationFrame(function () {
      nodes.forEach(function (el) {
        el.classList.add("is-ready");
      });
    });
  }

  /* ——— Landing ink fluid (main.landing-main backdrop; not home) ——— */
  function initInkWell() {
    if (!isLandingPage() || isHomePage()) return;
    var well = document.querySelector("[data-landing-ink]");
    if (!well) return;
    var canvas = well.querySelector(".landing-ink-canvas");
    if (!canvas) return;
    var mainEl =
      well.closest("main.landing-main") ||
      document.querySelector("main.landing-main") ||
      well.parentElement;
    var handle = null;

    function markStatic() {
      well.classList.add("is-static");
      well.classList.remove("is-live");
    }

    if (
      prefersReducedMotion() ||
      isLowEndDevice() ||
      (window.matchMedia && window.matchMedia("(pointer: coarse)").matches)
    ) {
      markStatic();
      return;
    }

    function remountAfterRestore() {
      if (handle && handle.destroy) handle.destroy();
      handle = window.InkFluid.mount(canvas, {
        host: well,
        pointerRoot: mainEl,
        autoSeed: false,
        onLost: markStatic,
        onRestored: remountAfterRestore,
      });
      if (handle) {
        well.classList.add("is-live");
        well.classList.remove("is-static");
      } else {
        markStatic();
      }
    }

    function tryMount() {
      if (!window.InkFluid || typeof window.InkFluid.mount !== "function") {
        return false;
      }
      handle = window.InkFluid.mount(canvas, {
        host: well,
        pointerRoot: mainEl,
        autoSeed: false,
        onLost: markStatic,
        onRestored: remountAfterRestore,
      });
      if (!handle) {
        markStatic();
        return true;
      }
      well.classList.add("is-live");
      well.classList.remove("is-static");
      return true;
    }

    // ink_fluid.js is defer-loaded before app.js; fail closed without a RAF
    // retry loop if a deployment serves the optional asset late.
    if (!tryMount()) markStatic();
  }

  /* ——— Landing interactive fluid distortion (SVG mesh only) ——— */
  function initLandingFluid() {
    if (!isLandingPage() || isHomePage() || prefersReducedMotion()) return;
    if (window.matchMedia && window.matchMedia("(pointer: coarse)").matches) {
      return;
    }
    if (isLowEndDevice()) return;

    var surface = document.querySelector("[data-fluid-surface]");
    if (!surface) return;
    var layer = surface.querySelector("[data-fluid-layer]");
    var displacement = surface.querySelector("[data-fluid-displacement]");
    var turbulence = surface.querySelector("[data-fluid-turbulence]");
    if (!displacement || !turbulence) return;

    var filterUrl = "url(#landing-fluid-filter)";
    var currentScale = 0;
    var targetScale = 0;
    var currentFx = 0.008;
    var currentFy = 0.012;
    var targetFx = currentFx;
    var targetFy = currentFy;
    var lastX = 0;
    var lastY = 0;
    var lastTime = 0;
    var settleTimer = 0;
    var raf = 0;
    var filterActive = false;
    var opening = false;
    displacement.setAttribute("scale", "0");

    function ensureFilter() {
      if (filterActive || !layer) return;
      layer.setAttribute("filter", filterUrl);
      filterActive = true;
    }

    function clearFilter() {
      if (!filterActive || !layer) return;
      layer.removeAttribute("filter");
      filterActive = false;
      displacement.setAttribute("scale", "0");
    }

    function render() {
      if (document.hidden) {
        raf = 0;
        return;
      }
      currentScale += (targetScale - currentScale) * 0.18;
      currentFx += (targetFx - currentFx) * 0.14;
      currentFy += (targetFy - currentFy) * 0.14;
      if (filterActive) {
        displacement.setAttribute("scale", currentScale.toFixed(2));
        turbulence.setAttribute(
          "baseFrequency",
          currentFx.toFixed(4) + " " + currentFy.toFixed(4)
        );
      }

      if (
        Math.abs(targetScale - currentScale) > 0.08 ||
        Math.abs(targetFx - currentFx) > 0.0001 ||
        Math.abs(targetFy - currentFy) > 0.0001
      ) {
        raf = requestAnimationFrame(render);
      } else {
        raf = 0;
        if (opening && targetScale === 0 && currentScale < 0.1) {
          opening = false;
          clearFilter();
        } else if (!opening && targetScale === 0 && currentScale < 0.1) {
          clearFilter();
        }
      }
    }

    function schedule() {
      if (document.hidden) return;
      ensureFilter();
      if (!raf) raf = requestAnimationFrame(render);
    }

    // Stay flat until the pointer explicitly enters the surface.

    surface.addEventListener("pointerenter", function () {
      opening = false;
      window.clearTimeout(settleTimer);
      surface.classList.add("is-fluid-active");
      targetScale = 2.5;
      schedule();
    });

    surface.addEventListener("pointermove", function (ev) {
      var rect = surface.getBoundingClientRect();
      if (!rect.width || !rect.height) return;
      var nx = Math.max(0, Math.min(1, (ev.clientX - rect.left) / rect.width));
      var ny = Math.max(0, Math.min(1, (ev.clientY - rect.top) / rect.height));
      var now = performance.now();
      var elapsed = lastTime ? Math.max(8, now - lastTime) : 16;
      var speed = lastTime
        ? Math.hypot(ev.clientX - lastX, ev.clientY - lastY) / elapsed
        : 0;
      var edge = Math.hypot(nx - 0.5, ny - 0.5);

      opening = false;
      targetScale = Math.min(12, 3 + speed * 8 + edge * 4);
      targetFx = 0.0074 + nx * 0.0024;
      targetFy = 0.0105 + ny * 0.003;
      lastX = ev.clientX;
      lastY = ev.clientY;
      lastTime = now;
      surface.classList.add("is-fluid-active");
      schedule();

      window.clearTimeout(settleTimer);
      settleTimer = window.setTimeout(function () {
        targetScale = 0;
        schedule();
      }, 400);
    });

    surface.addEventListener("pointerleave", function () {
      window.clearTimeout(settleTimer);
      surface.classList.remove("is-fluid-active");
      targetScale = 0;
      targetFx = 0.008;
      targetFy = 0.012;
      lastTime = 0;
      schedule();
    });

    document.addEventListener("visibilitychange", function () {
      if (document.hidden) {
        if (raf) {
          cancelAnimationFrame(raf);
          raf = 0;
        }
        window.clearTimeout(settleTimer);
      } else if (filterActive && (targetScale > 0 || currentScale > 0.1)) {
        schedule();
      }
    });
  }

  /* ——— Ink Bridge: quiet hairline on landing (CSS-only color swap, no draw animation) ——— */
  function initInkBridge() {
    if (!isLandingPage() || isHomePage()) return;
    var stroke = document.querySelector("[data-ink-bridge]");
    if (!stroke) return;
    stroke.classList.add("ink-bridge--quiet");
    stroke.classList.remove("is-drawn");
  }

  /* ——— Landing record-sheet write play (scroll into view + replay) ——— */
  function initLandingSheetPlay() {
    if (!isLandingPage() || isHomePage()) return;
    var sheet = document.querySelector("[data-landing-sheet]");
    var replayBtn = document.querySelector("[data-sheet-replay-btn]");
    var artifact = document.querySelector("[data-landing-artifact]");
    if (!sheet) return;
    var reduce = prefersReducedMotion();
    var playing = false;
    var hasPlayed = false;
    var lastReplay = 0;

    function clearWritten() {
      sheet.querySelectorAll(".is-written").forEach(function (el) {
        el.classList.remove("is-written");
      });
    }

    function showReplay() {
      if (!replayBtn) return;
      if (reduce) {
        replayBtn.classList.add("is-visible");
        return;
      }
      window.setTimeout(function () {
        replayBtn.classList.add("is-visible");
      }, 200);
    }

    function play() {
      if (playing) return;
      playing = true;
      hasPlayed = true;
      clearWritten();
      sheet.classList.add("is-pending");
      sheet.classList.remove("is-playing");
      if (replayBtn && !reduce) {
        replayBtn.classList.remove("is-visible");
      }
      var rows = Array.prototype.slice.call(
        sheet.querySelectorAll('[data-sheet-part="row"]')
      );
      var gap = sheet.querySelector('[data-sheet-part="gap"]');

      if (reduce) {
        sheet.classList.remove("is-pending");
        sheet.classList.add("is-playing");
        rows.forEach(function (row) {
          row.classList.add("is-written");
        });
        if (gap) gap.classList.add("is-written");
        playing = false;
        showReplay();
        return;
      }

      window.setTimeout(function () {
        sheet.classList.add("is-playing");
        rows.forEach(function (row, i) {
          window.setTimeout(function () {
            row.classList.add("is-written");
          }, 180 * i);
        });
        window.setTimeout(
          function () {
            if (gap) gap.classList.add("is-written");
            sheet.classList.remove("is-pending");
            playing = false;
            showReplay();
          },
          180 * rows.length + 120
        );
      }, 400);
    }

    // No automatic writing on first paint; users opt in with the replay control.
    if (replayBtn) replayBtn.classList.add("is-visible");

    if (replayBtn) {
      replayBtn.addEventListener("click", function () {
        var now = Date.now();
        if (now - lastReplay < 800) return;
        lastReplay = now;
        play();
      });
    }
  }

  /* ——— Landing capability ↔ sheet link ——— */
  function initLandingCapSheetLink() {
    if (!isLandingPage() || isHomePage()) return;
    var caps = document.querySelector("[data-landing-caps]");
    var sheet = document.querySelector("[data-landing-sheet]");
    if (!caps || !sheet) return;
    var buttons = Array.prototype.slice.call(caps.querySelectorAll('[role="tab"][data-cap]'));
    if (!buttons.length) return;
    var panels = Array.prototype.slice.call(sheet.querySelectorAll("[data-preview-view]"));

    function setActive(button) {
      buttons.forEach(function (btn) {
        var on = btn === button;
        btn.setAttribute("data-active", on ? "true" : "false");
        btn.setAttribute("aria-pressed", on ? "true" : "false");
        btn.setAttribute("aria-selected", on ? "true" : "false");
        btn.setAttribute("tabindex", on ? "0" : "-1");
      });
      if (button) {
        var view = button.getAttribute("data-sheet-cap") || button.getAttribute("data-cap");
        sheet.setAttribute(
          "data-active-cap",
          view
        );
        panels.forEach(function (panel) {
          var active = panel.getAttribute("data-preview-view") === view;
          panel.hidden = !active;
        });
        sheet.setAttribute("aria-labelledby", button.id);
      } else {
        sheet.removeAttribute("data-active-cap");
      }
    }

    buttons.forEach(function (btn, index) {
      btn.addEventListener("click", function () {
        setActive(btn);
      });
      btn.addEventListener("keydown", function (ev) {
        var next = -1;
        if (ev.key === "ArrowRight" || ev.key === "ArrowDown") next = (index + 1) % buttons.length;
        else if (ev.key === "ArrowLeft" || ev.key === "ArrowUp") next = (index - 1 + buttons.length) % buttons.length;
        else if (ev.key === "Home") next = 0;
        else if (ev.key === "End") next = buttons.length - 1;
        else if (ev.key === "Enter" || ev.key === " ") {
          ev.preventDefault();
          setActive(btn);
          return;
        } else return;
        ev.preventDefault();
        setActive(buttons[next]);
        buttons[next].focus();
      });
    });

    setActive(buttons.find(function (btn) { return btn.getAttribute("aria-selected") === "true"; }) || buttons[0]);
  }

  /* ——— Capability gold ripple (hover/focus) ——— */
  function initCapRipple() {
    if (!isLandingPage() || isHomePage() || prefersReducedMotion()) return;
    var caps = document.querySelector("[data-landing-caps]");
    if (!caps) return;
    var buttons = Array.prototype.slice.call(caps.querySelectorAll(".landing-cap"));

    buttons.forEach(function (btn) {
      function setCenter() {
        btn.style.setProperty("--rx", "50%");
        btn.style.setProperty("--ry", "50%");
      }

      btn.addEventListener("pointerenter", function (ev) {
        var rect = btn.getBoundingClientRect();
        if (!rect.width || !rect.height) return;
        var x = ((ev.clientX - rect.left) / rect.width) * 100;
        var y = ((ev.clientY - rect.top) / rect.height) * 100;
        btn.style.setProperty("--rx", x + "%");
        btn.style.setProperty("--ry", y + "%");
        btn.classList.remove("is-rippling");
        // Force reflow so the ripple can replay.
        void btn.offsetWidth;
        btn.classList.add("is-rippling");
      });

      btn.addEventListener("pointerleave", function () {
        btn.classList.remove("is-rippling");
      });

      btn.addEventListener("focus", function () {
        setCenter();
        btn.classList.add("is-rippling");
      });

      btn.addEventListener("blur", function () {
        btn.classList.remove("is-rippling");
      });
    });
  }

  /* ——— Landing workflow: sticky scroll-stack transition ——— */
  function initLandingScrollStack() {
    if (!isLandingPage() || isHomePage()) return;
    var section = document.querySelector("[data-scroll-stack]");
    if (!section) return;
    var cards = Array.prototype.slice.call(
      section.querySelectorAll("[data-stack-card]")
    );
    var meter = section.querySelector("[data-stack-meter]");
    if (!cards.length) return;

    var compact =
      window.matchMedia && window.matchMedia("(max-width: 860px)").matches;
    /* The workflow is a plain evidence path; keep it static and readable. */
    cards.forEach(function (card, index) {
      card.removeAttribute("style");
      card.classList.toggle("is-stack-active", index === 0);
      if (index === 0) card.setAttribute("aria-current", "step");
      else card.removeAttribute("aria-current");
    });
    if (meter) meter.style.transform = "scaleX(1)";
    return;

    var raf = 0;

    function update() {
      raf = 0;
      var active = 0;

      cards.forEach(function (card, index) {
        var rect = card.getBoundingClientRect();
        var stickyTop = parseFloat(window.getComputedStyle(card).top) || 0;
        if (rect.top <= stickyTop + 2) active = index;
      });

      cards.forEach(function (card, index) {
        var depth = index < active ? active - index : 0;
        var scale = Math.max(0.955, 1 - depth * 0.018);
        var shift = Math.max(-12, depth * -5);
        var isActive = index === active;

        card.style.setProperty("--stack-scale", scale.toFixed(3));
        card.style.setProperty("--stack-shift", shift + "px");
        card.classList.toggle("is-stack-active", isActive);
        card.classList.toggle("is-stack-passed", index < active);
        if (isActive) {
          card.setAttribute("aria-current", "step");
        } else {
          card.removeAttribute("aria-current");
        }
      });

      if (meter) {
        meter.style.transform =
          "scaleX(" + ((active + 1) / cards.length).toFixed(4) + ")";
      }
    }

    function queueUpdate() {
      if (!raf) raf = requestAnimationFrame(update);
    }

    window.addEventListener("scroll", queueUpdate, { passive: true });
    window.addEventListener("resize", queueUpdate);
    update();
  }

  /* ——— Landing FAQ: one focused answer at a time ——— */
  function initLandingFaq() {
    if (!isLandingPage() || isHomePage()) return;
    var items = Array.prototype.slice.call(
      document.querySelectorAll(".landing-faq-item")
    );
    if (!items.length) return;

    items.forEach(function (item) {
      item.addEventListener("toggle", function () {
        if (!item.open) return;
        items.forEach(function (other) {
          if (other !== item) other.open = false;
        });
      });
    });
  }

  /* ——— Scroll reveal ——— */
  function initScrollReveal() {
    if (prefersReducedMotion()) {
      document.querySelectorAll("[data-scroll-reveal]").forEach(function (el) {
        el.classList.add("is-in");
      });
      return;
    }

    // Landing how-steps only — never batch-reveal business panels/rows
    var howItems = Array.prototype.slice.call(
      document.querySelectorAll(".landing-how-steps [data-scroll-reveal]")
    );

    var targets = Array.prototype.slice.call(
      document.querySelectorAll("[data-scroll-reveal]")
    );
    if (!targets.length) return;

    if (!("IntersectionObserver" in window)) {
      targets.forEach(function (el) {
        el.classList.add("is-in");
      });
      return;
    }

    var io = new IntersectionObserver(
      function (entries) {
        entries.forEach(function (entry) {
          if (entry.isIntersecting) {
            entry.target.classList.add("is-in");
            io.unobserve(entry.target);
          }
        });
      },
      { threshold: 0.2 }
    );

    targets.forEach(function (el) {
      io.observe(el);
    });

    howItems.forEach(function (el, i) {
      el.style.transitionDelay = i * 80 + "ms";
    });
  }

  /* ——— Pedagogy scroll bridge (reading progress = ink→gold bridge) ——— */
  function initScrollBridge() {
    var host = document.querySelector("[data-reading-progress]");
    if (!host) return;
    var bar = host.querySelector(".reading-progress-bar");
    if (!bar) return;
    var stories = document.querySelector(".pedagogy-stories");
    if (!stories) return;

    if (prefersReducedMotion()) {
      bar.style.transition = "none";
      bar.style.transform = "scaleX(1)";
      return;
    }

    var raf = 0;

    function update() {
      raf = 0;
      var start = stories.offsetTop;
      var end = start + stories.offsetHeight - window.innerHeight * 0.35;
      var y = window.scrollY || window.pageYOffset;
      var ratio =
        end <= start ? 1 : Math.max(0, Math.min(1, (y - start + 80) / (end - start)));
      bar.style.transform = "scaleX(" + ratio + ")";
    }

    function onScroll() {
      if (!raf) raf = requestAnimationFrame(update);
    }

    update();
    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("resize", onScroll);
  }

  /* Alias kept for older hook names in tests / call sites */
  function initReadingProgress() {
    initScrollBridge();
  }

  /* ——— Nav motion polish ——— */
  function initNavMotion() {
    // Drawer / menu transitions are CSS-token driven; keep hook for tests.
    var header = document.querySelector("[data-mobile-nav]");
    if (!header) return;
    header.setAttribute("data-nav-motion", "true");
  }

  /* ——— Language switch fade ——— */
  function initLangSwitchFade() {
    var KEY = "lx-lang-switch";
    document.querySelectorAll(".lang-switch a[href]").forEach(function (link) {
      link.addEventListener("click", function () {
        try {
          sessionStorage.setItem(KEY, "1");
        } catch (e) {}
      });
    });
    var main = document.querySelector("main[data-main]");
    if (!main) return;
    try {
      if (sessionStorage.getItem(KEY) === "1") {
        sessionStorage.removeItem(KEY);
        main.classList.add("is-lang-fade");
      }
    } catch (e) {}
  }

  /* ——— Color theme (light / dark) ——— */
  function initThemeSwitch() {
    var KEY = "lx-theme";
    var root = document.documentElement;

    function currentTheme() {
      var attr = root.getAttribute("data-theme");
      if (attr === "dark" || attr === "light") return attr;
      try {
        var stored = localStorage.getItem(KEY);
        if (stored === "dark" || stored === "light") return stored;
      } catch (e) {}
      try {
        if (window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches) {
          return "dark";
        }
      } catch (e2) {}
      return "light";
    }

    function applyTheme(theme) {
      var next = theme === "dark" ? "dark" : "light";
      root.setAttribute("data-theme", next);
      try {
        localStorage.setItem(KEY, next);
      } catch (e) {}
      document.querySelectorAll("[data-theme-switch]").forEach(function (nav) {
        nav.querySelectorAll("[data-theme-set]").forEach(function (btn) {
          var on = btn.getAttribute("data-theme-set") === next;
          if (on) btn.setAttribute("aria-current", "true");
          else btn.removeAttribute("aria-current");
        });
      });
    }

    applyTheme(currentTheme());

    document.querySelectorAll("[data-theme-switch]").forEach(function (nav) {
      nav.querySelectorAll("[data-theme-set]").forEach(function (btn) {
        btn.addEventListener("click", function () {
          applyTheme(btn.getAttribute("data-theme-set"));
        });
      });
    });
  }

  /* ——— Empty-state breath (CSS-driven; hook for presence) ——— */
  function initEmptyBreath() {
    document.querySelectorAll(".empty").forEach(function (el) {
      if (!el.hasAttribute("data-empty-breath")) {
        el.setAttribute("data-empty-breath", "");
      }
    });
  }

  /* ——— Chart draw-in on first viewport entry ——— */
  function initChartDrawIn() {
    if (typeof Chart === "undefined") return;
    var reduce = prefersReducedMotion();
    var canvases = Array.prototype.slice.call(
      document.querySelectorAll(".chart-panel canvas")
    );
    if (!canvases.length) return;

    function reveal(canvas) {
      var chart = Chart.getChart ? Chart.getChart(canvas) : null;
      if (!chart) return;
      if (reduce) {
        chart.update("none");
        return;
      }
      chart.options.animation = {
        duration: 520,
        easing: "easeOutQuart"
      };
      chart.update();
    }

    if (!("IntersectionObserver" in window) || reduce) {
      canvases.forEach(reveal);
      return;
    }

    var io = new IntersectionObserver(
      function (entries) {
        entries.forEach(function (entry) {
          if (!entry.isIntersecting) return;
          reveal(entry.target);
          io.unobserve(entry.target);
        });
      },
      { threshold: 0.25 }
    );
    canvases.forEach(function (c) {
      io.observe(c);
    });
  }

  /* ——— Photo-grade dropzone motion ——— */
  function initDropzoneMotion() {
    document.querySelectorAll("[data-dropzone]").forEach(function (zone) {
      var input = zone.querySelector('input[type="file"]');
      if (!input) return;
      var dragDepth = 0;

      zone.addEventListener("dragenter", function (ev) {
        ev.preventDefault();
        dragDepth += 1;
        zone.classList.add("is-dragover");
      });
      zone.addEventListener("dragover", function (ev) {
        ev.preventDefault();
      });
      zone.addEventListener("dragleave", function () {
        dragDepth = Math.max(0, dragDepth - 1);
        if (!dragDepth) zone.classList.remove("is-dragover");
      });
      zone.addEventListener("drop", function (ev) {
        ev.preventDefault();
        dragDepth = 0;
        zone.classList.remove("is-dragover");
        zone.classList.add("is-drop-ok");
        window.setTimeout(function () {
          zone.classList.remove("is-drop-ok");
        }, 600);
        var files = ev.dataTransfer && ev.dataTransfer.files;
        if (files && files.length && input) {
          try {
            input.files = files;
            input.dispatchEvent(new Event("change", { bubbles: true }));
          } catch (e) {}
        }
      });
    });
  }

  /* ——— Sticky table header shadow ——— */
  function initStickyShadow() {
    document.querySelectorAll(".table-wrap").forEach(function (wrap) {
      wrap.setAttribute("data-sticky-shadow", "");
      wrap.addEventListener(
        "scroll",
        function () {
          wrap.classList.toggle("is-scrolled", wrap.scrollTop > 0 || wrap.scrollLeft > 0);
        },
        { passive: true }
      );
    });
  }

  /* ——— Progress chip hooks (no endless motion) ——— */
  function initProgressChipMotion() {
    document
      .querySelectorAll(".badge-improving, .badge-mastered")
      .forEach(function (el) {
        if (!el.hasAttribute("data-progress-chip")) {
          var cls = el.className || "";
          if (cls.indexOf("improving") >= 0) {
            el.setAttribute("data-progress-chip", "improving");
          } else if (cls.indexOf("mastered") >= 0) {
            el.setAttribute("data-progress-chip", "mastered");
          }
        }
      });
  }

  /* ——— Flash focus land ——— */
  function initFlashLand() {
    var flash = document.querySelector(".flash-list .flash-error, .flash-list .flash");
    if (!flash) return;
    var behavior = prefersReducedMotion() ? "auto" : "smooth";
    try {
      flash.scrollIntoView({ block: "nearest", behavior: behavior });
    } catch (e) {
      flash.scrollIntoView(true);
    }
  }

  /* ——— Dirty form tracking ——— */
  function initDirtyForms() {
    document.querySelectorAll("form[data-track-dirty]").forEach(function (form) {
      var mark = function () {
        form.classList.add("is-dirty");
        var panel = form.closest(".panel");
        if (panel) panel.classList.add("is-dirty");
      };
      form.addEventListener("input", mark);
      form.addEventListener("change", mark);
    });
  }

  ready(function () {
    readUiI18n();
    initMotionSystem();
    initFormLoading();
    initFilterBusy();
    initDeleteRows();
    initFlashEnhance();
    initAnalysisTabs();
    initConflictRecovery();
    initFilePreview();
    initPhotoGradeTabs();
    initRoleForms();
    initTeacherKey();
    initSummaryCharts();
    initChartDrawIn();
    initMobileNav();
    initNavMenus();
    initNavMotion();
    initStoryAccordion();
    initScrollBridge();
    initLangSwitchFade();
    initThemeSwitch();
    initEmptyBreath();
    initDropzoneMotion();
    initStickyShadow();
    initProgressChipMotion();
    initFlashLand();
    initDirtyForms();
    initAuthAudienceTabs();
    initScrollReveal();
    initPaperField();
    initHomeStagger();
    initInkWell();

    // Landing-only marketing motion — never on Home
    if (isLandingPage() && !isHomePage()) {
      initLandingReveal();
      initLandingParallax();
      initLandingFluid();
      initInkBridge();
      initLandingSheetPlay();
      initLandingCapSheetLink();
      initCapRipple();
      initLandingScrollStack();
      initLandingFaq();
    }
  });
})();
