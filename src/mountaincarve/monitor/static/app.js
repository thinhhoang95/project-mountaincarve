/* mountaincarve monitor: polls the recorder's files through the local API and renders
   grid fields (occupancy / prices), trajectories, topology, plan preview, convergence,
   schedule and sanity checks. No build step, no dependencies. */
"use strict";

const POLL_MS = 1500;
const RUNS_MS = 8000;
const STALE_S = 300;
const SLOTS = ["--s1", "--s2", "--s3", "--s4", "--s5", "--s6", "--s7", "--s8"];
const STAGE_NAMES = { explore_A: "Stage A explore (λ=0)", explore_B: "Stage B continuation", mm: "Stage 2 fixed-objective MM" };
const STAGE_VARS = { explore_A: "--stage-a", explore_B: "--stage-b", mm: "--stage-mm" };

const $ = (id) => document.getElementById(id);
const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
const isDark = () => matchMedia("(prefers-color-scheme: dark)").matches || document.documentElement.dataset.theme === "dark";
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const fmt = (v, d = 1) => (v == null || !isFinite(v) ? "–" : Math.abs(v) >= 1e5 ? v.toExponential(2) : (+v).toFixed(d));
const fmtT = (s) => { if (s == null) return "–"; s = Math.round(s); const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), x = s % 60;
  return h ? `${h}h${String(m).padStart(2, "0")}m` : m ? `${m}m${String(x).padStart(2, "0")}s` : `${x}s`; };

const S = {
  runs: [], runId: null, manifest: null, offset: 0, events: [], records: [],
  snapList: [], snaps: new Map(), viewIdx: -1, follow: true,
  live: { waves: {}, latest: null, iteration: null, stage: null, params: null, nSolves: 0, nSim: 0 },
  lastEventT: null, serverSkew: 0, selectedWave: null, charts: new Map(), chartSel: "",
  map: { zoom: 1, panX: 0, panY: 0, hover: null }, playing: null, polling: false,
};

/* ---------------------------------------------------------------- data access */
async function api(route, params = {}) {
  const q = new URLSearchParams(params).toString();
  const r = await fetch(`/api/${route}${q ? "?" + q : ""}`, { cache: "no-store" });
  if (!r.ok) throw new Error(`${route}: ${r.status}`);
  return r.json();
}
function decode(f) {
  if (!f) return null;
  const bin = atob(f.b64); const u8 = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) u8[i] = bin.charCodeAt(i);
  return { shape: f.shape, data: new Float32Array(u8.buffer) };
}
async function getSnap(name) {
  if (S.snaps.has(name)) return S.snaps.get(name);
  const s = await api("snapshot", { run: S.runId, name });
  s._fields = {};
  for (const k of Object.keys(s.fields || {})) s._fields[k] = decode(s.fields[k]);
  S.snaps.set(name, s);
  if (S.snaps.size > 60) S.snaps.delete(S.snaps.keys().next().value);
  return s;
}

async function refreshRuns() {
  try {
    const r = await api("runs");
    S.runs = r.runs; S.serverSkew = r.now - Date.now() / 1000;
    const sel = $("run-select"); const cur = S.runId;
    sel.innerHTML = S.runs.map((x) => `<option value="${esc(x.id)}">${esc(x.id)} · ${esc(x.status)}</option>`).join("")
      || `<option value="">no monitored runs under ${esc(r.root)}</option>`;
    if (cur && S.runs.some((x) => x.id === cur)) sel.value = cur;
    else if (S.runs.length) { const q = new URLSearchParams(location.search).get("run");
      selectRun(q && S.runs.some((x) => x.id === q) ? q : S.runs[0].id); }
  } catch (e) { console.warn(e); }
}

async function selectRun(id) {
  if (!id || id === S.runId) return;
  Object.assign(S, { runId: id, manifest: null, offset: 0, events: [], records: [], snapList: [], viewIdx: -1,
    selectedWave: null, charts: new Map(), chartSel: "", lastEventT: null });
  S.snaps.clear();
  S.live = { waves: {}, latest: null, iteration: null, stage: null, params: null, nSolves: 0, nSim: 0 };
  $("run-select").value = id;
  history.replaceState(null, "", `?run=${encodeURIComponent(id)}`);
  S.map = { zoom: 1, panX: 0, panY: 0, hover: null };
  await poll(true);
}

async function poll(force = false) {
  if (!S.runId || (S.polling && !force)) return;
  S.polling = true;
  try {
    const ev = await api("events", { run: S.runId, offset: S.offset });
    S.serverSkew = ev.now - Date.now() / 1000;
    const fresh = ev.events || [];
    S.offset = ev.offset;
    let needManifest = force || !S.manifest;
    for (const e of fresh) needManifest = ingest(e) || needManifest;
    if (needManifest) {
      S.manifest = await api("manifest", { run: S.runId });
      S.snapList = S.manifest.snapshots || [];
      for (const c of S.manifest.charts || []) if (!S.charts.has(c.file)) S.charts.set(c.file, null);
    }
    if (fresh.length || force) await renderAll();
    else renderHeader();
  } catch (e) { console.warn(e); }
  finally { S.polling = false; }
}

function ingest(e) {
  S.events.push(e); if (S.events.length > 3000) S.events.splice(0, 1000);
  S.lastEventT = e.t;
  switch (e.kind) {
    case "iteration_start":
      S.live.iteration = e.iteration; S.live.stage = e.stage; S.live.params = e.params; S.live.waves = {}; S.live.batch = e.wave_ids;
      return false;
    case "wave_solved":
      S.live.nSolves = e.n_solves; S.live.nSim = e.n_sim_calls_total;
      S.live.latest = { ...e.wave, _accepted: e.accepted, _iteration: e.iteration, _stage: e.stage };
      if (e.accepted) S.live.waves[e.wave.wave_id] = { ...e.wave, _liveIter: e.iteration };
      S.live.doneIds = (S.live.doneIds || new Set()); S.live.doneIds.add(e.wave.wave_id);
      return false;
    case "iteration_end":
      S.records = S.records.filter((r) => r.iteration !== e.record.iteration).concat([e.record]);
      S.records.sort((a, b) => a.iteration - b.iteration);
      S.live.waves = {}; S.live.doneIds = new Set();
      return true;
    case "run_start": case "run_end": case "chart": case "table": case "status": case "error":
      return true;
    default: return false;
  }
}

/* ---------------------------------------------------------------- view state */
function viewSnapName() {
  if (!S.snapList.length) return null;
  const i = S.follow || S.viewIdx < 0 ? S.snapList.length - 1 : Math.min(S.viewIdx, S.snapList.length - 1);
  return S.snapList[i];
}
function isLatestView() { return S.follow || S.viewIdx < 0 || S.viewIdx >= S.snapList.length - 1; }

/** Waves shown: snapshot incumbents, overlaid with accepted live solves when following. */
function currentWaves(snap) {
  const out = { ...(snap?.waves || {}) };
  if (isLatestView()) for (const [k, v] of Object.entries(S.live.waves)) out[k] = v;
  return out;
}

function bandLabels() {
  const z = S.manifest?.env?.grid?.z_edges || [];
  return z.slice(0, -1).map((a, k) => `${k}: ${(a / 1000).toFixed(0)}–${(z[k + 1] / 1000).toFixed(0)} kft`);
}

function entryFixes() {
  const fixes = new Set();
  for (const w of S.manifest?.waves || []) for (const f of w.flights) fixes.add(f.entry_fix);
  return [...fixes].sort();
}
function seriesColor(i) { return i < SLOTS.length ? css(SLOTS[i]) : css("--other"); }
function fixColor(fix) { return seriesColor(entryFixes().indexOf(fix)); }
function waveColor(wid) { const ids = (S.manifest?.waves || []).map((w) => w.wave_id); return seriesColor(ids.indexOf(wid)); }

/* ---------------------------------------------------------------- color ramps */
const RAMPS = {
  blue: { light: ["#e6f0fd", "#cde2fb", "#9ec5f4", "#6da7ec", "#3987e5", "#256abf", "#184f95", "#0d366b"],
          dark: ["#0f2747", "#104281", "#184f95", "#256abf", "#3987e5", "#6da7ec", "#9ec5f4", "#cde2fb"] },
  orange: { light: ["#fdeee6", "#fbd5c2", "#f6ad8a", "#f08757", "#eb6834", "#c4501f", "#9a3c14", "#6e2a0c"],
            dark: ["#3a1a0c", "#5e2810", "#8a3814", "#b9481a", "#d95926", "#ea8152", "#f3aa86", "#f9d2bd"] },
};
const hex2rgb = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
const lutCache = {};
function lut(name) {
  const key = name + (isDark() ? "d" : "l");
  if (lutCache[key]) return lutCache[key];
  const stops = RAMPS[name][isDark() ? "dark" : "light"].map(hex2rgb);
  const out = new Uint8ClampedArray(256 * 3);
  for (let i = 0; i < 256; i++) {
    const t = (i / 255) * (stops.length - 1); const a = Math.floor(t), b = Math.min(stops.length - 1, a + 1), f = t - a;
    for (let c = 0; c < 3; c++) out[i * 3 + c] = stops[a][c] * (1 - f) + stops[b][c] * f;
  }
  return (lutCache[key] = out);
}
function rampCss(name) { const s = RAMPS[name][isDark() ? "dark" : "light"]; return `linear-gradient(90deg, ${s.join(",")})`; }

/* ---------------------------------------------------------------- field extraction */
function fieldSlice(snap, which, band) {
  const g = S.manifest?.env?.grid; if (!g || !snap) return null;
  const src = which === "discount" ? (snap._fields.w_next || snap._fields.w_used) : snap._fields[which];
  if (!src) return null;
  const { nx, ny, nz } = g; const n2 = nx * ny; const out = new Float32Array(n2);
  if (band === "all") {
    for (let k = 0; k < nz; k++) for (let p = 0; p < n2; p++) out[p] += src.data[k * n2 + p];
    if (which !== "rho") for (let p = 0; p < n2; p++) out[p] /= nz;
  } else out.set(src.data.subarray(band * n2, band * n2 + n2));
  if (which === "discount") { let mx = -Infinity; for (const v of out) mx = Math.max(mx, v); for (let p = 0; p < n2; p++) out[p] = mx - out[p]; }
  return out;
}

