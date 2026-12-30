// The ship that remembers you: how each ship sounds, and saying what it has to say (docs/ship-voice.md). A plain script
// after quantum.js. What it says is chosen by the app from your own history (shipmind.py); this file only speaks and draws.
// With the voice downloaded, voice-worker.js makes the sound on this PC. Without it, the browser's own voice does.
"use strict";
let SV = null, svShip = "", svDraft = null, svWorker = null, svReady = false, svFail = "", svCtx = null, svJobs = new Map(), svNo = 0, svTimer = 0;
const FX = { clean: "Clean", speaker: "Cockpit speaker", radio: "Radio", computer: "Old computer" };
const WHO = { warm: "Warm", dry: "Dry", formal: "Formal", cheeky: "Cheeky" };
// Callouts that have to be instant: made ahead of time and kept, so a warning never waits for the voice.
const URGENT = ["Pull up", "Terrain", "Shields low", "Shields down", "Hull at fifty percent", "Hull critical", "Missile", "Shields powered off", "Check gear", "Sink rate", "Touchdown",
  "Quantum ready", "Arriving", "Quantum travel complete", "500", "100", "50", "20", "10", "5", "Stop now", "Stop in thirty seconds"];
const svInstalled = () => !!(SV && SV.pack.models[0] && SV.pack.models[0].installed);
const svSound = (cls) => (cls && S && S.settings.ship_voices && S.settings.ship_voices[cls]) || (SV && SV.sound[cls]) || null;

async function loadShipVoice() {
  const d = await getJson("/api/ship_voice");
  if (!d || !d.pack) return;
  SV = d;
  if (!svShip || !(svShip in d.ships)) svShip = d.current && d.current in d.ships ? d.current : Object.keys(d.ships)[0] || "";
  if (!svShip) {                                                  // no ship in your logs yet: start with any
    svShip = "RSI_Aurora_MR" in d.all ? "RSI_Aurora_MR" : Object.keys(d.all)[0] || "";
    const r = svShip && await post("/api/ship_voice", { action: "default", ship: svShip });
    if (r && r.ok) { d.sound[svShip] = r.voice; d.ships[svShip] = d.all[svShip]; }
  }
  if (svInstalled() && !(S && S.settings.ship_voice_default)) svStart();
  drawShipVoice(); drawStudio();
  clearTimeout(svTimer);
  if (d.pack.job && !d.pack.job.finished) svTimer = setTimeout(loadShipVoice, 1000);
}

// ------------------------------------------------------------------ making sound
function svStart() {
  if (svWorker || svFail) return;
  svWorker = new Worker("/static/voice-worker.js", { type: "module" });
  svWorker.onmessage = ({ data: m }) => {
    if (m.ready) { svReady = true; drawShipVoice(); svPrepare(); return; }
    const j = svJobs.get(m.id);
    if (m.error) { if (j) { svJobs.delete(m.id); j.fail(m.error); } else { svFail = m.error; drawShipVoice(); } return; }
    if (!j) return;
    j.parts.push(m.pcm);
    if (j.onPart) j.onPart(m.pcm);
    if (m.last) { svJobs.delete(m.id); j.done(j.parts); }
  };
  svWorker.onerror = (e) => { svFail = e.message || "the voice didn't start"; svWorker = null; svReady = false; for (const j of svJobs.values()) j.fail(svFail); svJobs.clear(); drawShipVoice(); };
  svWorker.postMessage({ do: "load", base: SV.pack.models[0].lib.replace(/[^/]+$/, ""), voices: Object.keys(SV.voices) });
}
// Depth changes how fast the sound is played back, so the speech is made slower or faster to match and keeps its pace.
const svRate = (v) => 2 ** (v.depth / 12);
function svMake(text, v, onPart, trying = false) {
  return new Promise((done, fail) => {
    const id = ++svNo;
    svJobs.set(id, { parts: [], onPart, done, fail, trying });
    svWorker.postMessage({ do: "say", id, text, voice: { a: v.a, b: v.b, mix: v.mix, life: v.life, speed: Math.max(0.5, Math.min(2, v.pace / 100 / svRate(v))) } });
  });
}
const svKey = (text, v) => [text, v.a, v.b, v.mix, v.life, v.pace, v.depth].join("|");
const svKept = new Map();                                         // urgent callouts, ready to play: key -> pcm
function svDb() {
  return new Promise((ok, no) => { const r = indexedDB.open("scdl-voice", 1); r.onupgradeneeded = () => r.result.createObjectStore("pcm"); r.onsuccess = () => ok(r.result); r.onerror = () => no(r.error); });
}
async function svStore(mode, f) {
  try { const db = await svDb(), t = db.transaction("pcm", mode), r = f(t.objectStore("pcm")); return await new Promise((ok) => { r.onsuccess = () => ok(r.result); r.onerror = () => ok(null); }); } catch { return null; }
}
let svPreparing = "";
async function svPrepare() {
  const st = (S && S.settings) || {}, cls = svAboard(), v = svSound(cls);
  if (!svReady || !v || stPack(cls) || !st.ship_talk || !st.ship_voice_all || svPreparing === svKey("", v)) return;
  svPreparing = svKey("", v);
  const mine = svPreparing;
  for (const text of URGENT) {
    if (svPreparing !== mine) return;                             // you changed ships meanwhile
    const k = svKey(text, v);
    if (svKept.has(k)) continue;
    let pcm = await svStore("readonly", (s) => s.get(k));
    if (!pcm) {
      try { pcm = svJoin(await svMake(text + (/\d$/.test(text) ? "." : "!"), v)); } catch { return; }
      svStore("readwrite", (s) => s.put(pcm, k));
    }
    svKept.set(k, pcm);
  }
}
function svJoin(parts) { const n = parts.reduce((a, p) => a + p.length, 0), out = new Float32Array(n); let at = 0; for (const p of parts) { out.set(p, at); at += p.length; } return out; }

