// The Ask tab: a small AI on this PC's graphics card (WebLLM in a worker). Loaded only when the tab is opened.
// - The model's files come from SC DataLink itself (/ai/..., downloaded once on a click: app/ai.py), never the web.
// - Each question gets a brief from /api/ai_brief: matching help sections, the mining data, this session's own facts.
// - Questions and answers stay in this tab. The model only writes text: it can't press anything or change settings.
// - The model takes graphics memory, so it's loaded on the first question and freed after a few idle minutes.
import { CreateWebWorkerMLCEngine, deleteModelAllInfoInCache } from "./vendor/web-llm.js";

const IDLE_MS = 5 * 60 * 1000;
const MODEL_KEY = "scdl-ai-model";
const EXAMPLES = ["What killed me last?", "How is this session going?", "Where can I mine Quantainium?",
                  "How do I pair my phone?", "How do I turn on fight clips?"];
let U = null;                // the dashboard's helpers: { $, html, esc, post, toast }
let st = null, lastFetch = 0, polling = false;
let engine = null, engineModel = null, worker = null, loading = null, idleTimer = null;
let busy = false, log = [];

export function init(helpers) {
  U = helpers;
  U.$("#ai-form").addEventListener("submit", (e) => { e.preventDefault(); ask(U.$("#ai-q").value); });
  U.$("#ai-chips").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) ask(b.textContent); });
  U.$("#ai-unload").onclick = () => unload("Graphics memory freed.");
  U.$("#ai-clear").onclick = () => { log = []; drawLog(); };
  U.$("#ai-setup").addEventListener("click", onSetupClick);
  U.html("#ai-chips", EXAMPLES.map((q) => `<button class="chip">${U.esc(q)}</button>`).join(""));
  show();
}

// Called on every dashboard render while the tab is open: cheap unless the status is stale.
export function show() {
  if (Date.now() - lastFetch > 3000) refresh();
}

async function refresh() {
  lastFetch = Date.now();
  const r = await U.post("/api/ai", { action: "status" });
  if (!r) return;
  st = r;
  drawSetup();
  const job = st.job;
  if (job && !job.finished && !polling) {           // a download is running: follow it every second
    polling = true;
    setTimeout(() => { polling = false; refresh(); }, 1000);
  }
}

function chosen() {
  if (!st) return null;
  const want = localStorage.getItem(MODEL_KEY);
  return st.models.find((m) => m.id === want) || st.models.find((m) => m.installed) || st.models[0] || null;
}

function drawSetup() {
  const { html, esc } = U;
  if (!navigator.gpu) {
    html("#ai-setup", `<p class="bad-text">This browser can't run the AI helper: it needs WebGPU (Chrome or Edge 113 or
      newer, with hardware acceleration on). The rest of SC DataLink works without it.</p>`);
    U.$("#ai-chat").hidden = true;
    return;
  }
  const cur = chosen(), job = st.job;
  const rows = st.models.map((m) => {
    const running = job && !job.finished && job.model === m.id;
    const pct = running && job.total ? Math.floor((100 * job.done) / job.total) : 0;
    const state = running
      ? `<span class="ai-bar"><span style="width:${pct}%"></span></span> ${pct}% of ${m.mb} MB
         <button class="small-btn" data-ai="cancel">Cancel</button>`
      : m.installed
        ? `<span class="good-text">downloaded</span> <button class="small-btn ghost" data-ai="remove" data-id="${esc(m.id)}">Remove</button>`
        : `<button class="small-btn primary" data-ai="download" data-id="${esc(m.id)}" ${job && !job.finished ? "disabled" : ""}>Download ${m.mb} MB</button>`;
    return `<label class="ai-model"><input type="radio" name="ai-model" value="${esc(m.id)}" ${cur && cur.id === m.id ? "checked" : ""}>
      <span><b>${esc(m.label)}</b><br><small class="muted">needs about ${m.vram_mb} MB of graphics memory while loaded ·
      ${esc(m.licence)} · based on ${esc(m.source)}</small></span><span class="ai-state">${state}</span></label>`;
  }).join("");
  const err = job && job.finished && job.error ? `<p class="bad-text">Download stopped: ${esc(job.error)}</p>` : "";
  html("#ai-setup", rows + err);
  U.$("#ai-chat").hidden = !(cur && cur.installed);
  U.$("#ai-load").textContent = engine ? `Loaded: ${engineModel}` : "Not loaded: the first question loads it (a few seconds).";
}

async function onSetupClick(e) {
  const radio = e.target.closest("input[name=ai-model]");
  if (radio) { localStorage.setItem(MODEL_KEY, radio.value); if (engineModel && engineModel !== radio.value) unload(); drawSetup(); return; }
  const b = e.target.closest("button[data-ai]");
  if (!b) return;
  const action = b.dataset.ai, model = b.dataset.id || "";
  if (action === "remove") {
    if (!confirm("Remove this model's files from this PC? You can download it again later.")) return;
    if (engineModel === model) await unload();
    const rec = st.models.find((m) => m.id === model) || {};
    try { await deleteModelAllInfoInCache(model, { model_list: [{ model: location.origin + `/ai/${model}/`, model_id: model, model_lib: location.origin + (rec.lib || "") }] }); }
    catch (_) { /* the browser had no copy */ }
  }
  if (action === "download") localStorage.setItem(MODEL_KEY, model);
  const r = await U.post("/api/ai", { action, model });
  if (r && r.ok === false) U.toast(r.error, "bad");
  lastFetch = 0;
  refresh();
}