/* ---------------------------------------------------------------- map geometry */
function viewMatrix() {
  const env = S.manifest?.env; const h = ((env?.runway_heading_deg || 0) * Math.PI) / 180;
  if ($("view").value === "faf") return [1, 0, 0, 1];
  const ux = Math.sin(h), uy = Math.cos(h); // +x in (E,N); +y = (-uy, ux)
  return [ux, -uy, uy, ux]; // u = m0 x + m1 y ; v = m2 x + m3 y
}
function mapTransform(cv) {
  const g = S.manifest.env.grid; const M = viewMatrix();
  const xs = [g.x0, g.x0 + g.nx * g.cell_nm], ys = [g.y0, g.y0 + g.ny * g.cell_nm];
  let umin = Infinity, umax = -Infinity, vmin = Infinity, vmax = -Infinity;
  for (const x of xs) for (const y of ys) { const u = M[0] * x + M[1] * y, v = M[2] * x + M[3] * y;
    umin = Math.min(umin, u); umax = Math.max(umax, u); vmin = Math.min(vmin, v); vmax = Math.max(vmax, v); }
  const W = cv.clientWidth, H = cv.clientHeight, pad = 24;
  const base = Math.min((W - 2 * pad) / (umax - umin), (H - 2 * pad) / (vmax - vmin));
  const sc = base * S.map.zoom; const uc = (umin + umax) / 2, vc = (vmin + vmax) / 2;
  const ex = W / 2 - sc * uc + S.map.panX, ey = H / 2 + sc * vc + S.map.panY;
  const T = {
    M, sc,
    pt: (x, y) => [sc * (M[0] * x + M[1] * y) + ex, -sc * (M[2] * x + M[3] * y) + ey],
    inv: (sx, sy) => { const u = (sx - ex) / sc, v = -(sy - ey) / sc; const det = M[0] * M[3] - M[1] * M[2];
      return [(M[3] * u - M[1] * v) / det, (-M[2] * u + M[0] * v) / det]; },
  };
  return T;
}

function drawMap(snap) {
  const cv = $("map"); const dpr = devicePixelRatio || 1;
  const W = cv.clientWidth, H = cv.clientHeight;
  if (cv.width !== Math.round(W * dpr) || cv.height !== Math.round(H * dpr)) { cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr); }
  const ctx = cv.getContext("2d"); ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, W, H);
  if (!S.manifest?.env) { ctx.fillStyle = css("--text-muted"); ctx.fillText("waiting for run_start…", 20, 30); return; }
  const env = S.manifest.env, g = env.grid; const T = mapTransform(cv);
  const which = $("field").value, bandV = $("band").value, band = bandV === "all" ? "all" : +bandV;
  const legend = [];

  // --- heatmap
  const vals = which === "none" ? null : fieldSlice(snap, which, band);
  if (vals) {
    const log = $("logscale").checked; let mx = 0, mn = Infinity;
    for (const v of vals) { if (v > mx) mx = v; if (v > 0 && v < mn) mn = v; }
    const ramp = which === "rho" ? "blue" : "orange"; const L = lut(ramp);
    const off = document.createElement("canvas"); off.width = g.nx; off.height = g.ny;
    const octx = off.getContext("2d"); const img = octx.createImageData(g.nx, g.ny);
    const lo = log ? Math.log10(Math.max(mn, mx * 1e-4)) : 0, hi = log ? Math.log10(mx || 1) : mx || 1;
    for (let j = 0; j < g.ny; j++) for (let i = 0; i < g.nx; i++) {
      const v = vals[j * g.nx + i]; const p = (j * g.nx + i) * 4;
      if (!(v > 0) && which !== "w_used" && which !== "w_next") { img.data[p + 3] = 0; continue; }
      let t = log ? (Math.log10(Math.max(v, 1e-12)) - lo) / (hi - lo || 1) : v / (hi || 1);
      t = Math.max(0, Math.min(1, t)); const li = Math.round(t * 255) * 3;
      img.data[p] = L[li]; img.data[p + 1] = L[li + 1]; img.data[p + 2] = L[li + 2]; img.data[p + 3] = 235;
    }
    octx.putImageData(img, 0, 0);
    const M = T.M, sc = T.sc, c = g.cell_nm; const [ox, oy] = T.pt(g.x0, g.y0);
    ctx.save(); ctx.imageSmoothingEnabled = false;
    ctx.setTransform(dpr * sc * M[0] * c, dpr * -sc * M[2] * c, dpr * sc * M[1] * c, dpr * -sc * M[3] * c, dpr * ox, dpr * oy);
    ctx.drawImage(off, 0, 0); ctx.restore();
    const unit = which === "rho" ? "NM/cell" : "toll per NM";
    legend.push(`<div>${esc($("field").selectedOptions[0].text)}${band === "all" ? (which === "rho" ? " · summed over bands" : " · band mean") : " · band " + esc(bandLabels()[band])}</div>
      <div class="bar" style="background:${rampCss(ramp)}"></div><div class="ends"><span>${log ? fmt(mn, 3) : "0"}</span><span>${fmt(mx, 3)} ${unit}${log ? " (log)" : ""}</span></div>`);
  } else if (which !== "none") legend.push(`<div class="muted">no ${esc(which)} field in this snapshot</div>`);

  // --- grid extent + cell lines
  ctx.lineWidth = 1; ctx.strokeStyle = css("--border");
  const poly = (pts, close = true) => { ctx.beginPath(); pts.forEach(([x, y], k) => { const [a, b] = T.pt(x, y); k ? ctx.lineTo(a, b) : ctx.moveTo(a, b); }); if (close) ctx.closePath(); };
  const X1 = g.x0 + g.nx * g.cell_nm, Y1 = g.y0 + g.ny * g.cell_nm;
  poly([[g.x0, g.y0], [X1, g.y0], [X1, Y1], [g.x0, Y1]]); ctx.stroke();
  if ($("ov-grid").checked) { ctx.strokeStyle = css("--grid"); ctx.beginPath();
    for (let i = 1; i < g.nx; i++) { const x = g.x0 + i * g.cell_nm; const a = T.pt(x, g.y0), b = T.pt(x, Y1); ctx.moveTo(...a); ctx.lineTo(...b); }
    for (let j = 1; j < g.ny; j++) { const y = g.y0 + j * g.cell_nm; const a = T.pt(g.x0, y), b = T.pt(X1, y); ctx.moveTo(...a); ctx.lineTo(...b); }
    ctx.stroke(); }

  // --- range rings around the FAF
  ctx.strokeStyle = css("--text-muted"); ctx.globalAlpha = 0.35; ctx.setLineDash([2, 4]);
  ctx.fillStyle = css("--text-muted"); ctx.font = "10px system-ui";
  for (let r = 10; r <= 60; r += 10) { const [cx, cy] = T.pt(0, 0); ctx.beginPath(); ctx.arc(cx, cy, r * T.sc, 0, 2 * Math.PI); ctx.stroke();
    ctx.globalAlpha = 0.7; ctx.fillText(`${r}`, cx + 3, cy - r * T.sc - 2); ctx.globalAlpha = 0.35; }
  ctx.setLineDash([]); ctx.globalAlpha = 1;

  // --- keep-outs
  if ($("ov-keepout").checked) for (const kz of env.keep_outs || []) {
    const inBand = band === "all" || (g.z_edges[band] < kz.z_max_ft && g.z_edges[band + 1] > kz.z_min_ft);
    poly(kz.polygon_nm); ctx.fillStyle = css("--critical"); ctx.globalAlpha = inBand ? 0.1 : 0.04; ctx.fill();
    ctx.globalAlpha = inBand ? 0.9 : 0.35; ctx.strokeStyle = css("--critical"); ctx.setLineDash([5, 3]); ctx.lineWidth = 1.5; ctx.stroke();
    ctx.setLineDash([]); const c = kz.polygon_nm.reduce((a, p) => [a[0] + p[0] / kz.polygon_nm.length, a[1] + p[1] / kz.polygon_nm.length], [0, 0]);
    const [lx, ly] = T.pt(...c); ctx.fillStyle = css("--text-secondary"); ctx.globalAlpha = inBand ? 1 : 0.5; ctx.textAlign = "center";
    ctx.fillText(`${kz.name} (${kz.z_min_ft / 1000}–${kz.z_max_ft / 1000} kft)`, lx, ly); ctx.textAlign = "left"; ctx.globalAlpha = 1;
  }

  // --- final approach axis, FAF and threshold
  const fd = env.faf_dist_nm || 5; const gate = env.faf_gate || {};
  ctx.strokeStyle = css("--text-secondary"); ctx.lineWidth = 1; ctx.setLineDash([6, 4]);
  ctx.beginPath(); ctx.moveTo(...T.pt(-25, 0)); ctx.lineTo(...T.pt(fd, 0)); ctx.stroke(); ctx.setLineDash([]);
  ctx.lineWidth = 3; ctx.strokeStyle = css("--text-primary");
  ctx.beginPath(); ctx.moveTo(...T.pt(-(gate.min_stabilized_nm || 4), 0)); ctx.lineTo(...T.pt(0, 0)); ctx.stroke();
  const [fx, fy] = T.pt(0, 0); ctx.fillStyle = css("--text-primary");
  ctx.beginPath(); ctx.moveTo(fx, fy - 6); ctx.lineTo(fx + 6, fy); ctx.lineTo(fx, fy + 6); ctx.lineTo(fx - 6, fy); ctx.closePath(); ctx.fill();
  ctx.font = "600 11px system-ui"; ctx.fillText("FAF", fx + 8, fy - 6);
  const [tx, ty] = T.pt(fd, 0); ctx.fillRect(tx - 3, ty - 3, 6, 6); ctx.fillText("THR", tx + 8, ty + 4);
  ctx.font = "10px system-ui";

  // --- topology graph
  const topo = snap?.topology;
  if ($("ov-topo").checked && topo) {
    const cc = (k, j, i) => [g.x0 + (i + 0.5) * g.cell_nm, g.y0 + (j + 0.5) * g.cell_nm];
    const es = topo.edges.filter((e) => band === "all" || e[0] === band || e[3] === band);
    const mxc = Math.max(1, ...es.map((e) => e[6]));
    ctx.strokeStyle = css("--text-primary"); ctx.lineCap = "round";
    for (const e of es) {
      const a = T.pt(...cc(e[0], e[1], e[2])), b = T.pt(...cc(e[3], e[4], e[5]));
      ctx.globalAlpha = 0.25 + 0.55 * Math.sqrt(e[6] / mxc); ctx.lineWidth = 0.8 + 4 * Math.sqrt(e[6] / mxc);
      if (e[1] === e[4] && e[2] === e[5]) { ctx.beginPath(); ctx.arc(a[0], a[1], 4, 0, 2 * Math.PI); ctx.lineWidth = 1.2; ctx.stroke(); }
      else { ctx.beginPath(); ctx.moveTo(...a); ctx.lineTo(...b); ctx.stroke(); }
    }
    ctx.globalAlpha = 1; ctx.lineCap = "butt";
    legend.push(`<div class="muted">topology: ${es.length} cell transitions shown (${topo.n_edges_total} total, ${topo.n_trajectories} feasible tracks); width ∝ √count, ring = vertical transition</div>`);
  }

  // --- trajectories
  const waves = currentWaves(snap); const colorBy = $("colorby").value; const sel = S.selectedWave;
  const clip = $("ov-clip").checked && band !== "all"; const zLo = band === "all" ? -1e9 : g.z_edges[band], zHi = band === "all" ? 1e9 : g.z_edges[band + 1];
  const altL = lut("blue"); const zMax = g.z_edges[g.z_edges.length - 1];
  const tracks = [];
  if ($("ov-traj").checked) for (const w of Object.values(waves)) for (const f of w.flights || []) if (f.traj) tracks.push({ w, f });
  const drawTrack = ({ w, f }, dim, width, dash) => {
    const tr = f.traj; const col = colorBy === "fix" ? fixColor(f.entry_fix) : colorBy === "wave" ? waveColor(w.wave_id) : null;
    ctx.lineWidth = width; ctx.setLineDash(dash || []); ctx.lineJoin = "round";
    for (let p = 1; p < tr.x.length; p++) {
      const zin = tr.z[p] >= zLo && tr.z[p] < zHi;
      if (clip && !zin) continue;
      if (col) ctx.strokeStyle = col; else { const li = Math.round(Math.min(1, tr.z[p] / zMax) * 255) * 3; ctx.strokeStyle = `rgb(${altL[li]},${altL[li + 1]},${altL[li + 2]})`; }
      ctx.globalAlpha = (dim ? 0.15 : w.feasible ? 0.9 : 0.55) * (band !== "all" && !zin ? 0.3 : 1);
      ctx.beginPath(); ctx.moveTo(...T.pt(tr.x[p - 1], tr.y[p - 1])); ctx.lineTo(...T.pt(tr.x[p], tr.y[p])); ctx.stroke();
    }
    ctx.setLineDash([]); ctx.globalAlpha = 1;
    const [sx, sy] = T.pt(tr.x[0], tr.y[0]); ctx.fillStyle = col || css("--text-secondary"); ctx.globalAlpha = dim ? 0.2 : 1;
    ctx.beginPath(); ctx.arc(sx, sy, 3, 0, 2 * Math.PI); ctx.fill(); ctx.globalAlpha = 1;
  };
  for (const t of tracks) if (t.w.wave_id !== sel) drawTrack(t, !!sel, 1.5, t.w.feasible ? null : [3, 3]);
  for (const t of tracks) if (t.w.wave_id === sel) drawTrack(t, false, 2.5, t.w.feasible ? null : [3, 3]);
  S.map.tracks = tracks; S.map.T = T;
  if (tracks.length && !S.map.autoFitted) { S.map.autoFitted = true; return fitTraffic(); }
  const latest = S.live.latest;
  if ($("ov-live").checked && latest && isLatestView() && latest.flights) for (const f of latest.flights) if (f.traj) drawTrack({ w: { ...latest, feasible: true }, f }, false, 1.2, [6, 3]);
  if (tracks.length && colorBy !== "alt") {
    const items = colorBy === "fix" ? entryFixes().map((fx, i) => [fx, seriesColor(i)]) : (S.manifest.waves || []).slice(0, 9).map((w, i) => [w.wave_id, seriesColor(i)]);
    legend.push(`<div class="swatches">${items.map(([n, c]) => `<span class="sw"><i style="background:${c}"></i>${esc(n)}</span>`).join("")}${$("ov-live").checked && latest ? `<span class="sw"><i style="background:repeating-linear-gradient(90deg,var(--text-secondary) 0 4px,transparent 4px 6px)"></i>latest solve (dashed)</span>` : ""}</div>`);
  } else if (tracks.length) legend.push(`<div>track altitude</div><div class="bar" style="background:${rampCss("blue")}"></div><div class="ends"><span>0 ft</span><span>${zMax} ft</span></div>`);

  // --- Phase 2 chart
  const chart = S.chartSel ? S.charts.get(S.chartSel) : null;
  if ($("ov-chart").checked && chart) {
    const graph = chart.chart.graph; let nDelay = 0;
    // delay elements (stretch legs, holds): thin dashed, under the base routes
    ctx.strokeStyle = css("--s7"); ctx.lineWidth = 1.2; ctx.globalAlpha = 0.6; ctx.setLineDash([5, 4]);
    for (const b of chart.chart.branches) for (const v of b.stretch || []) { nDelay++; poly(branchPolyline(v.nodes), false); ctx.stroke(); }
    ctx.setLineDash([]);
    ctx.strokeStyle = css("--s7"); ctx.fillStyle = css("--s7"); ctx.lineWidth = 3; ctx.globalAlpha = 0.85;
    for (const b of chart.chart.branches) {
      const pts = branchPolyline(b.nodes); poly(pts, false); ctx.stroke();
      for (const n of b.nodes) { const [a, c] = T.pt(n.x_nm, n.y_nm); ctx.beginPath(); ctx.arc(a, c, n.kind === "IF" ? 5 : 3.5, 0, 2 * Math.PI); ctx.fill(); }
      if (graph) continue; // a route graph labels its fixes once, below
      const [a, c] = T.pt(b.nodes[0].x_nm, b.nodes[0].y_nm); ctx.globalAlpha = 1; ctx.fillStyle = css("--text-primary"); ctx.font = "600 11px system-ui";
      ctx.fillText(`${b.branch_id} (n=${b.support_count})`, a + 7, c - 6); ctx.fillStyle = css("--s7"); ctx.globalAlpha = 0.85; ctx.font = "10px system-ui";
    }
    if (graph) {
      ctx.globalAlpha = 1; ctx.fillStyle = css("--text-primary");
      for (const n of graph.nodes) {
        if (!["entry", "merge", "diverge"].includes(n.role)) continue;
        const [a, c] = T.pt(n.x_nm, n.y_nm); ctx.font = n.role === "entry" ? "600 11px system-ui" : "10px system-ui";
        ctx.fillText(n.ident, a + 7, c - 6);
      }
    }
    ctx.globalAlpha = 1;
    const what = graph ? `${chart.chart.branch_count} itineraries on ${graph.edges.length} edges` : `${chart.chart.branch_count} branches`;
    legend.push(`<div class="swatches"><span class="sw"><i style="background:${css("--s7")};height:4px"></i>chart ${esc(chart.label)} · ${what}</span>${nDelay ? `<span class="sw"><i style="background:repeating-linear-gradient(90deg,${css("--s7")} 0 4px,transparent 4px 7px)"></i>delay elements (dashed)</span>` : ""}</div>`);
  }
  $("map-legend").innerHTML = legend.join("") || '<span class="muted">no data yet</span>';
  $("map-legend").hidden = !legend.length;
}

