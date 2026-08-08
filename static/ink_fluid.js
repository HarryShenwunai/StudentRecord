/**
 * Bounded WebGL2 ink well — curl-noise advection (no pressure solve).
 * Zero deps. Factory: window.InkFluid.mount(canvas, opts) ->
 * { destroy, pause, resume, clear, resize, syncTheme }
 */
(function (global) {
  "use strict";

  var VERT =
    "#version 300 es\n" +
    "precision highp float;\n" +
    "out vec2 vUv;\n" +
    "void main() {\n" +
    "  float x = float((gl_VertexID & 1) << 2);\n" +
    "  float y = float((gl_VertexID & 2) << 1);\n" +
    "  vUv = vec2(x * 0.5, y * 0.5);\n" +
    "  gl_Position = vec4(x - 1.0, y - 1.0, 0.0, 1.0);\n" +
    "}\n";

  var ADVECT_FRAG =
    "#version 300 es\n" +
    "precision highp float;\n" +
    "in vec2 vUv;\n" +
    "out vec4 fragColor;\n" +
    "uniform sampler2D uPrev;\n" +
    "uniform vec2 uTexel;\n" +
    "uniform float uDt;\n" +
    "uniform float uTime;\n" +
    "uniform float uDissipate;\n" +
    "uniform int uSplatCount;\n" +
    "uniform vec3 uSplats[8];\n" +
    "uniform vec2 uSplatVel[8];\n" +
    "float hash(vec2 p) {\n" +
    "  return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453);\n" +
    "}\n" +
    "float noise(vec2 p) {\n" +
    "  vec2 i = floor(p);\n" +
    "  vec2 f = fract(p);\n" +
    "  float a = hash(i);\n" +
    "  float b = hash(i + vec2(1.0, 0.0));\n" +
    "  float c = hash(i + vec2(0.0, 1.0));\n" +
    "  float d = hash(i + vec2(1.0, 1.0));\n" +
    "  vec2 u = f * f * (3.0 - 2.0 * f);\n" +
    "  return mix(a, b, u.x) + (c - a) * u.y * (1.0 - u.x) + (d - b) * u.x * u.y;\n" +
    "}\n" +
    "float fbm(vec2 p) {\n" +
    "  float v = 0.0;\n" +
    "  float a = 0.5;\n" +
    "  for (int i = 0; i < 4; i++) {\n" +
    "    v += a * noise(p);\n" +
    "    p *= 2.02;\n" +
    "    a *= 0.5;\n" +
    "  }\n" +
    "  return v;\n" +
    "}\n" +
    "float potential(vec2 p) {\n" +
    "  vec2 q = p + vec2(fbm(p + vec2(0.0, uTime * 0.04)), fbm(p + vec2(5.2, uTime * 0.03)));\n" +
    "  return fbm(q * 1.6 + vec2(uTime * 0.05, -uTime * 0.04));\n" +
    "}\n" +
    "vec2 curl(vec2 p) {\n" +
    "  float e = 0.012;\n" +
    "  float dx = potential(p + vec2(e, 0.0)) - potential(p - vec2(e, 0.0));\n" +
    "  float dy = potential(p + vec2(0.0, e)) - potential(p - vec2(0.0, e));\n" +
    "  return vec2(dy, -dx) / (2.0 * e);\n" +
    "}\n" +
    "void main() {\n" +
    "  /* Finer curl + weaker advection keeps ink trails tight, not cloud washes. */\n" +
    "  vec2 vel = curl(vUv * 3.6) * 0.007;\n" +
    "  vec2 uv = vUv - vel * uDt;\n" +
    "  float dens = texture(uPrev, clamp(uv, 0.001, 0.999)).r;\n" +
    "  float n =\n" +
    "    texture(uPrev, clamp(uv + vec2(uTexel.x, 0.0), 0.0, 1.0)).r +\n" +
    "    texture(uPrev, clamp(uv - vec2(uTexel.x, 0.0), 0.0, 1.0)).r +\n" +
    "    texture(uPrev, clamp(uv + vec2(0.0, uTexel.y), 0.0, 1.0)).r +\n" +
    "    texture(uPrev, clamp(uv - vec2(0.0, uTexel.y), 0.0, 1.0)).r;\n" +
    "  dens = mix(dens, n * 0.25, 0.045);\n" +
    "  dens *= uDissipate;\n" +
    "  for (int i = 0; i < 8; i++) {\n" +
    "    if (i >= uSplatCount) break;\n" +
    "    vec2 sp = uSplats[i].xy;\n" +
    "    float r = max(uSplats[i].z, 0.006);\n" +
    "    vec2 d = vUv - sp;\n" +
    "    float g = exp(-dot(d, d) / (r * r));\n" +
    "    float speed = length(uSplatVel[i]);\n" +
    "    dens += g * (0.16 + min(speed * 1.1, 0.22));\n" +
    "    dens += g * (d.x * uSplatVel[i].y - d.y * uSplatVel[i].x) * 1.1;\n" +
    "  }\n" +
    "  dens = clamp(dens, 0.0, 1.0);\n" +
    "  fragColor = vec4(dens, dens, dens, 1.0);\n" +
    "}\n";

  var DISPLAY_FRAG =
    "#version 300 es\n" +
    "precision highp float;\n" +
    "in vec2 vUv;\n" +
    "out vec4 fragColor;\n" +
    "uniform sampler2D uDye;\n" +
    "uniform vec3 uPaper;\n" +
    "uniform vec3 uInk;\n" +
    "uniform vec3 uGold;\n" +
    "uniform float uAbsorb;\n" +
    "void main() {\n" +
    "  float dens = texture(uDye, vUv).r;\n" +
    "  /* Quieter Beer–Lambert + thin gold rim — refined blotches, not heavy washes. */\n" +
    "  vec3 absorbed = uPaper * exp(-dens * uAbsorb);\n" +
    "  vec3 col = mix(absorbed, uInk, smoothstep(0.12, 0.82, dens) * 0.36);\n" +
    "  float edge = smoothstep(0.05, 0.16, dens) * (1.0 - smoothstep(0.26, 0.5, dens));\n" +
    "  col = mix(col, mix(col, uGold, 0.42), edge * 0.42);\n" +
    "  fragColor = vec4(col, 1.0);\n" +
    "}\n";

  function prefersReducedMotion() {
    return !!(
      global.matchMedia &&
      global.matchMedia("(prefers-reduced-motion: reduce)").matches
    );
  }

  function parseCssColor(raw, fallback) {
    if (!raw) return fallback;
    raw = String(raw).trim();
    var m = raw.match(/^#([0-9a-f]{6})$/i);
    if (m) {
      var n = parseInt(m[1], 16);
      return [(n >> 16) / 255, ((n >> 8) & 255) / 255, (n & 255) / 255];
    }
    m = raw.match(/^rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)/i);
    if (m) {
      return [
        Math.min(255, parseFloat(m[1])) / 255,
        Math.min(255, parseFloat(m[2])) / 255,
        Math.min(255, parseFloat(m[3])) / 255,
      ];
    }
    return fallback;
  }

  function readThemeColors(el) {
    var cs = global.getComputedStyle(el || document.documentElement);
    var paper = parseCssColor(cs.getPropertyValue("--surface"), [1, 1, 1]);
    var inkBlue = [0.039, 0.145, 0.251];
    var inkToken = parseCssColor(cs.getPropertyValue("--ink"), inkBlue);
    var paperLuma =
      paper[0] * 0.2126 + paper[1] * 0.7152 + paper[2] * 0.0722;
    return {
      paper: paper,
      /* Keep brand ink-blue for dye even in dark ( --ink flips to light text). */
      ink: paperLuma < 0.45 ? inkBlue : inkToken,
      gold: parseCssColor(
        cs.getPropertyValue("--gold") || cs.getPropertyValue("--brand"),
        [0.627, 0.49, 0.243]
      ),
    };
  }

  function createShader(gl, type, src) {
    var sh = gl.createShader(type);
    gl.shaderSource(sh, src);
    gl.compileShader(sh);
    if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) {
      var info = gl.getShaderInfoLog(sh) || "shader compile failed";
      gl.deleteShader(sh);
      throw new Error(info);
    }
    return sh;
  }

  function createProgram(gl, vsSrc, fsSrc) {
    var vs = createShader(gl, gl.VERTEX_SHADER, vsSrc);
    var fs = createShader(gl, gl.FRAGMENT_SHADER, fsSrc);
    var prog = gl.createProgram();
    gl.attachShader(prog, vs);
    gl.attachShader(prog, fs);
    gl.linkProgram(prog);
    gl.deleteShader(vs);
    gl.deleteShader(fs);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) {
      var info = gl.getProgramInfoLog(prog) || "program link failed";
      gl.deleteProgram(prog);
      throw new Error(info);
    }
    return prog;
  }

  function createTarget(gl, w, h, internalFormat, format, type) {
    var tex = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, tex);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    gl.texImage2D(
      gl.TEXTURE_2D,
      0,
      internalFormat,
      w,
      h,
      0,
      format,
      type,
      null
    );
    var fbo = gl.createFramebuffer();
    gl.bindFramebuffer(gl.FRAMEBUFFER, fbo);
    gl.framebufferTexture2D(
      gl.FRAMEBUFFER,
      gl.COLOR_ATTACHMENT0,
      gl.TEXTURE_2D,
      tex,
      0
    );
    var status = gl.checkFramebufferStatus(gl.FRAMEBUFFER);
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    if (status !== gl.FRAMEBUFFER_COMPLETE) {
      gl.deleteFramebuffer(fbo);
      gl.deleteTexture(tex);
      return null;
    }
    return { tex: tex, fbo: fbo, w: w, h: h };
  }

  function destroyTarget(gl, t) {
    if (!t) return;
    if (t.fbo) gl.deleteFramebuffer(t.fbo);
    if (t.tex) gl.deleteTexture(t.tex);
  }

  function mount(canvas, opts) {
    opts = opts || {};
    if (!canvas || !canvas.getContext) {
      return null;
    }
    if (prefersReducedMotion()) {
      return null;
    }
    if (
      global.matchMedia &&
      global.matchMedia("(pointer: coarse)").matches
    ) {
      return null;
    }
    var connection = global.navigator &&
      (global.navigator.connection || global.navigator.mozConnection || global.navigator.webkitConnection);
    if (connection && connection.saveData) return null;

    var host = opts.host || canvas.parentElement;
    var pointerRoot = opts.pointerRoot || host || canvas;
    var simSize = opts.simSize || 256;
    if (
      global.matchMedia &&
      global.matchMedia("(max-width: 640px)").matches
    ) {
      simSize = opts.mobileSimSize || 128;
    }
    var followPointer = true;
    if (
      global.matchMedia &&
      global.matchMedia("(pointer: coarse)").matches
    ) {
      followPointer = opts.followCoarse === true ? true : false;
    }

    var gl = canvas.getContext("webgl2", {
      alpha: false,
      antialias: false,
      depth: false,
      stencil: false,
      powerPreference: "low-power",
    });
    if (!gl) return null;

    var floatExt = gl.getExtension("EXT_color_buffer_float");
    gl.getExtension("OES_texture_float_linear");
    var formatSpec = null;
    if (floatExt) {
      formatSpec = {
        internal: gl.RGBA16F,
        format: gl.RGBA,
        type: gl.HALF_FLOAT,
      };
      var probe = createTarget(
        gl,
        4,
        4,
        formatSpec.internal,
        formatSpec.format,
        formatSpec.type
      );
      if (!probe) {
        formatSpec = null;
      } else {
        destroyTarget(gl, probe);
      }
    }
    if (!formatSpec) {
      formatSpec = {
        internal: gl.RGBA8,
        format: gl.RGBA,
        type: gl.UNSIGNED_BYTE,
      };
      var probe8 = createTarget(
        gl,
        4,
        4,
        formatSpec.internal,
        formatSpec.format,
        formatSpec.type
      );
      if (!probe8) {
        try {
          var lose = gl.getExtension("WEBGL_lose_context");
          if (lose) lose.loseContext();
        } catch (e) {}
        return null;
      }
      destroyTarget(gl, probe8);
    }

    var advectProg;
    var displayProg;
    try {
      advectProg = createProgram(gl, VERT, ADVECT_FRAG);
      displayProg = createProgram(gl, VERT, DISPLAY_FRAG);
    } catch (err) {
      return null;
    }

    var aPrev = createTarget(
      gl,
      simSize,
      simSize,
      formatSpec.internal,
      formatSpec.format,
      formatSpec.type
    );
    var aNext = createTarget(
      gl,
      simSize,
      simSize,
      formatSpec.internal,
      formatSpec.format,
      formatSpec.type
    );
    if (!aPrev || !aNext) {
      destroyTarget(gl, aPrev);
      destroyTarget(gl, aNext);
      return null;
    }

    var locAdv = {
      uPrev: gl.getUniformLocation(advectProg, "uPrev"),
      uTexel: gl.getUniformLocation(advectProg, "uTexel"),
      uDt: gl.getUniformLocation(advectProg, "uDt"),
      uTime: gl.getUniformLocation(advectProg, "uTime"),
      uDissipate: gl.getUniformLocation(advectProg, "uDissipate"),
      uSplatCount: gl.getUniformLocation(advectProg, "uSplatCount"),
      uSplats: [],
      uSplatVel: [],
    };
    var locDisp = {
      uDye: gl.getUniformLocation(displayProg, "uDye"),
      uPaper: gl.getUniformLocation(displayProg, "uPaper"),
      uInk: gl.getUniformLocation(displayProg, "uInk"),
      uGold: gl.getUniformLocation(displayProg, "uGold"),
      uAbsorb: gl.getUniformLocation(displayProg, "uAbsorb"),
    };
    for (var i = 0; i < 8; i++) {
      locAdv.uSplats.push(gl.getUniformLocation(advectProg, "uSplats[" + i + "]"));
      locAdv.uSplatVel.push(
        gl.getUniformLocation(advectProg, "uSplatVel[" + i + "]")
      );
    }

    var colors = readThemeColors(host || document.documentElement);
    var dprCap = 1.5;
    var maxBackingSize = opts.maxBackingSize || 1080;
    var raf = 0;
    var running = false;
    var paused = false;
    var destroyed = false;
    var lastTs = 0;
    var timeSec = 0;
    var splatQueue = [];
    var lastPtr = null;
    var lastPtrTs = 0;
    var idleSince = 0;
    var densEstimate = 0;
    var seeded = false;

    function resizeCanvas() {
      /* Size to the sticky canvas box (viewport fill), not the tall absolute host. */
      var wCss = canvas.clientWidth || canvas.offsetWidth || 1;
      var hCss = canvas.clientHeight || canvas.offsetHeight || 1;
      var dpr = Math.min(global.devicePixelRatio || 1, dprCap);
      var rawW = Math.max(1, Math.floor(wCss * dpr));
      var rawH = Math.max(1, Math.floor(hCss * dpr));
      var backingScale = Math.min(
        1,
        maxBackingSize / rawW,
        maxBackingSize / rawH
      );
      var w = Math.max(1, Math.floor(rawW * backingScale));
      var h = Math.max(1, Math.floor(rawH * backingScale));
      if (canvas.width !== w || canvas.height !== h) {
        canvas.width = w;
        canvas.height = h;
        return true;
      }
      return false;
    }

    function clearTargets() {
      gl.bindFramebuffer(gl.FRAMEBUFFER, aPrev.fbo);
      gl.viewport(0, 0, simSize, simSize);
      gl.clearColor(0, 0, 0, 1);
      gl.clear(gl.COLOR_BUFFER_BIT);
      gl.bindFramebuffer(gl.FRAMEBUFFER, aNext.fbo);
      gl.clear(gl.COLOR_BUFFER_BIT);
      gl.bindFramebuffer(gl.FRAMEBUFFER, null);
      densEstimate = 0;
    }

    function pushSplat(nx, ny, vx, vy, radius) {
      if (splatQueue.length >= 8) splatQueue.shift();
      splatQueue.push({
        x: nx,
        y: ny,
        r: radius || 0.02,
        vx: vx || 0,
        vy: vy || 0,
      });
      idleSince = 0;
      densEstimate = Math.min(1, densEstimate + 0.12);
      if (host) host.classList.add("has-ink");
      ensureLoop();
    }

    function seed() {
      if (destroyed || seeded) return;
      seeded = true;
      pushSplat(0.28, 0.62, 0.05, -0.025, 0.038);
      pushSplat(0.55, 0.42, -0.035, 0.04, 0.03);
      pushSplat(0.72, 0.7, 0.02, -0.03, 0.026);
    }

    function pointerFromEvent(ev) {
      /* Map against the sticky canvas (visible ink plane), not the tall main box. */
      var rect = canvas.getBoundingClientRect();
      if (!rect.width || !rect.height) return null;
      var x = (ev.clientX - rect.left) / rect.width;
      var y = 1 - (ev.clientY - rect.top) / rect.height;
      if (x < -0.02 || x > 1.02 || y < -0.02 || y > 1.02) return null;
      return {
        x: Math.max(0, Math.min(1, x)),
        y: Math.max(0, Math.min(1, y)),
      };
    }

    function onPointerMove(ev) {
      if (!followPointer || paused || destroyed) return;
      var p = pointerFromEvent(ev);
      if (!p) return;
      var now = performance.now();
      var vx = 0;
      var vy = 0;
      if (lastPtr && lastPtrTs) {
        var dt = Math.max(0.008, (now - lastPtrTs) / 1000);
        vx = (p.x - lastPtr.x) / dt;
        vy = (p.y - lastPtr.y) / dt;
      }
      lastPtr = p;
      lastPtrTs = now;
      var speed = Math.sqrt(vx * vx + vy * vy);
      var r = 0.016 + Math.min(0.018, speed * 0.005);
      pushSplat(p.x, p.y, vx * 0.008, vy * 0.008, r);
    }

    function onPointerLeave() {
      lastPtr = null;
      lastPtrTs = 0;
    }

    function onTouchMove(ev) {
      if (paused || destroyed) return;
      if (!ev.touches || !ev.touches.length) return;
      var t = ev.touches[0];
      onPointerMove({ clientX: t.clientX, clientY: t.clientY });
    }

    function drawFrame(ts) {
      raf = 0;
      if (destroyed || paused || document.hidden) {
        running = false;
        return;
      }
      if (!lastTs) lastTs = ts;
      var dt = Math.min(0.033, (ts - lastTs) / 1000);
      lastTs = ts;
      timeSec += dt;

      resizeCanvas();
      var splats = splatQueue.splice(0, 8);

      gl.useProgram(advectProg);
      gl.bindFramebuffer(gl.FRAMEBUFFER, aNext.fbo);
      gl.viewport(0, 0, simSize, simSize);
      gl.activeTexture(gl.TEXTURE0);
      gl.bindTexture(gl.TEXTURE_2D, aPrev.tex);
      gl.uniform1i(locAdv.uPrev, 0);
      gl.uniform2f(locAdv.uTexel, 1 / simSize, 1 / simSize);
      gl.uniform1f(locAdv.uDt, dt * 60);
      gl.uniform1f(locAdv.uTime, timeSec);
      gl.uniform1f(locAdv.uDissipate, 0.976);
      gl.uniform1i(locAdv.uSplatCount, splats.length);
      for (var s = 0; s < 8; s++) {
        if (s < splats.length) {
          gl.uniform3f(
            locAdv.uSplats[s],
            splats[s].x,
            splats[s].y,
            splats[s].r
          );
          gl.uniform2f(locAdv.uSplatVel[s], splats[s].vx, splats[s].vy);
        } else {
          gl.uniform3f(locAdv.uSplats[s], 0, 0, 0);
          gl.uniform2f(locAdv.uSplatVel[s], 0, 0);
        }
      }
      gl.drawArrays(gl.TRIANGLES, 0, 3);

      var tmp = aPrev;
      aPrev = aNext;
      aNext = tmp;

      densEstimate *= 0.976;
      if (splats.length) densEstimate = Math.min(1, densEstimate + 0.1);

      gl.useProgram(displayProg);
      gl.bindFramebuffer(gl.FRAMEBUFFER, null);
      gl.viewport(0, 0, canvas.width, canvas.height);
      gl.activeTexture(gl.TEXTURE0);
      gl.bindTexture(gl.TEXTURE_2D, aPrev.tex);
      gl.uniform1i(locDisp.uDye, 0);
      gl.uniform3fv(locDisp.uPaper, colors.paper);
      gl.uniform3fv(locDisp.uInk, colors.ink);
      gl.uniform3fv(locDisp.uGold, colors.gold);
      gl.uniform1f(locDisp.uAbsorb, 2.6);
      gl.drawArrays(gl.TRIANGLES, 0, 3);

      if (!lastPtr && densEstimate < 0.02 && !splats.length) {
        if (host) host.classList.remove("has-ink");
        running = false;
        lastTs = 0;
        return;
      }
      raf = requestAnimationFrame(drawFrame);
    }

    function ensureLoop() {
      if (destroyed || paused || document.hidden) return;
      if (!running) {
        running = true;
        lastTs = 0;
        raf = requestAnimationFrame(drawFrame);
      }
    }

    function pause() {
      paused = true;
      if (raf) {
        cancelAnimationFrame(raf);
        raf = 0;
      }
      running = false;
      lastTs = 0;
    }

    function resume() {
      if (destroyed) return;
      paused = false;
      idleSince = 0;
      if (splatQueue.length || densEstimate > 0.02) ensureLoop();
    }

    function syncTheme() {
      colors = readThemeColors(host || document.documentElement);
      if (running) ensureLoop();
    }

    function clear() {
      if (destroyed) return;
      splatQueue.length = 0;
      seeded = false;
      idleSince = 0;
      clearTargets();
      if (host) host.classList.remove("has-ink");
    }

    function resize() {
      if (destroyed) return;
      resizeCanvas();
      idleSince = 0;
    }

    function onVisibility() {
      if (document.hidden) {
        pause();
      } else {
        resume();
      }
    }

    function onContextLost(ev) {
      ev.preventDefault();
      pause();
      if (host) host.classList.add("is-static");
      if (host) host.classList.remove("has-ink");
      if (typeof opts.onLost === "function") opts.onLost();
    }

    function onContextRestored() {
      if (host) host.classList.remove("is-static");
      if (typeof opts.onRestored === "function") opts.onRestored();
      // Full remount is safer after restore — signal caller.
    }

    clearTargets();
    resizeCanvas();

    var pointerTarget = pointerRoot || host || canvas;
    if (followPointer) {
      pointerTarget.addEventListener("pointermove", onPointerMove, {
        passive: true,
      });
      pointerTarget.addEventListener("pointerleave", onPointerLeave);
    }
    pointerTarget.addEventListener("touchmove", onTouchMove, { passive: true });

    document.addEventListener("visibilitychange", onVisibility);
    canvas.addEventListener("webglcontextlost", onContextLost, false);
    canvas.addEventListener("webglcontextrestored", onContextRestored, false);

    var resizeObserver = null;
    if (global.ResizeObserver) {
      resizeObserver = new ResizeObserver(resize);
      resizeObserver.observe(canvas);
    }
    global.addEventListener("resize", resize, { passive: true });
    global.addEventListener("orientationchange", resize, { passive: true });
    if (global.visualViewport) {
      global.visualViewport.addEventListener("resize", resize, { passive: true });
    }

    var io = null;
    var cvListener = null;
    if (host && "oncontentvisibilityautostatechange" in host) {
      cvListener = function (ev) {
        if (ev.skipped) pause();
        else resume();
      };
      host.addEventListener("contentvisibilityautostatechange", cvListener);
    } else if (global.IntersectionObserver && host) {
      io = new IntersectionObserver(
        function (entries) {
          var ent = entries[0];
          if (!ent) return;
          if (ent.isIntersecting) resume();
          else pause();
        },
        { rootMargin: "200px" }
      );
      io.observe(host);
    }

    var themeObs = null;
    if (global.MutationObserver) {
      themeObs = new MutationObserver(function () {
        syncTheme();
      });
      themeObs.observe(document.documentElement, {
        attributes: true,
        attributeFilter: ["data-theme"],
      });
    }

    if (opts.autoSeed === true) {
      seed();
    }

    function destroy() {
      if (destroyed) return;
      destroyed = true;
      if (host) host.classList.remove("has-ink");
      pause();
      if (followPointer) {
        pointerTarget.removeEventListener("pointermove", onPointerMove);
        pointerTarget.removeEventListener("pointerleave", onPointerLeave);
      }
      pointerTarget.removeEventListener("touchmove", onTouchMove);
      document.removeEventListener("visibilitychange", onVisibility);
      canvas.removeEventListener("webglcontextlost", onContextLost);
      canvas.removeEventListener("webglcontextrestored", onContextRestored);
      global.removeEventListener("resize", resize);
      global.removeEventListener("orientationchange", resize);
      if (global.visualViewport) {
        global.visualViewport.removeEventListener("resize", resize);
      }
      if (resizeObserver) resizeObserver.disconnect();
      if (cvListener && host) {
        host.removeEventListener("contentvisibilityautostatechange", cvListener);
      }
      if (io) io.disconnect();
      if (themeObs) themeObs.disconnect();
      destroyTarget(gl, aPrev);
      destroyTarget(gl, aNext);
      if (advectProg) gl.deleteProgram(advectProg);
      if (displayProg) gl.deleteProgram(displayProg);
    }

    return {
      destroy: destroy,
      pause: pause,
      resume: resume,
      clear: clear,
      resize: resize,
      syncTheme: syncTheme,
    };
  }

  global.InkFluid = { mount: mount };
})(typeof window !== "undefined" ? window : this);
