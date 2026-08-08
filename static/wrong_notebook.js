/* Wrong notebook — upload compress, R2 PUT, confirm, status poll, detail tabs */
(function () {
  "use strict";

  function ready(fn) {
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", fn);
    } else {
      fn();
    }
  }

  function readJson(id) {
    var el = document.getElementById(id);
    if (!el) return null;
    try {
      return JSON.parse(el.textContent || "{}");
    } catch (e) {
      return null;
    }
  }

  function uuid() {
    if (window.crypto && crypto.randomUUID) return crypto.randomUUID();
    return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, function (c) {
      var r = (Math.random() * 16) | 0;
      var v = c === "x" ? r : (r & 0x3) | 0x8;
      return v.toString(16);
    });
  }

  function formatBytes(n) {
    if (n >= 1048576) return (n / 1048576).toFixed(1) + " MB";
    if (n >= 1024) return Math.round(n / 1024) + " KB";
    return n + " B";
  }

  function interpolate(template, map) {
    return String(template || "").replace(/\{(\w+)\}/g, function (_, key) {
      return map[key] != null ? String(map[key]) : "";
    });
  }

  /* ——— Accessible tablists (mobile + desktop) ——— */
  function initTablist(root, options) {
    var tabs = Array.prototype.slice.call(root.querySelectorAll('[role="tab"]'));
    if (!tabs.length) return null;

    function activate(name, focusTab) {
      tabs.forEach(function (tab) {
        var on = tab.getAttribute("data-wn-tab") === name;
        tab.classList.toggle("is-active", on);
        tab.setAttribute("aria-selected", on ? "true" : "false");
        tab.setAttribute("tabindex", on ? "0" : "-1");
        if (on && focusTab) tab.focus();
      });
      if (options && typeof options.onChange === "function") {
        options.onChange(name);
      }
    }

    tabs.forEach(function (tab) {
      tab.addEventListener("click", function () {
        activate(tab.getAttribute("data-wn-tab") || "", false);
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
        activate(tabs[next].getAttribute("data-wn-tab") || "", true);
      });
    });

    return { activate: activate };
  }

  function initDetailPage() {
    var cfg = readJson("wn-detail-config");
    if (!cfg && !document.querySelector("[data-wn-proof]")) return;

    var proof = document.querySelector("[data-wn-proof]");
    var desktopTabs = document.querySelector('[data-wn-tabs="desktop"]');
    var mobileTabs = document.querySelector('[data-wn-tabs="mobile"]');
    var panels = {
      render: document.querySelector('[data-wn-panel="render"]'),
      edit: document.querySelector('[data-wn-panel="edit"]'),
      ai: document.querySelector('[data-wn-panel="ai"]'),
      image: document.querySelector('[data-wn-panel="image"]')
    };

    function showDesktopPanel(name) {
      ["render", "edit", "ai"].forEach(function (key) {
        var panel = panels[key];
        if (!panel) return;
        var on = key === name;
        panel.classList.toggle("is-active", on);
        if (on) {
          panel.removeAttribute("hidden");
        } else {
          panel.setAttribute("hidden", "");
        }
      });
    }

    if (desktopTabs) {
      initTablist(desktopTabs, {
        onChange: function (name) {
          showDesktopPanel(name === "edit" ? "edit" : name === "ai" ? "ai" : "render");
        }
      });
    }

    if (mobileTabs && proof) {
      proof.setAttribute("data-mobile-view", "image");
      initTablist(mobileTabs, {
        onChange: function (name) {
          var view = name === "edit" ? "edit" : name === "content" ? "content" : "image";
          proof.setAttribute("data-mobile-view", view);
          if (view === "edit") {
            showDesktopPanel("edit");
            if (panels.edit) panels.edit.removeAttribute("hidden");
          } else if (view === "content") {
            showDesktopPanel("render");
            if (panels.render) panels.render.removeAttribute("hidden");
          }
        }
      });
    }

    var ta = document.querySelector("[data-wn-markdown]");
    var counter = document.querySelector("[data-wn-char-value]");
    var form = document.querySelector("[data-wn-edit-form]");
    var dirty = false;
    var initial = ta ? ta.value : "";

    function updateCount() {
      if (!ta || !counter) return;
      counter.textContent = String(ta.value.length);
    }

    if (ta) {
      ta.addEventListener("input", function () {
        dirty = ta.value !== initial;
        updateCount();
      });
      updateCount();
    }

    if (form) {
      form.addEventListener("submit", function () {
        dirty = false;
      });
    }

    window.addEventListener("beforeunload", function (ev) {
      if (!dirty) return;
      ev.preventDefault();
      ev.returnValue = (cfg && cfg.unsavedPrompt) || "";
    });
  }

  /* ——— List / upload pipeline ——— */
  function initListPage() {
    var cfg = readJson("wn-config");
    if (!cfg) return;

    var i18n = cfg.i18n || {};
    var form = document.querySelector("[data-wn-upload]");
    var studentEl = document.querySelector("[data-wn-student]");
    var fileInput = document.querySelector("[data-wn-files]");
    var queueEl = document.querySelector("[data-wn-queue]");
    var fileList = document.querySelector("[data-wn-file-list]");
    var previewWrap = document.querySelector("[data-wn-preview]");
    var previewImg = document.querySelector("[data-wn-preview-img]");
    var previewMeta = document.querySelector("[data-wn-preview-meta]");
    var liveEl = document.querySelector("[data-wn-live]");
    var listLive = document.querySelector("[data-wn-list-live]");
    var tbody = document.querySelector("[data-wn-tbody]");

    var canvas = document.createElement("canvas");
    var activeIds = {};
    (cfg.activeIds || []).forEach(function (id) {
      if (id) activeIds[id] = true;
    });

    var pollTimer = null;
    var pollStartedAt = 0;
    var backoffMs = 0;
    var putSlots = 0;
    var compressBusy = false;
    var stoppedForAuth = false;
    var previewObjectUrl = null;

    function setLive(text) {
      if (liveEl) liveEl.textContent = text || "";
    }

    function setListLive(text) {
      if (listLive) listLive.textContent = text || "";
    }

    function statusLabel(aiStatus) {
      if (aiStatus === "waiting_upload") return i18n.statusUploadingUi || "";
      if (aiStatus === "pending") return i18n.statusPending || "";
      if (aiStatus === "processing") return i18n.statusProcessing || "";
      if (aiStatus === "done") return i18n.statusDone || "";
      if (aiStatus === "failed") return i18n.statusFailed || "";
      if (aiStatus === "cancelled") return i18n.statusDeleting || "";
      return aiStatus || "";
    }

    function sourceLabel(src) {
      if (src === "user") return i18n.sourceUser || "";
      if (src === "ai") return i18n.sourceAi || "";
      return i18n.sourceNone || "";
    }

    function revokePreview() {
      if (previewObjectUrl) {
        URL.revokeObjectURL(previewObjectUrl);
        previewObjectUrl = null;
      }
      if (previewImg) previewImg.removeAttribute("src");
      if (previewWrap) previewWrap.hidden = true;
    }

    function showPreview(file) {
      revokePreview();
      if (!previewWrap || !previewImg || !previewMeta || !file) return;
      previewObjectUrl = URL.createObjectURL(file);
      previewImg.src = previewObjectUrl;
      previewMeta.textContent = interpolate(i18n.previewMeta || "{name} · {size}", {
        name: file.name,
        size: formatBytes(file.size)
      });
      previewWrap.hidden = false;
    }

    function clearCanvas() {
      canvas.width = 1;
      canvas.height = 1;
      var ctx = canvas.getContext("2d");
      if (ctx) ctx.clearRect(0, 0, 1, 1);
    }

    function isHeic(file) {
      var name = (file.name || "").toLowerCase();
      var type = (file.type || "").toLowerCase();
      return (
        type === "image/heic" ||
        type === "image/heif" ||
        name.endsWith(".heic") ||
        name.endsWith(".heif")
      );
    }

    function allowedType(file) {
      var type = (file.type || "").toLowerCase();
      if (type === "image/jpeg" || type === "image/png" || type === "image/webp") {
        return true;
      }
      var name = (file.name || "").toLowerCase();
      return (
        name.endsWith(".jpg") ||
        name.endsWith(".jpeg") ||
        name.endsWith(".png") ||
        name.endsWith(".webp")
      );
    }

    function decodeBitmap(file) {
      if (window.createImageBitmap) {
        return createImageBitmap(file, { imageOrientation: "from-image" }).catch(function () {
          return createImageBitmap(file);
        });
      }
      return new Promise(function (resolve, reject) {
        var url = URL.createObjectURL(file);
        var img = new Image();
        img.onload = function () {
          URL.revokeObjectURL(url);
          resolve(img);
        };
        img.onerror = function () {
          URL.revokeObjectURL(url);
          reject(new Error("decode"));
        };
        img.src = url;
      });
    }

    function drawScaled(source) {
      var w = source.width || source.naturalWidth || 0;
      var h = source.height || source.naturalHeight || 0;
      if (!w || !h) throw new Error("decode");
      var maxEdge = cfg.maxEdge || 2048;
      var scale = Math.min(1, maxEdge / Math.max(w, h));
      var tw = Math.max(1, Math.round(w * scale));
      var th = Math.max(1, Math.round(h * scale));
      canvas.width = tw;
      canvas.height = th;
      var ctx = canvas.getContext("2d");
      if (!ctx) throw new Error("decode");
      ctx.drawImage(source, 0, 0, tw, th);
      return { width: tw, height: th };
    }

    function canvasToBlob(quality) {
      return new Promise(function (resolve) {
        if (canvas.toBlob) {
          canvas.toBlob(
            function (blob) {
              resolve(blob);
            },
            "image/webp",
            quality
          );
        } else {
          resolve(null);
        }
      });
    }

    function compressFile(file) {
      return decodeBitmap(file).then(function (bitmap) {
        var size;
        try {
          size = drawScaled(bitmap);
        } finally {
          if (bitmap && typeof bitmap.close === "function") {
            bitmap.close();
          }
        }
        var qualities = cfg.qualities || [0.82, 0.76, 0.7];
        var target = cfg.maxOutputBytes || 1572864;
        var hard = cfg.hardOutputBytes || 5242880;
        var idx = 0;

        function tryNext() {
          if (idx >= qualities.length) {
            clearCanvas();
            return Promise.reject(new Error("webp_limit"));
          }
          var q = qualities[idx++];
          return canvasToBlob(q).then(function (blob) {
            if (!blob) {
              clearCanvas();
              return Promise.reject(new Error("webp_limit"));
            }
            if (blob.size <= target || (idx >= qualities.length && blob.size <= hard)) {
              if (blob.size > hard) {
                clearCanvas();
                return Promise.reject(new Error("webp_limit"));
              }
              var out = {
                blob: blob,
                width: size.width,
                height: size.height
              };
              clearCanvas();
              return out;
            }
            return tryNext();
          });
        }

        return tryNext();
      });
    }

    function jsonFetch(url, options) {
      var opts = options || {};
      var headers = opts.headers || {};
      headers["Accept"] = "application/json";
      if (opts.body != null) {
        headers["Content-Type"] = "application/json";
      }
      if (cfg.csrfToken) {
        headers["X-CSRF-Token"] = cfg.csrfToken;
      }
      return fetch(url, {
        method: opts.method || "GET",
        headers: headers,
        body: opts.body != null ? JSON.stringify(opts.body) : undefined,
        credentials: "same-origin",
        cache: "no-store"
      }).then(function (res) {
        return res.text().then(function (text) {
          var data = null;
          try {
            data = text ? JSON.parse(text) : null;
          } catch (e) {
            data = null;
          }
          return { res: res, data: data };
        });
      });
    }

    function putBlob(uploadUrl, headers, blob, onProgress) {
      return new Promise(function (resolve, reject) {
        var xhr = new XMLHttpRequest();
        xhr.open("PUT", uploadUrl, true);
        Object.keys(headers || {}).forEach(function (key) {
          xhr.setRequestHeader(key, headers[key]);
        });
        xhr.upload.onprogress = function (ev) {
          if (!ev.lengthComputable || !onProgress) return;
          onProgress(Math.round((ev.loaded / ev.total) * 100));
        };
        xhr.onload = function () {
          resolve({ status: xhr.status, etag: xhr.getResponseHeader("ETag") || "" });
        };
        xhr.onerror = function () {
          reject(new Error("put"));
        };
        xhr.send(blob);
      });
    }

    function completeUrl(entryId) {
      return String(cfg.uploadCompletePath || "/api/wrong-notebook/{id}/upload-complete").replace(
        "{id}",
        encodeURIComponent(entryId)
      );
    }

    function detailUrl(entryId) {
      return String(cfg.detailPath || "/wrong-notebook/{id}").replace(
        "{id}",
        encodeURIComponent(entryId)
      );
    }

    function makeRow(file) {
      var li = document.createElement("li");
      li.className = "wn-file-row";
      li.setAttribute("tabindex", "-1");
      li.innerHTML =
        '<span class="wn-file-name"></span>' +
        '<span class="wn-file-status" data-wn-file-status></span>' +
        '<span class="wn-file-meta" data-wn-file-meta></span>' +
        '<div class="wn-file-progress" hidden><span data-wn-file-bar></span></div>' +
        '<p class="wn-file-error" data-wn-file-error hidden></p>' +
        '<div class="wn-file-actions" data-wn-file-actions hidden></div>';
      li.querySelector(".wn-file-name").textContent = file.name;
      li.querySelector("[data-wn-file-meta]").textContent = formatBytes(file.size);
      return li;
    }

    function setRowStatus(row, text, state) {
      var st = row.querySelector("[data-wn-file-status]");
      if (st) st.textContent = text || "";
      row.classList.toggle("is-failed", state === "failed");
      row.classList.toggle("is-done", state === "done");
    }

    function setRowError(row, message) {
      var err = row.querySelector("[data-wn-file-error]");
      if (!err) return;
      if (message) {
        err.textContent = message;
        err.hidden = false;
        row.classList.add("is-failed");
        row.focus();
      } else {
        err.textContent = "";
        err.hidden = true;
      }
    }

    function setProgress(row, pct) {
      var wrap = row.querySelector(".wn-file-progress");
      var bar = row.querySelector("[data-wn-file-bar]");
      if (!wrap || !bar) return;
      if (pct == null) {
        wrap.hidden = true;
        return;
      }
      wrap.hidden = false;
      bar.style.width = Math.max(0, Math.min(100, pct)) + "%";
    }

    function ensurePoll() {
      if (pollTimer || stoppedForAuth) return;
      var ids = Object.keys(activeIds);
      if (!ids.length) return;
      pollStartedAt = Date.now();
      schedulePoll(0);
    }

    function clearPoll() {
      if (pollTimer) {
        clearTimeout(pollTimer);
        pollTimer = null;
      }
    }

    function nextPollDelay() {
      if (backoffMs > 0) return backoffMs;
      var elapsed = Date.now() - pollStartedAt;
      if (elapsed < 30000) return 2000;
      if (elapsed < 120000) return 5000;
      return 15000;
    }

    function schedulePoll(ms) {
      clearPoll();
      if (document.hidden) return;
      pollTimer = setTimeout(runPoll, ms);
    }

    document.addEventListener("visibilitychange", function () {
      if (document.hidden) {
        clearPoll();
      } else if (Object.keys(activeIds).length && !stoppedForAuth) {
        schedulePoll(0);
      }
    });

    function updateTableRow(item) {
      if (!tbody || !item || !item.id) return;
      var row = tbody.querySelector('[data-entry-id="' + item.id + '"]');
      var label = statusLabel(item.ai_status);
      if (row) {
        row.setAttribute("data-ai-status", item.ai_status || "");
        row.setAttribute("data-upload-status", item.upload_status || "");
        var active =
          item.ai_status === "pending" ||
          item.ai_status === "processing" ||
          item.ai_status === "waiting_upload";
        row.classList.toggle("wn-row-active", !!active);
        var text = row.querySelector("[data-wn-status-text]");
        if (text) text.textContent = label;
        var statusEl = row.querySelector("[data-wn-status]");
        if (statusEl) statusEl.setAttribute("data-status", item.ai_status || "");
        var err = row.querySelector("[data-wn-error]");
        if (item.error || item.ai_error_message) {
          var msg = item.error || item.ai_error_message;
          if (err) {
            err.textContent = msg;
          } else {
            var cell = row.children[2];
            if (cell) {
              var span = document.createElement("span");
              span.className = "wn-row-error";
              span.setAttribute("data-wn-error", "");
              span.textContent = msg;
              cell.appendChild(span);
            }
          }
        }
        var link = row.querySelector("[data-wn-detail-link]");
        if (link && item.detail_url) link.setAttribute("href", item.detail_url);
        return;
      }

      var tr = document.createElement("tr");
      tr.setAttribute("data-wn-row", "");
      tr.setAttribute("data-entry-id", item.id);
      tr.setAttribute("data-ai-status", item.ai_status || "");
      tr.setAttribute("data-upload-status", item.upload_status || "");
      if (
        item.ai_status === "pending" ||
        item.ai_status === "processing" ||
        item.ai_status === "waiting_upload"
      ) {
        tr.className = "wn-row-active";
      }
      var now = new Date();
      var stamp =
        now.getFullYear() +
        "-" +
        String(now.getMonth() + 1).padStart(2, "0") +
        "-" +
        String(now.getDate()).padStart(2, "0") +
        " " +
        String(now.getHours()).padStart(2, "0") +
        ":" +
        String(now.getMinutes()).padStart(2, "0");
      tr.innerHTML =
        '<td class="wn-mono"></td>' +
        "<td></td>" +
        '<td><span class="wn-status" data-wn-status data-status=""><span class="wn-status-text" data-wn-status-text></span></span></td>' +
        '<td class="wn-mono" data-wn-source></td>' +
        '<td class="row-actions"><a class="btn btn-sm" data-wn-detail-link href="#"></a></td>';
      tr.children[0].textContent = stamp;
      tr.children[1].textContent = item.stu_label || item.stu_id || "";
      var st = tr.querySelector("[data-wn-status]");
      var stText = tr.querySelector("[data-wn-status-text]");
      if (st) st.setAttribute("data-status", item.ai_status || "");
      if (stText) stText.textContent = label;
      tr.querySelector("[data-wn-source]").textContent = sourceLabel(item.markdown_source || "none");
      var a = tr.querySelector("[data-wn-detail-link]");
      a.href = item.detail_url || detailUrl(item.id);
      a.textContent = i18n.openDetail || "Open";
      if (tbody.firstChild) {
        tbody.insertBefore(tr, tbody.firstChild);
      } else {
        tbody.appendChild(tr);
      }
      var empty = document.querySelector(".wn-table + .empty, .panel .empty");
      if (empty && empty.closest(".panel") && tbody.closest(".panel") === empty.closest(".panel")) {
        empty.hidden = true;
      }
    }

    function runPoll() {
      pollTimer = null;
      if (document.hidden || stoppedForAuth || !navigator.onLine) {
        return;
      }
      var ids = Object.keys(activeIds);
      if (!ids.length) return;

      var url = cfg.statusUrl + "?ids=" + encodeURIComponent(ids.slice(0, 20).join(","));
      jsonFetch(url)
        .then(function (pack) {
          if (pack.res.status === 401 || pack.res.status === 403) {
            stoppedForAuth = true;
            clearPoll();
            setLive(i18n.errAuth || "");
            return;
          }
          if (pack.res.status === 429 || pack.res.status === 503) {
            backoffMs = backoffMs ? Math.min(backoffMs * 2, 30000) : 5000;
            if (backoffMs < 5000) backoffMs = 5000;
            schedulePoll(backoffMs);
            return;
          }
          backoffMs = 0;
          var items = Array.isArray(pack.data)
            ? pack.data
            : pack.data && Array.isArray(pack.data.items)
              ? pack.data.items
              : pack.data && Array.isArray(pack.data.statuses)
                ? pack.data.statuses
                : [];
          items.forEach(function (item) {
            if (!item || !item.id) return;
            updateTableRow(item);
            setListLive(
              interpolate(i18n.liveStatus || "{status}", {
                status: statusLabel(item.ai_status)
              })
            );
            var terminal =
              item.ai_status === "done" ||
              item.ai_status === "failed" ||
              item.ai_status === "cancelled";
            if (terminal) {
              delete activeIds[item.id];
            } else {
              activeIds[item.id] = true;
            }
          });
          if (Object.keys(activeIds).length) {
            schedulePoll(nextPollDelay());
          }
        })
        .catch(function () {
          backoffMs = backoffMs ? Math.min(backoffMs * 2, 30000) : 5000;
          schedulePoll(backoffMs);
        });
    }

    function waitPutSlot() {
      return new Promise(function (resolve) {
        function tick() {
          if (putSlots < 2) {
            putSlots += 1;
            resolve();
            return;
          }
          setTimeout(tick, 50);
        }
        tick();
      });
    }

    function releasePutSlot() {
      putSlots = Math.max(0, putSlots - 1);
    }

    function processOne(file, row, stuId, reuseRequestId) {
      setRowStatus(row, i18n.statusCompressing || "", "busy");
      setRowError(row, "");
      var actions = row.querySelector("[data-wn-file-actions]");
      if (actions) {
        actions.innerHTML = "";
        actions.hidden = true;
      }
      showPreview(file);

      var clientRequestId = reuseRequestId || uuid();
      row.setAttribute("data-wn-request-id", clientRequestId);

      return compressFile(file)
        .then(function (compressed) {
          revokePreview();
          setRowStatus(row, i18n.statusUploading || "", "busy");
          setProgress(row, 0);
          var signBody = {
            stu_id: stuId,
            original_filename: file.name || "image.webp",
            image_bytes: compressed.blob.size,
            image_width: compressed.width,
            image_height: compressed.height,
            client_request_id: clientRequestId
          };

          function requestSign() {
            return jsonFetch(cfg.uploadsUrl, { method: "POST", body: signBody });
          }

          function requestSignWithRetry() {
            return requestSign().then(function (pack) {
              if (pack.res.status === 401 || pack.res.status === 403) {
                stoppedForAuth = true;
                throw new Error("auth");
              }
              // Retry only transient storage/DB unavailability. Do not retry 429:
              // active-limit is not transient, and reusing client_request_id after a
              // soft-deleted quota row previously returned a dead upload URL.
              if (pack.res.status === 503) {
                return requestSign().then(function (retryPack) {
                  if (retryPack.res.status === 401 || retryPack.res.status === 403) {
                    stoppedForAuth = true;
                    throw new Error("auth");
                  }
                  if (!retryPack.res.ok || !retryPack.data || !retryPack.data.upload_url) {
                    throw new Error("sign");
                  }
                  return retryPack;
                });
              }
              if (!pack.res.ok || !pack.data || !pack.data.upload_url) {
                throw new Error("sign");
              }
              return pack;
            });
          }

          return requestSignWithRetry().then(function (pack) {
            var entryId = pack.data.entry_id;
            var uploadUrl = pack.data.upload_url;
            var putHeaders = pack.data.headers || {};
            if (!putHeaders["Content-Type"] && !putHeaders["content-type"]) {
              putHeaders["Content-Type"] = "image/webp";
            }
            if (!putHeaders["If-None-Match"] && !putHeaders["if-none-match"]) {
              putHeaders["If-None-Match"] = "*";
            }

            return waitPutSlot()
              .then(function () {
                return putBlob(uploadUrl, putHeaders, compressed.blob, function (pct) {
                  setProgress(row, pct);
                  setRowStatus(
                    row,
                    interpolate(i18n.progressPct || "{pct}%", { pct: pct }),
                    "busy"
                  );
                });
              })
              .then(function (putRes) {
                releasePutSlot();
                var needConfirm = true;
                if (putRes.status === 412) {
                  needConfirm = true;
                } else if (putRes.status < 200 || putRes.status >= 300) {
                  throw new Error("put");
                }
                setProgress(row, 100);
                setRowStatus(row, i18n.statusConfirming || "", "busy");
                if (!needConfirm) return null;

                function confirmOnce() {
                  return jsonFetch(completeUrl(entryId), {
                    method: "POST",
                    body: putRes.etag ? { etag: putRes.etag } : {}
                  });
                }

                return confirmOnce().then(function (cPack) {
                  if (cPack.res.status === 401 || cPack.res.status === 403) {
                    stoppedForAuth = true;
                    throw new Error("auth");
                  }
                  if (!cPack.res.ok) {
                    return confirmOnce().then(function (retryPack) {
                      if (retryPack.res.status === 401 || retryPack.res.status === 403) {
                        stoppedForAuth = true;
                        throw new Error("auth");
                      }
                      if (!retryPack.res.ok) throw new Error("confirm");
                      return retryPack;
                    });
                  }
                  return cPack;
                });
              })
              .then(function (cPack) {
                compressed.blob = null;
                setProgress(row, null);
                var aiStatus =
                  (cPack && cPack.data && cPack.data.ai_status) || "pending";
                setRowStatus(row, statusLabel(aiStatus), "done");
                activeIds[entryId] = true;
                updateTableRow({
                  id: entryId,
                  ai_status: aiStatus,
                  upload_status: "ready",
                  detail_url: detailUrl(entryId),
                  stu_id: stuId
                });
                setLive(
                  interpolate(i18n.liveFileDone || "{name}", { name: file.name })
                );
                ensurePoll();
              })
              .catch(function (err) {
                releasePutSlot();
                compressed.blob = null;
                throw err;
              });
          });
        })
        .catch(function (err) {
          revokePreview();
          clearCanvas();
          setProgress(row, null);
          var code = err && err.message;
          var msg = i18n.errGeneric || "";
          if (code === "auth") msg = i18n.errAuth || msg;
          else if (code === "webp_limit") msg = i18n.errWebpLimit || msg;
          else if (code === "decode") msg = i18n.errDecode || msg;
          else if (code === "sign") msg = i18n.errSign || msg;
          else if (code === "put") msg = i18n.errPut || msg;
          else if (code === "confirm") msg = i18n.errConfirm || msg;
          setRowStatus(row, i18n.statusFailed || "", "failed");
          setRowError(row, msg);
          setLive(interpolate(i18n.liveFileFail || "{name}", { name: file.name }));
          if (actions && code !== "auth" && code !== "webp_limit" && code !== "decode") {
            actions.hidden = false;
            var btn = document.createElement("button");
            btn.type = "button";
            btn.className = "btn btn-sm";
            btn.textContent = i18n.retry || "Retry";
            btn.addEventListener("click", function () {
              if (compressBusy || stoppedForAuth) return;
              processOne(file, row, stuId, clientRequestId);
            });
            actions.appendChild(btn);
          }
        });
    }

    function runQueue(files, stuId) {
      var list = Array.prototype.slice.call(files);
      var index = 0;

      function next() {
        if (stoppedForAuth || index >= list.length) {
          compressBusy = false;
          revokePreview();
          return Promise.resolve();
        }
        var file = list[index++];
        var row = makeRow(file);
        if (queueEl) queueEl.hidden = false;
        if (fileList) fileList.appendChild(row);
        return processOne(file, row, stuId).then(next);
      }

      compressBusy = true;
      return next();
    }

    if (form && cfg.canWrite) {
      form.addEventListener("submit", function (ev) {
        ev.preventDefault();
        if (compressBusy || stoppedForAuth) return;
        if (!navigator.onLine) {
          setLive(i18n.errOffline || "");
          return;
        }
        var stuId = studentEl ? String(studentEl.value || "").trim() : "";
        if (!stuId) {
          setLive(i18n.errNoStudent || "");
          if (studentEl) studentEl.focus();
          return;
        }
        var files = fileInput ? Array.prototype.slice.call(fileInput.files || []) : [];
        if (!files.length) {
          setLive(i18n.errNoFiles || "");
          return;
        }
        var maxFiles = cfg.maxFiles || 5;
        if (files.length > maxFiles) {
          setLive(i18n.errTooMany || "");
          return;
        }
        for (var i = 0; i < files.length; i++) {
          if (isHeic(files[i])) {
            setLive(i18n.errHeic || "");
            return;
          }
          if (!allowedType(files[i])) {
            setLive(i18n.errType || "");
            return;
          }
          if (files[i].size > (cfg.maxSourceBytes || 15728640)) {
            setLive(i18n.errSourceSize || "");
            return;
          }
        }
        if (fileList) fileList.innerHTML = "";
        setLive(interpolate(i18n.liveStarted || "{count}", { count: files.length }));
        runQueue(files, stuId);
      });
    }

    document.addEventListener("visibilitychange", function () {
      if (document.hidden) {
        clearPoll();
      } else if (Object.keys(activeIds).length) {
        pollStartedAt = Date.now();
        schedulePoll(0);
      }
    });

    window.addEventListener("online", function () {
      if (Object.keys(activeIds).length) {
        schedulePoll(0);
      }
    });

    window.addEventListener("offline", function () {
      clearPoll();
      setLive(i18n.errOffline || "");
    });

    if (Object.keys(activeIds).length) {
      ensurePoll();
    }
  }

  ready(function () {
    initDetailPage();
    initListPage();
  });
})();