function branchPolyline(nodes) {
  const pts = [];
  nodes.forEach((n, k) => {
    if (n.kind === "RF" && k > 0 && n.center_x_nm != null) {
      const p = nodes[k - 1]; const cx = n.center_x_nm, cy = n.center_y_nm;
      let a0 = Math.atan2(p.y_nm - cy, p.x_nm - cx), a1 = Math.atan2(n.y_nm - cy, n.x_nm - cx);
      const r = n.radius_nm || Math.hypot(n.x_nm - cx, n.y_nm - cy);
      if (n.turn_left) { while (a1 < a0) a1 += 2 * Math.PI; } else { while (a1 > a0) a1 -= 2 * Math.PI; }
      for (let s = 1; s <= 24; s++) { const a = a0 + ((a1 - a0) * s) / 24; pts.push([cx + r * Math.cos(a), cy + r * Math.sin(a)]); }
    } else pts.push([n.x_nm, n.y_nm]);
  });
  return pts;
}

/** Zoom/pan so the drawn tracks (plus FAF and threshold) fill the map. */
function fitTraffic() {
  const cv = $("map"); if (!S.manifest?.env || !(S.map.tracks || []).length) return;
  S.map.zoom = 1; S.map.panX = 0; S.map.panY = 0; const T = mapTransform(cv);
  let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
  const add = (x, y) => { const [a, b] = T.pt(x, y); x0 = Math.min(x0, a); x1 = Math.max(x1, a); y0 = Math.min(y0, b); y1 = Math.max(y1, b); };
  add(0, 0); add(S.manifest.env.faf_dist_nm || 5, 0);
  for (const t of S.map.tracks) for (let p = 0; p < t.f.traj.x.length; p++) add(t.f.traj.x[p], t.f.traj.y[p]);
  const W = cv.clientWidth, H = cv.clientHeight; const f = Math.min((W - 60) / (x1 - x0 || 1), (H - 60) / (y1 - y0 || 1));
  S.map.zoom = f; S.map.panX = (W / 2 - (x0 + x1) / 2) * f; S.map.panY = (H / 2 - (y0 + y1) / 2) * f;
  drawMap(S.curSnap);
}