// ------------------------------------------------------------------ playing it
// One output for all of the ship's voice. After a quiet minute it's replaced by a new one: one left open all day can end up playing into nothing.
let svUsed = 0, svWatch = 0, svAsked = false;
function svDropAudio() { svHush(); if (svCtx) { vol.out.delete(svCtx); svCtx.close().catch(() => { /* closed already */ }); } svCtx = null; clearTimeout(svWatch); svWatch = 0; }
function svAudio() {
  if (svCtx && !svPlaying.size && performance.now() - svUsed > 60000) svDropAudio();
  svCtx = svCtx || new AudioContext(); svUsed = performance.now();
  if (svCtx.state === "suspended") svCtx.resume().catch(() => { /* closed meanwhile */ });
  return svCtx;
}
// Turning a file into sound needs no output, so loading the lines doesn't open one before you've clicked in the page.
const svDecode = (bytes) => new OfflineAudioContext(1, 1, 48000).decodeAudioData(bytes);
// Did it really start? If not, forget the waiting lines, so they don't all come out later, and say why or start over.
function svCheck() {
  if (svWatch) return;
  const c = svCtx, t0 = c.currentTime;
  svWatch = setTimeout(() => {
    svWatch = 0;
    if (c !== svCtx || c.currentTime > t0 + 0.05) return;
    const blocked = c.state === "suspended";
    svDropAudio();
    if (blocked && !svAsked) { svAsked = true; toast("Your browser is keeping this page silent. Click anywhere in it once, and your ship can talk.", "warn"); }
  }, 1500);
}
function svChain(fx) {
  const c = svAudio(), into = c.createGain(), out = c.createGain();
  const filt = (type, f, q = 0.7, g = 0) => { const b = c.createBiquadFilter(); b.type = type; b.frequency.value = f; b.Q.value = q; b.gain.value = g; return b; };
  const chain = (...n) => { n.reduce((a, b) => (a.connect(b), b)); };
  const echo = (time, level, back) => { const d = c.createDelay(0.5), g = c.createGain(), f = c.createGain(); d.delayTime.value = time; g.gain.value = level; f.gain.value = back; into.connect(d); d.connect(f).connect(d); d.connect(g).connect(out); };
  if (fx === "speaker") { chain(into, filt("highpass", 220), filt("peaking", 1700, 1, 4), filt("lowpass", 5600), out); echo(0.011, 0.07, 0); }
  else if (fx === "radio") {
    const w = c.createWaveShaper(), curve = new Float32Array(1024);
    for (let i = 0; i < 1024; i++) curve[i] = Math.tanh(((i / 511.5) - 1) * 3.2) * 0.75;
    w.curve = curve; chain(into, filt("highpass", 420, 0.9), w, filt("lowpass", 2900, 0.9), out);
  } else if (fx === "computer") { chain(into, filt("highpass", 160), filt("lowpass", 6800), out); echo(0.0085, 0.6, 0.55); echo(0.0131, 0.35, 0.35); out.gain.value = 0.75; }
  else into.connect(out);
  out.connect(speaker(c));
  return into;
}
let svEnds = 0, svPlaying = new Set();
function svPlay(pcm, v, chain) {
  if (!pcm.length) return;
  const c = svAudio(), b = c.createBuffer(1, pcm.length, 24000), n = c.createBufferSource();
  b.copyToChannel(pcm, 0);
  n.buffer = b; n.playbackRate.value = svRate(v); n.connect(chain);
  const at = Math.max(c.currentTime + 0.03, svEnds);
  n.start(at); svEnds = at + pcm.length / 24000 / svRate(v) + 0.12;
  svPlaying.add(n); n.onended = () => svPlaying.delete(n); svCheck();
}
function svHush() { for (const n of svPlaying) { try { n.stop(); } catch { /* over already */ } } svPlaying.clear(); svEnds = 0; }
// The browser's own voice, bent as far as it goes: pace and pitch, no blending.
function svBrowser(text, v) {
  try {
    const u = new SpeechSynthesisUtterance(text), list = speechSynthesis.getVoices(), gb = v && v.a.startsWith("b"), he = v && v.a[1] === "m";
    if (v) {
      const fit = list.filter((x) => x.lang.startsWith(gb ? "en-GB" : "en-US")), sex = he ? /david|mark|guy|ryan|george|male\b/i : /zira|jenny|aria|hazel|sonia|libby|female/i;
      u.voice = fit.find((x) => sex.test(x.name)) || fit[0] || null;
      u.rate = v.pace / 100; u.pitch = Math.max(0, Math.min(2, svRate(v)));
    } else u.rate = 1.05;
    u.volume = Math.min(1, volGain()); speechSynthesis.speak(u);
  } catch { /* no voices */ }
}
async function svSpeak(text, v) {
  if (!v || !svReady) { svBrowser(text, v); return; }
  // Made completely before it starts: next to the game, speech can take longer to make than to say.
  try { const parts = await svMake(text, v), chain = svChain(v.fx); for (const p of parts) svPlay(p, v, chain); } catch (e) { svBrowser(text, v); }
}
const svAboard = () => { const sh = S && S.telemetry && S.telemetry.live && S.telemetry.view && S.telemetry.view.ship; return (sh && sh.class) || (SV && SV.current) || ""; };
// app.js and live.js ask here first: the built-in callouts in your ship's voice. False: use the browser's voice as before.
function shipSay(text) {
  const st = (S && S.settings) || {};
  if (PHONE || !st.ship_talk || !st.ship_voice_all) return false;
  if (stSay(text)) return true;                                    // a finished file in its studio voice
  if (!svReady) return false;
  const v = svSound(svAboard());
  if (!v) return false;
  const kept = svKept.get(svKey(String(text), v));
  if (kept) { svHush(); svPlay(kept, v, svChain(v.fx)); return true; }
  if (URGENT.includes(String(text))) { svPrepare(); return false; }      // not made yet: don't wait for it
  svSpeak(text, v);
  return true;
}
// The app picked something to say. Only one open tab says it.
function onShipSays(e) {
  const m = JSON.parse(e.data);
  if (PHONE || !S || !S.settings.ship_talk) return;
  const go = async () => {
    if (!SV) await loadShipVoice();
    const v = svSound(m.ship) || (SV && SV.sound[m.ship]);
    toast(`${(v && v.name) || "Your ship"}: ${m.text}`);
    if (!(await stRemark(m.ship, m.text, v))) await svSpeak(m.text, v);
  };
  if (navigator.locks) navigator.locks.request("scdl-say-" + m.id, { ifAvailable: true }, async (l) => { if (l) { await go(); await new Promise((r) => setTimeout(r, 4000)); } });
  else go();
}