async function load(model, rec) {
  if (engine && engineModel === model) return engine;
  if (loading) return loading;
  await unload();
  const abs = { ...rec, model: location.origin + rec.model, model_lib: location.origin + rec.model_lib };
  worker = new Worker(new URL("./ai-worker.js", import.meta.url), { type: "module" });
  setStatus("Loading the model onto the graphics card...");
  loading = CreateWebWorkerMLCEngine(worker, model, {
    appConfig: { model_list: [abs], cacheBackend: "cache" },
    initProgressCallback: (p) => setStatus(`Loading: ${Math.round((p.progress || 0) * 100)}%`),
  }).then((e) => { engine = e; engineModel = model; return e; })
    .finally(() => { loading = null; });
  return loading;
}

async function unload(msg) {
  clearTimeout(idleTimer);
  const e = engine;
  engine = null; engineModel = null;
  try { if (e) await e.unload(); } catch (_) { /* already gone */ }
  if (worker) { worker.terminate(); worker = null; }
  if (msg) setStatus(msg);
  if (st) drawSetup();
}

function setStatus(t) { U.$("#ai-load").textContent = t; }

async function ask(q) {
  q = (q || "").trim().slice(0, 500);
  const cur = chosen();
  if (!q || busy || !cur || !cur.installed) return;
  busy = true;
  U.$("#ai-q").value = "";
  const entry = { q, a: "", sources: [], pending: true };
  log.push(entry);
  log = log.slice(-12);
  drawLog();
  try {
    const brief = await U.post("/api/ai_brief", { q, model: cur.id, short: slowGpu });
    if (!brief || !brief.engine) throw new Error("the model's files aren't all there: download it again");
    entry.sources = brief.sources || [];
    const eng = await load(cur.id, brief.engine);
    setStatus(`Loaded: ${cur.label}`);
    // Each question stands alone: given the earlier answers, a small model tends to repeat them for a new question.
    const messages = [{ role: "system", content: brief.system },
                      { role: "user", content: `Notes:\n${brief.notes}\n\nQuestion: ${q}` }];
    const stream = await eng.chat.completions.create({ messages, stream: true, max_tokens: 220, temperature: 0.1,
                                                        repetition_penalty: 1.15 });
    for await (const chunk of stream) {
      entry.a += (chunk.choices[0] && chunk.choices[0].delta.content) || "";
      drawLog();
      if (repeating(entry.a)) { eng.interruptGenerate(); entry.a = entry.a.replace(/\s+\S*$/, " ..."); break; }
    }
    try { await showSpeed(eng, cur); } catch (_) { /* stats are optional */ }
  } catch (e) {
    entry.a = entry.a || "";
    entry.err = String((e && e.message) || e);
  } finally {
    entry.pending = false;
    busy = false;
    drawLog();
    clearTimeout(idleTimer);
    idleTimer = setTimeout(() => unload("Freed the graphics memory after 5 idle minutes."), IDLE_MS);
  }
}

// Which graphics chip the browser gave the model, and how fast it answered. Chrome and Edge on Windows use the
// browser's own adapter (often Windows' first one: on a PC with graphics in the CPU too, that can be the small one).
// That's the player's choice to change, in Windows' settings: we only say where.
let gpuName = null;
let slowGpu = localStorage.getItem("scdl-ai-slow") === "1";   // measured on the last answer: shorter notes next time
async function showSpeed(eng, cur) {
  if (gpuName === null) {
    const a = await navigator.gpu.requestAdapter({ powerPreference: "high-performance" });
    const i = (a && a.info) || {};
    gpuName = [i.vendor, i.architecture, i.description].filter(Boolean).join(" ") || "unknown";
  }
  const stats = await eng.runtimeStatsText();             // "prefill: 30.1 tokens/sec, decoding: 11.4 tokens/sec"
  const m = /decoding:\s*([\d.]+)/.exec(stats), dec = m ? parseFloat(m[1]) : 0;
  const p = /prefill:\s*([\d.]+)/.exec(stats), pre = p ? parseFloat(p[1]) : 0;
  if (pre) {          // reading the notes is most of the wait on a slow chip: shorter notes from the next question on
    slowGpu = pre < 200;
    localStorage.setItem("scdl-ai-slow", slowGpu ? "1" : "0");
  }
  setStatus(`Loaded: ${cur.label} · graphics: ${gpuName} · writing ${dec.toFixed(0)} words/s` +
            (slowGpu ? " · short notes (slow graphics chip)" : ""));
  U.$("#ai-slow").hidden = !slowGpu;
}

// A small model sometimes loops ("...In the X tab, ... In the X tab, ..."): stop it when a line comes back.
function repeating(text) {
  const lines = text.split(/(?<=[.!?])\s+|\n+/).map((l) => l.trim()).filter((l) => l.length > 20);
  return lines.length > 2 && new Set(lines).size < lines.length;
}

function drawLog() {
  const { html, esc } = U;
  html("#ai-log", log.map((e) => `<div class="ai-q">${esc(e.q)}</div>
    <div class="ai-a">${esc(e.a).replace(/\n/g, "<br>")}${e.pending ? '<span class="ai-dots">...</span>' : ""}
    ${e.err ? `<div class="bad-text">Couldn't answer: ${esc(e.err)}</div>` : ""}
    ${e.sources.length && !e.pending ? `<div class="ai-src">From: ${e.sources.map((s) => esc(`${s.title} (${s.page})`)).join(" · ")}</div>` : ""}</div>`).join(""));
  const el = U.$("#ai-log");
  el.scrollTop = el.scrollHeight;
}