function mapHover(ev) {
  const cv = $("map"); const tip = $("map-tip"); const snap = S.curSnap;
  if (!S.manifest?.env || !S.map.T) { tip.hidden = true; return; }
  const rect = cv.getBoundingClientRect(); const sx = ev.clientX - rect.left, sy = ev.clientY - rect.top;
  const g = S.manifest.env.grid; const [x, y] = S.map.T.inv(sx, sy);
  const i = Math.floor((x - g.x0) / g.cell_nm), j = Math.floor((y - g.y0) / g.cell_nm);
  const rows = [];
  let title = `x ${x.toFixed(1)} NM, y ${y.toFixed(1)} NM`;
  // nearest trajectory point within 8 px
  let best = null;
  for (const t of S.map.tracks || []) { const tr = t.f.traj; for (let p = 0; p < tr.x.length; p++) {
    const [a, b] = S.map.T.pt(tr.x[p], tr.y[p]); const d = Math.hypot(a - sx, b - sy);
    if (d < 8 && (!best || d < best.d)) best = { d, t, p }; } }
  if (best) { const { t, p } = best; const tr = t.f.traj;
    title = `${t.f.flight_id} · wave ${t.w.wave_id}`;
    rows.push(["entry fix", t.f.entry_fix], ["alt", `${fmt(tr.z[p], 0)} ft`], ["CAS", `${fmt(tr.cas[p], 0)} kt`], ["t", `${fmt(tr.t[p], 0)} s`],
      ["chain", t.f.chain?.text || "–"], ["delay", `${fmt(t.f.delay_s, 0)} s`]); }
  if (i >= 0 && i < g.nx && j >= 0 && j < g.ny && snap) {
    const bandV = $("band").value; const band = bandV === "all" ? "all" : +bandV;
    rows.push(["cell (i, j)", `${i}, ${j}${band === "all" ? "" : " · k " + band}`]);
    for (const [k, lbl] of [["rho", "ρ"], ["w_used", "wₖ"], ["w_next", "wₖ₊₁"]]) {
      const v = fieldSlice(snap, k, band); if (v) rows.push([lbl, fmt(v[j * g.nx + i], 4)]); }
  }
  tip.innerHTML = `<div class="t">${esc(title)}</div>` + rows.map(([a, b]) => `<div class="r"><span>${esc(a)}</span><b>${esc(b)}</b></div>`).join("");
  tip.hidden = false;
  const W = cv.clientWidth; tip.style.left = `${Math.min(sx + 14, W - 330)}px`; tip.style.top = `${sy + 14}px`;
}

function setupMapInteraction() {
  const cv = $("map"); let drag = null;
  cv.addEventListener("wheel", (e) => { if (!e.ctrlKey && !e.metaKey) return; e.preventDefault(); const f = e.deltaY < 0 ? 1.15 : 1 / 1.15;
    const r = cv.getBoundingClientRect(); const mx = e.clientX - r.left - cv.clientWidth / 2, my = e.clientY - r.top - cv.clientHeight / 2;
    S.map.panX = mx - (mx - S.map.panX) * f; S.map.panY = my - (my - S.map.panY) * f; S.map.zoom *= f; drawMap(S.curSnap); }, { passive: false });
  cv.addEventListener("pointerdown", (e) => { drag = { x: e.clientX, y: e.clientY, px: S.map.panX, py: S.map.panY }; cv.classList.add("dragging"); cv.setPointerCapture(e.pointerId); });
  cv.addEventListener("pointermove", (e) => { if (drag) { S.map.panX = drag.px + e.clientX - drag.x; S.map.panY = drag.py + e.clientY - drag.y; drawMap(S.curSnap); } else mapHover(e); });
  cv.addEventListener("pointerup", () => { drag = null; cv.classList.remove("dragging"); });
  cv.addEventListener("pointerleave", () => { $("map-tip").hidden = true; });
  $("reset-view").onclick = () => { S.map.zoom = 1; S.map.panX = 0; S.map.panY = 0; drawMap(S.curSnap); };
  $("fit-traffic").onclick = () => fitTraffic();
  new ResizeObserver(() => drawMap(S.curSnap)).observe($("map-wrap"));
}

/* ---------------------------------------------------------------- small SVG charts */
const NS = "http://www.w3.org/2000/svg";
function el(tag, attrs = {}, parent) { const e = document.createElementNS(NS, tag); for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v); if (parent) parent.appendChild(e); return e; }
function niceTicks(lo, hi, n = 4) {
  if (!(hi > lo)) { hi = lo + 1; }
  const step0 = (hi - lo) / n; const mag = 10 ** Math.floor(Math.log10(step0)); const st = [1, 2, 5, 10].map((m) => m * mag).find((s) => s >= step0) || step0;
  const out = []; for (let v = Math.ceil(lo / st) * st; v <= hi + 1e-9 * st; v += st) out.push(+v.toPrecision(12)); return out;
}
/**
 * opts: {title, xs, series:[{name, ys, color, dash, kind:'line'|'bar'|'stack'|'dots'}], log, stages, marker, height, xLabel, yFmt}
 */
function smallChart(container, opts) {
  const wrap = document.createElement("div"); wrap.className = "small"; container.appendChild(wrap);
  const lg = opts.series.length > 1 ? `<span class="lg">${opts.series.map((s) => `<span class="sw"><i style="background:${s.color}"></i>${esc(s.name)}</span>`).join("")}</span>` : "";
  wrap.innerHTML = `<div class="ttl"><span>${esc(opts.title)}</span>${lg}</div>`;
  const W = Math.max(220, wrap.clientWidth || 260), H = opts.height || 120, m = { l: 42, r: 8, t: 6, b: 18 };
  const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, height: H }, wrap);
  const xs = opts.xs; if (!xs.length) { el("text", { x: m.l, y: H / 2 }, svg).textContent = "no data yet"; return; }
  const xmin = Math.min(...xs) - 0.5, xmax = Math.max(...xs) + 0.5;
  const X = (x) => m.l + ((x - xmin) / (xmax - xmin || 1)) * (W - m.l - m.r);
  let vals = []; const stacked = opts.series.some((s) => s.kind === "stack");
  if (stacked) xs.forEach((_, k) => vals.push(opts.series.reduce((a, s) => a + (s.ys[k] || 0), 0)));
  else for (const s of opts.series) vals.push(...s.ys.filter((v) => v != null && isFinite(v)));
  if (opts.log) vals = vals.filter((v) => v > 0);
  let lo = opts.zero || opts.series.some((s) => s.kind === "bar" || s.kind === "stack") ? 0 : Math.min(...vals), hi = Math.max(...vals);
  if (!vals.length) { lo = 0; hi = 1; }
  if (opts.log) { lo = Math.log10(Math.min(...vals)); hi = Math.log10(Math.max(...vals)); if (hi - lo < 1) { lo -= 0.5; hi += 0.5; } }
  else if (hi === lo) { hi = lo + 1; lo = opts.zero ? 0 : lo - 1; }
  else if (!opts.zero && lo !== 0) { const p = (hi - lo) * 0.08; lo -= p; hi += p; }
  const Y = (v) => { const t = opts.log ? (Math.log10(Math.max(v, 1e-300)) - lo) / (hi - lo) : (v - lo) / (hi - lo); return H - m.b - t * (H - m.t - m.b); };
  // stage shading
  for (const st of opts.stages || []) el("rect", { x: X(st.x0 - 0.5), y: m.t, width: Math.max(0, X(st.x1 + 0.5) - X(st.x0 - 0.5)), height: H - m.t - m.b, fill: css(STAGE_VARS[st.stage] || "--stage-a") }, svg);
  // grid + y ticks
  const ticks = opts.log ? niceTicks(lo, hi, 3).filter((t) => Number.isInteger(t)).map((t) => 10 ** t) : niceTicks(lo, hi, 3);
  for (const t of ticks) { const y = Y(t); if (y < m.t - 1 || y > H - m.b + 1) continue; el("line", { x1: m.l, x2: W - m.r, y1: y, y2: y, class: "gridl" }, svg);
    el("text", { x: m.l - 4, y: y + 3, "text-anchor": "end" }, svg).textContent = opts.log ? `1e${Math.round(Math.log10(t))}` : (opts.yFmt || ((v) => fmt(v, Math.abs(hi - lo) < 5 ? 2 : 0)))(t); }
  el("line", { x1: m.l, x2: W - m.r, y1: H - m.b, y2: H - m.b, class: "axis" }, svg);
  const xt = xs.length > 12 ? xs.filter((_, k) => k % Math.ceil(xs.length / 8) === 0) : xs;
  for (const x of xt) el("text", { x: X(x), y: H - 5, "text-anchor": "middle" }, svg).textContent = x;
  // marks
  const bw = Math.max(2, Math.min(18, ((W - m.l - m.r) / xs.length) * 0.6));
  if (stacked) xs.forEach((x, k) => { let base = 0; opts.series.forEach((s) => { const v = s.ys[k] || 0; if (v <= 0) return;
      const y0 = Y(base), y1 = Y(base + v); el("rect", { x: X(x) - bw / 2, y: y1 + 1, width: bw, height: Math.max(0, y0 - y1 - 2), rx: 2, fill: s.color }, svg); base += v; }); });
  for (const s of opts.series) {
    if (s.kind === "bar") { xs.forEach((x, k) => { const v = s.ys[k]; if (v == null) return; el("rect", { x: X(x) - bw / 2, y: Y(v), width: bw, height: Math.max(0, Y(lo) - Y(v)), rx: 2, fill: s.color }, svg); }); continue; }
    if (s.kind === "stack") continue;
    const pts = xs.map((x, k) => [X(x), s.ys[k]]).filter(([, v]) => v != null && isFinite(v) && (!opts.log || v > 0));
    if (s.kind !== "dots" && pts.length > 1) el("polyline", { points: pts.map(([a, v]) => `${a},${Y(v)}`).join(" "), fill: "none", stroke: s.color, "stroke-width": 2, "stroke-dasharray": s.dash || "", "stroke-linejoin": "round" }, svg);
    if (s.kind === "dots" || pts.length <= 12) for (const [a, v] of pts) el("circle", { cx: a, cy: Y(v), r: s.kind === "dots" ? 3.5 : 2.5, fill: s.color, stroke: css("--surface-1"), "stroke-width": 1.5 }, svg);
  }
  if (opts.marker != null) el("line", { x1: X(opts.marker), x2: X(opts.marker), y1: m.t, y2: H - m.b, stroke: css("--text-secondary"), "stroke-dasharray": "2 2" }, svg);
  // hover layer
  const cross = el("line", { y1: m.t, y2: H - m.b, stroke: css("--text-muted"), visibility: "hidden" }, svg);
  const hit = el("rect", { x: m.l, y: 0, width: W - m.l - m.r, height: H, fill: "transparent" }, svg);
  const tip = document.createElement("div"); tip.className = "tooltip"; tip.hidden = true; wrap.appendChild(tip);
  hit.addEventListener("mousemove", (e) => {
    const r = svg.getBoundingClientRect(); const px = ((e.clientX - r.left) / r.width) * W;
    let k = 0; xs.forEach((x, q) => { if (Math.abs(X(x) - px) < Math.abs(X(xs[k]) - px)) k = q; });
    cross.setAttribute("x1", X(xs[k])); cross.setAttribute("x2", X(xs[k])); cross.setAttribute("visibility", "visible");
    const stg = (opts.stages || []).find((s) => xs[k] >= s.x0 && xs[k] <= s.x1);
    tip.innerHTML = `<div class="t">${esc(opts.xLabel || "iter")} ${xs[k]}${stg ? " · " + esc(stg.stage) : ""}</div>` +
      opts.series.map((s) => `<div class="r"><span><span class="dot" style="background:${s.color}"></span>${esc(s.name)}</span><b>${(opts.tipFmt || ((v) => fmt(v, 3)))(s.ys[k])}</b></div>`).join("");
    tip.hidden = false; const left = ((X(xs[k]) / W) * r.width) + 10; tip.style.left = `${Math.min(left, r.width - 200)}px`; tip.style.top = "20px";
  });
  hit.addEventListener("mouseleave", () => { tip.hidden = true; cross.setAttribute("visibility", "hidden"); });
}

