// v16: WebGL liquid glass for the Overview hero (App.glass). One WebGL1 context, no libraries.
//   pass 1 (backdrop, to a texture): the hero's crimson gradient, the key-light cone, a faint dot grid.
//   pass 2 (screen): draws that texture, and inside the dock's rounded rect treats the glass as a lens: rim-weighted refraction,
//   chromatic dispersion, a Fresnel rim, a specular highlight placed by the key light, an inner tint, and a soft shadow outside.
// v18: the key light is fixed, straight above the figure (a vertical cone from the hero's top edge onto the hood): no sweep, no pointer
// follow, so nothing here animates and there is no rAF at all. The specular comes from that fixed light. Rendering is on demand (a
// frame per update()); off-screen it does nothing. Fallbacks (no WebGL, context lost, reduced transparency, more contrast): do
// nothing and the CSS glass of v14 stays. The hero's contract is in docs/v16-spec.md and docs/v18-spec.md.
App.glass = (() => {
  const OPEN = 0.66, RIM = 18, STRENGTH = 14, RADIUS = 16;   // OPEN: the cone's full opening in radians (about 38 deg)
  const PREC = "#ifdef GL_FRAGMENT_PRECISION_HIGH\nprecision highp float;\n#else\nprecision mediump float;\n#endif\n";
  const VS = "attribute vec2 a; void main(){ gl_Position = vec4(a, 0.0, 1.0); }";

  // ---------- pass 1: the backdrop. Coordinates are CSS px from the hero's top-left, y down.
  const FS_BACK = PREC + `
uniform vec2 uRes; uniform float uDpr; uniform vec2 uLight; uniform vec2 uAxis; uniform float uCone; uniform float uLen; uniform float uPeak; uniform vec3 uPool;
void main(){
  vec2 p = vec2(gl_FragCoord.x, uRes.y - gl_FragCoord.y) / uDpr, wh = uRes / uDpr;
  // CSS linear-gradient(180deg, #9B2626, #7F1D1D 46%, #5E1515): lighter at the top, darker at the bottom
  float t = clamp(p.y / wh.y, 0.0, 1.0);
  vec3 c0 = vec3(155., 38., 38.) / 255., c1 = vec3(127., 29., 29.) / 255., c2 = vec3(94., 21., 21.) / 255.;
  vec3 col = t < 0.46 ? mix(c0, c1, t / 0.46) : mix(c1, c2, (t - 0.46) / 0.54);
  // key-light cone, straight down from above the figure: angle off the axis (full opening uCone) narrows the beam, so it is narrow at
  // the top and widens onto the hood and the laptop; distance fades it out toward the desk line (uLen); warm white at 20%
  vec2 v = p - uLight; float dist = max(length(v), 0.001);
  float ang = acos(clamp(dot(v / dist, uAxis), -1.0, 1.0));
  float across = 1.0 - smoothstep(uCone * 0.17, uCone * 0.5, ang);
  float along = (1.0 - smoothstep((uPeak > 0.25 ? 0.8 : 0.4) * uLen, uLen, dist)) * smoothstep(0.0, 100.0, dist);
  col = mix(col, vec3(255., 236., 214.) / 255., uPeak * across * along);
  // wide screens: a soft elliptical pool of the same light on the desk line under the laptop (uPool: desk y, half width, half height)
  if (uPool.y > 0.0) { vec2 pq = (p - vec2(uLight.x, uPool.x)) / uPool.yz; col = mix(col, vec3(255., 236., 214.) / 255., 0.18 * (1.0 - smoothstep(0.0, 1.0, length(pq)))); }
  // dot grid: 2px dots every 24px at 5% rose-white, so the lens has detail to bend
  float dd = length(mod(p, 24.0) - 12.0);
  col = mix(col, vec3(1.0, 0.961, 0.961), 0.05 * (1.0 - smoothstep(0.5, 1.5, dd)));
  gl_FragColor = vec4(col, 1.0);
}`;

  // ---------- pass 2: the screen. uRect = dock centre (xy) and half size (zw) in CSS px.
  const FS_GLASS = PREC + `
uniform sampler2D uTex; uniform vec2 uRes; uniform float uDpr; uniform vec4 uRect; uniform vec2 uLight; uniform float uHas; uniform vec4 uText[6]; uniform float uNT;
vec3 bg(vec2 q){ return texture2D(uTex, vec2(q.x * uDpr / uRes.x, 1.0 - q.y * uDpr / uRes.y)).rgb; }
// signed distance to a rounded rect: negative inside
float sdBox(vec2 r, vec2 hs){ vec2 q = abs(r) - hs + ${RADIUS}.0; return length(max(q, 0.0)) + min(max(q.x, q.y), 0.0) - ${RADIUS}.0; }
void main(){
  vec2 p = vec2(gl_FragCoord.x, uRes.y - gl_FragCoord.y) / uDpr;
  vec3 col = bg(p);
  if (uHas < 0.5) { gl_FragColor = vec4(col, 1.0); return; }
  vec2 rel = p - uRect.xy, hs = uRect.zw;
  float d = sdBox(rel, hs), aa = clamp(0.5 - d, 0.0, 1.0);          // aa: 1 inside the glass, a 1px soft edge
  // soft shadow straight down, outside the glass only (the CSS shadow is off under has-gl)
  col *= 1.0 - 0.34 * (1.0 - smoothstep(-6.0, 26.0, sdBox(rel - vec2(0.0, 14.0), hs))) * (1.0 - aa);
  if (aa > 0.0) {
    float depth = max(-d, 0.0);
    // outward surface normal: the SDF gradient (rounded corners), or the nearer flat edge's axis in the straight runs
    vec2 q = abs(rel) - hs + ${RADIUS}.0, n = sign(rel) * max(q, 0.0);
    if (dot(n, n) < 1e-6) n = sign(rel) * (q.x > q.y ? vec2(1.0, 0.0) : vec2(0.0, 1.0));
    n = normalize(n);
    // height profile: 0 at the rim, 1 in the flat centre, steep near the rim; k = 1-h is the rim weight
    float h = 1.0 - pow(1.0 - clamp(depth / ${RIM}.0, 0.0, 1.0), 3.0), k = 1.0 - h;
    // refraction: the rim pulls in the background from outside (up to STRENGTH px), the centre magnifies slightly (0.97).
    // Dispersion: R, G, B take 1.00 / 1.06 / 1.12 of that offset, so the fringe exists only where the offset is large.
    vec2 base = uRect.xy + rel * mix(1.0, 0.97, h), off = n * k * ${STRENGTH}.0;
    vec3 g = vec3(bg(base + off).r, bg(base + off * 1.06).g, bg(base + off * 1.12).b);
    // Fresnel: white that grows toward grazing angles, i.e. the rim
    g += 0.18 * pow(k, 3.0);
    // inner tint rgba(255,245,245,.10)
    g = mix(g, vec3(1.0, 0.961, 0.961), 0.10);
    // specular: toward the fixed key light (above). A rim highlight on the edges that face it (the top), plus a faint soft glint inside
    vec2 ld = normalize(uLight - uRect.xy);
    float facing = max(dot(n, ld), 0.0);
    g += 0.35 * pow(facing, 3.0) * pow(k, 1.2);
    vec2 gp = (rel - ld * hs * 0.55) / vec2(hs.x * 0.35, hs.y * 1.1);
    g += 0.07 * exp(-dot(gp, gp));
    // the rim's own rainbow: the lit edge splits into hues that rotate around the glass (dispersion of the rim light)
    // Prismatic band: the outer ~3px gets a cosine-palette hue ramp (R, G, B phase-shifted by thirds) whose hue runs with the
    // edge normal's angle plus the light's angle (fixed now: the hues sit still). Strongest on the edges facing
    // the light and on the opposite edge (light passing through), weakest at right angles to it.
    float hue = (atan(n.y, n.x) + atan(ld.y, ld.x)) * 0.3183;                 // two full cycles round the rim
    vec3 rainbow = 0.5 + 0.5 * cos(6.2832 * (hue + vec3(0.0, 0.333, 0.667)));
    float band = 1.0 - smoothstep(0.3, 3.2, depth), through = abs(dot(n, ld));
    g += rainbow * 0.45 * band * (0.3 + 0.7 * through * through);
    // text guard: the glass may not get brighter than a cap, so #FFF5F5 text keeps its contrast on any rasteriser. Interior: a
    // general cap (faded in over depth 2-6px). Under each button's text (uText: centre and half size in CSS px, padded) a lower
    // cap applies right up to the rim. Scaling keeps the hue; the rim, fringe and bevel stay everywhere else.
    float tm = 0.0;
    for (int i = 0; i < 6; i++) {
      if (float(i) < uNT) { vec2 q2 = abs(p - uText[i].xy) - uText[i].zw; tm = max(tm, 1.0 - smoothstep(-4.0, 10.0, max(q2.x, q2.y))); }
    }
    float lin = dot(pow(g, vec3(2.2)), vec3(0.2126, 0.7152, 0.0722));        // relative luminance (gamma 2.2 approximation)
    float cap = mix(0.055, 0.045, tm), gate = max(smoothstep(2.0, 6.0, depth), tm);
    g *= mix(1.0, pow(min(1.0, cap / max(lin, 1e-4)), 1.0 / 2.2), gate);
    // 1px inner edge: bright on the top (the light is overhead), darker on the bottom
    float e = 1.0 - smoothstep(0.0, 1.3, depth), l = dot(n, vec2(0.0, -1.0));
    g += e * l * (l > 0.0 ? 0.35 : 0.25);
    col = mix(col, clamp(g, 0.0, 1.0), aa);
  }
  gl_FragColor = vec4(col, 1.0);
}`;

  const mq = (q) => (window.matchMedia ? matchMedia(q) : { matches: false, addEventListener() {} });
  const mqRT = mq("(prefers-reduced-transparency: reduce)"), mqHC = mq("(prefers-contrast: more)");

  let hero = null, canvas = null, gl = null, P = null, tex = null, fbo = null, dock = null;
  let dpr = 1, W = 0, H = 0, vis = true, ro = null, io = null, mo = null, dead = false;
  let rest = { x: 0, y: 0 }, cone = 90, reach = 0, peak = 0.2, desk = 0, poolRx = 0, rect = null, texts = new Float32Array(24), nt = 0;

  // ---------- GL plumbing
  function compile(type, src) {
    const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
    return s;
  }
  function program(fs, names) {
    const p = gl.createProgram();
    gl.attachShader(p, compile(gl.VERTEX_SHADER, VS)); gl.attachShader(p, compile(gl.FRAGMENT_SHADER, fs));
    gl.bindAttribLocation(p, 0, "a"); gl.linkProgram(p);
    if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p));
    const u = {}; names.forEach((n) => { u[n] = gl.getUniformLocation(p, n); });
    return { p, u };
  }
  function build() {
    const c = document.createElement("canvas");
    c.className = "hero-gl"; c.setAttribute("aria-hidden", "true");
    // software rendering (SwiftShader) counts as a major performance caveat: skip it on real pages, allow it in tests
    const g = c.getContext("webgl", { alpha: false, antialias: false, depth: false, stencil: false, failIfMajorPerformanceCaveat: !window.__glassSoft });
    if (!g) return false;
    gl = g; canvas = c;
    P = { back: program(FS_BACK, ["uRes", "uDpr", "uLight", "uAxis", "uCone", "uLen", "uPeak", "uPool"]),
          glass: program(FS_GLASS, ["uTex", "uRes", "uDpr", "uRect", "uLight", "uHas", "uText", "uNT"]) };
    const buf = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, buf);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);   // one big triangle covers the screen
    gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
    tex = gl.createTexture(); fbo = gl.createFramebuffer();
    canvas.addEventListener("webglcontextlost", (e) => { e.preventDefault(); destroy(); });
    return true;
  }
  function allocate(w, h) {
    gl.bindTexture(gl.TEXTURE_2D, tex);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, w, h, 0, gl.RGBA, gl.UNSIGNED_BYTE, null);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    gl.bindFramebuffer(gl.FRAMEBUFFER, fbo);
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, tex, 0);
    return gl.checkFramebufferStatus(gl.FRAMEBUFFER) === gl.FRAMEBUFFER_COMPLETE;
  }

  // ---------- the hero's numbers: light position and cone from CSS variables (defaults when missing), the dock's rect
  function px(v, whole, dflt) {
    const s = String(v || "").trim(), n = parseFloat(s);
    if (!isFinite(n)) return dflt;
    return s.endsWith("%") ? (n / 100) * whole : n;
  }
  function textBox(b) {
    const n = b.firstChild; if (!n) return null;
    const rg = document.createRange(); rg.selectNodeContents(n);
    const r = rg.getBoundingClientRect(); return r.width > 0 ? r : null;
  }
  function measure() {
    const cs = getComputedStyle(hero), hr = hero.getBoundingClientRect();
    W = hero.clientWidth; H = hero.clientHeight;
    // the fixed key light: --light-x/--light-y (the figure's centre, 8% of the hero's height above its top edge), --cone-angle (90: straight down)
    // and --light-len (how far down the beam reaches: the desk line)
    rest = { x: px(cs.getPropertyValue("--light-x"), W, 0.5 * W), y: px(cs.getPropertyValue("--light-y"), H, -0.08 * H) };
    cone = px(cs.getPropertyValue("--cone-angle"), 360, 90);
    reach = px(cs.getPropertyValue("--light-len"), H, 0.7 * H);
    peak = px(cs.getPropertyValue("--light-peak"), 1, 0.2); desk = px(cs.getPropertyValue("--light-desk"), H, 0.4 * H); poolRx = px(cs.getPropertyValue("--pool-rx"), W, 0);
    dock = hero.querySelector(".hero-dock");
    const r = dock && dock.getBoundingClientRect();
    nt = 0;                                                         // each button's text box, padded 4px, for the shader's text guard
    if (dock) for (const b of dock.querySelectorAll("button")) {
      const t = textBox(b); if (!t || nt >= 6) continue;
      texts.set([t.left - hr.left + t.width / 2, t.top - hr.top + t.height / 2, t.width / 2 + 4, t.height / 2 + 4], nt * 4); nt++;
    }
    rect = r && r.width > 0 ? { x: r.left - hr.left + r.width / 2, y: r.top - hr.top + r.height / 2, hw: r.width / 2, hh: r.height / 2 } : null;
  }

  // ---------- drawing (two passes)
  function draw() {
    if (!gl || W <= 0 || H <= 0) return;
    const L = rest, a = (cone * Math.PI) / 180;
    const rw = canvas.width, rh = canvas.height;
    gl.bindFramebuffer(gl.FRAMEBUFFER, fbo); gl.viewport(0, 0, rw, rh);
    gl.useProgram(P.back.p);
    gl.uniform2f(P.back.u.uRes, rw, rh); gl.uniform1f(P.back.u.uDpr, dpr); gl.uniform2f(P.back.u.uLight, L.x, L.y);
    gl.uniform2f(P.back.u.uAxis, Math.cos(a), Math.sin(a)); gl.uniform1f(P.back.u.uCone, OPEN); gl.uniform1f(P.back.u.uLen, Math.max(1, reach));
    gl.uniform1f(P.back.u.uPeak, peak); gl.uniform3f(P.back.u.uPool, desk - 4, peak > 0.25 ? Math.max(1, poolRx) : 0, Math.max(1, poolRx * 0.115));
    gl.drawArrays(gl.TRIANGLES, 0, 3);
    gl.bindFramebuffer(gl.FRAMEBUFFER, null); gl.viewport(0, 0, rw, rh);
    gl.useProgram(P.glass.p);
    gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, tex); gl.uniform1i(P.glass.u.uTex, 0);
    gl.uniform2f(P.glass.u.uRes, rw, rh); gl.uniform1f(P.glass.u.uDpr, dpr); gl.uniform2f(P.glass.u.uLight, L.x, L.y);
    gl.uniform1f(P.glass.u.uHas, rect ? 1 : 0);
    gl.uniform4f(P.glass.u.uRect, rect ? rect.x : 0, rect ? rect.y : 0, rect ? rect.hw : 0, rect ? rect.hh : 0);
    gl.uniform4fv(P.glass.u.uText, texts); gl.uniform1f(P.glass.u.uNT, nt);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
  }

  // ---------- lifecycle
  function wanted() { return !mqRT.matches && !mqHC.matches; }
  function usable() { return hero && !hero.classList.contains("hidden") && hero.clientWidth > 0 && hero.clientHeight > 0; }
  function ensureCanvas() {
    if (canvas && hero.firstChild !== canvas) hero.insertBefore(canvas, hero.firstChild);
  }
  function init() {
    hero = document.getElementById("hero");
    if (!hero || gl || dead || !wanted()) return false;
    try { if (!build() || !allocate(2, 2)) throw new Error("webgl"); } catch (e) { fail(); return false; }
    hero.insertBefore(canvas, hero.firstChild);
    if (typeof ResizeObserver !== "undefined") { ro = new ResizeObserver(() => update()); ro.observe(hero); }
    if (typeof IntersectionObserver !== "undefined") {
      io = new IntersectionObserver((es) => { vis = es[es.length - 1].isIntersecting; if (vis) update(); }, { threshold: 0 });
      io.observe(hero);
    }
    // the hero re-renders with replaceChildren(), which drops the canvas: put it back before the next paint
    if (typeof MutationObserver !== "undefined") {
      mo = new MutationObserver(() => { if (canvas && hero.firstChild !== canvas) { ensureCanvas(); update(); } });
      mo.observe(hero, { childList: true });
    }
    return true;
  }
  function fail() { destroy(); }
  function destroy() {
    if (ro) ro.disconnect(); if (io) io.disconnect(); if (mo) mo.disconnect(); ro = io = mo = null;
    if (hero) hero.classList.remove("has-gl");
    if (canvas && canvas.parentNode) canvas.parentNode.removeChild(canvas);
    canvas = gl = P = tex = fbo = null;
  }
  // update: re-measure, resize the canvas, draw. The hero calls this after each fit and after each render.
  function update() {
    if (!gl && !init()) return;
    hero = document.getElementById("hero");
    if (!hero || !canvas) return;
    if (!usable()) { vis = false; return; }
    ensureCanvas();
    measure();
    dpr = Math.min(2, window.devicePixelRatio || 1);
    const w = Math.max(1, Math.round(W * dpr)), h = Math.max(1, Math.round(H * dpr));
    if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; if (!allocate(w, h)) { fail(); return; } }
    vis = true;
    draw();
    hero.classList.add("has-gl");                                     // after the first frame, so the hero is never blank
  }

  // ---------- test hook: contrast of #FFF5F5 under each (unpressed) dock button. The light is fixed, so there is one pose to read.
  function lum(r, g, b) { const f = (c) => { c /= 255; return c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4); }; return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b); }
  function _probe() {
    if (!gl || !rect) return null;
    update(); if (!rect) return null;
    const hr = hero.getBoundingClientRect(), px1 = new Uint8Array(4), text = lum(255, 245, 245);
    let worst = Infinity, where = null; const per = {};
    draw();
    for (const b of dock.querySelectorAll("button")) {
      if (b.getAttribute("aria-pressed") === "true") continue;       // the pressed button has its own opaque #FFF5F5 fill and #7F1D1D text
      const r = textBox(b); if (!r) continue;                                  // the text's own box, not the button's
      for (let i = 0; i <= 8; i++) for (let j = 0; j <= 2; j++) {
        const x = r.left - hr.left + (r.width * i) / 8, y = r.top - hr.top + r.height * (0.1 + 0.4 * j);
        gl.readPixels(Math.round(x * dpr), Math.round(canvas.height - y * dpr), 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, px1);
        // the button's own hover fill (rgba(255,245,245,.12)) can sit between the glass and the text: count it
        const rr = px1[0] * 0.88 + 255 * 0.12, gg = px1[1] * 0.88 + 245 * 0.12, bb = px1[2] * 0.88 + 245 * 0.12;
        const L = lum(rr, gg, bb), ratio = (text + 0.05) / (L + 0.05);
        if (ratio < (per[b.textContent] || Infinity)) per[b.textContent] = +ratio.toFixed(2);
        if (ratio < worst) { worst = ratio; where = { button: b.textContent, px: [px1[0], px1[1], px1[2]] }; }
      }
    }
    return { worst: +worst.toFixed(2), where, perButton: per };
  }

  App.onRender(() => update());
  const rebuild = () => { if (wanted()) update(); else destroy(); };
  mqRT.addEventListener && mqRT.addEventListener("change", rebuild);
  mqHC.addEventListener && mqHC.addEventListener("change", rebuild);
  return { update, destroy, _probe };
})();