// ------------------------------------------------------------------ the studio (Settings > Ship voice)
const svNow = () => svDraft || svSound(svShip) || { a: "af_heart", b: "bm_george", mix: 0, pace: 100, life: 100, depth: 0, fx: "clean", who: "warm", name: "" };
const svSlide = (k, label, lo, hi, step, left, right, off) => `<label class="sv-slide ${off ? "off" : ""}"><span>${label}</span><small>${left}</small><input type="range" data-sv="${k}" min="${lo}" max="${hi}" step="${step}" value="${svNow()[k]}" ${off ? "disabled" : ""}><small>${right}</small></label>`;
function drawShipVoice() {
  if (PHONE || !SV || !$("#sub-shipvoice") || !S) return;
  const p = SV.pack.models[0], job = SV.pack.job, st = S.settings, v = svNow(), has = svInstalled();
  html("#sv-pack", !p ? "" : has ? `<p class="small">${svFail ? `<span class="bad-text">The voice couldn't start: ${esc(svFail)}. The browser's voice is used instead.</span>` : svReady ? "Voice downloaded and ready." : "Voice downloaded. Waking it up..."} <button class="small-btn ghost" data-sva="remove">Remove it (${p.mb} MB)</button></p>`
    : job && !job.finished ? `<p class="small">Downloading: ${Math.round(100 * job.done / Math.max(1, job.total))}% of ${Math.round(job.total / 1e6)} MB <button class="small-btn" data-sva="cancel">Stop</button></p><div class="mfd-bar"><i style="width:${100 * job.done / Math.max(1, job.total)}%"></i></div>`
    : `<p>Download the voice to blend, tune and hear your ship properly: ${p.mb} MB, once. It runs on your processor, on this PC. Until then your browser's own voice reads the lines.</p>${job && job.error ? `<p class="small bad-text">${esc(job.error)}</p>` : ""}<button class="primary" data-sva="download">Download the voice</button>`);
  $("#sv-on").checked = !!st.ship_talk; $("#sv-all").checked = st.ship_voice_all !== false; $("#sv-all").disabled = !has;
  const how = $("#sv-how"), you = $("#sv-you");
  if (document.activeElement !== how) how.value = st.ship_talk_how || "normal";
  if (document.activeElement !== you) you.value = st.ship_talk_you || "Captain";
  const ships = Object.entries(SV.ships);
  html("#sv-ship", ships.map(([k, n]) => `<option value="${esc(k)}" ${k === svShip ? "selected" : ""}>${esc(n)}${k === SV.current ? " (flying now)" : ""}</option>`).join("")
    + `<optgroup label="Any other ship">${Object.entries(SV.all).filter(([k]) => !(k in SV.ships)).sort((a, b) => a[1].localeCompare(b[1])).map(([k, n]) => `<option value="${esc(k)}">${esc(n)}</option>`).join("")}</optgroup>`);
  if (svDraft && $("#sv-form").contains(document.activeElement) && document.activeElement.type === "range") return;      // don't redraw under your finger
  const pick = (k) => `<select data-sv="${k}">${Object.entries(SV.voices).map(([id, l]) => `<option value="${id}" ${v[k] === id ? "selected" : ""}>${esc(l)}</option>`).join("")}</select>`;
  const opts = (k, o) => `<div class="chips">${Object.entries(o).map(([id, l]) => `<button class="chip ${v[k] === id ? "on" : ""}" data-svp="${k}:${id}">${l}</button>`).join("")}</div>`;
  btDraw();
  html("#sv-form", `<label>Its name <input type="text" data-sv="name" maxlength="30" value="${esc(v.name)}" placeholder="optional"></label>
    <div class="sv-row"><span>Character</span>${opts("who", WHO)}</div>
    ${stPack(svShip) ? "" : `<div class="q-two"><label>First voice ${pick("a")}</label><label>Second voice ${pick("b")}</label></div>
    ${svSlide("mix", "Blend", 0, 100, 5, "first", "second", !has)}${svSlide("pace", "Pace", 60, 150, 5, "slow", "fast")}${svSlide("life", "Expressiveness", 0, 200, 10, "flat", "lively", !has)}`}${svSlide("depth", "Size", -6, 6, 1, "big", "small")}
    <div class="sv-row"><span>Sound</span>${opts("fx", FX)}</div>
    <div class="row">${stPack(svShip) ? "" : `<button class="primary" data-sva="try">Hear it</button>`}<button class="small-btn" data-sva="save" ${svDraft ? "" : "disabled"}>Save</button>${stPack(svShip) ? "" : `<button class="small-btn ghost" data-sva="dice">Surprise me</button><button class="small-btn ghost" data-sva="default">As built</button>`}<button class="small-btn ghost" data-sva="memory">What do you remember?</button></div>
    <div id="sv-lines" class="small"></div>`);
}
if (!PHONE) {
  const box = $("#sub-shipvoice");
  const edit = (k, val) => { svDraft = { ...svNow(), [k]: val }; };
  box.addEventListener("input", (e) => { const k = e.target.dataset.sv; if (k && (e.target.type === "range" || k === "name")) { edit(k, e.target.type === "range" ? +e.target.value : e.target.value); $("[data-sva=save]").disabled = false; } });
  box.addEventListener("change", async (e) => {
    const t = e.target, k = t.dataset.sv;
    if (t.id === "sv-ship") { svShip = t.value; svDraft = null; if (!(svShip in SV.sound)) { const r = await post("/api/ship_voice", { action: "default", ship: svShip }); if (r && r.ok) { SV.sound[svShip] = r.voice; SV.ships[svShip] = SV.all[svShip] || svShip; } } drawShipVoice(); return; }
    if (t.id === "sv-on") { await saveSettings({ ship_talk: t.checked }); if (t.checked) { svAudio(); svPrepare(); } }
    if (t.id === "sv-all") saveSettings({ ship_voice_all: t.checked });
    if (t.id === "sv-how") saveSettings({ ship_talk_how: t.value });
    if (t.id === "sv-you") saveSettings({ ship_talk_you: t.value });
    if (k && t.tagName === "SELECT") { edit(k, t.value); drawShipVoice(); }
    if (k && t.type === "range") svTry();
    if (k && stPack(svShip)) $("[data-sva=save]").disabled = false;
  });
  box.addEventListener("click", async (e) => {
    const c = e.target.closest("[data-svp]"), b = e.target.closest("[data-sva]");
    if (c) { const [k, val] = c.dataset.svp.split(":"); edit(k, val); drawShipVoice(); svTry(); return; }
    if (!b) return;
    const a = b.dataset.sva;
    if (["download", "cancel", "remove"].includes(a)) {
      const r = await post("/api/ship_voice", { action: a });
      if (r && r.ok === false) toast(r.error, "warn");
      if (a === "remove" && svWorker) { svWorker.terminate(); svWorker = null; svReady = false; svKept.clear(); svPreparing = ""; svStore("readwrite", (s) => s.clear()); }
      svFail = ""; loadShipVoice();
    }
    if (a === "try") svTry();
    if (a === "save") {
      const r = await saveSettings({ ship_voices: { ...(S.settings.ship_voices || {}), [svShip]: { ...svNow(), pack: ((S.settings.ship_voices || {})[svShip] || {}).pack } } });
      if (r && r.ok === false) { toast(r.error, "warn"); return; }
      SV.sound[svShip] = svNow(); svDraft = null; toast("Saved"); drawShipVoice(); svPrepare();
    }
    if (a === "default") { const r = await post("/api/ship_voice", { action: "default", ship: svShip }); if (r && r.ok) { svDraft = r.voice; drawShipVoice(); svTry(); } }
    if (a === "dice") {
      const ids = Object.keys(SV.voices), any = (l) => l[Math.floor(Math.random() * l.length)];
      svDraft = { ...svNow(), a: any(ids), b: any(ids), mix: any([20, 30, 40, 50, 60]), pace: any([90, 95, 100, 105, 110]), life: any([80, 100, 120, 150]), depth: any([-3, -2, -1, 0, 1, 2]), fx: any(Object.keys(FX)), who: any(Object.keys(WHO)) };
      drawShipVoice(); svTry();
    }
    if (a === "memory") {
      html("#sv-lines", "Thinking back...");
      const r = await post("/api/ship_voice", { action: "memory", ship: svShip, name: SV.ships[svShip] || "", voice: svNow() });
      html("#sv-lines", r && r.ok ? (r.lines.length ? r.lines.map((l) => `<p class="sv-line">“${esc(l)}”</p>`).join("") : "Nothing worth saying yet. Fly together a little more.") : "That didn't work.");
      if (r && r.lines && r.lines[0]) { svHush(); if (!(await stRemark(svShip, r.lines[0], svNow()))) svSpeak(r.lines[0], svNow()); }
    }
  });
  loadShipVoice();
}
// ------------------------------------------------------------------ the sound booth: your own words, any combination
let btRows = [], btRun = 0, btNo = 0;
const btText = () => $("#bt-text").value.trim();
const btName = (v) => `${v.mix < 100 ? SV.voices[v.a] : ""}${v.mix > 0 && v.mix < 100 ? ` + ${v.mix}% ` : ""}${v.mix > 0 ? SV.voices[v.b] : ""}`;
const btMore = (v) => [`pace ${v.pace}`, `expressiveness ${v.life}`, v.depth ? `size ${v.depth > 0 ? "+" : ""}${v.depth}` : "", FX[v.fx].toLowerCase()].filter(Boolean).join(", ");
function btDraw(state) {
  const stu = !!stPack(svShip);
  $("#bt-how-l").hidden = !stu; for (const k of ["voices", "blend", "fx"]) $(`[data-bt=${k}]`).hidden = stu;
  if (state != null) $("#bt-state").textContent = state;
  html("#bt-list", btRows.map((r) => `<div class="bt-row ${r.playing ? "on" : ""}"><button class="small-btn" data-bt="play" data-n="${r.n}" ${r.parts || r.text0 || r.file ? "" : "disabled"} aria-label="Play ${esc(btName(r.v))}">${r.parts || r.text0 || r.file ? "&#9654;" : "..."}</button>
    <div class="grow"><b>${esc(r.vid ? ((ST && ST.voices.find((x) => x.id === r.vid)) || { name: "Studio voice" }).name : btName(r.v))}</b><div class="small muted">${esc(r.vid ? r.how || "natural" : btMore(r.v))} · “${esc(r.text.slice(0, 60))}${r.text.length > 60 ? "..." : ""}”</div></div>${r.vid ? `<select data-bta="${r.n}" aria-label="Use for"><option value="">Use for...</option>${ST ? Object.entries(ST.actions).map(([a, x]) => `<option value="${a}">${esc(x.when)}</option>`).join("") : ""}</select>` : `<button class="small-btn ghost" data-bt="use" data-n="${r.n}">Use this</button>`}</div>`).join(""));
}
async function btPlay(r) {
  svHush(); try { speechSynthesis.cancel(); } catch { /* none */ }
  for (const x of btRows) x.playing = x === r;
  btDraw();
  if (r.file) { stPlay("takes", r.file, r.v, true); return 0; }
  if (!r.parts) { svBrowser(r.text, r.v); return 0; }
  const chain = svChain(r.v.fx);
  for (const p of r.parts) svPlay(p, r.v, chain);
  return Math.max(0, svEnds - svAudio().currentTime);
}
// Makes each one, plays it when it's ready, and keeps it in the list to compare.
async function btTry(list) {
  const text = btText() || "Welcome aboard. Where are we going today?", run = ++btRun;
  btForget();
  const vid = stPack(svShip);
  if (vid) {
    const how = $("#bt-how").value.trim(), r = { n: ++btNo, v: { ...list[0] }, text, vid, how };
    btRows = [r, ...btRows].slice(0, 40); btDraw("Making it...");
    r.file = await stBooth(vid, text, how);
    if (!r.file) { btRows = btRows.filter((x) => x !== r); btDraw("That didn't work."); return; }
    if (run === btRun) btPlay(r);
    btDraw(""); return;
  }
  if (!svReady) { const r = { n: ++btNo, v: list[0], text, text0: true }; btRows = [r, ...btRows].slice(0, 40); btPlay(r); btDraw(svInstalled() ? "The voice is still waking up." : "Your browser's voice: download the voice to hear blends."); return; }
  svAudio();
  let free = 0;                                                    // when the last one has finished playing
  for (const [i, v] of list.entries()) {
    const r = { n: ++btNo, v: { ...v }, text };
    btRows = [r, ...btRows].slice(0, 40);
    btDraw(list.length > 1 ? `${i + 1} of ${list.length}` : "Making it...");
    try { r.parts = await svMake(text, r.v, null, true); if (!r.parts.some((x) => x.length)) throw new Error("there's nothing to say"); } catch (e) { btRows = btRows.filter((x) => x !== r); btDraw(run === btRun ? `That didn't work: ${e.message || e}.` : null); return; }
    const wait = free - performance.now();
    if (wait > 0) await new Promise((ok) => setTimeout(ok, wait));
    if (run !== btRun) { btDraw(); return; }
    free = performance.now() + 1000 * (await btPlay(r)) + 350;
  }
  btDraw("");
}
// Takes back what's still waiting to be made.
function btForget() { const ids = [...svJobs].filter(([, j]) => j.trying).map(([id]) => id); if (svWorker && ids.length) svWorker.postMessage({ do: "drop", ids }); }
if (!PHONE) {
  $("#bt-text").value = localStorage.getItem("scdl-booth") || "";
  $("#bt-text").addEventListener("input", (e) => localStorage.setItem("scdl-booth", e.target.value));
  $("#sv-booth").addEventListener("change", async (e) => {
    const r = e.target.dataset.bta && btRows.find((x) => x.n === +e.target.dataset.bta), a = e.target.value;
    if (!r || !a) return;
    stVoice = r.vid; e.target.value = "";
    if (await stDo({ do: "edit", voice: r.vid, phrases: { [a]: [...stRows(a), { text: r.text, how: r.how, n: 0 }] } })) toast("Added to its words. Press Render to make the final file.");
  });
  $("#sv-booth").addEventListener("click", (e) => {
    const b = e.target.closest("[data-bt]"); if (!b || !SV) return;
    const k = b.dataset.bt, v = svNow(), r = btRows.find((x) => x.n === +b.dataset.n);
    if (k === "say") btTry([v]);
    if (k === "voices") btTry(Object.keys(SV.voices).map((id) => ({ ...v, a: id, mix: 0 })));
    if (k === "blend") btTry([0, 25, 50, 75, 100].map((mix) => ({ ...v, mix })));
    if (k === "fx") btTry(Object.keys(FX).map((fx) => ({ ...v, fx })));
    if (k === "stop") { btRun++; btForget(); svHush(); try { speechSynthesis.cancel(); } catch { /* none */ } btDraw("Stopped."); }
    if (k === "clear") { btRows = []; btDraw(""); }
    if (k === "play" && r) { btRun++; btPlay(r); }
    if (k === "use" && r) { svDraft = { ...svNow(), ...r.v, who: v.who, name: v.name }; drawShipVoice(); toast("In the form above. Press Save to keep it."); $("#sv-form").scrollIntoView({ block: "nearest", behavior: "smooth" }); }
  });
}
let svTryNo = 0;
async function svTry() {
  if (stPack(svShip)) { const l = await stFetch(stPack(svShip)), f = l && Object.values(l.actions).flat()[0]; svHush(); stPlay(stPack(svShip), f || "ref.wav", svNow(), true); return; }
  const no = ++svTryNo, v = svNow(), own = btText(), r = own ? { ok: true, text: own } : await post("/api/ship_voice", { action: "sample", ship: svShip, voice: v });
  if (no !== svTryNo || !r || !r.ok) return;
  btRun++; btForget(); svHush(); try { speechSynthesis.cancel(); } catch { /* none */ }
  if (!v || !svReady) { svBrowser(r.text, v); return; }
  const chain = svChain(v.fx), b = $("[data-sva=try]");
  if (b) b.textContent = "Making it...";
  svMake(r.text, v, (pcm) => { if (no === svTryNo) svPlay(pcm, v, chain); }, true).catch((e) => { if (e !== "stopped") svBrowser(r.text, v); }).finally(() => { const x = $("[data-sva=try]"); if (x && no === svTryNo) x.textContent = "Hear it"; });
}
let svWas = "";
setInterval(() => { const c = svAboard(); if (c && c !== svWas) { svWas = c; svPrepare(); stPrepareAboard(); } }, 5000);      // a new ship under you: get its callouts ready