function stagesOf(rows) {
  const out = []; for (const r of rows) { const l = out[out.length - 1]; if (l && l.stage === r.stage) l.x1 = r.iteration; else out.push({ stage: r.stage, x0: r.iteration, x1: r.iteration }); } return out;
}

/* ---------------------------------------------------------------- panels */
function renderHeader() {
  const m = S.manifest; const pill = $("status-pill");
  const now = Date.now() / 1000 + S.serverSkew; const age = S.lastEventT ? now - S.lastEventT : null;
  let st = m?.status || "no run", cls = "";
  if (["running", "starting", "phase1_done"].includes(st)) { cls = age != null && age > STALE_S ? "stale" : "running"; if (cls === "stale") st += " (stale?)"; }
  else if (st === "finished") cls = "done"; else if (st === "failed" || st === "interrupted") cls = "failed";
  pill.className = `pill ${cls}`; pill.textContent = st;
  const planned = m?.schedule?.length || 0; const it = S.live.iteration;
  const last = S.events.length ? S.events[S.events.length - 1] : null;
  const batch = S.live.batch?.length || 0; const done = S.live.doneIds?.size || 0;
  const chips = [
    ["stage", S.live.stage ? (STAGE_NAMES[S.live.stage] || S.live.stage) : "–"],
    ["iteration", it != null ? `${it + 1} / ${planned || "?"}` : "–"],
    ["waves this iter", batch ? `${done} / ${batch}` : "–"],
    ["solves", S.live.nSolves], ["sim calls", S.live.nSim.toLocaleString()],
    ["elapsed", fmtT(last?.elapsed_s)], ["last event", age != null ? `${fmtT(age)} ago` : "–"],
  ];
  $("header-stats").innerHTML = chips.map(([k, v]) => `<span class="chip">${esc(k)} <b>${esc(v)}</b></span>`).join("");
}

function renderConvergence() {
  const host = $("conv"); host.innerHTML = ""; const R = S.records; const xs = R.map((r) => r.iteration);
  const stages = stagesOf(R); const marker = S.curSnap?.iteration;
  $("stage-legend").innerHTML = Object.entries(STAGE_NAMES).map(([k, v]) => `<span><span class="box" style="background:${css(STAGE_VARS[k])}"></span>${esc(v)}</span>`).join("");
  const c1 = css("--s1"), c2 = css("--s2"), c3 = css("--s3");
  const hasExcess = R.some((r) => r.penalty_excess);
  if (hasExcess) smallChart(host, { title: "Objective  (J̄ops + penalty excess)", xs, stages, marker, series: [{ name: "J̄ + excess", ys: R.map((r) => (r.mean_j_ops != null && r.penalty_excess != null ? r.mean_j_ops + r.penalty_excess : null)), color: c1 }] });
  smallChart(host, { title: hasExcess ? "Raw total objective  (incl. empty-grid constant)" : "Total objective  (J̄ops + penalty)", xs, stages, marker, series: [{ name: "objective", ys: R.map((r) => r.total_objective), color: hasExcess ? css("--text-muted") : c1 }] });
  smallChart(host, { title: hasExcess ? "Components (same units)" : "Components", xs, stages, marker, series: [
    { name: "mean J_ops", ys: R.map((r) => r.mean_j_ops), color: c1 },
    { name: hasExcess ? "penalty excess" : "penalty", ys: R.map((r) => (hasExcess ? r.penalty_excess : r.penalty)), color: c2 }] });
  smallChart(host, { title: "Waves per iteration", xs, stages, marker, zero: true, tipFmt: (v) => fmt(v, 0), series: [
    { name: "feasible", ys: R.map((r) => r.n_feasible), color: c3, kind: "stack" },
    { name: "infeasible", ys: R.map((r) => r.n_infeasible), color: css("--s8"), kind: "stack" }] });
  smallChart(host, { title: "Rel. Δρ  (‖ρₖ₊₁−ρₖ‖₁/‖ρₖ‖₁, log)", xs, stages, marker, log: true, series: [{ name: "rel Δρ", ys: R.map((r) => r.rel_rho_change), color: c1 }] });
  smallChart(host, { title: "Accepted updates", xs, stages, marker, zero: true, tipFmt: (v) => fmt(v, 0), series: [{ name: "accepted", ys: R.map((r) => r.n_accepted_updates), color: c1, kind: "bar" }] });
  smallChart(host, { title: "Motif archive size", xs, stages, marker, zero: true, tipFmt: (v) => fmt(v, 0), series: [{ name: "motifs", ys: R.map((r) => r.motif_count), color: c1 }] });
  const mono = S.manifest?.phase1_result?.mm_objective_monotone;
  $("conv-note").textContent = R.length ? `${R.length} iterations recorded${mono != null ? ` · MM monotone: ${mono}` : ""}` : "";
}

function renderSchedule() {
  const host = $("sched"); host.innerHTML = ""; const P = S.manifest?.schedule || []; const R = S.records;
  const its = [...new Set([...P.map((p) => p.iteration), ...R.map((r) => r.iteration)])].sort((a, b) => a - b);
  const byP = new Map(P.map((p) => [p.iteration, p])), byR = new Map(R.map((r) => [r.iteration, r]));
  const stages = stagesOf(its.map((i) => ({ iteration: i, stage: (byR.get(i) || byP.get(i) || {}).stage })));
  const marker = S.live.iteration ?? S.curSnap?.iteration;
  const mk = (title, key, rkey = key) => smallChart(host, { title, xs: its, stages, marker, height: 90, series: [
    { name: "planned", ys: its.map((i) => byP.get(i)?.[key] ?? null), color: css("--text-muted"), dash: "4 3" },
    { name: "run", ys: its.map((i) => byR.get(i)?.[rkey] ?? null), color: css("--s1"), kind: "dots" }] });
  mk("λ  (penalty weight)", "lam"); mk("α  (concavity)", "alpha"); mk("ε  (offset)", "eps"); mk("σ  (smoothing, NM)", "sigma_nm");
  smallChart(host, { title: "Batch size (waves)", xs: its, stages, marker, height: 90, zero: true, tipFmt: (v) => fmt(v, 0), series: [
    { name: "planned", ys: its.map((i) => byP.get(i)?.batch_size ?? null), color: css("--text-muted"), dash: "4 3" },
    { name: "run", ys: its.map((i) => byR.get(i)?.n_waves_eval ?? null), color: css("--s1"), kind: "dots" }] });
  const p = S.live.params || (R.length ? R[R.length - 1] : null);
  $("current-params").innerHTML = p ? [["λ", p.lam], ["α", p.alpha], ["ε", p.eps], ["σ NM", p.sigma_nm], ["η (EMA)", p.eta], ["batch", p.batch_size]]
    .filter(([, v]) => v != null).map(([k, v]) => `<span class="chip">${k} <b>${fmt(v, 3)}</b></span>`).join("") : "";
}

function prevSnapWaves() {
  const name = viewSnapName(); const i = S.snapList.indexOf(name); if (i <= 0) return null;
  return S.snaps.get(S.snapList[i - 1])?.waves || null;
}

function renderPlan(snap) {
  const waves = currentWaves(snap); const prev = prevSnapWaves(); const bank = S.manifest?.waves || [];
  const rows = bank.map((b) => ({ b, w: waves[b.wave_id] }));
  const good = rows.filter((r) => r.w?.feasible), bad = rows.filter((r) => !r.w || !r.w.feasible);
  const th = `<thead><tr><th>Wave</th><th>Kind</th><th class="num">Flights</th><th>Status</th><th class="num">J_ops</th><th class="num">Toll ⟨w,Δρ⟩</th>
    <th class="num">Surrogate</th><th class="num">Δ J vs prev</th><th class="num">Mean delay s</th><th class="num">Fuel kg</th><th class="num">Tokens</th><th class="num">Sims</th><th class="num">Widen</th><th>Sequence</th></tr></thead>`;
  const tr = ({ b, w }) => {
    const fl = w?.flights || []; const dl = fl.map((f) => f.delay_s).filter((v) => v != null);
    const pj = prev?.[b.wave_id]?.j_ops; const d = w?.j_ops != null && pj != null ? w.j_ops - pj : null;
    const live = w?._liveIter != null ? `<span class="new-badge">iter ${w._liveIter}</span>` : "";
    return `<tr data-w="${esc(b.wave_id)}" class="${S.selectedWave === b.wave_id ? "sel" : ""}">
      <td><span class="dot" style="background:${waveColor(b.wave_id)}"></span><code>${esc(b.wave_id)}</code>${live}</td><td>${esc(b.kind)}</td><td class="num">${b.n_flights}</td>
      <td>${w ? (w.feasible ? '<span class="st ok">feasible</span>' : '<span class="st bad">infeasible</span>') : '<span class="st warn">not solved</span>'}</td>
      <td class="num">${fmt(w?.j_ops)}</td><td class="num">${fmt(w?.toll)}</td><td class="num">${fmt(w?.surrogate)}</td>
      <td class="num ${d > 1e-6 ? "delta-up" : d < -1e-6 ? "delta-down" : ""}">${d == null ? "–" : (d > 0 ? "+" : "") + fmt(d)}</td>
      <td class="num">${dl.length ? fmt(dl.reduce((a, v) => a + v, 0) / dl.length, 0) : "–"}</td>
      <td class="num">${fl.length ? fmt(fl.reduce((a, f) => a + (f.fuel_kg || 0), 0), 0) : "–"}</td>
      <td class="num">${fl.length ? fl.reduce((a, f) => a + (f.n_tokens || 0), 0) : "–"}</td>
      <td class="num">${w?.n_sim_calls ?? "–"}</td><td class="num">${w?.widening?.length ?? "–"}</td>
      <td class="mono">${esc((w?.sequence_order || []).join(" → "))}</td></tr>`;
  };
  $("wave-table").innerHTML = th + `<tbody>${good.map(tr).join("") || `<tr><td colspan="14" class="empty">no feasible waves yet</td></tr>`}</tbody>`;
  $("bad-table").innerHTML = `<thead><tr><th>Wave</th><th>Kind</th><th>Status</th><th class="num">Missing</th><th class="num">Sim fail</th><th class="num">Gate fail</th><th class="num">Keep-out</th><th class="num">Sep conflicts</th><th class="num">Off-chart</th><th>Reasons</th></tr></thead><tbody>` +
    (bad.map(({ b, w }) => `<tr data-w="${esc(b.wave_id)}" class="${S.selectedWave === b.wave_id ? "sel" : ""}"><td><code>${esc(b.wave_id)}</code></td><td>${esc(b.kind)}</td>
      <td>${w ? '<span class="st bad">infeasible</span>' : '<span class="st warn">not solved yet</span>'}</td>
      ${["missing", "sim_failures", "gate_failures", "keepout", "sep_conflicts", "off_chart"].map((k) => `<td class="num">${w?.counts?.[k] ?? "–"}</td>`).join("")}
      <td class="wrap">${esc((w?.reasons || []).slice(0, 4).join("; "))}${w?.n_reasons > 4 ? ` <span class="muted">(+${w.n_reasons - 4} more)</span>` : ""}</td></tr>`).join("") ||
      `<tr><td colspan="10" class="empty">none</td></tr>`) + "</tbody>";
  $("plan-note").textContent = `${good.length} feasible · ${bad.length} incomplete/unsolved · ${bank.length} in bank`;
  for (const t of [$("wave-table"), $("bad-table")]) t.querySelectorAll("tbody tr[data-w]").forEach((r) => r.onclick = () => { S.selectedWave = S.selectedWave === r.dataset.w ? null : r.dataset.w; renderView(); });
}

function distToGo(tr) {
  const n = tr.x.length; const d = new Array(n).fill(0);
  for (let p = n - 2; p >= 0; p--) d[p] = d[p + 1] + Math.hypot(tr.x[p + 1] - tr.x[p], tr.y[p + 1] - tr.y[p]);
  return d;
}

function renderDetail(snap) {
  const wid = S.selectedWave; const w = wid ? currentWaves(snap)[wid] : null;
  const ft = $("flight-table"), tl = $("faf-timeline"), ap = $("alt-profile"), cp = $("cas-profile");
  if (!w) { ft.innerHTML = ""; tl.innerHTML = ap.innerHTML = cp.innerHTML = `<div class="empty">select a wave</div>`; $("detail-title").textContent = "Wave detail"; $("detail-note").textContent = "click a wave in the plan table"; return; }
  $("detail-title").textContent = `Wave ${wid}`;
  $("detail-note").textContent = `${w.kind} · ${w.feasible ? "feasible" : "infeasible"} · J_ops ${fmt(w.j_ops)} · toll ${fmt(w.toll)} · ${w.n_sim_calls} sim calls`;
  const order = w.sequence_order || []; const fl = [...w.flights].sort((a, b) => (order.indexOf(a.flight_id) + 1 || 999) - (order.indexOf(b.flight_id) + 1 || 999));
  ft.innerHTML = `<thead><tr><th class="num">#</th><th>Flight</th><th>Entry fix</th><th>Wake</th><th>Type</th><th>Edit chain</th><th class="num">Entry t s</th><th class="num">Nominal FAF s</th><th class="num">Planned FAF s</th><th class="num">Delay s</th><th class="num">Fuel kg</th><th class="num">Tokens</th><th>Sim</th></tr></thead><tbody>` +
    fl.map((f) => `<tr><td class="num">${order.indexOf(f.flight_id) + 1 || "–"}</td><td><code>${esc(f.flight_id)}</code></td>
      <td><span class="dot" style="background:${fixColor(f.entry_fix)}"></span>${esc(f.entry_fix)}</td><td>${esc(f.wake)}</td><td>${esc(f.aircraft_type)}</td>
      <td class="mono">${esc(f.chain?.text)}</td><td class="num">${fmt(f.entry_time_s, 0)}</td><td class="num">${fmt(f.t_nom_s, 0)}</td><td class="num">${fmt(f.faf_time_s, 0)}</td>
      <td class="num">${fmt(f.delay_s, 0)}</td><td class="num">${fmt(f.fuel_kg, 0)}</td><td class="num">${f.n_tokens ?? "–"}</td>
      <td>${f.sim_ok == null ? "–" : f.sim_ok ? '<span class="st ok">ok</span>' : `<span class="st bad">${esc(f.status || "fail")}</span>`}${f.off_chart ? ' <span class="st warn">off-chart</span>' : ""}</td></tr>`).join("") + "</tbody>";
  renderTimeline(tl, fl, order);
  renderProfiles(ap, cp, fl);
}

function renderTimeline(host, fl, order) {
  host.innerHTML = ""; const seq = fl.filter((f) => f.faf_time_s != null).sort((a, b) => a.faf_time_s - b.faf_time_s);
  if (!seq.length) { host.innerHTML = `<div class="empty">no trajectories</div>`; return; }
  const sepT = S.manifest.env.wake_time_sep_s || {};
  const ts = seq.flatMap((f) => [f.faf_time_s, f.t_nom_s].filter((v) => v != null));
  const t0 = Math.min(...ts), t1 = Math.max(...ts); const W = Math.max(300, host.clientWidth || 400), rowH = 18, H = 26 + seq.length * rowH;
  const m = { l: 96, r: 96 }; const X = (t) => m.l + ((t - t0) / (t1 - t0 || 1)) * (W - m.l - m.r);
  const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, height: H, width: "100%" }, host);
  for (const t of niceTicks(t0, t1, 5)) { el("line", { x1: X(t), x2: X(t), y1: 4, y2: H - 16, class: "gridl" }, svg); el("text", { x: X(t), y: H - 4, "text-anchor": "middle" }, svg).textContent = `${t}s`; }
  seq.forEach((f, r) => {
    const y = 12 + r * rowH; const col = fixColor(f.entry_fix);
    const lb = el("text", { x: m.l - 6, y: y + 3, "text-anchor": "end" }, svg); lb.textContent = `${r + 1}. ${String(f.flight_id).split("-")[0].slice(0, 10)}`; el("title", {}, lb).textContent = f.flight_id;
    if (f.t_nom_s != null) { el("line", { x1: X(f.t_nom_s), x2: X(f.faf_time_s), y1: y, y2: y, stroke: col, "stroke-width": 2, opacity: 0.5 }, svg);
      el("circle", { cx: X(f.t_nom_s), cy: y, r: 4, fill: css("--surface-1"), stroke: col, "stroke-width": 1.5 }, svg); }
    el("circle", { cx: X(f.faf_time_s), cy: y, r: 4.5, fill: col, stroke: css("--surface-1"), "stroke-width": 1.5 }, svg);
    if (r > 0) { const p = seq[r - 1]; const gap = f.faf_time_s - p.faf_time_s; const req = sepT[`${p.wake}${f.wake}`];
      const okc = req == null || gap >= req - 1e-6; const tx = el("text", { x: X(f.faf_time_s) + 8, y: y + 3 }, svg);
      tx.textContent = `+${fmt(gap, 0)}s${req != null ? ` (min ${req})` : ""}`; if (!okc) tx.setAttribute("style", `fill:${css("--critical")};font-weight:600`); }
  });
}

function renderProfiles(ap, cp, fl) {
  const gate = S.manifest.env.gate || S.manifest.env.faf_gate || {}; const zE = S.manifest.env.grid.z_edges;
  const mk = (host, key, unit, band) => {
    host.innerHTML = ""; const tracks = fl.filter((f) => f.traj);
    if (!tracks.length) { host.innerHTML = `<div class="empty">no trajectories</div>`; return; }
    const W = Math.max(300, host.clientWidth || 400), H = 200, m = { l: 46, r: 10, t: 8, b: 20 };
    const all = tracks.map((f) => ({ f, d: distToGo(f.traj), v: f.traj[key] }));
    const dmax = Math.max(...all.map((a) => a.d[0])); const vs = all.flatMap((a) => a.v);
    let lo = Math.min(...vs, band ? band[0] : Infinity), hi = Math.max(...vs, band ? band[1] : -Infinity); const pad = (hi - lo) * 0.06; lo -= pad; hi += pad;
    const X = (d) => W - m.r - (d / (dmax || 1)) * (W - m.l - m.r), Y = (v) => H - m.b - ((v - lo) / (hi - lo || 1)) * (H - m.t - m.b);
    const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, height: H, width: "100%" }, host);
    if (key === "z") for (const z of zE) if (z > lo && z < hi) { el("line", { x1: m.l, x2: W - m.r, y1: Y(z), y2: Y(z), class: "gridl", "stroke-dasharray": "3 3" }, svg); }
    for (const t of niceTicks(lo, hi, 4)) { el("text", { x: m.l - 4, y: Y(t) + 3, "text-anchor": "end" }, svg).textContent = key === "z" ? `${(t / 1000).toFixed(0)}k` : t; }
    for (const t of niceTicks(0, dmax, 5)) el("text", { x: X(t), y: H - 5, "text-anchor": "middle" }, svg).textContent = `${t}`;
    el("text", { x: W - m.r, y: m.t + 8, "text-anchor": "end" }, svg).textContent = `NM to go · ${unit}`;
    if (band) el("rect", { x: X(0) - 6, y: Y(band[1]), width: 6, height: Math.max(1, Y(band[0]) - Y(band[1])), fill: css("--good"), opacity: 0.5 }, svg);
    for (const a of all) el("polyline", { points: a.d.map((d, p) => `${X(d)},${Y(a.v[p])}`).join(" "), fill: "none", stroke: fixColor(a.f.entry_fix), "stroke-width": 2, "stroke-linejoin": "round", opacity: 0.9 }, svg);
  };
  mk(ap, "z", "ft (dashed = grid bands, green = FAF gate)", gate.alt_min_ft != null ? [gate.alt_min_ft, gate.alt_max_ft] : null);
  mk(cp, "cas", "kt (green = FAF gate)", gate.cas_min_kt != null ? [gate.cas_min_kt, gate.cas_max_kt] : null);
}

function pointInPoly(x, y, poly) { let hit = false; for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) { const [x1, y1] = poly[i], [x2, y2] = poly[j];
  if ((y1 > y) !== (y2 > y) && x < x1 + ((y - y1) * (x2 - x1)) / (y2 - y1)) hit = !hit; } return hit; }

function renderChecks(snap) {
  const out = []; const add = (lvl, lbl, det) => out.push({ lvl, lbl, det });
  const m = S.manifest; const R = S.records; const waves = Object.values(currentWaves(snap)); const env = m?.env;
  // liveness
  const now = Date.now() / 1000 + S.serverSkew; const age = S.lastEventT ? now - S.lastEventT : null;
  if (["running", "starting"].includes(m?.status)) add(age > STALE_S ? "warning" : "good", "Run is alive", age == null ? "no events yet" : `last event ${fmtT(age)} ago${age > STALE_S ? ": no progress for a while, check the process" : ""}`);
  else if (m?.status === "failed") add("critical", "Run failed", (m.error || "").split("\n").filter(Boolean).slice(-1)[0] || "");
  // MM monotone
  const trace = (m?.phase1_result?.mm_objectives || []).length >= 2 ? m.phase1_result.mm_objectives
    : R.filter((r) => r.stage === "mm" && r.total_objective != null).map((r) => r.total_objective);
  if (trace.length >= 2) { let bad = 0; for (let k = 1; k < trace.length; k++) if (trace[k] > trace[k - 1] + 1e-6) bad++;
    add(bad ? "critical" : "good", "Stage 2 MM objective is non-increasing", bad ? `${bad} increase(s): the MM acceptance rule should prevent this` : `${trace.length} objective values, ${fmt(trace[0])} → ${fmt(trace[trace.length - 1])}`); }
  else add("pending", "Stage 2 MM objective is non-increasing", "checked once MM has ≥ 2 iterations");
  // coverage
  const bank = m?.waves || []; const feas = waves.filter((w) => w.feasible); const unsolved = bank.length - waves.length;
  add(feas.length === bank.length ? "good" : feas.length ? "warning" : "pending", "All waves have a feasible incumbent", `${feas.length}/${bank.length} feasible${unsolved ? `, ${unsolved} not solved yet` : ""}${waves.length - feas.length ? `, ${waves.length - feas.length} infeasible (see the incomplete table)` : ""}`);
  // geometry litmus on feasible incumbents
  if (env && feas.length) {
    const gate = env.faf_gate || {}; let endBad = 0, kzBad = 0, spBad = 0, off = 0, nTr = 0; const sepT = env.wake_time_sep_s || {};
    for (const w of feas) {
      const fl = w.flights.filter((f) => f.traj); nTr += fl.length;
      for (const f of fl) { const t = f.traj, n = t.x.length - 1; if (f.off_chart) off++;
        if (Math.hypot(t.x[n], t.y[n]) > (gate.faf_capture_radius_nm ?? 0.75) + 1e-6 || t.z[n] < gate.alt_min_ft - 1 || t.z[n] > gate.alt_max_ft + 1) endBad++;
        for (const kz of env.keep_outs || []) { let hit = false; for (let p = 0; p <= n && !hit; p++) hit = t.z[p] >= kz.z_min_ft && t.z[p] <= kz.z_max_ft && pointInPoly(t.x[p], t.y[p], kz.polygon_nm); if (hit) { kzBad++; break; } } }
      const seq = fl.filter((f) => f.faf_time_s != null).sort((a, b) => a.faf_time_s - b.faf_time_s);
      for (let k = 1; k < seq.length; k++) { const req = sepT[`${seq[k - 1].wake}${seq[k].wake}`]; if (req != null && seq[k].faf_time_s - seq[k - 1].faf_time_s < req - 1e-6) spBad++; }
    }
    add(endBad ? "critical" : "good", "Tracks end in the FAF gate", endBad ? `${endBad}/${nTr} feasible tracks end outside the capture radius or altitude window (downsampled tracks)` : `${nTr} tracks end within ${gate.faf_capture_radius_nm ?? 0.75} NM of the FAF, ${gate.alt_min_ft}–${gate.alt_max_ft} ft`);
    add(kzBad ? "critical" : "good", "No keep-out intrusions", kzBad ? `${kzBad} feasible tracks sample inside a keep-out: the feasibility checker and this view disagree` : "independent re-check on the recorded samples");
    add(spBad ? "critical" : "good", "FAF wake time spacing holds", spBad ? `${spBad} consecutive pairs below the wake minimum` : "all consecutive FAF pairs meet the wake time table");
    add(off ? "warning" : "good", "No off-chart interventions in Phase 1", off ? `${off} flights flagged off-chart` : "reported separately from fuel and delay");
  }
  // prices
  const g = env?.grid; const rho = snap?._fields?.rho, w = snap?._fields?.w_next || snap?._fields?.w_used;
  if (g && rho) {
    let mass = 0, neg = 0; for (const v of rho.data) { mass += v; if (v < -1e-9) neg++; }
    add(neg ? "critical" : "good", "Occupancy ρ is non-negative", `Σρ = ${fmt(mass, 1)} NM per wave inside the grid${neg ? `, ${neg} negative cells` : ""}`);
    if (w && w.data.some((v) => v > 0)) {
      let bad = 0, so = 0, no = 0, se = 0, ne = 0; for (let p = 0; p < w.data.length; p++) { const v = w.data[p]; if (!(v >= 0) || !isFinite(v)) bad++; if (rho.data[p] > 1e-6) { so += v; no++; } else { se += v; ne++; } }
      const occ = no ? so / no : null, emp = ne ? se / ne : null;
      add(bad ? "critical" : occ != null && emp != null && occ < emp ? "good" : "warning", "Trail discount is active (price lower on used cells)",
        `mean w on occupied cells ${fmt(occ, 3)} vs empty ${fmt(emp, 3)}${bad ? `; ${bad} non-finite or negative prices` : ""}${occ >= emp ? ": the concave penalty should make shared cells cheaper" : ""}`);
    } else add("pending", "Trail discount is active (price lower on used cells)", "prices are zero while λ = 0 (Stage A)");
  }
  // widening
  const wid = waves.flatMap((x) => x.widening || []); const term = wid.filter((e) => e.tier >= 3 && !e.recovered).length;
  if (wid.length) add(term ? "warning" : "good", "Search widening", `${wid.length} widening events in shown incumbents, ${term} terminal`);
  $("checks").innerHTML = out.map((c) => `<li class="${c.lvl}"><span class="ic">${{ good: "✓", warning: "!", critical: "✕", pending: "…" }[c.lvl]}</span><div><div class="lbl">${esc(c.lbl)}</div><div class="det">${esc(c.det)}</div></div></li>`).join("");
  $("checks-scope").textContent = snap ? `at iteration ${snap.iteration}${isLatestView() && Object.keys(S.live.waves).length ? " + live solves" : ""}` : "";
}

function kvGroup(title, obj, hot = new Set()) {
  if (!obj) return "";
  const rows = Object.entries(obj).filter(([, v]) => v == null || typeof v !== "object").map(([k, v]) => `<dt>${esc(k)}</dt><dd class="${hot.has(k) ? "hot" : ""}">${esc(typeof v === "number" ? +v.toPrecision(6) : v)}</dd>`).join("");
  return `<div class="kv"><h3>${esc(title)}</h3><dl>${rows}</dl></div>`;
}
function renderConfig() {
  const m = S.manifest; if (!m) { $("config").innerHTML = ""; return; }
  const env = m.env || {}; const bank = m.waves || [];
  const kinds = {}; for (const w of bank) kinds[w.kind] = (kinds[w.kind] || 0) + 1;
  const run = { name: m.name, status: m.status, created: m.created, updated: m.updated, git: m.git_commit, pid: m.pid, ...(m.meta || {}) };
  const g = env.grid || {}; const grid = g.nx ? { cells: `${g.nx} × ${g.ny} × ${g.nz}`, cell_nm: g.cell_nm, x0: g.x0, y0: g.y0, z_edges_ft: (g.z_edges || []).join(", ") } : null;
  const wavesSum = { waves: bank.length, flights: bank.reduce((a, w) => a + w.n_flights, 0), ...Object.fromEntries(Object.entries(kinds).map(([k, v]) => [`kind ${k}`, v])), entry_fixes: entryFixes().join(", ") };
  $("config").innerHTML = [kvGroup("Run", run), kvGroup("Phase 1 (outer loop)", m.phase1_config, new Set(["lam_final", "alpha_final", "eps_final", "explore_iters", "mm_iters"])),
    kvGroup("Sequencer (inner loop)", m.sequencer_config, new Set(["beam_width", "n_candidates", "top_k"])), kvGroup("J_ops cost weights", env.cost_weights),
    kvGroup("FAF gate", env.faf_gate), kvGroup("Grid", grid), kvGroup("Environment", { name: env.name, runway_heading_deg: env.runway_heading_deg, faf_dist_nm: env.faf_dist_nm, vertical_sep_ft: env.vertical_sep_ft, keep_outs: (env.keep_outs || []).length }),
    kvGroup("Wave bank", wavesSum), m.phase1_result ? kvGroup("Phase 1 result", { mm_status: m.phase1_result.mm_status, mm_monotone: m.phase1_result.mm_objective_monotone, feasible: m.phase1_result.feasible_wave_ids?.length, infeasible: m.phase1_result.infeasible_wave_ids?.length, excluded: m.phase1_result.excluded_wave_ids?.length }) : ""].join("");
}

async function renderP2() {
  const m = S.manifest; const host = $("p2"); const sel = $("chart-select"); const charts = m?.charts || [];
  sel.innerHTML = `<option value="">(none)</option>` + charts.map((c) => `<option value="${esc(c.file)}">${esc(c.label)} · ${c.branch_count} branches</option>`).join("");
  if (!S.chartSel && charts.length) S.chartSel = charts[charts.length - 1].file;
  sel.value = S.chartSel;
  if (S.chartSel && !S.charts.get(S.chartSel)) { try { S.charts.set(S.chartSel, await api("snapshot", { run: S.runId, name: S.chartSel })); } catch (e) { console.warn(e); } }
  const c = S.chartSel ? S.charts.get(S.chartSel) : null; let html = "";
  if (c) {
    html += `<h3>Branches of ${esc(c.label)} (${esc(c.chart.name)})</h3><div class="table-wrap"><table class="data"><thead><tr><th>Branch</th><th>Entry fix</th><th class="num">Support</th><th class="num">Legs</th><th class="num">Median delay s</th><th>Nodes</th></tr></thead><tbody>` +
      c.chart.branches.map((b) => `<tr><td><code>${esc(b.branch_id)}</code></td><td><span class="dot" style="background:${fixColor(b.entry_fix)}"></span>${esc(b.entry_fix)}</td><td class="num">${b.support_count}</td><td class="num">${b.n_legs}</td><td class="num">${fmt(b.median_delay_s, 0)}</td>
        <td class="mono">${esc(b.nodes.map((n) => `${n.kind}${n.ident ? ":" + n.ident : ""}(${fmt(n.x_nm)},${fmt(n.y_nm)})`).join(" → "))}</td></tr>`).join("") + "</tbody></table></div>";
    if (c.chart.graph) {
      const g = c.chart.graph; const len = g.edges.reduce((t, e) => t + e.length_nm, 0);
      html += `<h3>Route graph</h3><p>${g.nodes.length} fixes, ${g.edges.length} edges, ${fmt(len, 0)} NM of edges, ${g.itineraries.length} itineraries, ${g.delay_elements.length} delay elements.</p>`;
      html += `<div class="table-wrap"><table class="data"><thead><tr><th>Edge</th><th>Kind</th><th class="num">NM</th><th class="num">Training flights</th><th>Itineraries</th></tr></thead><tbody>` +
        g.edges.map((e) => `<tr><td><code>${esc(e.edge_id)}</code></td><td>${esc(e.kind)}</td><td class="num">${fmt(e.length_nm)}</td><td class="num">${e.support}</td><td class="mono">${esc(e.itineraries.join(", "))}</td></tr>`).join("") + "</tbody></table></div>";
      if (g.delay_elements.length) html += `<div class="table-wrap"><table class="data"><thead><tr><th>Delay element</th><th>Kind</th><th class="num">Variants</th><th class="num">Max extra NM</th></tr></thead><tbody>` +
        g.delay_elements.map((d) => `<tr><td><code>${esc(d.element_id)}</code></td><td>${esc(d.kind)}</td><td class="num">${d.n_variants}</td><td class="num">${fmt(d.max_extra_nm)}</td></tr>`).join("") + "</tbody></table></div>";
    }
    if (c.chart.pruning_log?.length) html += `<h3>Replay-gated pruning log</h3><ul>${c.chart.pruning_log.map((p) => `<li><code>${esc(p.branch_id)}</code> (${esc(p.entry_fix)}, support ${p.support_count}): ${p.pruned ? "<b>pruned</b>" : "kept"} - ${esc(p.reason)}</li>`).join("")}</ul>`;
  } else html += `<div class="empty">no Phase 2 chart logged yet (recorder.log_chart)</div>`;
  for (const t of m?.tables || []) {
    const cols = [...new Set(t.rows.flatMap((r) => Object.keys(r).filter((k) => r[k] == null || typeof r[k] !== "object")))];
    html += `<h3>${esc(t.title)}</h3><div class="table-wrap"><table class="data"><thead><tr>${cols.map((k) => `<th>${esc(k)}</th>`).join("")}</tr></thead><tbody>` +
      t.rows.map((r) => `<tr>${cols.map((k) => `<td class="${typeof r[k] === "number" ? "num" : ""}">${esc(typeof r[k] === "number" ? fmt(r[k], 2) : r[k])}</td>`).join("")}</tr>`).join("") + "</tbody></table></div>";
  }
  host.innerHTML = html;
}

function renderEvents() {
  const evs = S.events.slice(-200).reverse();
  const line = (e) => {
    let txt = "";
    switch (e.kind) {
      case "wave_solved": txt = `iter ${e.iteration} ${e.stage}: ${e.wave.wave_id} ${e.wave.feasible ? "feasible" : "INFEASIBLE"} J=${fmt(e.wave.j_ops)} toll=${fmt(e.wave.toll)} sims=${e.wave.n_sim_calls}${e.accepted ? " ✓ accepted" : " (kept incumbent)"}`; break;
      case "iteration_start": txt = `iter ${e.iteration} ${e.stage}: λ=${fmt(e.params?.lam, 2)} α=${fmt(e.params?.alpha, 2)} ε=${fmt(e.params?.eps, 3)} σ=${fmt(e.params?.sigma_nm, 2)} · ${e.wave_ids.length} waves`; break;
      case "iteration_end": txt = `iter ${e.iteration} done: obj=${fmt(e.record.total_objective)} J=${fmt(e.record.mean_j_ops)} feas=${e.record.n_feasible}/${e.record.n_waves_eval} relΔρ=${fmt(e.record.rel_rho_change, 4)}`; break;
      case "note": case "error": txt = e.text; break;
      case "chart": txt = `${e.label}: ${e.branch_count} branches`; break;
      case "status": txt = e.status; break;
      case "run_start": txt = `${e.n_waves} waves, ${e.n_planned_iters} planned iterations`; break;
      case "run_end": txt = `Phase 1 done: ${e.feasible_wave_ids?.length} feasible, MM monotone ${e.mm_objective_monotone}`; break;
      default: txt = JSON.stringify(e).slice(0, 160);
    }
    const cls = e.kind === "error" || e.level === "warning" || e.level === "error" || (e.kind === "wave_solved" && !e.wave.feasible) ? "warn" : "";
    return `<li class="${cls}"><span class="tm">${fmtT(e.elapsed_s)}</span><span class="k">${esc(e.kind)}</span><span>${esc(txt)}</span></li>`;
  };
  $("events").innerHTML = evs.map(line).join("");
  $("events-note").textContent = `${S.events.length} events`;
}

function renderScrubber() {
  const sc = $("scrub"); const n = S.snapList.length; sc.max = Math.max(0, n - 1);
  const idx = S.follow || S.viewIdx < 0 ? n - 1 : Math.min(S.viewIdx, n - 1); sc.value = Math.max(0, idx); sc.disabled = n < 2;
  const s = S.curSnap; $("scrub-label").textContent = s ? `iter ${s.iteration} · ${s.stage} (${idx + 1}/${n})${S.follow ? " · live" : ""}` : "no snapshots yet";
  $("go-live").classList.toggle("on", S.follow); $("follow").checked = S.follow;
}

function populateBands() {
  const sel = $("band"); const labels = bandLabels(); const cur = sel.value;
  if (sel.options.length !== labels.length + 1) sel.innerHTML = `<option value="all">all bands</option>` + labels.map((l, k) => `<option value="${k}">${esc(l)}</option>`).join("");
  if (cur) sel.value = cur;
}

async function renderView() {
  const name = viewSnapName(); S.curSnap = name ? await getSnap(name).catch(() => null) : null;
  const i = S.snapList.indexOf(name); if (i > 0 && !S.snaps.has(S.snapList[i - 1])) getSnap(S.snapList[i - 1]).then(() => renderPlan(S.curSnap)).catch(() => {});
  drawMap(S.curSnap); renderPlan(S.curSnap); renderDetail(S.curSnap); renderChecks(S.curSnap); renderScrubber();
}

async function renderAll() {
  populateBands(); renderHeader(); renderConvergence(); renderSchedule(); renderConfig(); renderEvents();
  await renderP2(); await renderView();
}

/* ---------------------------------------------------------------- wiring */
function init() {
  setupMapInteraction();
  $("run-select").onchange = (e) => selectRun(e.target.value);
  for (const id of ["field", "band", "logscale", "colorby", "view", "ov-traj", "ov-clip", "ov-topo", "ov-chart", "ov-live", "ov-keepout", "ov-grid"]) $(id).addEventListener("change", () => { if (id === "view") { S.map.panX = S.map.panY = 0; } drawMap(S.curSnap); if (id === "band") renderChecks(S.curSnap); });
  $("chart-select").onchange = async (e) => { S.chartSel = e.target.value; await renderP2(); drawMap(S.curSnap); };
  $("follow").onchange = (e) => { S.follow = e.target.checked; if (!S.follow) S.viewIdx = S.snapList.length - 1; renderView(); };
  $("go-live").onclick = () => { S.follow = true; stopPlay(); renderView(); };
  $("scrub").oninput = (e) => { S.follow = false; S.viewIdx = +e.target.value; renderView(); };
  $("play").onclick = () => { if (S.playing) return stopPlay(); S.follow = false; if (S.viewIdx < 0 || S.viewIdx >= S.snapList.length - 1) S.viewIdx = 0; $("play").textContent = "❚❚";
    S.playing = setInterval(() => { if (S.viewIdx >= S.snapList.length - 1) return stopPlay(); S.viewIdx++; renderView(); }, 900); renderView(); };
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => renderAll());
  refreshRuns(); setInterval(refreshRuns, RUNS_MS); setInterval(() => poll(), POLL_MS);
  setInterval(renderHeader, 1000);
}
function stopPlay() { clearInterval(S.playing); S.playing = null; $("play").textContent = "▶"; }
init();
