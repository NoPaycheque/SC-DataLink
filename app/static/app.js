"use strict";
// DataLink dashboard. The server is the source of truth: it pushes
//   bootstrap -> full state + feed + raw lines
//   state     -> full snapshot (throttled to ~2/s)
//   event     -> one feed item (live)
//   raw       -> batch of raw log lines (live)

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const CAT_LABEL = {};   // feed categories shown under another name
const fmtN = (n) => (n == null ? "-" : Number(n).toLocaleString(undefined, { maximumFractionDigits: 0 }));
const tLocal = (ts) => { if (!ts) return ""; const d = new Date(ts); return isNaN(d) ? "" : d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" }); };
const dLocal = (ts) => { if (!ts) return ""; const d = new Date(ts); return isNaN(d) ? "" : d.toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }); };
const ago = (ts) => { const s = (Date.now() - new Date(ts)) / 1000; if (!isFinite(s)) return ""; if (s < 60) return "just now"; if (s < 3600) return `${Math.floor(s / 60)}m ago`; if (s < 86400) return `${Math.floor(s / 3600)}h ago`; return dLocal(ts); };

let S = null;            // latest snapshot
let feed = [];           // feed items
let raw = [];            // raw lines
let samples = [];        // CPU/RAM/FPS samples (bootstrap history + one "sample" event every 2 s)
let lastChart = 0;       // when the perf charts were last drawn (0 = draw on the next render)

// Replace an element's HTML only when it actually changed: rewriting identical HTML still makes the
// browser re-layout and repaint, which costs GPU time on the monitor the dashboard is on.
function html(el, s) {
  const node = typeof el === "string" ? $(el) : el;
  if (node && node._html !== s) { node._html = s; node.innerHTML = s; }
}
const visible = () => !document.hidden;
let feedCat = "all";
let killFilter = "all";
let activeTab = location.hash.slice(1) || localStorage.getItem("scc-tab") || "overview";
// Settings has sub-tabs; Performance and Raw log live there now (they were tabs of their own before 0.17.5).
const SUBS = ["general", "shipvoice", "history", "gamecfg", "perf", "advisor", "raw"];
let settingsSub = localStorage.getItem("scc-sub") || "general";
if (SUBS.includes(activeTab) && activeTab !== "general") { settingsSub = activeTab; activeTab = "settings"; }
const view = () => (activeTab === "settings" ? settingsSub : activeTab);   // what's on screen
// Opened on a paired phone (phone.py)? Then this page is only the Ship tab: the phone's server sends nothing else.
const PHONE = !["127.0.0.1", "localhost"].includes(location.hostname);
if (PHONE) { activeTab = "ship"; document.documentElement.classList.add("phone"); }
let lastAlertNames = new Set();

// Settings > General shows one section at a time (index.html: .set-pane), or everything that matches the search box.
function showSettings(name) {
  const box = $("#sub-general"), panes = $$(".set-pane"), words = $("#set-find").value.trim().toLowerCase().split(/\s+/).filter(Boolean);
  if (!panes.some((p) => p.dataset.pane === name)) name = "look";
  localStorage.setItem("scc-set", name);
  $$("#set-nav button").forEach((b) => b.classList.toggle("active", !words.length && b.dataset.set === name));
  const hit = (el) => { const t = el.textContent.toLowerCase(); return words.every((w) => t.includes(w)); };
  let any = false;
  for (const p of panes) {
    let inPane = false;
    for (const c of p.querySelectorAll(".card")) {
      const rows = [...c.querySelectorAll(".set")], found = words.length && !hit(c.querySelector("h2")) ? rows.filter(hit) : rows;
      const some = found.length < rows.length && found.length > 0, show = !words.length || hit(c);
      rows.forEach((r) => r.classList.toggle("nohit", some && !found.includes(r)));
      c.classList.toggle("some", some); c.hidden = !show; inPane = inPane || show;
    }
    p.classList.toggle("active", words.length ? inPane : p.dataset.pane === name);
    any = any || inPane;
  }
  $("#set-none").hidden = any;
}
$("#set-nav").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) { $("#set-find").value = ""; showSettings(b.dataset.set); } });
$("#set-find").addEventListener("input", () => showSettings(localStorage.getItem("scc-set")));
showSettings(localStorage.getItem("scc-set"));

// ------------------------------------------------------------------ tabs
// The app is told which tab is open: the Mining tab's screen reader only runs while it is. Told again after a reconnect.
const PAGE_ID = Math.random().toString(36).slice(2) + Date.now().toString(36);
const tellTab = () => { if (!PHONE) fetch("/api/page", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ page: PAGE_ID, tab: activeTab }) }).catch(() => {}); };
function showTab(name) {
  if (PHONE) name = "ship";
  if (SUBS.includes(name)) { settingsSub = name; name = "settings"; }   // e.g. showTab("perf")
  if (name === "gamecfg" || (name === "settings" && settingsSub === "gamecfg")) ucfg = null;   // fresh USER.cfg status
  activeTab = name;
  localStorage.setItem("scc-sub", settingsSub);
  $$("#settings-tabs button").forEach((b) => b.classList.toggle("active", b.dataset.sub === settingsSub));
  $$(".subtab").forEach((t) => t.classList.toggle("active", t.id === "sub-" + settingsSub));
  localStorage.setItem("scc-tab", name);
  $$("#tabs button").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
  $$(".tab").forEach((t) => t.classList.toggle("active", t.id === "tab-" + name));
  lastChart = 0;
  tellTab();
  render();
}
$("#tabs").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) showTab(b.dataset.tab); });
$("#settings-tabs").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) showTab(b.dataset.sub); });

// ----------------------------------------------------------------- theme
// Light, dark, OLED (true black) or "auto" (follow Windows' light / dark setting). Kept per browser (localStorage),
// so a paired phone with an OLED screen can use OLED while the PC stays dark.
const THEMES = { auto: "Follow Windows", dark: "Dark", oled: "OLED dark (true black)", light: "Light" };
const THEME_BG = { dark: "#0A0F14", oled: "#000000", light: "#F3F7FA" };
const sysDark = window.matchMedia ? matchMedia("(prefers-color-scheme: dark)") : null;
let themeChoice = THEMES[localStorage.getItem("scc-theme")] ? localStorage.getItem("scc-theme") : "dark";
function applyTheme() {
  const t = themeChoice === "auto" ? (sysDark && !sysDark.matches ? "light" : "dark") : themeChoice;
  document.documentElement.dataset.theme = t;
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.content = THEME_BG[t];
  const btn = $("#theme-btn");
  if (btn) btn.title = `Theme: ${THEMES[themeChoice]} (click for the next one; all choices in Settings > General)`;
  const sel = $("#set-theme");
  if (sel && sel.value !== themeChoice) sel.value = themeChoice;
  lastChart = 0; if (S) renderPerf();
}
function setTheme(t) { themeChoice = THEMES[t] ? t : "dark"; localStorage.setItem("scc-theme", themeChoice); applyTheme(); }
if (sysDark && sysDark.addEventListener) sysDark.addEventListener("change", () => { if (themeChoice === "auto") applyTheme(); });
const THEME_CYCLE = ["dark", "oled", "light"];
$("#theme-btn").onclick = () => {
  const i = THEME_CYCLE.indexOf(themeChoice);
  setTheme(THEME_CYCLE[(i + 1) % THEME_CYCLE.length]);
  toast(`Theme: ${THEMES[themeChoice]}`);
};

// ------------------------------------------------------------------- sse
function connect() {
  if (new URLSearchParams(location.search).has("static")) {  // one-shot snapshot (screenshots / debugging)
    fetch("/api/bootstrap").then((r) => r.json()).then(applyBootstrap);
    return;
  }
  const es = new EventSource(PHONE ? "/events" : `/events?page=${PAGE_ID}`);
  es.addEventListener("bootstrap", (e) => {
    const b = JSON.parse(e.data);
    // Reconnected to a different DataLink (an update, or a rebuild with the same version)? Reload to get its page.
    const build = `${b.app.version}/${b.app.build || ""}`;
    if (loadedBuild && build !== loadedBuild) { location.reload(); return; }
    loadedBuild = build;
    loadedVersion = b.app.version;
    applyBootstrap(b);
    tellTab();
  });
  es.addEventListener("phone", (e) => {   // a phone: the Ship tab's settings changed on the PC
    if (!S) return;
    S.settings = { ...S.settings, ...JSON.parse(e.data).settings };
    if (visible()) renderShip();
  });
  es.addEventListener("state", (e) => { S = JSON.parse(e.data); if (visible()) { render(); renderStatus(); } });
  es.addEventListener("sample", (e) => {
    const s = JSON.parse(e.data);
    samples.push(s); if (samples.length > 1800) samples.splice(0, samples.length - 1800);
    if (S) { S.game.running = true; S.game.cpu = s.cpu; S.game.ram_mb = s.ram_mb; }
    if (visible()) { renderStatus(); if (view() === "perf") renderPerf(); }
  });
  es.addEventListener("event", (e) => {
    const it = JSON.parse(e.data);
    feed.push(it); if (feed.length > 600) feed.shift();
    if (it.alert) onAlert(it);
    else if (it.sev === "bad" || it.sev === "good") toast(it.title, it.sev);
    if (activeTab === "overview" && visible()) renderFeed(true);
  });
  es.addEventListener("tm", (e) => {     // game telemetry, up to 4 times a second (in a ship) while it changes
    if (!S) return;
    S.telemetry = JSON.parse(e.data);
    shipTrack();
    tmNotices(S.telemetry);
    tmCallouts(S.telemetry);
    ownAlerts(S.telemetry);
    quantumGuide(S.telemetry);
    planetGuide(S.telemetry);
    ghostTick(S.telemetry);
    stMoments(S.telemetry);
    if (!visible()) return;
    if (activeTab === "overview") renderTelemetry();
    else if (activeTab === "ship") renderShip();
    else if (activeTab === "me") drawYouHud();
    else if (view() === "general") renderTmSettings();
    else if (view() === "perf") renderDiag();
  });
  es.addEventListener("landing", (e) => onLanding(e));      // live.js, loaded after this file
  es.addEventListener("voice", (e) => onVoice(e));
  es.addEventListener("ship_says", (e) => onShipSays(e));
  es.addEventListener("medal", (e) => onMedal(e));
  es.addEventListener("memory", (e) => { const m = JSON.parse(e.data); toast(m.text, "bad"); if (S && S.settings.tm_voice) say(m.text); else chime(false); });
  es.addEventListener("raw", (e) => {
    raw.push(...JSON.parse(e.data)); if (raw.length > 1500) raw = raw.slice(-1500);
    if (view() === "raw" && visible()) renderRaw();
  });
  es.onerror = () => {
    setConn(false);
    // Browsers retry on their own, but give up for good on some errors - then retry ourselves,
    // so a tab left open always comes back when DataLink starts again.
    if (es.readyState === EventSource.CLOSED) { es.close(); setTimeout(connect, 3000); }
  };
  es.onopen = () => setConn(true);
}
let loadedVersion = null;
let loadedBuild = null;
const verLess = (a, b) => { const x = String(a).split(".").map(Number), y = String(b).split(".").map(Number);
  for (let i = 0; i < Math.max(x.length, y.length); i++) { if ((x[i] || 0) !== (y[i] || 0)) return (x[i] || 0) < (y[i] || 0); } return false; };
function applyBootstrap(b) {
  S = b.state; feed = b.feed || []; raw = b.raw || []; samples = b.samples || [];
  $("#ver").textContent = "v" + b.app.version;
  if (b.installs) renderInstalls(b.installs);
  setConn(true);
  renderAll();
}
function setConn(ok) { const p = $("#st-conn"); p.textContent = ok ? "live" : "reconnecting..."; p.className = "pill " + (ok ? "good" : "bad"); }

// ---------------------------------------------------------------- alerts
let audioCtx = null;
// ------------------------------------------------------------------ volume (top bar): this app's sounds only, kept per browser
// Every sound goes through speaker(ctx) instead of straight to the PC, so a change is heard at once, also mid-sentence.
const vol = { v: Math.max(0, Math.min(150, Number(localStorage.getItem("scdl-vol") ?? 100) || 0)), mute: localStorage.getItem("scdl-mute") === "1", out: new Map() };
const volGain = () => (vol.mute ? 0 : (vol.v / 100) ** 1.6);        // ears don't hear in straight lines
function speaker(ctx) {
  if (!vol.out.has(ctx)) {
    const g = ctx.createGain(), lim = ctx.createDynamicsCompressor();
    lim.threshold.value = -2; lim.knee.value = 0; lim.ratio.value = 20; lim.attack.value = 0.002; lim.release.value = 0.1;       // above 100% it gets louder, not distorted
    g.gain.value = volGain(); g.connect(lim).connect(ctx.destination); vol.out.set(ctx, g);
  }
  return vol.out.get(ctx);
}
// Browsers keep a page silent until you click in it, also after it reloads itself. So the first click or key wakes every sound output,
// not only the one that button uses: otherwise the mute button beeps while the ship's voice waits, unheard.
function wakeSound() { for (const c of vol.out.keys()) if (c.state === "suspended") c.resume().catch(() => { /* closed meanwhile */ }); }
for (const t of ["pointerdown", "keydown"]) window.addEventListener(t, wakeSound, { capture: true, passive: true });
// Another headset, or a screen with speakers that slept: an old output can go on playing into nothing. Start with new ones.
function newSound() {
  for (const c of vol.out.keys()) c.close().catch(() => { /* closed already */ });
  vol.out.clear(); audioCtx = null;
  if (typeof svDropAudio === "function") svDropAudio();
}
if (navigator.mediaDevices) navigator.mediaDevices.addEventListener("devicechange", newSound);
function setVolume(v, mute) {
  vol.v = Math.max(0, Math.min(150, Math.round(v))); vol.mute = mute;
  localStorage.setItem("scdl-vol", vol.v); localStorage.setItem("scdl-mute", mute ? "1" : "0");
  drawVolume();
  if (mute && window.speechSynthesis) speechSynthesis.cancel();      // the browser's own voice can't be turned down while it talks
}
function drawVolume() {
  for (const [c, g] of vol.out) g.gain.setTargetAtTime(volGain(), c.currentTime, 0.02);
  const off = vol.mute || !vol.v, b = $("#vol-mute");
  $("#vol").value = vol.v; $("#vol").setAttribute("aria-valuetext", vol.mute ? "muted" : `${vol.v}%`);
  $("#vol-box").classList.toggle("off", off); b.setAttribute("aria-pressed", String(vol.mute));
  b.title = vol.mute ? "Sound is off. Click to turn it on" : "Mute DataLink's voices and sounds";
  $("#vol-box").title = `Volume ${vol.mute ? "off" : `${vol.v}%`}. Only this app's voices and sounds, in this browser`;
}
function volBlip() {        // so you hear how loud it is
  if (vol.mute || !vol.v) return;
  try {
    audioCtx = audioCtx || new AudioContext(); if (audioCtx.state === "suspended") audioCtx.resume();
    const o = audioCtx.createOscillator(), g = audioCtx.createGain(), t = audioCtx.currentTime;
    o.type = "sine"; o.frequency.value = 660; g.gain.setValueAtTime(0.16, t); g.gain.exponentialRampToValueAtTime(0.0001, t + 0.14);
    o.connect(g).connect(speaker(audioCtx)); o.start(); o.stop(t + 0.15);
  } catch (_) { /* no sound device */ }
}
$("#vol").oninput = (e) => setVolume(+e.target.value, false);
$("#vol").onchange = volBlip;
$("#vol-mute").onclick = () => { setVolume(vol.v || 50, !(vol.mute || !vol.v)); volBlip(); };
$("#vol-down").onclick = () => { setVolume(vol.v - 10, vol.mute); volBlip(); };
$("#vol-up").onclick = () => { setVolume(vol.v + 10, false); volBlip(); };
window.addEventListener("storage", (e) => { if (e.key === "scdl-vol" || e.key === "scdl-mute") { vol.v = Number(localStorage.getItem("scdl-vol") ?? 100); vol.mute = localStorage.getItem("scdl-mute") === "1"; drawVolume(); } });       // another tab
drawVolume();

function beep(hostile) {
  if (!S || !S.settings.alert_sound) return;
  try {
    audioCtx = audioCtx || new AudioContext();
    const o = audioCtx.createOscillator(), g = audioCtx.createGain();
    o.type = "square"; o.frequency.value = hostile ? 880 : 620;
    g.gain.setValueAtTime(0.06, audioCtx.currentTime);
    g.gain.exponentialRampToValueAtTime(0.0001, audioCtx.currentTime + 0.35);
    o.connect(g).connect(speaker(audioCtx)); o.start(); o.stop(audioCtx.currentTime + 0.36);
  } catch (_) { /* audio blocked until user interacts */ }
}
function onAlert(it) {
  toast(it.title + (it.detail ? ` - ${it.detail}` : ""), it.sev === "bad" ? "bad" : it.sev === "good" ? "good" : "warn");
  beep(it.sev === "bad");
}
function toast(text, sev = "info") {
  const el = document.createElement("div");
  el.className = "toast " + sev; el.textContent = text;
  $("#toasts").appendChild(el);
  setTimeout(() => el.remove(), 6000);
  while ($("#toasts").children.length > 5) $("#toasts").firstChild.remove();
}

// ---------------------------------------------------------------- render
function renderAll() { if (PHONE) { if (S) renderShip(); return; } renderStatus(); render(); renderFeed(); renderRaw(); }
// Hidden tab (minimised / another tab in front): nothing is drawn; catch up once when it shows again.
document.addEventListener("visibilitychange", () => { if (visible() && S) { lastChart = 0; renderAll(); } });
// A page can be the first thing drawn after a refresh, so wait until every script is there.
document.addEventListener("DOMContentLoaded", () => { if (S) renderAll(); });
function render() {
  if (!S || document.readyState === "loading") return;
  liveSettings();
  renderGroupBadge();
  renderHistory();
  ({ group: renderGroup, overview: renderOverview, ship: renderShip, combat: renderCombat, servers: renderServers, economy: renderEconomy, blueprints: () => { renderBlueprints(); renderBpBook(); },
     perf: renderPerf, mining: renderMining, raw: renderRaw, general: renderSettings, history: renderSettings,
     shipvoice: () => { if (!SV) loadShipVoice(); else drawShipVoice(); if (!ST) loadStudio(); else drawStudio(); },
     gamecfg: () => { if (ucfg === null) loadUcfg(); },
     advisor: () => { if (adv === undefined) loadAdvisor(); },
     clips: () => renderClips(S.settings), replay: renderReplay, ask: renderAsk, shipyard: renderShipyard,
     industry: () => renderIndustry(), quantum: () => renderQuantum(), career: () => renderCareer(), planets: () => renderPlanets(), standing: () => renderStanding(), me: () => renderYou() }[view()] || (() => {}))();
}

// The Ask tab's AI helper (ai.js, WebLLM) is a separate module, loaded the first time the tab is opened: its library
// is large and most people never open it. Not on a phone (no WebGPU over plain http, and the phone gets the Ship tab).
let askMod = null;
function renderAsk() {
  if (PHONE) return;
  if (!askMod) {
    askMod = import("/static/ai.js").then((m) => { m.init({ $, html, esc, post, toast }); return m; })
      .catch((e) => { html("#ai-setup", `<p class="bad-text">The AI helper couldn't start: ${esc(e.message)}</p>`); askMod = null; });
  } else askMod.then((m) => m && m.show());
}

// The Shipyard tab (shipyard.js) is loaded the first time it's opened: its data file is a few MB.
let yardMod = null;
function renderShipyard() {
  if (PHONE) return;
  if (!yardMod) {
    yardMod = import("/static/shipyard.js").then((m) => { m.init({ $, html, esc, post, toast }); return m; })
      .catch((e) => { html("#sy-main", `<p class="bad-text">The shipyard couldn't start: ${esc(e.message)}</p>`); yardMod = null; });
  }
}

function renderStatus() {
  if (!S) return;
  $("#top-clip").hidden = !(S.clips && S.clips.buffer_on);   // only while OBS's replay buffer is recording
  const g = $("#st-game");
  g.textContent = S.game.running ? `game: running${S.game.ram_mb ? ` · ${(S.game.ram_mb / 1024).toFixed(1)} GB` : ""}` : "game: not running";
  g.className = "pill " + (S.game.running ? "good" : "");
  const cur = S.servers && S.servers.current;
  const sp = $("#st-server");
  sp.textContent = cur ? `server: ${cur.name ? `"${cur.name}" ` : ""}${cur.short} (${cur.region_label})${cur.name ? "" : " · NAME?"}${cur.visited_today ? ` · been here ${cur.visited_today}x this session` : " · new this session"}` : "server: -";
  $("#srv-badge").textContent = cur && !cur.name ? "?" : "";
  sp.className = "pill " + (cur ? (cur.visited_today ? "warn" : "good") : "");
  const L = S.location;
  const sc = S.ships && S.ships.current;
  const shipTxt = sc ? (sc.confirmed ? "flying " : "ship: ") + sc.ship : L.ship ? "in " + L.ship : null;
  const loc = [L.jurisdiction, shipTxt].filter(Boolean).join(" · ") || "-";
  const lp = $("#st-loc");
  lp.textContent = `location: ${loc}${L.armistice === true ? " · armistice" : L.armistice === false ? " · COMBAT ZONE" : ""}`;
  lp.className = "pill " + (L.armistice === false ? "warn" : "");
}

function tile(label, value, sub = "") {
  return `<div class="tile"><div class="label">${esc(label)}</div><div class="value">${value}</div><div class="sub">${esc(sub)}</div></div>`;
}

function renderOverview() {
  const my = S.my, eco = S.economy;
  html("#tiles", [
    tile("Ships destroyed (all)", fmtN(S.combat.kills.filter((k) => k.full).length), `${fmtN(S.combat.kills.length)} destruction events`),
    tile("Your ship kills", fmtN(my.kills || 0), `${fmtN(my.pvp_kills || 0)} PvP · ${fmtN(my.pve_kills || 0)} PvE · ${fmtN(my.disables || 0)} disabled`),
    tile("Your deaths", fmtN(my.deaths || 0), `${fmtN(my.foot_deaths || 0)} on foot · ${fmtN(my.downs || 0)} downed · ${fmtN(my.injuries || 0)} injuries · ${fmtN(my.ships_lost || 0)} ships lost`),
    tile("Spent", fmtN(eco.spent), "aUEC in shops"),
    tile("Received", fmtN(eco.received + eco.payouts), `transfers + payouts${eco.sent ? " · " + fmtN(eco.sent) + " sent" : ""}`),
    tile("Contracts done", fmtN(eco.contracts_done), `+${fmtN(eco.rep)} rep`),
    tile("Blueprints", fmtN(S.blueprints.session.length), `${fmtN(S.blueprints.all.length)} all-time`),
  ].join(""));
  renderTelemetry();
}

// ----------------------------------------------------------------- game telemetry (telemetry.py, 5.0+, local only)
const TM_WORD = { on_foot: "on foot", eva: "EVA", seated: "seated", in_game: "in game", front_end: "main menu",
  loading: "loading", nav: "NAV", navigation: "NAV", scm: "SCM", stealth: "stealth", traveling: "traveling",
  aligning: "aligning", idle: "ready", cooldown: "cooling down", off: "off", quantum_navigation: "quantum",
  major_flashing: "major", major_on: "major", minor_flashing: "minor", minor_on: "minor" };
const tmWord = (w) => (w == null ? "" : TM_WORD[w] || String(w).replace(/_/g, " "));
const pct = (v) => (v == null ? "-" : `${v}%`);
const fmtEta = (s) => (s == null ? "" : s >= 60 ? `${Math.floor(s / 60)}m ${String(s % 60).padStart(2, "0")}s` : `${s}s`);
// ------------------------------------------------- game notices (telemetry): what the game sends no event for
// Pop-ups when the tracked contract, an objective, your CrimeStat, your location or the armistice zone changes.
// The same idea as CIG's Telemetry Viewer: each rule compares values, so a repeated frame changes nothing, and what's
// already there when the app connects isn't announced. Display only: nothing here sends anything to the game.
const shape = (t) => String(t || "").replace(/\d+/g, "#");     // "1/5 boxes" and "2/5 boxes" are the same objective
let tmN = null;      // what the last frame showed: {c: contract, crime, where, arm, warned}
function chime(good) {
  if (!S || !S.settings.tm_notice_sound) return;
  try {
    audioCtx = audioCtx || new AudioContext();
    const o = audioCtx.createOscillator(), g = audioCtx.createGain();
    o.type = "sine"; o.frequency.setValueAtTime(good ? 660 : 520, audioCtx.currentTime);
    o.frequency.linearRampToValueAtTime(good ? 990 : 390, audioCtx.currentTime + 0.18);
    g.gain.setValueAtTime(0.05, audioCtx.currentTime); g.gain.exponentialRampToValueAtTime(0.0001, audioCtx.currentTime + 0.3);
    o.connect(g).connect(speaker(audioCtx)); o.start(); o.stop(audioCtx.currentTime + 0.31);
  } catch (_) { /* audio blocked until the page is clicked once */ }
}
function notice(text, sev = "info") {
  if (!S || S.settings.tm_notices === false) return;
  toast(text, sev);
  if (S.settings.tm_voice) say(text); else chime(sev !== "bad" && sev !== "warn");
}
// Spoken callouts: the browser's own speech, on this PC or the paired phone. Nothing leaves the device, and nothing
// here sends anything to the game (advisory only, like the pop-ups).
function say(text) {
  if (!S || !S.settings.tm_voice) return;
  if (shipSay(text) || !window.speechSynthesis) return;            // in your ship's voice, when it has one (shipvoice.js)
  try { const u = new SpeechSynthesisUtterance(text); u.rate = 1.05; u.volume = Math.min(1, volGain()); speechSynthesis.speak(u); } catch (_) { /* no voices */ }
}
// Ground proximity, like an aircraft's GPWS: time to impact = height above the ground / sink rate. 2 = PULL UP,
// 1 = TERRAIN, 0 = clear. Quiet when landed, in quantum, with no ground reading, or on a gear-down landing approach.
function gpws(sh) {
  const h = sh ? sh.ralt ?? sh.hgt : null;        // hgt: worked out from the altitude while the game sends no height
  if (!sh || sh.landed || h == null || sh.vsi == null || sh.vsi >= -2) return 0;
  if (sh.qt && ["aligning", "traveling"].includes(sh.qt.state)) return 0;
  const gear = sh.gear === "deployed" || sh.gear === "deploying", tti = h / -sh.vsi;
  if (gear && sh.vsi > -15) return 0;
  const left = brakeIn(sh);                       // live.js: knows how hard this ship can brake? Then warn by that
  if (left != null) return left < limit("brake_now") ? 2 : left < limit("brake_warn") ? 1 : 0;
  if (tti < 4 && h < 2000) return 2;
  if (tti < 8 && h < 4000) return 1;
  return 0;
}
let gpwsLvl = 0, gpwsSaid = 0, fuelSaid = null, farSaid = null;
function tmCallouts(T) {
  const v = T && T.live ? T.view : null, sh = v && v.ship;
  const now = Date.now();
  learnBrake(sh, now); learnThrust(sh, now);
  const L = S.settings.tm_gpws === false ? 0 : gpws(sh);
  if (L === 2 && now - gpwsSaid > 2500) { say("Pull up"); gpwsSaid = now; }
  else if (L === 1 && gpwsLvl === 0) say("Terrain");
  gpwsLvl = L;
  // hydrogen at this burn: one callout at 10 and one at 5 minutes, once the tank is half empty
  const m = sh ? sh.fuel_h_min : null;
  if (!sh || (m != null && m > 15)) fuelSaid = null;
  if (m != null && sh.fuel_h <= 50) for (const t of [5, 10]) if (m <= t && (fuelSaid == null || fuelSaid > t)) {
    fuelSaid = t; notice(`About ${m} minute${m === 1 ? "" : "s"} of hydrogen left at this burn`, "warn"); break;
  }
  // a jump longer than the tank, going by what this ship used on your own jumps
  const Q = sh && sh.qt, far = Q && Q.state === "aligning" && Q.km != null && sh.qt_range != null && Q.km / 1e6 > sh.qt_range ? qtDest(Q) || "far" : null;
  if (far && far !== farSaid) notice(`That's ${(Q.km / 1e6).toFixed(1)} Gm, and your quantum fuel lasts about ${sh.qt_range} Gm`, "warn");
  farSaid = far;
  calloutsSpoken(sh, L, now);
}
// More spoken callouts (Settings > General, under "say the pop-ups and warnings out loud"): landing, combat and
// quantum. Each one fires when a value crosses a line, once, and resets when the value goes back; a repeated frame
// says nothing. Spoken only (the browser's voice): nothing here sends anything to the game.
const LAND_CALLS = [500, 100, 50, 20, 10];          // m above the ground, said on the way down
let CO = null;                                       // what the last frame showed, per callout
function calloutsSpoken(sh, gpwsLevel, now) {
  const st = (S && S.settings) || {};
  if (!sh || !st.tm_voice) { CO = null; return; }
  const first = !CO || CO.ship !== sh.name;
  if (first) CO = { ship: sh.name, said: {} };
  const once = (k, text, gap = 0) => { if (gap ? now - (CO.said[k] || 0) > gap : !CO.said[k]) { CO.said[k] = now; if (!first) say(text); } };
  const clear = (k) => { delete CO.said[k]; };
  // landing: height above the ground on the way down, "check gear" and "sink rate" (GPWS takes over when it's worse)
  const inQt = sh.qt && ["spooling", "aligning", "traveling"].includes(sh.qt.state);
  if (st.tm_voice_land !== false && !inQt) {
    const h = sh.ralt, down = sh.vsi != null && sh.vsi < -0.5, gearDown = sh.gear === "deployed" || sh.gear === "deploying";
    if (sh.landed) { if (CO.wasFlying) once("landed", "Touchdown"); CO.wasFlying = false; CO.hLine = null; }
    else if (h != null) {
      CO.wasFlying = true; clear("landed");
      if (h > 700) { CO.hLine = null; clear("gear"); }
      if (down && h < 600 && (sh.speed == null || sh.speed < 200) && !gpwsLevel) {
        const t = LAND_CALLS.find((x, i) => h <= x && (CO.hLine == null || CO.hLine > x) && (i === LAND_CALLS.length - 1 || h > LAND_CALLS[i + 1]));
        if (t != null) { CO.hLine = t; if (!first) say(String(t)); }
        if (h < limit("gear_height") && sh.gear === "retracted" && (sh.speed == null || sh.speed < 60)) once("gear", "Check gear");
        if (h < 100 && gearDown && sh.vsi < -limit("sink")) once("sink", "Sink rate", 3000);
      }
      if (CO.hLine != null && h > CO.hLine * 1.5) CO.hLine = [...LAND_CALLS].reverse().find((x) => h <= x) ?? null;   // climbed back up
    }
  }
  // combat: shields and hull crossing their lines, a missile lock warning, shields switched off
  if (st.tm_voice_combat !== false) {
    // each line is said once on the way down and again only after the value has come back 10 points above it
    const lineCall = (k, v, lines, words) => {
      if (v == null) return;
      const A = CO[k] || (CO[k] = {});
      let spoke = false;
      for (const t of lines) {               // most severe first
        if (v <= t && !A[t]) { A[t] = true; if (!first && !spoke) { say(words[t]); spoke = true; } }
        else if (v > t + 10) A[t] = false;
      }
    };
    const sd = limit("shields_down"), sl = limit("shields_low"), hc = limit("hull_critical"), hh = limit("hull_half");
    lineCall("shld", sh.shields_nav ? null : sh.shields, [sd, sl], { [sl]: "Shields low", [sd]: "Shields down" });
    lineCall("hull", sh.health, [hc, hh], { [hh]: hh === 50 ? "Hull at fifty percent" : `Hull at ${hh} percent`, [hc]: "Hull critical" });
    const misl = !!(sh.warn && sh.warn.misl);
    if (misl) once("misl", "Missile", 6000); else clear("misl");
    const off = (sh.power_off || []).some((p) => p.startsWith("shield"));
    if (off && !sh.shields_nav && sh.shields != null) once("shoff", "Shields powered off"); else if (!off) clear("shoff");
  }
  // quantum: ready to jump, arriving, arrived
  if (st.tm_voice_qt !== false && sh.qt) {
    const q = sh.qt, was = CO.qt;
    if (q.state === "aligning" && q.spool >= 100 && q.cal >= 100) once("qready", "Quantum ready");
    else if (q.state !== "aligning") clear("qready");
    if (q.state === "traveling" && q.eta != null && q.eta <= 10) once("qarr", "Arriving");
    if (was === "traveling" && q.state !== "traveling" && !first) say("Quantum travel complete");
    if (q.state !== "traveling") clear("qarr");
    CO.qt = q.state;
  }
}
// What's hitting you and from where (hits.py): ballistic rounds hurt the hull through the shields, energy fire drains
// the shields first, and with the shields down everything lands on the hull.
const HIT_NAME = { ballistic: "BALLISTIC FIRE", energy: "ENERGY FIRE", hull: "HULL HITS" };
const HIT_TIP = { ballistic: "the hull is hit with the shields up: ballistic rounds (or a collision); shields won't stop it",
  energy: "the shields are draining and holding the hull", hull: "the shields are down: every hit lands on the hull" };
const hitText = (h) => (h ? `${HIT_NAME[h.kind].toLowerCase()}${h.from ? ` from the ${h.from}` : ""}` : "");
const fuelLeft = (sh) => (sh && sh.fuel_h_min != null ? `~${sh.fuel_h_min} min at this burn` : "");
function tmNotices(T) {
  const v = T && T.live ? T.view : null, me = v && v.me;
  if (!me) { tmN = null; return; }         // menu, loading, disconnected: start over without announcing
  const first = !tmN, n = tmN || { warned: {} };
  // A new revision whose details haven't arrived yet carries no "contract": keep the last one until they do.
  const c = v.contract || null, pending = !c && !!v.contract_pending;
  if (!first && !pending) {
    const was = n.c;
    if (c && (!was || was.id !== c.id)) notice(`New contract: ${c.title}${c.giver ? ` (from ${c.giver})` : ""}`);
    else if (c && was) {
      if (c.done > was.done) notice(`Objective complete: ${was.objective || c.title} (${Math.min(c.done, c.total)} of ${c.total})`, "good");
      if (c.objective && shape(c.objective) !== shape(was.objective)) notice(`New objective: ${c.objective}`, "warn");
    } else if (!c && was) {
      const done = was.total > 0 && was.done >= was.total;     // the game doesn't say whether it failed or was dropped
      notice(done ? `Contract complete: ${was.title}` : `Contract ended: ${was.title}`, done ? "good" : "info");
    }
  }
  if (c && c.ends) {
    const left = (c.ends - Date.now()) / 60000;
    for (const m of [5, 1]) {
      const k = `${c.id}:${m}`;
      if (left <= m && left > 0 && !n.warned[k]) { n.warned[k] = true; if (!first) notice(`${c.title}: ${m === 1 ? "1 minute" : "5 minutes"} left`, "warn"); }
    }
  }
  if (!pending) n.c = c;
  // CrimeStat
  if (n.crime != null && me.crime !== n.crime)
    notice(me.crime > n.crime ? `CrimeStat raised to ${me.crime}` : me.crime ? `CrimeStat lowered to ${me.crime}` : "CrimeStat cleared",
      me.crime > n.crime ? "bad" : "good");
  n.crime = me.crime;
  // Location: entering a deeper or a different place announces it; moving up the chain (leaving a station) doesn't.
  const w = me.where || [];
  if (w.length) {
    const b = n.where;
    if (b && w[w.length - 1] !== b[b.length - 1] && w.length >= b.length)
      notice(`Entered ${w[w.length - 1]}${w.length > 1 ? ` · ${w[w.length - 2]}` : ""}`);
    n.where = w;
  }
  if (n.arm != null && me.armistice !== n.arm) notice(me.armistice ? "Entering an armistice zone" : "Leaving the armistice zone", me.armistice ? "good" : "warn");
  n.arm = me.armistice;
  tmN = n;
}
// Contract countdown: <span data-cd="unix ms"> ticks every second wherever it's shown (frames don't come that often on foot).
const cdClass = (ms) => (ms - Date.now() < 300000 ? "lv-bad" : ms - Date.now() < 900000 ? "lv-warn" : "");
const cdText = (ms) => { const s = Math.max(0, Math.round((ms - Date.now()) / 1000));
  return s >= 3600 ? `${Math.floor(s / 3600)}h ${String(Math.floor(s / 60) % 60).padStart(2, "0")}m` : `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; };
const cdSpan = (ms) => `<span data-cd="${Number(ms)}" class="${cdClass(ms)}">${cdText(ms)}</span>`;
setInterval(() => {
  for (const el of document.querySelectorAll("[data-cd]")) {
    const ms = +el.dataset.cd, t = cdText(ms), c = cdClass(ms);
    if (el.textContent !== t) el.textContent = t;
    if (el.className !== c) el.className = c;
  }
}, 1000);
// A tile whose subtitle holds markup the caller already escaped (tile() escapes its own).
const tileHtml = (label, value, subHtml) => `<div class="tile"><div class="label">${esc(label)}</div><div class="value">${value}</div><div class="sub">${subHtml}</div></div>`;

// Death card: the clues from your own last 30 s (hits.py death_clues) plus the log's cause when it has one (an
// on-foot death is only written at respawn). Shown on Overview and the Ship tab until dismissed or 30 minutes old.
const DC_KEY = "scdl-death-dismissed";
function logDeathFor(t) {
  const list = (S.combat && S.combat.deaths) || [];
  return list.find((d) => d.kind === "death" && d.ts && Date.parse(d.ts) >= t - 60000 && Date.parse(d.ts) <= t + 900000) || null;
}
function deathCard(T) {
  const D = T && T.death;
  if (!D || Date.now() - D.t > 1800000 || String(D.t) === localStorage.getItem(DC_KEY)) return "";
  const log = PHONE ? null : logDeathFor(D.t), P = D.trail || [];
  const W = 300, H = 60, x = (t) => ((t + 30) / 30) * W, y = (v) => H - 4 - (v / 100) * (H - 8);
  const line = (k, cls) => { let d = "", pen = false;
    for (const p of P) { if (p[k] == null) { pen = false; continue; } d += `${pen ? "L" : "M"}${x(p.t).toFixed(1)},${y(p[k]).toFixed(1)}`; pen = true; }
    return d ? `<path class="fr-l ${cls}" d="${d}"></path>` : ""; };
  const when = new Date(D.t).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  return `<div class="death-card"><div class="dc-head"><b>YOU DIED</b> <span class="muted small">${esc(when)}</span>
      <button class="small-btn ghost" data-dc="${D.t}" title="Hide this card">Dismiss</button></div>
    ${log ? `<div class="dc-log">${esc(log.how)}${log.killer ? ` <span class="muted small">(the game's log)</span>` : ""}</div>` : ""}
    <ul class="dc-clues">${(D.clues || []).map((c) => `<li>${esc(c)}</li>`).join("")}</ul>
    ${P.length > 1 ? `<svg viewBox="0 0 ${W} ${H}" class="dc-svg" preserveAspectRatio="none">${line("hull", "hull")}${line("shld", "shld")}${line("hp", "hp")}</svg>
      <div class="small muted"><span class="fr-key hull"></span>hull <span class="fr-key shld"></span>shields <span class="fr-key hp"></span>your health · the last 30 s</div>` : ""}</div>`;
}
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-dc]");
  if (!b) return;
  localStorage.setItem(DC_KEY, b.dataset.dc);
  html("#tm-death", ""); html("#sh-death", "");
});
function renderTelemetry() {
  const T = S.telemetry, st = S.settings || {};
  const pill = $("#tm-pill");
  if (!T || !T.live || !T.view) {
    pill.textContent = "telemetry off"; pill.className = "pill";
    const why = !st.telemetry_on ? "Turned off in Settings."
      : !st.telemetry_passphrase_set ? "Star Citizen 5.0 can show your ship and character here live. Set it up in Settings > General > Game telemetry."
      : T ? `Telemetry: ${T.status}.` : "";
    html("#tm-body", `<div class="muted small">${esc(why)}</div>`);
    return;
  }
  pill.textContent = "live"; pill.className = "pill good";
  html("#tm-death", deathCard(T));
  const v = T.view, me = v.me || {}, sh = v.ship, p = v.perf, c = v.contract, tiles = [];
  if (sh) {
    tiles.push(tile(sh.name || "Ship", sh.health == null ? "-" : esc(pct(sh.health)),
      `hull${sh.shields != null ? ` · shields ${sh.shields}%${sh.faces && sh.faces.length > 1 ? ` (${sh.faces.join(" / ")})` : ""}` : ""}${sh.mode ? ` · ${tmWord(sh.mode)}` : ""}${sh.hits ? ` · ${hitText(sh.hits)}` : ""}`));
    if (sh.qt && sh.qt.state && sh.qt.state !== "off")
      tiles.push(tile("Quantum", esc(tmWord(sh.qt.state)),
        [qtDest(sh.qt), sh.qt.eta != null ? `ETA ${fmtEta(sh.qt.eta)}` : "", sh.qt.km != null ? `${fmtN(sh.qt.km)} km` : ""].filter(Boolean).join(" · ")));
    tiles.push(tile("Fuel", esc(pct(sh.fuel_h)), `hydrogen${fuelLeft(sh) ? ` ${fuelLeft(sh)}` : ""}${sh.fuel_q != null ? ` · quantum ${sh.fuel_q}%${sh.qt_range != null ? `, about ${sh.qt_range} Gm` : ""}` : ""}${sh.speed != null ? ` · ${fmtN(sh.speed)} m/s` : ""}`));
  }
  if (v.me) {
    tiles.push(tile("You", esc(pct(me.health)), [capTxt(me), `oxygen ${pct(me.oxygen)}`, me.bpm ? `${me.bpm} bpm` : "",
      tmWord(me.on), me.role && me.role !== "pilot" ? tmWord(me.role) : ""].filter(Boolean).join(" · ")));
    const where = (me.where || []);
    tiles.push(tile("Where", esc(where.length ? where[where.length - 1] : "-"),
      [where.slice(0, -1).join(" > "), me.law, me.armistice ? "armistice" : ""].filter(Boolean).join(" · ")));
    if (me.crime) tiles.push(tile("CrimeStat", `<span style="color:var(--bad)">${esc(me.crime)}</span>`, me.law || ""));
    if (me.balance != null) tiles.push(tileHtml("Balance", `<span class="priv">${fmtN(me.balance)}</span>`, "aUEC"));
  }
  const sun = PHONE ? "" : sunTile(); if (sun) tiles.push(sun);
  if (c) tiles.push(tileHtml("Contract", esc(c.total ? `${c.done}/${c.total}` : "tracked"),
    [esc(c.title), esc(c.objective), c.ends ? `ends in ${cdSpan(c.ends)}` : ""].filter(Boolean).join(" · ")));
  if (p) tiles.push(tile("Game FPS", esc(p.fps ?? "-"), [T.diag && T.diag.who !== undefined && T.diag.n >= 5 ? T.diag.verdict : "",
    p.ping != null ? `ping ${p.ping} ms` : "", p.server_fps != null ? `server ${p.server_fps} fps` : "",
    p.shard_name || ""].filter(Boolean).join(" · ")));
  const warn = sh && sh.warn ? Object.entries(sh.warn) : [];
  html("#tm-body", `<div class="tiles" style="margin-bottom:${warn.length ? 8 : 0}px">${tiles.join("")}</div>`
    + (warn.length ? `<div class="small">${warn.map(([k, s]) => `<span class="pill ${s.startsWith("major") ? "bad" : "warn"}">${esc(k.toUpperCase())} ${esc(tmWord(s))}</span>`).join(" ")}</div>` : ""));
}
function renderTmSettings() {
  const st = S.settings, T = S.telemetry;
  $("#set-tm-on").checked = !!st.telemetry_on;
  $("#set-tm-notices").checked = st.tm_notices !== false;
  $("#set-tm-sound").checked = !!st.tm_notice_sound;
  $("#set-tm-voice").checked = !!st.tm_voice;
  $("#set-tm-gpws").checked = st.tm_gpws !== false;
  $("#set-tm-land").checked = st.tm_land_view !== false;
  for (const k of ["land", "combat", "qt"]) { const b = $(`#set-tm-voice-${k}`); b.checked = st[`tm_voice_${k}`] !== false; b.disabled = !st.tm_voice; }
  if (document.activeElement !== $("#set-tm-port")) $("#set-tm-port").value = st.telemetry_port || 2942;
  $("#set-tm-pass").placeholder = st.telemetry_passphrase_set ? "saved - paste a new one to change it" : "paste from the game";
  $("#tm-set-status").textContent = T ? T.status : "";
}

// ----------------------------------------------------------------- Ship tab (telemetry): hull and shields at a glance
const lv = (v) => (v == null ? "" : v >= 60 ? "lv-good" : v >= 30 ? "lv-warn" : "lv-bad");
const WARN_NAME = { misl: "MISSILE", hit: "TAKING HITS", shld: "SHIELDS", pwr: "POWER", thr: "THRUSTERS", wpn: "WEAPONS",
  cool: "COOLING", qdrv: "QUANTUM DRIVE", radr: "RADAR WARNING", prox: "PROXIMITY" };
const WARN_ORDER = Object.keys(WARN_NAME);
const POWER_NAME = { powerplants: "power plant", engines: "engines", weapons: "weapons", coolers: "coolers", life_support: "life support",
  gravity_generators: "gravity", sensors: "radar", shield_generators: "shield generators", shield_emitters: "shield emitters" };
const SH_WINDOW = 10000;   // ms: "-12% in 10 s"
const shHist = { ship: null, hull: [], shld: [] };
// Called on every telemetry message, whatever tab is open, so the Ship tab's "lost in 10 s" is right when it's opened.
function shipTrack() {
  const sh = S.telemetry && S.telemetry.live && S.telemetry.view && S.telemetry.view.ship, now = Date.now();
  if (!sh || sh.name !== shHist.ship) { shHist.hull = []; shHist.shld = []; shHist.ship = sh ? sh.name : null; }
  if (!sh) return;
  for (const [k, v] of [["hull", sh.health], ["shld", sh.shields_nav ? null : sh.shields]]) {
    const h = shHist[k];
    if (v == null) { h.length = 0; continue; }
    const last = h.length ? h[h.length - 1][1] : null;
    if (last !== v) h.push([now, v]);
    if (last != null && v < last) shHist[k + "Hit"] = true;      // flash the gauge on the next draw
  }
}
function shDelta(k, now) {
  const h = shHist[k];
  while (h.length > 1 && now - h[1][0] > SH_WINDOW) h.shift();   // h[0] = the value 10 s ago (or the first seen)
  return h.length > 1 ? h[h.length - 1][1] - h[0][1] : 0;
}
function shGauge(k, v, gaugeId) {
  const g = $(gaugeId), big = $(`#sh-${k}`), bar = $(`#sh-${k}-bar`);
  html(big, v == null ? "-" : `${v}%`);
  const cls = lv(v), w = `${v ?? 0}%`;
  if (big.className !== "big " + cls) big.className = "big " + cls;
  if (bar.className !== cls) bar.className = cls;
  if (bar.style.width !== w) bar.style.width = w;
  const d = shDelta(k, Date.now());
  html(`#sh-${k}-d`, d < 0 ? `<span class="lv-bad">${d}% in the last 10 s</span>` : d > 0 ? `+${d}% in the last 10 s` : "");
  if (shHist[k + "Hit"]) { shHist[k + "Hit"] = false; g.classList.remove("hit"); void g.offsetWidth; g.classList.add("hit"); }
}
// Landing view: on the way down near the ground the Status view leads with what a landing needs (Galaxy-Flight-Deck
// style); it goes away once landed or back above 250 m. Display only.
// shown below limit("land_view") metres above the ground, hidden again 100 m above that
let landView = false;
function approach(sh) {
  const inQt = sh && sh.qt && ["spooling", "aligning", "traveling"].includes(sh.qt.state);
  if (!sh || sh.landed || sh.ralt == null || inQt || (S.settings || {}).tm_land_view === false) return (landView = false);
  if (sh.ralt < limit("land_view") && (sh.speed == null || sh.speed < 150)) landView = true;
  else if (sh.ralt > limit("land_view") + 100) landView = false;
  return landView;
}
const sinkLv = (vsi, gearDown) => (vsi == null || vsi >= -3 ? "lv-good" : vsi > (gearDown ? -8 : -15) ? "lv-warn" : "lv-bad");
function landPanel(sh) {
  const gearDown = sh.gear === "deployed", moving = sh.gear === "deploying" || sh.gear === "retracting";
  const gearCls = gearDown ? "lv-good" : moving ? "lv-warn" : sh.gear ? "lv-bad blink" : "muted";
  const gearTxt = gearDown ? "DOWN" : moving ? "MOVING" : sh.gear ? "UP" : "-";
  const g = (label, big, cls, sub) => `<div class="ship-gauge"><div class="label">${label}</div><div class="big ${cls}">${big}</div><div class="delta muted">${sub}</div></div>`;
  return g("ABOVE GROUND", `${fmtN(sh.ralt)}<small> m</small>`, sh.ralt < 20 ? "lv-warn" : "", sh.alt != null ? `altitude ${fmtN(sh.alt)} m` : "")
    + g("DESCENT", sh.vsi == null ? "-" : `${sh.vsi > 0 ? "+" : ""}${sh.vsi}<small> m/s</small>`, sinkLv(sh.vsi, gearDown || moving), sh.vsi != null && sh.vsi < -0.5 && sh.ralt ? `~${Math.round(sh.ralt / -sh.vsi)} s to the ground` : "")
    + g("GEAR", gearTxt, gearCls, sh.vtol ? `VTOL ${esc(tmWord(sh.vtol))}` : "")
    + g("SPEED", `${fmtN(sh.speed)}<small> m/s</small>`, "", sh.heading != null ? `heading ${String(sh.heading).padStart(3, "0")}&deg;` : "");
}
// A ship from above with its shields around it, like the game's own display. Always the same ship: it shows which side is weak, not what
// you fly. Faces come in the game's order: front, back, left, right (1 = bubble, 2 = front and back, 4 = quadrants).
const SHIP_SHAPE = "M160 74 L167 92 L170 112 L205 142 L207 153 L172 147 L171 158 L183 171 L183 177 L165 173 L160 178 L155 173 L137 177 L137 171 L149 158 L148 147 L113 153 L115 142 L150 112 L153 92 Z";
function shieldShip(sh) {
  const F = sh.faces || [], none = sh.shields == null || sh.shields_nav, hit = sh.hits && sh.hits.from, R = 84;
  // [name, middle of the arc in degrees (0 = ahead), half its width, where its number goes]
  const L = F.length >= 4 ? [["front", 0, 38, 160, 30], ["back", 180, 38, 160, 239], ["left", 270, 38, 63, 133, "end"], ["right", 90, 38, 257, 133, "start"]]
    : F.length === 2 ? [["front", 0, 82, 160, 30], ["back", 180, 82, 160, 239]] : [["bubble", 0, 179.9, 160, 30]];
  const at = (deg) => { const a = deg * Math.PI / 180; return `${(160 + R * Math.sin(a)).toFixed(1)} ${(125 - R * Math.cos(a)).toFixed(1)}`; };
  const arc = (mid, half) => `M${at(mid - half)} A${R} ${R} 0 ${half > 90 ? 1 : 0} 1 ${at(mid + half)}`;
  const say = none ? (sh.shields_nav ? "off while in NAV" : "no shields") : L.map(([n], k) => `${n} ${pct(F.length ? F[k] : sh.shields)}`).join(", ");
  return `<svg class="shield-ship" viewBox="0 0 320 250" role="img" aria-label="Shields: ${esc(say)}">
    <g transform="translate(160 125) scale(1.12) translate(-160 -126)"><path class="hull ${sh.health != null && sh.health < 60 ? lv(sh.health) : ""}" d="${SHIP_SHAPE}"/><path class="canopy" d="M160 96 L164 108 L160 118 L156 108 Z"/></g>
    ${L.map(([n, mid, half, x, y, anchor], k) => {
      const p = none ? null : F.length ? F[k] : sh.shields, on = !none && hit === n;
      return `<g class="${none ? "off" : lv(p)} ${on ? "hit" : ""}"><path class="track" d="${arc(mid, half)}"/>${p ? `<path class="lit" d="${arc(mid, half * Math.max(0.08, Math.min(1, p / 100)))}"/>` : ""}
        ${none ? "" : `<text x="${x}" y="${y}" text-anchor="${anchor || "middle"}">${pct(p)}</text>${on ? `<text class="tag" x="${anchor ? x : 206}" y="${anchor ? y + 17 : y - 4}" text-anchor="${anchor || "start"}">HIT</text>` : ""}`}</g>`; }).join("")}
    ${none ? `<text class="none" x="160" y="239" text-anchor="middle">${esc(say)}</text>` : ""}</svg>`;
}
function renderShip() {
  const T = S.telemetry, st = S.settings || {}, v = T && T.live && T.view, sh = v && v.ship;
  html("#sh-death", deathCard(T));
  const pill = $("#sh-pill");
  pill.textContent = v ? "live" : "telemetry off"; pill.className = "pill " + (v ? "good" : "");
  $("#sh-mfd").hidden = shipView !== "mfd";
  $("#sh-board").hidden = shipView !== "board";
  if (shipView !== "status") $("#sh-self").hidden = true;
  if (shipView === "board") {
    $("#sh-live").hidden = true; $("#sh-ctl").hidden = true; $("#sh-empty").hidden = !!v;
    if (!v) html("#sh-empty", "Waiting for the game's telemetry. You can arrange your board already.");
    $("#sh-name").textContent = sh ? sh.name || "Ship" : "Board"; if (!sh) html("#sh-sub", "");
    renderBoard(v);
    return;
  }
  if (shipView === "mfd") {
    $("#sh-live").hidden = true; $("#sh-ctl").hidden = true; $("#sh-empty").hidden = !!v;
    if (!v) html("#sh-empty", st.telemetry_on ? `Waiting for the game's telemetry (${esc(T ? T.status : "starting")}).` : "Game telemetry is turned off in Settings > General > Game telemetry.");
    $("#sh-name").textContent = sh ? sh.name || "Ship" : "MFD"; if (!sh) html("#sh-sub", "");
    renderMfd(v);
    return;
  }
  if (shipView === "controls") {
    $("#sh-live").hidden = true; $("#sh-empty").hidden = true; $("#sh-ctl").hidden = false;
    if (sh) $("#sh-name").textContent = sh.name || "Ship";
    renderShipControls(v, sh);
    return;
  }
  $("#sh-ctl").hidden = true;
  const meNow = v && v.me;
  $("#sh-self").hidden = !(!sh && meNow);
  if (!sh && meNow) {                    // on foot, EVA or in a seat that isn't a vehicle: your own vitals
    $("#sh-live").hidden = true; $("#sh-empty").hidden = true;
    renderSelf(v);
    return;
  }
  $("#sh-live").hidden = !sh; $("#sh-empty").hidden = !!sh;
  if (!sh) {
    $("#sh-name").textContent = "Ship"; html("#sh-sub", "");
    html("#sh-empty", !v
      ? (!st.telemetry_on ? "Game telemetry is turned off in Settings > General > Game telemetry."
        : !st.telemetry_passphrase_set ? "This tab shows your ship's hull and shields live, from Star Citizen 5.0's game telemetry. Turn on Game Telemetry in the game's options (Comms, FOIP, VR &amp; Head Tracking) and paste its passphrase into Settings > General > Game telemetry."
        : `Waiting for the game's telemetry (${esc(T ? T.status : "starting")}).`)
      : "Not flying right now. Hull, shields and warnings show up here as soon as you take the controls of a ship.");
    return;
  }
  $("#sh-name").textContent = sh.name || "Ship";
  const me = v.me || {};
  html("#sh-sub", esc([sh.maker, sh.mode ? tmWord(sh.mode) + (sh.spooled === false ? " (spooling)" : "") : "",
    me.health != null ? `you ${me.health}% health` : "", me.armistice ? "armistice" : ""].filter(Boolean).join(" · ")));
  // warnings: missile and hits first, big; flashing ones blink like they do in the cockpit
  const warn = sh.warn || {};
  const alerts = WARN_ORDER.filter((k) => warn[k]).map((k) => {
    const s = warn[k], bad = k === "misl" || k === "hit" || s.startsWith("major");
    return `<div class="ship-alert ${bad ? "bad" : ""} ${s.endsWith("flashing") ? "blink" : ""}">${esc(WARN_NAME[k])}</div>`;
  });
  const off = (sh.power_off || []).filter((p) => p.startsWith("shield"));
  if (off.length && !sh.shields_nav && !warn.shld) alerts.push(`<div class="ship-alert">SHIELDS POWERED OFF</div>`);
  const Hh = sh.hits;
  if (Hh) alerts.unshift(`<div class="ship-alert ${Hh.kind === "energy" ? "" : "bad"}" title="${esc(HIT_TIP[Hh.kind])}">${HIT_NAME[Hh.kind]}${Hh.from ? ` · ${Hh.from.toUpperCase()}` : ""}${Hh.kind === "ballistic" ? `<small>through your shields</small>` : Hh.kind === "hull" ? `<small>shields down</small>` : ""}</div>`);
  const G = st.tm_gpws === false ? 0 : gpws(sh);
  if (G) alerts.unshift(`<div class="ship-alert bad ${G === 2 ? "blink" : ""}">${G === 2 ? "PULL UP" : "TERRAIN"}</div>`);
  html("#sh-alerts", alerts.join(""));
  const landing = approach(sh), landBox = $("#sh-land");
  landBox.hidden = !landing;
  if (landing) html(landBox, landPanel(sh));
  shGauge("hull", sh.health, "#sh-hull-g");
  shGauge("shld", sh.shields_nav ? null : sh.shields, "#sh-shld-g");
  if (sh.shields_nav) html("#sh-shld-d", "off while in NAV");
  html("#sh-faces", `<div class="lab">SHIELD FACES</div>${shieldShip(sh)}`);
  const tiles = [];
  if (sh.cm) tiles.push(tile("Countermeasures", `${fmtN(sh.cm.decoy ?? 0)} / ${fmtN(sh.cm.noise ?? 0)}`, "decoys / noise"));
  if (sh.guns && sh.guns[1]) tiles.push(tile("Guns ready", `<span class="${sh.guns[0] < sh.guns[1] ? "lv-warn" : ""}">${sh.guns[0]}/${sh.guns[1]}</span>`, sh.preset || ""));
  if (sh.boost != null) tiles.push(tile("Boost", `<span class="${sh.boost_low ? "lv-bad" : lv(sh.boost)}">${sh.boost}%</span>`, sh.boost_low ? "too low to boost" : "afterburner reserve"));
  if (sh.speed != null) tiles.push(tile("Speed", `${fmtN(sh.speed)}`, `m/s${sh.g != null ? ` · ${sh.g} G` : ""}`));
  tiles.push(tile("Fuel", `<span class="${lv(sh.fuel_h)}">${pct(sh.fuel_h)}</span>`, `hydrogen${fuelLeft(sh) ? ` ${fuelLeft(sh)}` : ""}${sh.fuel_q != null ? ` · quantum ${sh.fuel_q}%${sh.qt_range != null ? `, about ${sh.qt_range} Gm` : ""}` : ""}`));
  if (sh.qt && sh.qt.state && !["off", "idle"].includes(sh.qt.state))
    tiles.push(tile("Quantum", esc(tmWord(sh.qt.state)), [qtDest(sh.qt), sh.qt.eta != null ? `ETA ${fmtEta(sh.qt.eta)}` : ""].filter(Boolean).join(" · ")));
  if ((sh.power_off || []).length) tiles.push(tile("Switched off", `<span class="lv-warn">${sh.power_off.length}</span>`, sh.power_off.map((p) => POWER_NAME[p] || p).join(", ")));
  if (v.perf && v.perf.server_fps != null) tiles.push(tile("Server FPS", `<span class="${v.perf.server_fps < 10 ? "lv-bad" : v.perf.server_fps < 20 ? "lv-warn" : ""}">${v.perf.server_fps}</span>`,
    [v.perf.fps != null ? `you ${v.perf.fps} fps` : "", v.perf.ping != null ? `ping ${v.perf.ping} ms` : ""].filter(Boolean).join(" · ")));
  html("#sh-tiles", tiles.join(""));
}
// --- Your own vitals (on foot / EVA). Thresholds are ours, the game doesn't send any.
// Warning levels from CIG's Star Citizen SDK field catalog (crates/sc-field-catalog/fields.toml, sc-5.0.4), so the
// colours match the Telemetry Viewer and StarDeck: [warning, danger, critical]; "low" trips at or below, "high" at or above.
const CIG_LEVELS = {
  health: { low: [50, 25, 10] }, oxygen: { low: [50, 25, 10] }, fuel: { low: [50, 20] },
  body_temp: { low: [35.5, 35, 34], high: [38, 39, 40] }, ext_temp: { low: [-20], high: [40] }, rad: { high: [0.3, 0.7, 1.5] } };
// -> 0 fine, 1 warning, 2 danger, 3 critical
function cigLevel(k, v) {
  const L = CIG_LEVELS[k]; if (!L || v == null) return 0;
  let n = 0;
  (L.low || []).forEach((t, i) => { if (v <= t) n = Math.max(n, i + 1); });
  (L.high || []).forEach((t, i) => { if (v >= t) n = Math.max(n, i + 1); });
  return n;
}
const cigLv = (k, v) => (v == null ? "" : ["lv-good", "lv-warn", "lv-bad", "lv-bad blink"][cigLevel(k, v)]);
const bodyLv = (t) => cigLv("body_temp", t);
function meAlerts(me) {
  const a = [], add = (txt, bad, blink) => a.push(`<div class="ship-alert ${bad ? "bad" : ""} ${blink ? "blink" : ""}">${txt}</div>`);
  const H = cigLevel("health", me.health), O = cigLevel("oxygen", me.oxygen), R = cigLevel("rad", me.rad);
  if (H >= 2) add("LOW HEALTH", true, H >= 3);
  if (O >= 2) add("LOW OXYGEN", true, O >= 3);
  if (R >= 2) add("RADIATION", true, R >= 3);
  if (me.intox >= 3) add("OVERDOSE", true, true); else if (me.intox === 2) add("INTOXICATED");
  if (cigLevel("body_temp", me.temp) >= 2) add(me.temp >= 38 ? "OVERHEATING" : "TOO COLD", true, cigLevel("body_temp", me.temp) >= 3);
  if (me.thirst != null && me.thirst < 20) add("THIRSTY");
  if (me.hunger != null && me.hunger < 20) add("HUNGRY");
  return a.join("");
}
const capTxt = (me) => (me.health_cap != null ? `max ${me.health_cap}% until treated` : "");
const meGauge = (label, v, sub = "", k = "health") => `<div class="ship-gauge"><div class="label">${label}</div><div class="big ${cigLv(k, v)}">${v == null ? "-" : v + "%"}</div>
  <div class="bar"><i class="${cigLv(k, v)}" style="width:${v ?? 0}%"></i></div><div class="delta muted">${sub}</div></div>`;
function meTiles(me) {
  const t = [];
  t.push(tile("Hydration", `<span class="${lv(me.thirst)}">${pct(me.thirst)}</span>`, me.thirst != null && me.thirst < 20 ? "drink something" : "thirst"));
  t.push(tile("Food", `<span class="${lv(me.hunger)}">${pct(me.hunger)}</span>`, me.hunger != null && me.hunger < 20 ? "eat something" : "hunger"));
  if (me.temp != null) t.push(tile("Body temperature", `<span class="${bodyLv(me.temp)}">${me.temp}&deg;C</span>`, "37 is normal"));
  if (me.bpm) t.push(tile("Heart rate", fmtN(me.bpm), "bpm"));
  if (me.ext_temp != null) t.push(tile("Outside", `<span class="${cigLevel("ext_temp", me.ext_temp) ? "lv-warn" : ""}">${me.ext_temp}&deg;C</span>`, me.breathable ? "air is breathable" : "air not breathable"));
  if (me.rad) t.push(tile("Radiation", `<span class="${cigLv("rad", me.rad)}">${me.rad}</span>`, "exposure rate here"));
  if (me.gravity != null) t.push(tile("Gravity", `${me.gravity} G`, me.pressure != null ? `pressure ${me.pressure} atm` : ""));
  if (me.intox) t.push(tile("Intoxication", `<span class="${me.intox >= 3 ? "lv-bad" : "lv-warn"}">${["sober", "mild", "intoxicated", "overdose"][me.intox] || me.intox}</span>`, ""));
  if (me.crime) t.push(tile("CrimeStat", `<span class="lv-bad">${me.crime}</span>`, me.law || ""));
  return t.join("");
}
// The game sends no destination for a jump to a station (SDK issue #33): say so instead of leaving a gap.
const qtDest = (q) => q.dest || (q.state === "traveling" ? "the game doesn't name this stop" : "");
function renderSelf(v) {
  const me = v.me, drives = me.on === "seated" && me.role === "pilot";   // seated at the controls, yet no vehicle data
  $("#sh-name").textContent = me.on === "eva" ? "EVA" : me.on === "seated" ? "Seated" : "On foot";
  html("#sh-sub", esc([drives ? "the game sends no readings for this vehicle" : "", (me.where || []).slice(-1)[0], me.armistice ? "armistice" : "", me.law].filter(Boolean).join(" · ")));
  html("#me-alerts", meAlerts(me));
  html("#me-gauges", meGauge("HEALTH", me.health, capTxt(me)) + meGauge("BLOOD OXYGEN", me.oxygen, me.breathable === false ? "the air here isn't breathable" : "", "oxygen"));
  const c = v.contract;
  html("#me-tiles", meTiles(me) + (c ? tileHtml("Contract", esc(c.total ? `${c.done}/${c.total}` : "tracked"),
    [esc(c.title), esc(c.objective), c.ends ? `ends in ${cdSpan(c.ends)}` : ""].filter(Boolean).join(" · ")) : ""));
}

// --- MFD view: four screens, each showing a page the player picks (display only; Controls is where buttons act).
const MFD_PAGES = { power: "Power", flight: "Flight / IFCS", weapons: "Weapons", shields: "Shields & hull", nav: "Nav & quantum", landing: "Landing", self: "Self" };
const MFD_KEYS = Object.keys(MFD_PAGES);
let mfdSlots = (() => { try { const x = JSON.parse(localStorage.getItem("scc-mfd")); if (Array.isArray(x) && x.length === 4 && x.every((p) => MFD_PAGES[p])) return x; } catch { /* default */ } return ["shields", "power", "weapons", "flight"]; })();
const ANN_ORDER = [["pwr", "PWR"], ["wpn", "WPN"], ["thr", "THR"], ["shld", "SHLD"], ["cool", "COOL"], ["qdrv", "QDRV"], ["radr", "RADR"], ["prox", "PROX"], ["hit", "HIT"], ["misl", "MISL"]];
const SYS_ORDER = [["powerplants", "Power plant"], ["engines", "Engines"], ["weapons", "Weapons"], ["coolers", "Coolers"], ["life_support", "Life support"],
  ["gravity_generators", "Gravity"], ["sensors", "Radar"], ["shield_generators", "Shield gens"], ["shield_emitters", "Shield emitters"]];
const IFCS_NAME = { coupled: "Coupled", g_safe: "G-safe", esp: "Stick precision", speed_limiter: "Speed limiter", cruise_mode: "Cruise",
  proximity_assist: "Proximity assist", proximity_assist_landing: "Proximity (landing)", stability: "Stability assist",
  gravity_compensation: "Gravity compensation", wind_compensation: "Wind compensation", command_behaviour: "Command behaviour", core: "IFCS core" };
const rows = (list) => `<div class="mfd-rows">${list.filter(Boolean).map(([k, val]) => `<div class="k">${k}</div><div class="v">${val}</div>`).join("")}</div>`;
const onOff = (x) => (x ? `<span class="lv-good">ON</span>` : `<span class="muted">OFF</span>`);
const mfdBar = (p) => `<div class="mfd-bar"><i style="width:${Math.max(0, Math.min(100, p || 0))}%"></i></div>`;
function mfdAnn(sh) {
  const A = sh.ann || {};
  return `<div class="mfd-ann">${ANN_ORDER.map(([k, l]) => { const s = A[k] || "";
    const c = s.startsWith("major") ? "major" : s.startsWith("minor") ? "minor" : s === "nominal" ? "ok" : "";
    return `<span class="${c} ${s.endsWith("flashing") ? "blink" : ""}" title="${esc(tmWord(s) || "no data")}">${l}</span>`; }).join("")}</div>`;
}
const contractRows = (c) => c ? `<div class="mfd-h">CONTRACT</div>` + rows([["Contract", esc(c.title)], c.objective && ["Objective", esc(c.objective)],
  c.total && ["Done", `${c.done} of ${c.total}`], c.ends && ["Time left", cdSpan(c.ends)]]) : "";
const MFD_RENDER = {
  power(v, sh) {
    if (!sh) return null;
    const P = sh.power;
    return `<div class="mfd-h">WARNING PANEL</div>${mfdAnn(sh)}<div class="mfd-h">SYSTEMS</div>` + (P
      ? `<div class="mfd-sys">${SYS_ORDER.map(([k, l]) => `<div class="${P[k] ? "on" : "off"}">${l}<small>${P[k] ? "ON" : "OFF"}</small></div>`).join("")}</div>`
      : `<div class="muted">This vehicle doesn't report its power.</div>`);
  },
  flight(v, sh) {
    if (!sh) return null;
    const I = sh.ifcs || {}, keys = Object.keys(IFCS_NAME).filter((k) => k in I);
    return `<div class="mfd-h">FLIGHT ASSISTS</div>` + (keys.length
      ? rows(keys.map((k) => [IFCS_NAME[k], k === "coupled" ? (I[k] ? `<span class="lv-good">COUPLED</span>` : `<span class="lv-warn">DECOUPLED</span>`) : onOff(I[k])]))
      : `<div class="muted">No flight assists reported.</div>`)
      + `<div class="mfd-h">INSTRUMENTS</div>` + rows([
        ["Speed", sh.speed != null ? `${fmtN(sh.speed)} m/s` : "-"],
        sh.g != null && ["G-force", `${sh.g} G${sh.g_max != null ? ` <span class="muted">· peak ${sh.g_max} G</span>` : ""}`],
        sh.light_amp && ["Night vision", `<span class="lv-good">ON</span>`],
        sh.alt != null && ["Altitude", `${fmtN(sh.alt)} m`],
        sh.ralt ? ["Above ground", `${fmtN(sh.ralt)} m`] : null,
        sh.vsi ? ["Vertical speed", `${sh.vsi > 0 ? "+" : ""}${sh.vsi} m/s`] : null,
        sh.heading != null && ["Heading", `${String(sh.heading).padStart(3, "0")}&deg;`],
        sh.atmo ? ["Air density", `${sh.atmo} kg/m&sup3;`] : null,
        sh.boost != null && ["Boost", `<span class="${sh.boost_low ? "lv-bad" : lv(sh.boost)}">${sh.boost}%</span>`],
        sh.gear && ["Landing gear", esc(tmWord(sh.gear))],
        sh.vtol && ["VTOL", esc(tmWord(sh.vtol))]]);
  },
  weapons(v, sh) {
    if (!sh) return null;
    const W = sh.weapons;
    if (!W) return `<div class="muted">No weapon controls in this seat.</div>`;
    const cm = sh.cm || {};
    return rows([["Preset", esc(sh.preset || "-")], ["Ready", `<span class="${sh.guns && sh.guns[0] < sh.guns[1] ? "lv-warn" : "lv-good"}">${sh.guns ? sh.guns.join(" / ") : "-"}</span>`],
        ["Gimbals", sh.gimbals_locked ? `<span class="lv-warn">LOCKED</span>` : "free"], ["Staggered fire", onOff(sh.staggered)],
        ["Decoys / noise", `${fmtN(cm.decoy ?? 0)} / ${fmtN(cm.noise ?? 0)}`]])
      + `<div class="mfd-h">WEAPONS</div>` + (W.length ? W.map(([name, powered, ready, inPreset]) =>
        `<div class="mfd-gun ${inPreset ? "" : "out"}"><span>${esc(name)}</span>${!powered ? `<span class="lv-bad">NO POWER</span>` : ready ? `<span class="lv-good">READY</span>` : `<span class="lv-warn">NOT READY</span>`}</div>`).join("")
        : `<div class="muted">No weapons.</div>`);
  },
  shields(v, sh) {
    if (!sh) return null;
    const P = sh.power || {};
    return `<div class="mfd-rows"><div class="k">Hull</div><div class="v mfd-big ${lv(sh.health)}">${pct(sh.health)}</div>
        <div class="k">Shields</div><div class="v mfd-big ${lv(sh.shields)}">${sh.shields == null ? "none" : pct(sh.shields)}</div></div>`
      + (sh.hits ? `<div class="mfd-h">TAKING</div><div class="${sh.hits.kind === "energy" ? "lv-warn" : "lv-bad"}">${esc(hitText(sh.hits))}</div><div class="small muted">${esc(HIT_TIP[sh.hits.kind])}</div>` : "")
      + (sh.shields == null ? "" : shieldShip(sh))
      + (sh.power ? `<div class="mfd-h">POWER</div>` + rows([["Generators", onOff(P.shield_generators)], ["Emitters", onOff(P.shield_emitters)]]) : "");
  },
  nav(v, sh) {
    if (!sh) return null;
    const q = sh.qt, d = sh.doors;
    return `<div class="mfd-h">QUANTUM</div>` + (q ? rows([["Drive", esc(tmWord(q.state) || "-")], (q.dest || q.state === "traveling") && ["Destination", esc(qtDest(q))],
        q.eta != null && ["Arrival in", fmtEta(q.eta)], q.km != null && ["Distance", `${fmtN(q.km)} km`]])
        + (q.state === "aligning" ? `<div class="small muted">Spool ${q.spool}% · calibration ${q.cal}%</div>${mfdBar(Math.min(q.spool, q.cal))}` : "")
        : `<div class="muted">No quantum drive.</div>`)
      + `<div class="mfd-h">FUEL</div>` + rows([["Hydrogen", `<span class="${cigLv("fuel", sh.fuel_h)}">${pct(sh.fuel_h)}</span>`], fuelLeft(sh) && ["Time left", esc(fuelLeft(sh))], sh.fuel_q != null && ["Quantum", `<span class="${cigLv("fuel", sh.fuel_q)}">${pct(sh.fuel_q)}</span>`]])
      + mfdBar(sh.fuel_h)
      + `<div class="mfd-h">SHIP</div>` + rows([["Mode", esc(sh.mode ? tmWord(sh.mode) + (sh.spooled === false ? " (spooling)" : "") : "-")],
        ["Landed", sh.landed ? "yes" : "no"], ["Lights", onOff(sh.lights)],
        d && d.open && ["Doors", `${esc(d.open)}${d.lock ? " · " + esc(d.lock) : ""}`]]) + contractRows(v.contract);
  },
  landing(v, sh) {
    if (!sh) return null;
    const gearDown = sh.gear === "deployed" || sh.gear === "deploying";
    return `<div class="mfd-rows"><div class="k">Above ground</div><div class="v mfd-big">${sh.ralt == null ? "-" : fmtN(sh.ralt) + " m"}</div>
        <div class="k">Descent</div><div class="v mfd-big ${sinkLv(sh.vsi, gearDown)}">${sh.vsi == null ? "-" : `${sh.vsi > 0 ? "+" : ""}${sh.vsi} m/s`}</div></div>`
      + rows([["Landing gear", sh.gear ? `<span class="${gearDown ? "lv-good" : "lv-warn"}">${esc(tmWord(sh.gear))}</span>` : "-"],
        sh.vtol && ["VTOL", esc(tmWord(sh.vtol))], ["Speed", sh.speed != null ? `${fmtN(sh.speed)} m/s` : "-"],
        sh.alt != null && ["Altitude", `${fmtN(sh.alt)} m`], ["Landed", sh.landed ? `<span class="lv-good">yes</span>` : "no"],
        sh.heading != null && ["Heading", `${String(sh.heading).padStart(3, "0")}&deg;`]]);
  },
  self(v) {
    const me = v.me;
    if (!me) return null;
    return `<div class="mfd-rows"><div class="k">Health</div><div class="v mfd-big ${cigLv("health", me.health)}">${pct(me.health)}</div></div>` + rows([
      me.health_cap != null && ["Health max", `<span class="lv-warn">${me.health_cap}%</span> <span class="muted">until treated</span>`],
      ["Blood oxygen", `<span class="${cigLv("oxygen", me.oxygen)}">${pct(me.oxygen)}</span>`], ["Hydration", `<span class="${lv(me.thirst)}">${pct(me.thirst)}</span>`],
      ["Food", `<span class="${lv(me.hunger)}">${pct(me.hunger)}</span>`], me.temp != null && ["Body temperature", `<span class="${bodyLv(me.temp)}">${me.temp}&deg;C</span>`],
      me.bpm ? ["Heart rate", `${fmtN(me.bpm)} bpm`] : null, me.ext_temp != null && ["Outside", `${me.ext_temp}&deg;C`],
      ["Air", me.breathable ? "breathable" : `<span class="lv-warn">not breathable</span>`],
      me.intox ? ["Intoxication", `<span class="lv-warn">${["sober", "mild", "intoxicated", "overdose"][me.intox] || me.intox}</span>`] : null]);
  },
};
function renderMfd(v) {
  const box = $("#sh-mfd");
  if (box.children.length !== 4) {    // built once; each screen's body is then filled with html() (only on change)
    box.innerHTML = [0, 1, 2, 3].map((i) => `<div class="mfd" data-slot="${i}"><div class="mfd-top">
      <button class="ghost small-btn" data-mfd="prev" aria-label="Previous page">&#8249;</button>
      <select data-mfd="pick" aria-label="Page for screen ${i + 1}">${MFD_KEYS.map((k) => `<option value="${k}">${MFD_PAGES[k]}</option>`).join("")}</select>
      <button class="ghost small-btn" data-mfd="next" aria-label="Next page">&#8250;</button></div><div class="mfd-body"></div></div>`).join("");
  }
  [...box.children].forEach((scr, i) => {
    const page = mfdSlots[i], sel = scr.querySelector("select");
    if (sel.value !== page) sel.value = page;
    const out = v ? MFD_RENDER[page](v, v.ship) : null;
    html(scr.querySelector(".mfd-body"), out ?? `<div class="mfd-empty">${!v ? "NO TELEMETRY" : page === "self" ? "NO PLAYER DATA" : "NOT IN A VEHICLE"}</div>`);
  });
}
function mfdSet(i, page) { mfdSlots[i] = page; localStorage.setItem("scc-mfd", JSON.stringify(mfdSlots)); renderShip(); }
$("#sh-mfd").addEventListener("change", (e) => { const s = e.target.closest("[data-mfd=pick]"); if (s) mfdSet(+s.closest(".mfd").dataset.slot, s.value); });
$("#sh-mfd").addEventListener("click", (e) => {
  const b = e.target.closest("[data-mfd=prev],[data-mfd=next]"); if (!b) return;
  const i = +b.closest(".mfd").dataset.slot, at = MFD_KEYS.indexOf(mfdSlots[i]);
  mfdSet(i, MFD_KEYS[(at + (b.dataset.mfd === "next" ? 1 : MFD_KEYS.length - 1)) % MFD_KEYS.length]);
});

// The "lost in the last 10 s" line runs down even when no new telemetry arrives (nothing changed in the game).
setInterval(() => { if (S && activeTab === "ship" && visible()) renderShip(); }, 1000);
$("#sh-full").onclick = () => (document.fullscreenElement ? document.exitFullscreen() : $("#tab-ship").requestFullscreen());

// --- Ship controls: each button sends ONE game action when clicked (game_actions.py). CIG's terms: actions only on
// the player's deliberate press, never from a display update. So nothing here sends an action except the click
// handler below, one action per click; the telemetry only decides which buttons are on screen and which are lit.
let shipView = localStorage.getItem("scc-shipview") || "status";
let shipLayoutPick = "auto";          // "auto" = follow what the ship is doing
let shipEditing = false;
let gameActions = null;               // the game's list (POST /api/game_actions), for the editor and labels
const SHIP_LAYOUT_NAME = { always: "Always", scm: "SCM / combat", nav: "NAV", landing: "Landing", quantum: "Quantum",
  mining: "Mining", salvage: "Salvage", scanning: "Scanning" };
// Built-in layouts, from the actions CIG's SDK shows. Only buttons the game lists are offered once the list is known.
const SHIP_LAYOUT_DEFAULT = {
  always: ["v_power_toggle_shields", "v_power_toggle_weapons", "v_power_toggle_thrusters", "v_lights"],
  scm: ["v_weapon_gimbals_state_toggle", "v_weapon_staggered_fire_toggle", "v_ifcs_vector_decoupling_toggle", "v_ifcs_toggle_gforce_safety", "v_ifcs_reset_gmeter_max"],
  nav: ["v_ifcs_speed_limiter_toggle", "v_ifcs_proximity_assist_toggle", "v_ifcs_vector_decoupling_toggle"],
  landing: ["v_toggle_landing_system", "v_vtol_toggle", "v_toggle_all_doors"],     // door locks: the game accepts it but does nothing (5.0.0, SDK issue #17)
  quantum: [], mining: [], salvage: [], scanning: [] };
const ACTION_LABEL = { v_power_toggle_shields: "Shields power", v_power_toggle_weapons: "Weapons power",
  v_power_toggle_thrusters: "Thrusters power", v_lights: "Lights", v_weapon_gimbals_state_toggle: "Gimbal lock",
  v_weapon_staggered_fire_toggle: "Staggered fire", v_ifcs_vector_decoupling_toggle: "Decoupled",
  v_ifcs_toggle_gforce_safety: "G-safety", v_ifcs_speed_limiter_toggle: "Speed limiter",
  v_ifcs_proximity_assist_toggle: "Proximity assist", v_toggle_landing_system: "Landing gear", v_vtol_toggle: "VTOL",
  v_toggle_all_doors: "All doors", v_toggle_all_doorlocks: "Door locks", v_power_toggle: "Ship power",
  v_ifcs_reset_gmeter_max: "Reset peak G", v_ifcs_toggle_esp: "Stick precision", v_ifcs_gravity_compensation_toggle: "Gravity compensation",
  v_ifcs_throttle_swap_mode: "Cruise", v_ifcs_stability_toggle: "Stability assist", v_ifcs_core_toggle: "IFCS core",
  v_ifcs_wind_compensation_toggle: "Wind compensation", v_ifcs_command_toggle: "Command behaviour",
  v_light_amplification_toggle: "Night vision", v_weapon_pip_prec_line_toggle: "Precision lines",
  v_weapon_pip_combination_type_toggle: "Single pip", v_weapon_pip_toggle_lead_lag: "Lag pips", v_weapon_pip_fade_toggle: "Fading pips",
  v_weapon_ui_scale_toggle: "Magnified HUD" };
const actionLabel = (a) => ACTION_LABEL[a] || a.replace(/^v_/, "").replace(/_toggle$|^toggle_/g, "").replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
// Which buttons the telemetry can show as on / off (lit). The pairs follow CIG's SDK field catalog (fields.toml:
// each "Toggle" field names the action that mirrors it).
const IFCS_ACTION = { v_ifcs_toggle_gforce_safety: "g_safe", v_ifcs_speed_limiter_toggle: "speed_limiter",
  v_ifcs_proximity_assist_toggle: "proximity_assist", v_ifcs_toggle_esp: "esp", v_ifcs_gravity_compensation_toggle: "gravity_compensation",
  v_ifcs_throttle_swap_mode: "cruise_mode", v_ifcs_stability_toggle: "stability", v_ifcs_core_toggle: "core",
  v_ifcs_wind_compensation_toggle: "wind_compensation", v_ifcs_command_toggle: "command_behaviour" };
const WPN_ACTION = { v_weapon_pip_prec_line_toggle: "prec_lines", v_weapon_pip_combination_type_toggle: "single_pip",
  v_weapon_pip_toggle_lead_lag: "lag_pip", v_weapon_pip_fade_toggle: "pip_fade", v_weapon_ui_scale_toggle: "magnified" };
function actionLit(a, sh) {
  const off = sh.power_off || [];
  if (a === "v_lights") return sh.lights;
  if (a === "v_power_toggle_shields") return !off.includes("shield_generators");
  if (a === "v_power_toggle_weapons") return !off.includes("weapons");
  if (a === "v_power_toggle_thrusters") return !off.includes("engines");
  if (a === "v_weapon_gimbals_state_toggle") return sh.gimbals_locked;
  if (a === "v_toggle_landing_system") return sh.gear != null ? sh.gear !== "retracted" : undefined;
  const ifcs = sh.ifcs || {}, flag = (x) => (x == null ? undefined : !!x);
  if (a === "v_ifcs_vector_decoupling_toggle") return ifcs.coupled == null ? undefined : !ifcs.coupled;   // lit = decoupled
  if (a in IFCS_ACTION) return flag(ifcs[IFCS_ACTION[a]]);
  if (a in WPN_ACTION) return sh.wpn_set ? flag(sh.wpn_set[WPN_ACTION[a]]) : undefined;
  if (a === "v_light_amplification_toggle") return flag(sh.light_amp);
  if (a === "v_weapon_staggered_fire_toggle") return flag(sh.staggered);
  if (a === "v_vtol_toggle") return sh.vtol != null ? sh.vtol !== "retracted" : undefined;
  if (a === "v_toggle_all_doors") return sh.doors && sh.doors.open ? sh.doors.open === "opened" : undefined;
  if (a === "v_toggle_all_doorlocks") return sh.doors && sh.doors.lock ? sh.doors.lock === "locked" : undefined;
  if (a === "v_power_toggle") return sh.power ? Object.values(sh.power).every(Boolean) : undefined;   // CIG: "all power on"
  return undefined;
}
function shipLayouts() { const own = (S.settings && S.settings.ship_layouts) || {}; return { ...SHIP_LAYOUT_DEFAULT, ...own }; }
function shipAutoLayout(v) {
  const sh = v && v.ship, me = (v && v.me) || {};
  if (!sh) return "always";
  if (sh.landed || (sh.gear && sh.gear !== "retracted")) return "landing";
  if (me.mode === "quantum_navigation" || (sh.qt && ["spooling", "aligning", "traveling"].includes(sh.qt.state))) return "quantum";
  if (["mining", "salvage", "scanning"].includes(me.mode)) return me.mode;
  return sh.mode === "navigation" ? "nav" : "scm";
}
function renderShipControls(v, sh) {
  const st = S.settings || {};
  $("#sh-ctl-off").hidden = !!st.ship_controls; $("#sh-ctl-on").hidden = !st.ship_controls;
  $("#sh-ctl-edit").hidden = PHONE;            // a phone can't change settings: edit the buttons on the PC
  if (!st.ship_controls && PHONE) {
    html("#sh-ctl-off", `<h2>Ship controls</h2><p>The controls are turned off. Turn them on on your PC: DataLink, <b>Ship</b> tab,
      <b>Controls</b>, <b>Turn on Ship controls</b>. This page updates by itself.</p>`);
    return;
  }
  if (!st.ship_controls) {
    html("#sh-ctl-off", `<h2>Ship controls</h2>
      <p>Buttons for your ship's switches (shield and weapon power, lights, gimbal lock, landing gear, doors, flight assists, and any other
      action the game offers), with a set of buttons for each mode: SCM, NAV, landing, quantum, mining, salvage, scanning. The right set
      shows up by itself when your mode changes.</p>
      <p><b>Each click sends exactly one action to the game. Nothing is ever sent on its own.</b> That's what CIG's terms for the game's
      telemetry allow (no macros, no automation).</p>
      <p>It needs two switches: <b>Game Telemetry Actions</b> = Yes in the game (Options &gt; Comms, FOIP, VR &amp; Head Tracking), and this one.
      Keep the game's <b>Local Services Access</b> on <b>Local Only</b>.</p>
      <label><input type="checkbox" id="sh-ctl-enable"> Turn on Ship controls</label>`);
    return;
  }
  const L = shipLayouts(), auto = shipAutoLayout(v), cur = shipLayoutPick === "auto" ? auto : shipLayoutPick;
  html("#sh-layouts", [`<button class="chip ${shipLayoutPick === "auto" ? "on" : ""}" data-l="auto">Auto: ${esc(SHIP_LAYOUT_NAME[auto])}</button>`]
    .concat(Object.keys(SHIP_LAYOUT_NAME).filter((k) => k !== "always").map((k) =>
      `<button class="chip ${shipLayoutPick === k ? "on" : ""}" data-l="${k}">${esc(SHIP_LAYOUT_NAME[k])}</button>`)).join(""));
  const listed = gameActions && gameActions.ok ? new Set(gameActions.actions.map((a) => a.name)) : null;
  const btn = (a) => {
    const lit = sh ? actionLit(a, sh) : undefined, missing = listed && !listed.has(a);
    return `<button class="ship-btn ${lit === true ? "lit" : lit === false ? "unlit" : ""} ${missing ? "missing" : ""}" data-a="${esc(a)}"
      title="${esc(a)}${missing ? " - the game doesn't offer this right now" : ""}">${esc(actionLabel(a))}${lit === undefined ? "" : `<small>${lit ? "ON" : "OFF"}</small>`}</button>`;
  };
  const group = (k) => (L[k] || []).length ? `<div class="ship-btn-group"><div class="lab">${esc(SHIP_LAYOUT_NAME[k])}</div><div class="ship-btn-row">${L[k].map(btn).join("")}</div></div>` : "";
  html("#sh-btns", group("always") + (cur !== "always" ? group(cur) : "")
    || `<div class="muted">No buttons in this layout yet. Click <b>Edit buttons</b> to add some.</div>`);
  if (!sh && !$("#sh-ctl-msg")._busy) html("#sh-ctl-msg", v ? "Not flying: buttons work once you're in a seat that has them." : "Waiting for the game's telemetry.");
}
async function shipLoadActions() {
  gameActions = await post("/api/game_actions", {});
  return gameActions;
}
function renderShipEditor() {
  const ed = $("#sh-ctl-editor");
  ed.hidden = !shipEditing;
  if (!shipEditing) return;
  const L = shipLayouts(), k = shipLayoutPick === "auto" ? shipAutoLayout(S.telemetry && S.telemetry.view) : shipLayoutPick;
  const edit = [k, "always"];
  if (!gameActions) { html(ed, `<div class="muted">Asking the game which actions it offers...</div>`); return; }
  if (!gameActions.ok) { html(ed, `<div class="muted">Couldn't get the list: ${esc(gameActions.error)}.</div><button id="sh-ed-retry" class="small-btn">Try again</button>`); return; }
  const cats = {};
  for (const a of gameActions.actions) (cats[a.category || "other"] = cats[a.category || "other"] || []).push(a.name);
  html(ed, `<div class="card-head"><h2>Buttons for "${esc(SHIP_LAYOUT_NAME[k])}" and "Always"</h2><button id="sh-ed-done" class="primary small-btn">Done</button></div>
    <p class="small muted">Tick what you want. These are all the actions your game offers right now (it depends on the seat and ship).
    Pick another layout above to edit that one. "Reset" goes back to the built-in buttons.</p>
    <table class="tbl"><thead><tr><th>Action</th><th>${esc(SHIP_LAYOUT_NAME[k])}</th><th>Always</th></tr></thead><tbody>
    ${Object.entries(cats).map(([c, names]) => `<tr><td colspan="3" class="muted small"><b>${esc(c)}</b></td></tr>` + names.map((n) =>
      `<tr><td>${esc(actionLabel(n))} <span class="muted small">${esc(n)}</span></td>${edit.map((lk) =>
        `<td><input type="checkbox" data-lk="${lk}" data-an="${esc(n)}" ${(L[lk] || []).includes(n) ? "checked" : ""}></td>`).join("")}</tr>`).join("")).join("")}
    </tbody></table><button id="sh-ed-reset" class="ghost small-btn">Reset "${esc(SHIP_LAYOUT_NAME[k])}" and "Always"</button>`);
}
async function shipSaveLayout(lk, list) {
  const own = { ...((S.settings && S.settings.ship_layouts) || {}), [lk]: list };
  if (list === null) delete own[lk];
  const r = await post("/api/settings", { ship_layouts: own });
  if (r && r.ok) S.settings = r.settings;
}
$$("#sh-view .chip").forEach((c) => c.classList.toggle("on", c.dataset.v === shipView));
$("#sh-view").addEventListener("click", (e) => {
  const b = e.target.closest(".chip"); if (!b) return;
  shipView = b.dataset.v; localStorage.setItem("scc-shipview", shipView);
  $$("#sh-view .chip").forEach((c) => c.classList.toggle("on", c === b));
  renderShip();
});
$("#sh-ctl").addEventListener("change", async (e) => {
  if (e.target.id === "sh-ctl-enable") {
    const r = await post("/api/settings", { ship_controls: e.target.checked });
    if (r && r.ok) { S.settings = r.settings; renderShip(); }
  } else if (e.target.dataset.lk) {
    const lk = e.target.dataset.lk, n = e.target.dataset.an, cur = shipLayouts()[lk] || [];
    await shipSaveLayout(lk, e.target.checked ? [...cur.filter((x) => x !== n), n] : cur.filter((x) => x !== n));
    renderShip();
  }
});
$("#sh-ctl").addEventListener("click", async (e) => {
  const lay = e.target.closest("#sh-layouts .chip");
  if (lay) { shipLayoutPick = lay.dataset.l; renderShip(); renderShipEditor(); return; }
  if (e.target.id === "sh-ctl-edit" || e.target.id === "sh-ed-done") {
    shipEditing = e.target.id === "sh-ctl-edit" ? !shipEditing : false;
    renderShipEditor();
    if (shipEditing) { await shipLoadActions(); renderShipEditor(); renderShip(); }
    return;
  }
  if (e.target.id === "sh-ed-retry") { gameActions = null; renderShipEditor(); await shipLoadActions(); renderShipEditor(); return; }
  if (e.target.id === "sh-ed-reset") {
    const k = shipLayoutPick === "auto" ? shipAutoLayout(S.telemetry && S.telemetry.view) : shipLayoutPick;
    await shipSaveLayout(k, null); await shipSaveLayout("always", null);
    renderShip(); renderShipEditor(); return;
  }
  // THE ONLY PLACE AN ACTION IS SENT: the player clicked this one button -> this one action.
  const b = e.target.closest(".ship-btn"); if (!b || b.disabled) return;
  b.disabled = true;
  const r = await post("/api/game_action", { action: b.dataset.a });
  b.disabled = false;
  const msg = $("#sh-ctl-msg");
  msg._busy = true; clearTimeout(msg._t); msg._t = setTimeout(() => { msg._busy = false; html(msg, ""); }, 4000);
  if (r && r.ok) { html(msg, `<span class="lv-good">${esc(actionLabel(b.dataset.a))}: sent</span>`); b.classList.add("sent"); setTimeout(() => b.classList.remove("sent"), 400); }
  else html(msg, `<span class="lv-bad">${esc(actionLabel(b.dataset.a))}: ${esc((r && r.error) || "failed")}</span>`);
});

function renderFeed(fresh = false) {
  const list = feed.filter((f) => feedCat === "all" || f.cat === feedCat).slice(-300).reverse();
  html("#feed", list.length ? list.map((f, i) => `<li class="${f.alert ? "alert" : ""} ${fresh && i === 0 ? "fresh" : ""}">
      <span class="t">${tLocal(f.ts)}</span><span class="sev ${esc(f.sev)}"></span>
      <span>${esc(f.title)}${f.detail ? ` <span class="muted small">${esc(f.detail)}</span>` : ""}</span>
      <span class="cat">${esc(CAT_LABEL[f.cat] || f.cat)}</span></li>`).join("")
    : `<li class="empty" style="display:block">Nothing yet. Events show up here as soon as the game writes them.</li>`);
}
$("#feed-filters").addEventListener("click", (e) => {
  const b = e.target.closest(".chip"); if (!b) return;
  feedCat = b.dataset.cat; $$("#feed-filters .chip").forEach((c) => c.classList.toggle("on", c === b)); renderFeed();
});

function table(el, head, rows, empty = "No data yet.") {
  html(el, rows.length
    ? `<thead><tr>${head.map((h) => `<th class="${h.endsWith("#") ? "num" : ""}">${esc(h.replace(/#$/, ""))}</th>`).join("")}</tr></thead><tbody>${rows.join("")}</tbody>`
    : `<tbody><tr><td class="empty">${esc(empty)}</td></tr></tbody>`);
}

// ---------------------------------------------------------------- combat
// Sub-tabs like Sightings: Overview (latest timeline | scoreboard + ships), Deaths & downs, Ship log
let combatSub = localStorage.getItem("combat-sub") || "overview";
$("#combat-tabs").onclick = (e) => {
  const b = e.target.closest("[data-sub]"); if (!b) return;
  combatSub = b.dataset.sub; localStorage.setItem("combat-sub", combatSub); if (S) renderCombat();
};
const DEATH_ICON = { death: "☠", downed: "✚", test: "📷" };

function renderCombatStats() {
  const my = S.my || {};
  const chip = (n, label, cls = "") => `<span class="statchip ${cls}"><b>${fmtN(n || 0)}</b> ${label}</span>`;
  html("#combat-stats", [
    chip(my.kills, "ship kills", "good"), chip(my.pvp_kills, "PvP"), chip(my.disables, "disabled"),
    chip(my.ships_lost, "ships lost", my.ships_lost ? "bad" : ""), chip(my.deaths, "deaths", my.deaths ? "bad" : ""),
    chip(my.downs, "downs"), chip(my.injuries, "injuries"),
  ].join(""));
}

function renderCombatLatest() {
  const items = [];
  for (const d of S.combat.deaths.slice(0, 15)) {
    items.push({ ts: d.ts, html: `<div class="prow ${d.kind === "death" ? "hostile" : "unknown"}">
      <div class="prow-top"><b>${DEATH_ICON[d.kind] || "🩹"} ${esc(d.how)}</b>${d.killer ? ` <b class="bad-text">${who(d.killer, d.killer_npc)}</b>` : ""}
        <span class="muted small">${tLocal(d.ts)}${d.server ? " · " + esc(d.server) : ""}</span></div>
      </div>` });
  }
  for (const k of S.combat.kills.slice(0, 40)) {
    if (!k.mine && !k.by_me && k.killer_npc && k.reason !== "Combat") continue;   // background noise
    const cls = k.mine ? "hostile" : k.by_me ? "friendly" : "";
    items.push({ ts: k.ts, html: `<div class="prow ${cls}">
      <div class="prow-top">${k.mine ? '<span class="tag bad">your ship</span>' : k.by_me ? '<span class="tag good">by you</span>' : ""}
        <b>${esc(k.ship)}</b> ${k.full ? "destroyed" : "disabled"} by <b>${who(k.killer, k.killer_npc)}</b>${k.killer_npc ? ' <span class="tag">NPC</span>' : ""}
        <span class="muted small">${tLocal(k.ts)}${k.reason !== "Combat" ? " · " + esc(k.reason) : ""}</span></div></div>` });
  }
  items.sort((a, b) => String(b.ts).localeCompare(String(a.ts)));
  html("#combat-latest", items.length ? items.slice(0, 30).map((i) => i.html).join("")
    : '<div class="empty">Nothing yet this session. Ship destructions and your deaths show up here as the log writes them.</div>');
}

function renderScoreboard() {
  const nc = !!S.settings.count_noncombat;
  $("#noncombat").checked = nc;
  const sb = S.combat.scoreboard.map((r) => ({ ...r, total: r.kills + (nc ? r.other : 0) }))
    .filter((r) => r.total + r.disables > 0).sort((a, b) => b.total - a.total || b.disables - a.disables);
  html("#scoreboard", sb.length ? sb.slice(0, 25).map((r) => `<div class="srow ${S.me.name && r.name === S.me.name ? "byme" : ""}">
      <div><b>${who(r.name, r.npc)}</b> ${r.npc ? '<span class="tag">NPC</span>' : '<span class="tag warn">player</span>'}
        <span class="muted small" style="float:right">${r.total} kill${r.total === 1 ? "" : "s"}${r.disables ? ` · ${r.disables} disabled` : ""}</span></div>
      <div class="muted small">${Object.entries(r.ships).map(([s, n]) => `${esc(s)}${n > 1 ? " ×" + n : ""}`).join(", ")}</div></div>`).join("")
    : '<div class="empty">No combat kills logged yet.</div>');
  html("#ships", S.combat.ships.length ? S.combat.ships.slice(0, 25).map((s) => `<div class="srow">
      <b>${esc(s.ship)}</b> <span class="muted small" style="float:right">${s.destroyed || 0} destroyed${s.disabled ? ` · ${s.disabled} disabled` : ""}${s.by_me ? ` · ${s.by_me} by you` : ""}</span></div>`).join("")
    : '<div class="empty">No ships destroyed yet.</div>');
}

function renderDeaths() {
  const drows = [];
  for (const d of S.combat.deaths) {
    const key = d.id || d.ts;
    const icon = DEATH_ICON[d.kind] || "🩹";
    const sc = d.screen;
    const scr = !sc ? '<span class="muted small">-</span>' : sc.pending ? '<span class="muted small">reading…</span>'
      : sc.error ? `<span class="tag warn" title="${esc(sc.error)}">capture failed</span>`
      : sc.names && sc.names.length ? sc.names.map((n) => `<span class="pchip hostile" title="${esc(n.why)}">${esc(n.name)}</span>`).join("")
      : '<span class="muted small">no names</span>';
    drows.push(`<tr class="incident" data-id="${esc(key)}"><td>${tLocal(d.ts)}</td><td>${icon} ${esc(d.how)}${d.killer ? ` <b>${who(d.killer, d.killer_npc)}</b>` : ""}</td>
      <td class="small">${esc(d.server || "")}</td><td>${scr}</td></tr>`);
    if (openIncidents.has(key)) {
      drows.push(`<tr class="detail"><td colspan="4">
        ${(d.gear || []).length ? `<div>Gear left on your body: ${(d.gear_named || d.gear).map(esc).join(", ")}${d.gear_value && d.gear_value.priced
          ? ` - <b>~${aUEC(d.gear_value.value)}</b> <span class="muted small">(${d.gear_value.priced} of ${d.gear_value.count} items priced from your purchases)</span>` : ""}</div>` : ""}
        ${sc && sc.area ? `<div>Captured: ${esc(sc.area)}</div>` : ""}
        ${sc && sc.text ? `<div>Text read off your screen:</div><div class="ocr">${esc(sc.text)}</div>` : ""}
        ${sc && sc.files ? `<div class="thumbs">${sc.files.map((f) => `<a href="/captures/${encodeURIComponent(f)}" target="_blank"><img src="/captures/${encodeURIComponent(f)}" loading="lazy" alt="screenshot"></a>`).join("")}</div>` : ""}
      </td></tr>`);
    }
  }
  table("#deaths", ["Time", "What happened", "Server", "Screen"], drows, "No deaths, downs or injuries this session.");
}

function renderKillLog() {
  const kills = S.combat.kills.filter((k) => killFilter === "all" || (killFilter === "mine" && k.mine) || (killFilter === "by_me" && k.by_me)
    || (killFilter === "combat" && k.reason === "Combat") || (killFilter === "players" && !k.killer_npc));
  table("#kills", ["Time", "Ship", "Result", "Reason", "Killer"],
    kills.slice(0, 400).map((k) => `<tr class="${k.mine ? "mine" : k.by_me ? "byme" : ""}"><td>${tLocal(k.ts)}</td><td>${esc(k.ship)}${k.mine ? ' <span class="tag bad">yours</span>' : ""}</td>
      <td>${k.full ? "destroyed" : "disabled"}</td><td>${esc(k.reason)}</td>
      <td>${who(k.killer, k.killer_npc)} ${k.killer_npc ? '<span class="tag">NPC</span>' : k.by_me ? '<span class="tag good">you</span>' : ""}</td></tr>`),
    "No ship destructions yet.");
}

function renderCombat() {
  $$("#combat-tabs .chip").forEach((c) => c.classList.toggle("on", c.dataset.sub === combatSub));
  for (const k of ["overview", "deaths", "log"]) $("#combat-" + k).hidden = k !== combatSub;
  $("#c-deaths").textContent = S.combat.deaths.length || "";
  $("#c-kills").textContent = S.combat.kills.length || "";
  renderCombatStats();
  if (combatSub === "overview") { renderCombatLatest(); renderScoreboard(); }
  else if (combatSub === "deaths") renderDeaths();
  else renderKillLog();
}
$("#noncombat").onchange = (e) => saveSettings({ count_noncombat: e.target.checked });
const openIncidents = new Set();
$("#deaths").addEventListener("click", (e) => {
  if (e.target.closest("a")) return;
  const tr = e.target.closest("tr.incident"); if (!tr) return;
  const k = tr.dataset.id; openIncidents.has(k) ? openIncidents.delete(k) : openIncidents.add(k); renderCombat();
});
$("#kill-filters").addEventListener("click", (e) => {
  const b = e.target.closest(".chip"); if (!b) return;
  killFilter = b.dataset.f; $$("#kill-filters .chip").forEach((c) => c.classList.toggle("on", c === b)); renderCombat();
});

// ------------------------------------------------------------------- group
function memberChips(P) {
  const members = P.members || [];
  return P.state !== "on" ? `<div class="muted small">${esc(P.state || "")}</div>`
    : members.length ? `<div>${members.map((m) => m.refused
        ? `<span class="pchip hostile">${esc(m.handle)} - KEY CHANGED <button data-forget="${esc(m.handle)}">Trust new key</button></span>`
        : `<span class="pchip ${m.online ? "friendly" : ""}" title="${m.online ? "heard from in the last 15 min" : "heard from earlier this session"}">${who(m.handle)}${m.app
            ? ` <span class="muted small">v${esc(m.app)}${loadedVersion && m.app !== loadedVersion && verLess(m.app, loadedVersion) ? " · outdated" : ""}</span>` : ""}</span>`).join("")}</div>`
      : `<div class="muted small">Connected. Members show up here when they start DataLink.</div>`;
}
function partyLine(P) {
  const online = (P.members || []).filter((m) => m.online).length;
  return P.state === "on"
    ? `${P.connection === "connected" ? "connected" : P.connection} · ${online} online · ${fmtN(P.sent || 0)} messages sent this session`
    : (P.state || "");
}
$("#grp-members").addEventListener("click", (e) => {
  const b = e.target.closest("button[data-forget]"); if (!b) return;
  if (confirm(`Trust ${b.dataset.forget}'s new key? Only do this if they reinstalled DataLink or changed PC.`))
    post("/api/party_forget", { handle: b.dataset.forget });
});

// ----------------------------------------------------------------- group
let grpShow = false;
function renderGroupBadge() {
  const P = S.party || {};
  const on = P.state === "on" && P.connection === "connected";
  const b = $("#group-badge");
  const n = (P.members || []).filter((m) => m.online).length + 1;     // you included
  // only worth showing when someone else is online: "1" would just be you
  b.textContent = on ? (n > 1 ? String(n) : "") : S.settings.group_code ? "" : "!";
  b.className = "badge " + (on ? "count" : "attn");      // the count is information; "!" = no group set up yet
  b.title = on ? "Group members online (you included)" : S.settings.group_code ? "" : "No group yet: create or join one";
}
function renderGroup() {
  renderThreats();
  const st = S.settings, P = S.party || {}, code = st.group_code || "", relay = st.relay_url || "";
  $("#grp-have").style.display = code ? "" : "none";
  $("#grp-none").style.display = code ? "none" : "";
  $("#grp-code").textContent = grpShow ? code : code.replace(/-[0-9A-Z]{4}/g, "-••••");
  $("#grp-show").textContent = grpShow ? "Hide" : "Show";
  $("#grp-relay").textContent = relay || "none - public relays (built in)";
  $("#grp-relay").classList.toggle("muted", !relay);
  $("#grp-copy-relay").style.display = relay ? "" : "none";
  $("#grp-and-relay").style.display = relay ? "" : "none";
  const stopped = String(P.connection || "").startsWith("stopped");
  $("#grp-stopped").style.display = code && stopped ? "" : "none";
  $("#grp-stopped-why").textContent = stopped ? String(P.connection).replace(/^stopped: /, "") : "";
  $("#grp-share").checked = !!st.party_share;
  $("#grp-state").textContent = partyLine(P);
  html("#grp-members", memberChips(P));
  $("#grp-mode").textContent = P.mode === "relay" ? "your own relay" : P.mode === "nostr" ? "public Nostr relays" : "";
  table("#grp-relays", ["Relay", "Status", ""], (P.relays || []).map((r) =>
    `<tr><td class="small">${esc(r.url)}</td><td><span class="tag ${r.state === "connected" ? "good" : r.state === "connecting" ? "" : "warn"}">${esc(r.state)}</span></td>
      <td class="small muted">${esc(r.error || "")}</td></tr>`),
    code ? "Not connected yet." : "Create or join a group first.");
  const ta = $("#grp-nostr");
  if (document.activeElement !== ta && !ta.dataset.dirty) ta.value = (st.nostr_relays || []).join("\n");
  ta.placeholder = "built-in list:\n" + (S.default_nostr_relays || []).join("\n");
  if (document.activeElement !== $("#grp-own-relay")) $("#grp-own-relay").value = st.relay_url || "";
}
async function groupAction(action, code = "", relay = "") {
  const r = await post("/api/group", { action, code, relay });
  if (!r) return;
  $("#grp-msg").textContent = r.ok ? "" : r.error;
  if (r.ok && action === "create") { grpShow = true; toast("Group created - copy the code and send it to your friends", "good"); }
  if (r.ok && action === "join") {
    $("#grp-join-code").value = ""; $("#grp-join-relay").value = "";
    toast(r.relay ? `Joined the group on ${r.relay}` : "Joined the group", "good");
  }
  if (r.ok && action === "leave") toast("Left the group", "info");
}
// A whole invite message (or code@address) pasted into Group code: split it into the two fields right away.
function splitPastedInvite() {
  const box = $("#grp-join-code"), text = box.value;
  const m = text.match(/(DL|VL)[-\s]?[0-9A-Z]{4}(?:[-\s]?[0-9A-Z]{4}){3,5}/i);
  const url = text.match(/\b(?:wss?|https?):\/\/[^\s'"<>]+/i) || (text.includes("@") ? [text.split("@")[1].trim().split(/\s/)[0]] : null)
    || text.match(/address:\s*(\S+)/i)?.slice(1);
  if (m && m[0] !== text.trim()) box.value = m[0].toUpperCase();
  if (url && url[0] && !$("#grp-join-relay").value) $("#grp-join-relay").value = url[0];
}
$("#grp-join-code").addEventListener("paste", () => setTimeout(splitPastedInvite, 0));
const joinNow = () => groupAction("join", $("#grp-join-code").value, $("#grp-join-relay").value);
$("#grp-create").onclick = () => groupAction("create");
$("#grp-new").onclick = () => {
  if (confirm("Start a new group on the public relays? You get a new code; friends need it to stay connected with you."
    + (S.settings.relay_url ? "\n\n(Your current group is on its own relay server - for a new group there, ask its host for an invite.)" : "")))
    groupAction("create");
};
$("#grp-leave").onclick = () => { if (confirm("Leave the group? You stop sharing and receiving sightings until you join again.")) groupAction("leave"); };
$("#grp-join").onclick = joinNow;
for (const id of ["#grp-join-code", "#grp-join-relay"]) $(id).onkeydown = (e) => { if (e.key === "Enter") joinNow(); };
$("#grp-show").onclick = () => { grpShow = !grpShow; renderGroup(); };
$("#grp-retry").onclick = () => { groupAction("retry"); toast("Reconnecting…", "info"); };
async function copyText(text, what) {
  try { await navigator.clipboard.writeText(text); toast(`${what} copied`, "good"); }
  catch (_) { grpShow = true; renderGroup(); toast("Couldn't copy - select it and copy it by hand", "warn"); }
}
$("#grp-copy").onclick = () => copyText((S.party && S.party.invite) || S.settings.group_code || "", "Invite");
$("#grp-copy-code").onclick = () => copyText(S.settings.group_code || "", "Group code");
$("#grp-copy-relay").onclick = () => copyText(S.settings.relay_url || "", "Relay address");
$("#grp-share").onchange = (e) => saveSettings({ party_share: e.target.checked });
$("#grp-nostr").oninput = (e) => { e.target.dataset.dirty = "1"; };
$("#grp-relays-save").onclick = async () => {
  const ta = $("#grp-nostr");
  await saveSettings({ nostr_relays: ta.value, relay_url: $("#grp-own-relay").value });
  delete ta.dataset.dirty;
  $("#grp-relays-msg").textContent = "saved - reconnecting";
  setTimeout(() => { $("#grp-relays-msg").textContent = ""; }, 4000);
};
// ---------------------------------------------- group intel (Group tab, intel.py): members' own reports
function renderThreats() {
  const T = (S.intel && S.intel.threats) || [];
  table("#threats", ["When", "Who", "What happened", "Where", "Server"], T.map((r) => `<tr>
    <td>${esc(ago(r.ts))}</td><td><b class="bad-text">${who(r.foe)}</b></td>
    <td>${esc(r.what)} ${esc(r.by)}'s ${esc(r.ship || "ship")}</td><td>${esc(r.place || "-")}</td>
    <td>${esc(r.server || "-")}${r.shard && r.shard === S.shard ? ' <span class="tag bad">your server</span>' : ""}</td></tr>`),
    "Quiet: nobody in your group lost a ship to a player in the last 30 minutes.");
  const el = $("#threat-strip");
  el.hidden = !T.length;
  if (T.length) html(el, T.slice(0, 3).map((r) => `<div><b>THREAT</b> ${esc(r.foe)} ${esc(r.what)} ${esc(r.by)}'s ${esc(r.ship || "ship")}${r.place ? " at " + esc(r.place) : ""}
    <span class="muted small">· ${esc(ago(r.ts))}${r.shard && r.shard === S.shard ? " · your server" : ""}</span></div>`).join(""));
}

// ----------------------------------------------------------------- ships
const aUEC = (n) => (n == null ? "-" : `${fmtN(n)} aUEC`);

// --------------------------------------------------------------- servers
const mins = (m) => (m == null ? "-" : m >= 60 ? `${Math.floor(m / 60)}h ${m % 60}m` : `${m}m`);
const srvLabel = (name, short) => name ? `<b>${esc(name)}</b> <span class="muted small">${esc(short)}</span>` : `<span class="unnamed">${esc(short)}</span>`;
const nameCell = (shard, name, short) => `<span class="namecell" data-shard="${esc(shard)}" data-name="${esc(name || "")}" title="Click to name / rename">${srvLabel(name, short)}</span>`;
const renameLink = (shard, name) => `<span class="namecell" data-shard="${esc(shard)}" data-name="${esc(name || "")}">rename</span>`;
async function saveServerName(shard, name) {
  const r = await post("/api/server_name", { shard, name });
  if (r && r.ok) toast(name ? `Saved: this server is "${r.name}"` : "Server name removed", "good");
}
function askServerName(shard, current) {
  const n = window.prompt(`Server name for ${shard}\n(leave empty to remove the name)`, current || "");
  if (n !== null) saveServerName(shard, n.trim());
}
document.addEventListener("click", (e) => {
  const c = e.target.closest(".namecell"); if (c) askServerName(c.dataset.shard, c.dataset.name);
});
function renderServerNameAsk(cur) {
  const box = $("#name-ask");
  if (!cur || cur.name) { box.innerHTML = ""; box.dataset.shard = ""; return; }
  if (box.dataset.shard === cur.shard) return;  // don't wipe what the user is typing
  box.dataset.shard = cur.shard;
  box.innerHTML = `<div class="name-ask"><span>⚠ You're on a server you haven't named yet: <b>${esc(cur.short)}</b> (${esc(cur.region_label)}).
      What does the main menu call it?</span>
    <input id="name-ask-input" type="text" maxlength="60" placeholder="e.g. beautiful_pigeon">
    <button class="primary" id="name-ask-save">Save name</button>
    ${cur.suggest ? `<button id="name-ask-sug">Use "${esc(cur.suggest.name)}" (same server number before a patch)</button>` : ""}</div>`;
  const save = () => { const v = $("#name-ask-input").value.trim(); if (v) saveServerName(cur.shard, v); };
  $("#name-ask-save").onclick = save;
  $("#name-ask-input").onkeydown = (e) => { if (e.key === "Enter") save(); };
  if (cur.suggest) $("#name-ask-sug").onclick = () => saveServerName(cur.shard, cur.suggest.name);
}
function renderServers() {
  const sv = S.servers, cur = sv.current;
  $("#scan-status").textContent = sv.scan_status;
  renderServerNameAsk(cur);
  html("#server-hero", cur
    ? `<div><div class="muted small">CURRENT SERVER</div>
         ${cur.name ? `<div class="srvname">${esc(cur.name)}</div><div class="facts">${esc(cur.short)} · ${esc(cur.region_label)} · ${esc(cur.shard)}
           · ${renameLink(cur.shard, cur.name)}</div>`
                    : `<div class="big">${esc(cur.short)}</div><div class="facts">${esc(cur.region_label)} · ${esc(cur.shard)} · <span style="color:var(--warn)">name unknown</span></div>`}</div>
       <div class="banner ${cur.visited_today ? "seen" : "new"}">${cur.visited_today
         ? `ALREADY BEEN HERE THIS SESSION - ${cur.visited_today}x, last joined ${tLocal(cur.last_visit)}` : "NEW - first time on this server this session"}</div>
       <div class="facts">joined ${tLocal(cur.start)}<br>${cur.strangers} other players · ${cur.kills} ship destructions seen<br>
         ${(() => { const se = cur.errors.filter((e) => e.kind !== "game crash").length, gc = cur.errors.length - se;
           return (se ? `<span style="color:var(--bad)">${se} server error(s)</span>` : "no server errors") + (gc ? ` · ${gc} game crash(es)` : ""); })()}</div>`
    : `<div><div class="muted small">CURRENT SERVER</div><div class="big muted">not connected</div>
         <div class="facts">Join a server in-game and it shows up here.</div></div>`);
  table("#srv-today", ["Server", "Region", "Visits#", "First join", "Last join", "Time", "Other players#", "Ship kills seen#", "Avg FPS#", "Errors#"],
    sv.today.map((s) => `<tr class="${s.current ? "current" : ""}"><td>${nameCell(s.shard, s.name, s.short)}${s.current ? ' <span class="tag good">you are here</span>' : ""}</td>
      <td>${esc(s.region_label)}</td><td class="num">${s.visits}</td><td>${tLocal(s.first)}</td><td>${tLocal(s.last)}</td><td>${mins(s.minutes)}</td>
      <td class="num">${s.strangers}</td><td class="num">${s.kills}</td><td class="num">${s.fps ?? ""}</td>
      <td class="num">${s.errors ? `<span class="tag bad">${s.errors}</span>` : "0"}</td></tr>`),
    "No servers joined this session yet.");
  $("#srv-since").textContent = sv.since ? `since ${dLocal(sv.since)}` : "";
  table("#srv-named", ["Name", "Server", "Region", "Saved", ""],
    sv.named.map((n) => `<tr><td><b>${esc(n.name)}</b></td><td class="small">${esc(n.shard)}</td><td>${esc(n.label)}</td>
      <td class="small">${esc((n.saved || "").replace("T", " "))}</td>
      <td>${renameLink(n.shard, n.name)} · <a href="#" data-unname="${esc(n.shard)}">remove</a></td></tr>`),
    "No server names saved yet. When you join an unnamed server you'll be asked for its name.");
}
$("#srv-named").addEventListener("click", (e) => {
  const a = e.target.closest("a[data-unname]"); if (!a) return;
  e.preventDefault(); saveServerName(a.dataset.unname, "");
});

// --------------------------------------------------------------- economy
// The Economy tab has its own range (separate from Settings -> History & old logs). It asks /api/economy, which answers from
// the indexed logs; "Last session" and ranges reaching today refresh as new purchases come in (at most every 5 s).
let ecoRange = { range: "session" }, ecoData = null, ecoAt = 0, ecoBusy = false;
async function fetchEconomy(force = false) {
  if (ecoBusy || (!force && Date.now() - ecoAt < 5000)) return;
  ecoBusy = true;
  try {
    const q = new URLSearchParams(ecoRange.from ? { from: ecoRange.from, to: ecoRange.to } : { range: ecoRange.range });
    const r = await fetch("/api/economy?" + q);
    const d = await r.json();
    if (!d.ok) { toast(d.error, "bad"); return; }
    ecoData = d; ecoAt = Date.now();
    if (activeTab === "economy") renderEconomyRange();
  } catch (_) { /* reconnecting */ } finally { ecoBusy = false; }
}
const bar = (pct) => `<span class="eco-bar"><span style="width:${Math.max(1, Math.min(100, pct))}%"></span></span>`;
function renderEconomyRange() {
  const d = ecoData; if (!d) return;
  $("#eco-label").textContent = `${d.label}${d.indexing ? ` · still indexing old logs (${d.scan_status})` : ""}`;
  const session = !ecoRange.from && ecoRange.range === "session";
  const wal = d.wallet;
  html("#eco-tiles", [
    wal && wal.balance ? tile("Balance", fmtN(wal.balance.value), `${wal.balance.src === "game" ? "from the game's telemetry" : "read from your mobiGlas"} ${session ? tLocal(wal.balance.ts) : dLocal(wal.balance.ts)}`) : "",
    tile("Spent", fmtN(d.spent), d.spent_unlogged ? `${fmtN(d.purchases_count)} purchases + ${fmtN(d.spent_unlogged)} from your balance`
      : `${fmtN(d.purchases_count)} purchases`),
    tile("Sold", fmtN(d.sold), "shop sales"),
    tile("Received", fmtN(d.received), "sent to you by players"),
    d.income_unlogged ? tile("Other income", fmtN(d.income_unlogged), "from your balance (mission rewards...)") : "",
    session ? tile("Contract payouts", fmtN(S.economy.payouts), "entered by you") : "",
    tile("Net", (d.net >= 0 ? "+" : "") + fmtN(d.net), `aUEC · ${d.label}`),
    tile("Contracts done", fmtN(d.contracts_done), `+${fmtN(d.rep)} rep`),
  ].join(""));
  table("#eco-cats", ["Category", "Spent#", "Share", "Buys#"], d.categories.map((c) =>
    `<tr><td>${esc(c.category)}${c.from_balance ? ' <span class="tag" title="worked out from your balance">balance</span>' : ""}</td><td class="num">${fmtN(c.spent)}</td><td>${bar(c.share)} <span class="small muted">${c.share}%</span></td>
     <td class="num">${c.buys}</td></tr>`), "No purchases in this range.");
  table("#eco-top", ["Item", "Category", "Qty#", "Spent#"], d.top_items.map((i) =>
    `<tr><td title="${esc(i.item)}">${esc(i.name)}</td><td class="small muted">${esc(i.category)}</td><td class="num">${fmtN(i.qty)}</td>
     <td class="num">${fmtN(i.spent)}</td></tr>`), "No purchases in this range.");
  table("#eco-repeat", ["Item", "Times bought#", "Qty#", "Spent#"], d.repeat_items.map((i) =>
    `<tr><td title="${esc(i.item)}">${esc(i.name)} <span class="small muted">${esc(i.category)}</span></td><td class="num">${i.times}</td>
     <td class="num">${fmtN(i.qty)}</td><td class="num">${fmtN(i.spent)}</td></tr>`), "Nothing bought more than once in this range.");
  const maxDay = Math.max(1, ...d.by_day.map((x) => x.spent));
  table("#eco-days", ["Day", "Spent#", ""], d.by_day.slice().reverse().map((x) =>
    `<tr><td>${esc(x.day)}</td><td class="num">${fmtN(x.spent)}</td><td>${bar(100 * x.spent / maxDay)}</td></tr>`), "No purchases in this range.");
  $("#eco-pcount").textContent = d.purchases_total > d.purchases.length ? `newest ${d.purchases.length} of ${fmtN(d.purchases_total)}` : "";
  table("#purchases", ["When", "Item", "Qty#", "Price#", "Shop"],
    d.purchases.map((p) => `<tr><td class="small">${session ? tLocal(p.ts) : dLocal(p.ts)}</td><td title="${esc(p.item)}">${esc(p.name)}${p.kind === "sell" ? ' <span class="tag good">sold</span>' : ""}
      <span class="small muted">${esc(p.category)}</span></td><td class="num">${p.quantity}</td>
      <td class="num">${fmtN(p.price)}</td><td class="small muted">${esc(p.shop)}</td></tr>`), "No purchases in this range.");
  $("#eco-wallet-status").textContent = wal ? `${fmtN(wal.readings)} balance reading${wal.readings === 1 ? "" : "s"} · reader: ${d.wallet_status}`
    : `reader: ${d.wallet_status}`;
  const kindName = { claim: "Insurance claim", landing: "Landing services", other: "Other cost", income: "Income" };
  table("#eco-wallet", ["When", "What", "Amount#", ""],
    ((wal && wal.items) || []).map((it) => `<tr><td class="small">${session ? tLocal(it.ts) : dLocal(it.ts)}</td>
      <td>${esc(kindName[it.kind] || it.kind)}${it.kind === "income" ? ' <span class="tag good">in</span>' : ""}</td>
      <td class="num">${it.kind === "income" ? "+" : "-"}${fmtN(it.amount)}</td><td class="small muted">${esc(it.note || "")}</td></tr>`),
    S.telemetry && S.telemetry.live ? "Nothing yet. With the game's telemetry on, each claim, repair or refuel that changes your balance shows up here."
      : "Nothing yet. Open your mobiGlas before and after a claim, a repair or a refuel - the change in your balance shows up here.");
  table("#eco-ships", ["Ship", "Destroyed#", "Disabled#", "Claims#", "Claim cost#", "Last lost", "Killed by"],
    (d.ships || []).map((r) => `<tr><td>${esc(r.ship)}</td><td class="num">${r.lost}</td><td class="num">${r.disabled}</td>
      <td class="num">${r.claims}</td><td class="num">${r.claim_cost ? fmtN(r.claim_cost) : '<span class="muted">-</span>'}</td>
      <td class="small">${r.last_lost ? (session ? tLocal(r.last_lost) : dLocal(r.last_lost)) : ""}</td>
      <td class="small muted">${r.by.map(esc).join(", ")}</td></tr>`),
    "None of your ships lost or claimed in this range.");
  table("#transfers", ["When", "From / to", "Amount#"],
    d.transfers.map((t) => `<tr><td class="small">${session ? tLocal(t.ts) : dLocal(t.ts)}</td><td>${t.to ? "to " + who(t.to) : who(t.from)}</td><td class="num ${t.amount < 0 ? "bad-text" : ""}">${fmtN(t.amount)}</td></tr>`),
    "No money sent or received in this range.");
}
function setEcoRange(r) {
  ecoRange = r;
  $$(".eco-quick button").forEach((b) => b.classList.toggle("on", !r.from && b.dataset.range === r.range));
  ecoData = null; $("#eco-label").textContent = "loading…";
  fetchEconomy(true);
}
$$(".eco-quick button").forEach((b) => b.onclick = () => setEcoRange({ range: b.dataset.range }));
$("#eco-apply").onclick = () => {
  const from = $("#eco-from").value, to = $("#eco-to").value || from;
  if (!from) { toast("Pick a From date", "warn"); return; }
  setEcoRange({ from, to });
};
function renderEconomy() {
  const e = S.economy;
  // ranges that reach "now" keep up with new purchases; fixed date ranges in the past only load once
  const live = !ecoRange.from && ["session", "today", "7", "30", "all"].includes(ecoRange.range);
  if (!ecoData || live) fetchEconomy(!ecoData);
  if (ecoData) renderEconomyRange();
  const focused = document.activeElement && document.activeElement.classList.contains("payout");
  if (!focused) {
    table("#contracts", ["Accepted", "Contract", "Status", "Rep#", "Blueprints", "Payout (aUEC)"],
      e.contracts.map((c) => `<tr><td>${tLocal(c.accepted)}</td><td>${esc(c.name)}${c.bp ? ' <span class="tag">BP</span>' : ""}</td>
        <td><span class="tag ${c.status === "complete" ? "good" : c.status === "failed" ? "bad" : ""}">${esc(c.status)}</span></td>
        <td class="num">${c.rep ?? ""}</td><td>${c.blueprints.map(esc).join(", ")}</td>
        <td><input class="payout" type="number" min="0" data-key="${esc(c.key)}" value="${c.payout ?? ""}" placeholder="-" style="width:120px"></td></tr>`),
      "No contracts this session.");
  }
}
$("#contracts").addEventListener("change", (e) => {
  const i = e.target.closest("input.payout"); if (!i) return;
  post("/api/payout", { key: i.dataset.key, amount: i.value === "" ? null : Number(i.value) });
});

// ------------------------------------------------------------ blueprints
function renderBlueprints() {
  const q = $("#bp-search").value.trim().toLowerCase();
  const sessionKeys = new Set(S.blueprints.session.map((b) => b.ts + b.name));
  const rows = S.blueprints.all.filter((b) => !q || (b.name + " " + (b.contract || "")).toLowerCase().includes(q));
  table("#blueprints", ["Received", "Blueprint", "From contract", "Where"],
    rows.map((b) => `<tr class="${sessionKeys.has(b.ts + b.name) ? "byme" : ""}"><td>${dLocal(b.ts)}</td><td>${esc(b.name)}</td>
      <td>${esc(b.contract || "")}</td><td class="small muted">${esc(b.location || "")}</td></tr>`),
    "No blueprints logged yet. They are recorded from the 'Received Blueprint' notification.");
}
$("#bp-search").oninput = renderBlueprints;

// ----------------------------------------------------------- performance
function lineChart(el, pts, { unit = "", digits = 0, yMax = null } = {}) {
  const box = $(el);
  if (pts.length < 2) { box.innerHTML = `<div class="empty">Waiting for the game process...</div>`; return; }
  const W = box.clientWidth || 500, H = box.clientHeight || 180, m = { l: 40, r: 10, t: 8, b: 20 };
  const x0 = pts[0].t, x1 = pts[pts.length - 1].t;
  const vmax = yMax ?? (Math.max(...pts.map((p) => p.v)) * 1.15 || 1);
  const X = (t) => m.l + ((t - x0) / Math.max(1, x1 - x0)) * (W - m.l - m.r);
  const Y = (v) => H - m.b - (v / vmax) * (H - m.t - m.b);
  const ticks = [0, 0.5, 1].map((f) => f * vmax);
  const path = pts.map((p, i) => `${i ? "L" : "M"}${X(p.t).toFixed(1)},${Y(p.v).toFixed(1)}`).join("");
  const area = `${path}L${X(x1).toFixed(1)},${Y(0)}L${X(x0).toFixed(1)},${Y(0)}Z`;
  box.innerHTML = `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">
    <g class="grid">${ticks.map((v) => `<line x1="${m.l}" x2="${W - m.r}" y1="${Y(v)}" y2="${Y(v)}"/>`).join("")}</g>
    <g class="axis">${ticks.map((v) => `<text x="${m.l - 6}" y="${Y(v) + 4}" text-anchor="end">${v.toFixed(digits)}</text>`).join("")}
      <text x="${m.l}" y="${H - 4}">${new Date(x0 * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</text>
      <text x="${W - m.r}" y="${H - 4}" text-anchor="end">${new Date(x1 * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</text></g>
    <path class="area" d="${area}"/><path class="line" d="${path}"/>
    <line class="cross" y1="${m.t}" y2="${H - m.b}" visibility="hidden"/><circle class="dot" r="4" visibility="hidden"/>
    <rect x="${m.l}" y="0" width="${W - m.l - m.r}" height="${H}" fill="transparent"/></svg>`;
  const svg = $("svg", box), cross = $(".cross", svg), dot = $(".dot", svg), tip = $("#tooltip");
  svg.addEventListener("mousemove", (ev) => {
    const r = svg.getBoundingClientRect();
    const px = ((ev.clientX - r.left) / r.width) * W;
    let best = pts[0];
    for (const p of pts) if (Math.abs(X(p.t) - px) < Math.abs(X(best.t) - px)) best = p;
    cross.setAttribute("x1", X(best.t)); cross.setAttribute("x2", X(best.t)); cross.setAttribute("visibility", "visible");
    dot.setAttribute("cx", X(best.t)); dot.setAttribute("cy", Y(best.v)); dot.setAttribute("visibility", "visible");
    tip.hidden = false; tip.style.left = ev.clientX + 12 + "px"; tip.style.top = ev.clientY - 28 + "px";
    tip.textContent = `${new Date(best.t * 1000).toLocaleTimeString()} · ${best.v.toFixed(digits)}${unit}`
      + (best.shown && best.shown > best.v * 1.25 ? ` · shown ${best.shown.toFixed(0)} with frame gen` : "");
  });
  svg.addEventListener("mouseleave", () => { cross.setAttribute("visibility", "hidden"); dot.setAttribute("visibility", "hidden"); tip.hidden = true; });
}
// Keep at most ~one point per 2 px of chart width (averaging each bucket): 1800 samples become ~300.
function thin(pts, maxPts) {
  if (pts.length <= maxPts) return pts;
  const k = Math.ceil(pts.length / maxPts), out = [];
  for (let i = 0; i < pts.length; i += k) {
    const b = pts.slice(i, i + k), n = b.length;
    out.push({ t: b[n - 1].t, v: b.reduce((a, p) => a + p.v, 0) / n,
               shown: b[n - 1].shown });
  }
  return out;
}
const CHART_EVERY_MS = 5000;   // charts redraw at most every 5 s (the numbers next to them stay live)
let overlayAsked = null;   // {on, until}: the switch the user just clicked, until the control window applies it
function renderPerfOptions() {
  const st = S.settings;
  const asked = overlayAsked && Date.now() < overlayAsked.until ? overlayAsked.on : null;
  $("#perf-overlay").checked = asked ?? !!st.fps_overlay;
  $("#perf-overlay-note").textContent = asked != null && asked !== !!st.fps_overlay ? "(switching...)" : "";
  $("#perf-live").checked = st.perf_live !== false;
  $("#perf-log-fps").checked = st.perf_log_fps !== false;
  $("#perf-log-fps").disabled = st.perf_live === false;
  $("#perf-live-box").style.display = st.perf_live === false ? "none" : "";
  $("#perf-off-note").hidden = st.perf_live !== false;
  $("#perf-off-note").style.display = st.perf_live === false ? "" : "none";
}
$("#perf-overlay").onchange = (e) => {
  overlayAsked = { on: e.target.checked, until: Date.now() + 4000 };
  saveSettings({ fps_overlay: e.target.checked });
};
$("#perf-live").onchange = (e) => {
  if (!e.target.checked) samples = [];
  lastChart = 0; saveSettings({ perf_live: e.target.checked });
};
$("#perf-log-fps").onchange = (e) => {
  if (!e.target.checked) samples = samples.map(({ fps, shown_fps, ...rest }) => rest);
  lastChart = 0; saveSettings({ perf_log_fps: e.target.checked });
};
// "Is it me or the server?" (perfdiag.py): the game's own numbers, needs Game Telemetry Debug Info in the game.
const WHO_NAME = { server: "Server", network: "Connection", pc: "Your PC" };
function renderDiag() {
  const T = S.telemetry, d = T && T.diag, st = S.settings || {};
  if (!T || !T.live) {
    html("#diag-body", `<p class="muted small">${!st.telemetry_on || !st.telemetry_passphrase_set
      ? "Needs the game's telemetry (Star Citizen 5.0+): set it up in Settings > General > Game telemetry."
      : "Waiting for the game's telemetry."}</p>`); $("#diag-n").textContent = ""; return;
  }
  if (!d) {
    html("#diag-body", `<p class="small">In Star Citizen, turn on <b>Game Telemetry Debug Info</b> (Options &gt; Comms, FOIP, VR &amp;
      Head Tracking, at the end). The game then sends its own performance numbers, and this card tells you whether a slowdown is
      <b>the server</b>, <b>your connection</b> or <b>your PC</b>, and what to do about it.</p>`); $("#diag-n").textContent = ""; return;
  }
  const a = d.avg || {}, n1 = (v, u = "", dg = 0) => (v == null ? "-" : `${Number(v).toFixed(dg)}${u}`);
  $("#diag-n").textContent = d.n ? `last ${Math.min(20, d.n)} s` : "";
  const cls = d.who === null ? (d.items.length ? "" : "lv-good") : d.items.some((i) => i.level === "bad") ? "lv-bad" : "lv-warn";
  const fm = a.frame_ms || 0, seg = (ms) => (fm && ms ? Math.min(100, (ms / fm) * 100) : 0);
  html("#diag-body", `<div class="diag-verdict ${cls}">${esc(d.verdict)}</div>`
    + (d.items.length ? `<div class="diag-items">${d.items.map((i) => `<div class="diag-item ${i.level}"><span class="tag ${i.level}">${esc(WHO_NAME[i.who])}</span>
        <b>${esc(i.title)}</b><div class="small muted">${esc(i.detail)}</div></div>`).join("")}</div>` : "")
    + `<div class="tiles" style="margin-top:10px">${[
      tile("Your FPS", n1(a.fps), a.frame_ms ? `${n1(a.frame_ms, " ms", 1)} a frame` : ""),
      tileHtml("Frame time", n1(a.frame_ms, " ms", 1), `<div class="diag-bars">${[["main thread", a.main_ms], ["render thread", a.render_ms], ["GPU", a.gpu_ms]]
        .map(([l, ms]) => `<div><span>${l}</span><i style="width:${seg(ms)}%" class="${seg(ms) >= 85 ? "hot" : ""}"></i><em>${n1(ms, " ms", 1)}</em></div>`).join("")}</div>`),
      tile("Video memory", a.vram == null ? "-" : `${Math.round(a.vram * 100)}%`, "of the driver's budget (highest)"),
      tile("Connection", n1(a.ping, " ms"), [a.loss != null ? `${n1(a.loss, "% lost", 1)}` : "", a.jitter != null ? `±${n1(a.jitter, " ms")}` : ""].filter(Boolean).join(" · ")),
      tile("Server", n1(a.server_fps, " FPS"), a.server_max_ms ? `longest frame ${n1(a.server_max_ms, " ms")}` : ""),
    ].join("")}</div>
    <p class="small muted" style="margin:8px 0 0">From the game's own numbers (Game Telemetry Debug Info), averaged over the last 20 seconds.
      The limits are rules of thumb, not CIG's.</p>`);
}
function renderPerf() {
  if (!S || view() !== "perf") return;
  renderPerfOptions();
  renderDiag();
  const sm = S.settings.perf_live === false ? [] : samples;
  const fpsAll = sm.filter((s) => s.fps != null);
  const lf = fpsAll[fpsAll.length - 1];
  $("#fps-now").textContent = lf ? `now ${lf.fps.toFixed(0)} FPS${lf.shown_fps && lf.shown_fps > lf.fps * 1.25 ? ` (shown ${lf.shown_fps.toFixed(0)} with frame gen)` : ""}` : "";
  const last = sm[sm.length - 1];
  $("#cpu-now").textContent = last ? `now ${last.cpu.toFixed(0)}%` : "";
  $("#ram-now").textContent = last ? `now ${(last.ram_mb / 1024).toFixed(1)} GB` : "";
  if (S.settings.perf_live !== false && Date.now() - lastChart >= CHART_EVERY_MS) {
    lastChart = Date.now();
    const maxPts = Math.max(60, Math.round(($("#chart-cpu").clientWidth || 600) / 2));
    const fpsPts = thin(fpsAll.map((s) => ({ t: s.t, v: s.fps, shown: s.shown_fps })), maxPts);
    if (fpsPts.length >= 2) lineChart("#chart-fps", fpsPts, { unit: " FPS", digits: 0 });
    else $("#chart-fps").innerHTML = `<div class="empty">${S.settings.perf_log_fps === false
      ? "FPS isn't sent to this page (option above) - the in-game counter still works."
      : "Turn on the FPS counter (above or in the control window) to record live FPS."}</div>`;
    lineChart("#chart-cpu", thin(sm.map((s) => ({ t: s.t, v: s.cpu })), maxPts), { unit: "%", digits: 0, yMax: 100 });
    lineChart("#chart-ram", thin(sm.map((s) => ({ t: s.t, v: s.ram_mb / 1024 })), maxPts), { unit: " GB", digits: 1 });
  }
  const labels = { cpu: "CPU", cpu_threads: "Threads", gpu: "GPU", vram_mb: "VRAM (MB)", ram_mb: "RAM (MB)", os: "OS", display: "Display",
    resolution: "Resolution", perf_index_cpu: "Perf index CPU", perf_index_gpu: "Perf index GPU", game_version: "Game version", branch: "Branch" };
  table("#sysinfo", ["Item", "Value"], Object.entries(S.perf.system).map(([k, v]) => `<tr><td class="muted">${esc(labels[k] || k)}</td><td>${esc(v)}</td></tr>`),
    "Read from the top of Game.log once the game starts.");
  table("#levels", ["Time", "Avg FPS#", "Frame ms#", "<16 ms#", "Frames#", "RAM max (GB)#"],
    S.perf.levels.map((l) => `<tr><td>${tLocal(l.ts)}</td><td class="num">${(l.fps_whole ?? 0).toFixed(1)}</td><td class="num">${(l.ms_whole ?? 0).toFixed(1)}</td>
      <td class="num">${(l.under16_whole ?? 0).toFixed(0)}%</td><td class="num">${fmtN(l.frames)}</td><td class="num">${l.mem_max_mb ? (l.mem_max_mb / 1024).toFixed(1) : ""}</td></tr>`),
    "No level summaries yet.");
}
window.addEventListener("resize", () => { lastChart = 0; renderPerf(); });

// ---------------------------------------------------------------- mining
// Screen-read signatures, rock scans and cargo (mining.py). The location picker's list is fetched once.
const RARITY_TAG = { Legendary: "bad", Epic: "warn", Rare: "good", Uncommon: "", Common: "" };
const rarityTag = (r) => r ? `<span class="tag ${RARITY_TAG[r] ?? ""}">${esc(r)}</span>` : "";
const pctTxt = (p) => (p == null ? "" : `${p}%`);
let minePlaces = null, mineDecodeTyped = null;
async function loadMinePlaces() {
  try { minePlaces = (await (await fetch("/api/mining_places")).json()).places || []; } catch { minePlaces = []; }
  if (!minePlaces.length) { setTimeout(loadMinePlaces, 3000); return; }          // the app is restarting: ask again
  renderMining();
}
function decodedRows(rows, withP) {
  return rows.map((c) => `<tr class="${c.fits ? "" : "muted"}"><td><b>${c.count} &times;</b> ${esc(c.label)} ${rarityTag(c.rarity)}</td>
    <td class="small muted">${esc(c.group)}</td><td class="num">${fmtN(c.sig)} each</td>${withP ? `<td class="num">${pctTxt(c.p)}</td>` : ""}</tr>`);
}
function renderRocksSeen() {
  const KIND = { hand: "hand", ROC: "ROC", ship: "ship" };
  table("#rocks-seen", ["Rock", "Mined by", "Times#", "Last seen", "Where you were"], (S.rocks_seen || []).map((r) =>
    `<tr><td><b>${esc(r.rock)}</b></td><td>${esc(KIND[r.kind] || r.kind)}</td><td class="num">${r.n}</td>
     <td class="small">${tLocal(r.last)}</td><td class="small">${esc(r.places.map(([p, c]) => p + (c > 1 ? " ×" + c : "")).join(", ")) || '<span class="muted">-</span>'}</td></tr>`),
    "No rocks named in the log yet this session.");
}
function renderMining() {
  renderRocksSeen();
  const M = S.mining;
  if (!M) return;
  if (minePlaces === null) { minePlaces = []; loadMinePlaces(); }
  if (oreFind === null) renderOreFind();
  const sel = $("#mine-place");
  if (document.activeElement !== sel) {
    const autoName = M.auto_place ? (minePlaces.find((p) => p.slug === M.auto_place) || {}).name || M.auto_place : "unknown";
    let opts = `<option value="auto">Auto: last quantum jump (${esc(autoName)})</option>`;
    let sys = null;
    for (const p of minePlaces) {
      if (p.system !== sys) { if (sys !== null) opts += "</optgroup>"; sys = p.system; opts += `<optgroup label="${esc(sys || "?")}">`; }
      opts += `<option value="${esc(p.slug)}">${esc(p.name)}${p.type && p.type !== "Asteroid" ? ` (${esc(p.type.toLowerCase())})` : ""}</option>`;
    }
    if (sys !== null) opts += "</optgroup>";
    if (sel.dataset.sig !== opts) { sel.innerHTML = opts; sel.dataset.sig = opts; }
    sel.value = M.picked || "auto";
  }
  $("#mine-status").textContent = `screen reading: ${M.status} · game data ${M.data_version}`;
  // last ping (or a number typed in)
  const T = mineDecodeTyped, sg = M.signature;
  if (T) {
    html($("#mine-sig"), `<div class="big">${fmtN(T.value)}</div><div class="muted small">typed in · decoded for ${esc(M.place_name || "anywhere (no location)")}</div>`);
    table("#mine-decoded", ["What", "Kind", "Base#", ...(T.place ? ["Odds#"] : [])], decodedRows(T.decoded, !!T.place), "Nothing spawns with that signature here.");
  } else if (sg) {
    html($("#mine-sig"), `<div class="big">${fmtN(sg.value)}</div><div class="muted small">${tLocal(sg.ts)} · ${esc(sg.place_name || "location unknown: pick it above")}</div>`);
    table("#mine-decoded", ["What", "Kind", "Base#", ...(sg.place ? ["Odds#"] : [])], decodedRows(sg.decoded, !!sg.place), "Nothing known spawns with that signature here.");
  } else {
    html($("#mine-sig"), `<div class="muted">No ping read yet. Ping your radar near a mining area; the number over a cluster is read off the screen.</div>`);
    table("#mine-decoded", [], []);
  }
  // last rock
  const R = M.results;
  html($("#mine-rock"), R ? `<div><b>${esc(R.rock || "?")}</b> ${R.difficulty ? `<span class="tag">${esc(R.difficulty)}</span>` : ""}</div>
    <div class="small">mass ${fmtN(R.mass)} · resistance ${R.res ?? "-"}% · instability ${R.inst ?? "-"} · ${R.scu ?? "-"} SCU</div>`
    : `<div class="muted">No rock scanned yet. Scan one in mining mode and its RESULTS panel is read.</div>`);
  table("#mine-comp", ["Share#", "Material", "Quality#"], (R ? R.comp : []).map((c) =>
    `<tr><td class="num">${c.pct}%</td><td>${esc(c.ore)}</td><td class="num">${c.q ?? ""}</td></tr>`), "");
  // chart for this place
  $("#mine-chart-note").textContent = M.place_name ? `${M.place_name}${M.place_system ? " · " + M.place_system : ""}` : "pick a location above";
  const hi = (d, n) => d.ground || n >= d.cluster[0] && n <= d.cluster[1];
  table("#mine-chart", ["Deposit", "Kind", M.chart.some((d) => d.ground) ? "Ground#" : "Odds#", "Cluster#", "1#", "2#", "3#", "4#", "5#", "6#", "7#", "8#"],
    M.chart.map((d) => `<tr><td>${esc(d.label)} ${rarityTag(d.rarity)}</td><td class="small muted">${esc(d.group)}</td>
      <td class="num">${d.ground ? `<span class="small">${esc(d.ground)}</span>` : `${d.p}%`}</td><td class="num">${d.ground ? "-" : `${d.cluster[0]}-${d.cluster[1]}`}</td>
      ${d.sums.map((v, i) => `<td class="num ${hi(d, i + 1) ? "" : "muted"}">${hi(d, i + 1) ? `<b>${fmtN(v)}</b>` : fmtN(v)}</td>`).join("")}</tr>`),
    "No mining data for this location.");
  // cargo
  const C = M.cargo;
  html($("#mine-cargo-head"), C ? `<div><b>${C.used ?? "-"} / ${C.capacity ?? "-"} SCU</b> <span class="muted small">${tLocal(C.ts)}</span></div>`
    : `<div class="muted">Not read yet (the CARGO panel of a mining ship's HUD).</div>`);
  table("#mine-cargo", ["Material", "Quality#", "SCU#"], (C ? C.items : []).map((i) =>
    `<tr><td>${esc(i.ore)}</td><td class="num">${i.q ?? ""}</td><td class="num">${i.scu}</td></tr>`), "");
  table("#mine-tally", ["Rock", "Rocks#", "Avg quality#"], M.tally.map((t) =>
    `<tr><td>${esc(t.ore)}</td><td class="num">${t.rocks}</td><td class="num">${t.avg_q ?? ""}</td></tr>`), "None here yet.");
  renderMiningGroup(M);
  table("#mine-scans", ["Time", "Rock", "Mass#", "SCU#", "Ping#"], M.scans.map((s) =>
    `<tr><td class="small">${dLocal(s.ts)}</td><td>${esc(s.rock)}</td><td class="num">${fmtN(s.mass)}</td><td class="num">${s.scu ?? ""}</td><td class="num">${s.sig ? fmtN(s.sig) : ""}</td></tr>`), "");
}
$("#mine-place").onchange = (e) => saveSettings({ mining_place: e.target.value });
const oreList = (o) => Object.entries(o || {}).map(([k, v]) => `${esc(k)} ${v}`).join(", ");
function renderMiningGroup(M) {
  const G = M.group;
  if (!G) return;
  for (const id of ["#mine-q", "#mine-q-slider"]) if (document.activeElement !== $(id)) $(id).value = G.min_q;
  $("#mine-grp-since").textContent = `since ${dLocal(G.since)} · ${G.rocks} quality ${G.min_q}+ rocks (${G.hq_scu} SCU) · ${G.scu} SCU mined in all`;
  html($("#mine-grp-note"), M.sharing
    ? `Everyone in your group with DataLink shares how much they mine (worked out from their cargo hold). A rock with an ore of quality ${G.min_q}+ goes in the rock log once it's mined, with the SCU they actually got from it. Shared encrypted, like sightings; members who were offline catch up within 30 min.`
    : "Only your own mining shows here: join or create a group (Group tab) to share it with your crew.");
  table("#mine-grp", ["Player", `Quality ${G.min_q}+ rocks#`, "SCU from them#", "SCU mined in all#", "Mined", "Quality rocks"], G.players.map((p) =>
    `<tr><td><b>${esc(p.player)}</b></td><td class="num">${p.rocks}</td><td class="num">${p.hq_scu}</td><td class="num">${p.scu}</td>
      <td class="small">${oreList(p.ores)}</td><td class="small muted">${oreList(p.found)}</td></tr>`),
    "Nothing yet. Scan a rock and mine it; your group's records show up here too.");
  html($("#mine-grp-ores"), Object.keys(G.ores).length ? `<b>Group total:</b> ${oreList(G.ores)} SCU` : "");
  table("#mine-grp-log", ["Time", "Player", "Rock", "Quality#", "SCU of it#", "SCU in all#", "Where"], G.log.map((r) =>
    `<tr><td class="small">${tLocal(r.ts)}</td><td>${esc(r.player)}</td><td>${esc(r.hq_ore || r.rock || "")}
      <span class="small muted">${oreList(r.ores)}</span></td><td class="num"><b>${r.q}</b></td>
      <td class="num"><b>${r.hq_scu}</b></td><td class="num">${r.scu}</td>
      <td class="small muted">${esc(r.place_name || r.place || "")}</td></tr>`), `No quality ${G.min_q}+ rocks mined yet.`);
}
const setMineQ = (v) => { v = Math.max(0, Math.min(1000, Math.round(Number(v) || 0))); $("#mine-q").value = v; $("#mine-q-slider").value = v; return v; };
$("#mine-q-slider").oninput = (e) => setMineQ(e.target.value);                 // follows the slider while dragging
$("#mine-q-slider").onchange = (e) => saveSettings({ mining_hq_quality: setMineQ(e.target.value) });
$("#mine-q").onchange = (e) => saveSettings({ mining_hq_quality: setMineQ(e.target.value) });
$("#mine-grp-reset").onclick = () => { if (confirm("Start a new mining tally from now? (Older records are kept, just not counted.)")) post("/api/mining_tally", { action: "reset" }); };
$("#mine-grp-12h").onclick = () => post("/api/mining_tally", { action: "12h" });
$("#mine-grp-copy").onclick = () => {
  const G = S.mining && S.mining.group;
  if (!G) return;
  const lines = [`Mining tally since ${dLocal(G.since)}: ${G.scu} SCU mined, ${G.rocks} quality ${G.min_q}+ rocks (${G.hq_scu} SCU)`]
    .concat(G.players.map((p) => `- ${p.player}: ${p.scu} SCU mined (${Object.entries(p.ores).map(([k, v]) => `${k} ${v}`).join(", ") || "-"}), ${p.rocks} quality rocks (${p.hq_scu} SCU)`))
    .concat(G.log.slice().reverse().map((r) => `  ${tLocal(r.ts)} ${r.player}: ${r.hq_ore} q${r.q}, ${r.hq_scu} SCU of it (${r.scu} in all)${r.place_name ? " at " + r.place_name : ""}`));
  if (Object.keys(G.ores).length) lines.push(`Total: ${Object.entries(G.ores).map(([k, v]) => `${k} ${v}`).join(", ")} SCU`);
  copyText(lines.join("\n"), "mining tally");
};
// ore finder (Mining tab)
let oreFind = null, oreRetry = 0, oreTurn = 0;      // last /api/mining_find answer
const ORE_MAX = 8, oreName = (o) => o.replace(/ \((Ore|Raw|R)\)$|^Raw /g, "");
let orePicks = [];       // the ores you're after: one shows its odds everywhere, more rank the places that have most of them
try { orePicks = (JSON.parse(localStorage.getItem("scdl-ores")) || []).filter((o) => typeof o === "string").slice(0, ORE_MAX); } catch { /* none kept */ }
function setOres(L) { orePicks = L; try { localStorage.setItem("scdl-ores", JSON.stringify(L)); } catch { /* not kept */ } loadOreFind(); }
async function loadOreFind() {
  const mine = ++oreTurn, ore = orePicks.join("|"), kind = $("#ore-kind").value;
  let r = null;
  try { r = await (await fetch(`/api/mining_find?ore=${encodeURIComponent(ore)}&group=${encodeURIComponent(kind)}`)).json(); } catch { /* the app is restarting */ }
  if (mine !== oreTurn) return;                          // another ore was picked meanwhile
  clearTimeout(oreRetry);
  if (!r || !(r.ores || []).length) {                  // no answer is not "no ores": keep what's there and ask again
    $("#ore-find-note").textContent = "Couldn't load the ores. Trying again...";
    oreRetry = setTimeout(loadOreFind, 3000);
    return;
  }
  oreFind = r;
  renderOreFind();
}
function renderOreFind() {
  if (oreFind === null) { oreFind = { ores: [], rows: [] }; loadOreFind(); return; }
  // the picker lists what the chosen kind of mining can find (all kinds: one group each)
  const sel = $("#ore-pick"), want = $("#ore-kind").value, picked = oreFind.picked || [];
  const KIND = { "Ship Mining": "Ship mining", "Vehicle Mining": "ROC (vehicle) mining", "FPS Mining": "Hand (FPS) mining" };
  const by = oreFind.by_group || {};
  const opts = `<option value="">${!picked.length ? "Pick an ore..." : picked.length < ORE_MAX ? "Add another ore..." : `${ORE_MAX} ores is the most`}</option>` + Object.entries(by).filter(([g]) => !want || g === want)
    .map(([g, ores]) => `<optgroup label="${esc(KIND[g] || g)}">${ores.filter((o) => !picked.includes(o)).map((o) => `<option ${picked.length < ORE_MAX ? "" : "disabled"}>${esc(o)}</option>`).join("")}</optgroup>`).join("");
  if (sel.dataset.sig !== opts) {
    sel.innerHTML = opts; sel.dataset.sig = opts;
  }
  sel.value = "";
  html("#ore-picked", picked.map((o) => `<button class="chip on" data-ore="${esc(o)}" title="Take ${esc(o)} off" aria-label="Take ${esc(o)} off">${esc(oreName(o))} ✕</button>`).join("") + (picked.length > 1 ? `<button class="chip" data-ore="">Clear</button>` : ""));
  const kind = { "Ship Mining": "ship", "Vehicle Mining": "ROC", "FPS Mining": "hand" };
  $("#ore-find-note").textContent = `${(oreFind.ores || []).length} ores in the game data (${S.mining ? S.mining.data_version : "?"})`;
  const multi = picked.length > 1;
  $("#ore-multi-n").hidden = !multi;
  if (multi) { renderOreMulti(picked, kind); return; }
  table("#ore-find", ["Place", "Kind", "Mostly#", "Some#", "Best quality#", "Rocks it's in"], oreFind.rows.map((r) => r.note
    ? `<tr><td colspan="6"><b>${esc(r.name)}</b>${r.system ? ` <span class="muted small">${esc(r.system)}</span>` : ""}
       <span class="muted small"> · ${esc(kind[r.group] || r.group)} · placed there by hand, so no odds or quality</span></td></tr>`
    : `<tr class="clickable" data-slug="${esc(r.slug)}" title="Make this your mining location">
    <td><b>${esc(r.name)}</b> <span class="muted small">${esc([r.type, r.parent && r.parent !== r.system ? r.parent : "", r.system, r.bases ? `${r.bases} mining bases in it` : ""].filter(Boolean).join(" · "))}</span></td>
    <td>${esc(kind[r.group] || r.group)}</td><td class="num">${r.main ? r.main + "%" : "-"}${r.ground ? `<div class="small muted">only on ${esc(r.ground)}</div>` : ""}</td><td class="num">${r.any}%</td>
    <td class="num">${r.q || "-"}</td><td class="small">${esc(r.rocks.join(", "))}</td></tr>`),
    picked.length ? "That ore doesn't spawn for this kind of mining." : "Pick an ore to see where it spawns. Add more to find the best place for all of them.");
}
// Several ores: a row per place, the ones with most of them at once first (mining.py find_ores).
function renderOreMulti(picked, kind) {
  const n = picked.length, R = oreFind.rows, top = R[0], all = R.filter((r) => r.here >= n).length, how = (k) => esc(kind[k] || k);
  const tools = new Set(R.flatMap((r) => r.by.map((x) => x.kind))).size > 1;
  const cell = (r, o) => {
    const x = r.ores[o];
    if (!x) return `<td class="num muted">-</td>`;
    const k = tools ? `<div class="small muted">${how(x.group)}</div>` : "", g = x.ground ? `<div class="small muted">${esc(x.ground)}</div>` : "";
    return x.main ? `<td class="num"><b>${x.main}%</b>${k}${g}</td>` : `<td class="num muted" title="Only a little of it, in ${x.any}% of the rocks there">a little${k}</td>`;
  };
  html("#ore-multi-n", !top ? "" : `${all ? `<b>${all} place${all === 1 ? " has" : "s have"} ${n === 2 ? "both" : `all ${n}`}.</b>` : `No place has ${n === 2 ? "both" : `all ${n}`}. The most is <b>${top.here} of ${n}</b>.`}
    ${tools ? "Ship, ROC and hand mining each have their own rocks, so their odds are shown apart." : ""} <b>Yours</b> is how many of the rocks there are mostly one of your ores.`);
  table("#ore-find", ["Place", "Has#", "Yours#", ...picked.map((o) => `${oreName(o)}#`)], R.map((r) => `<tr class="clickable" data-slug="${esc(r.slug)}" title="Make this your mining location">
    <td><b>${esc(r.name)}</b> <span class="muted small">${esc([r.type, r.parent && r.parent !== r.system ? r.parent : "", r.system].filter(Boolean).join(" · "))}</span></td>
    <td class="num"><b class="${r.here >= n ? "good-text" : ""}">${r.here} of ${n}</b></td>
    <td class="num">${r.by.map((x) => `<div>${x.p}%${tools || x.on ? ` <span class="small muted">${[tools ? how(x.kind) : "", x.on ? esc(x.on) : ""].filter(Boolean).join(", ")}</span>` : ""}</div>`).join("") || "-"}</td>${picked.map((o) => cell(r, o)).join("")}</tr>`)
    .concat((oreFind.notes || []).map((x) => `<tr><td colspan="${n + 3}"><b>${esc(oreName(x.ore))}:</b> ${esc(x.name)} <span class="muted small">${esc(x.system || "")} · placed there by hand, so no odds</span></td></tr>`)),
    "None of these spawn for this kind of mining.");
}
$("#ore-pick").onchange = (e) => { const o = e.target.value; if (o && !orePicks.includes(o) && orePicks.length < ORE_MAX) setOres([...orePicks, o]); };
$("#ore-picked").onclick = (e) => { const b = e.target.closest("[data-ore]"); if (b) setOres(b.dataset.ore ? orePicks.filter((o) => o !== b.dataset.ore) : []); };
$("#ore-kind").onchange = loadOreFind;
$("#ore-find").onclick = (e) => {
  const tr = e.target.closest("tr[data-slug]");
  if (tr) { saveSettings({ mining_place: tr.dataset.slug }); $("#mine-place").value = tr.dataset.slug; }
};
$("#mine-decode").oninput = async (e) => {
  const v = e.target.value.replace(/[^0-9]/g, "");
  if (!v) { mineDecodeTyped = null; renderMining(); return; }
  try {
    const r = await (await fetch(`/api/mining_decode?sig=${v}`)).json();
    mineDecodeTyped = r.ok ? r : null;
  } catch { mineDecodeTyped = null; }
  renderMining();
};

// ---------------------------------------------- PC advisor (Settings -> PC advisor, advisor.py)
let adv;               // the last scan (undefined = not asked yet)
const ADV_ORDER = { bad: 0, warn: 1, info: 2, good: 3 };
const ADV_LABEL = { bad: "Fix this", warn: "Worth changing", info: "Suggestion", good: "Looks good" };
const ADV_OPEN = { gamemode: "Open Game Mode", graphics: "Open Graphics settings", captures: "Open Captures",
  display: "Open Display settings", storage: "Open Storage", power: "Open Power settings", powerplan: "Open Power Options",
  pagefile: "Open Performance Options", coreisolation: "Open Core isolation", taskmgr: "Open Task Manager",
  shaders: "Open shader cache folder", gamecfg: "Open Game settings" };
async function loadAdvisor() {
  adv = null;
  try { adv = await (await fetch("/api/advisor")).json(); } catch { adv = { ok: false }; }
  renderAdvisor();
}
function advRow(i) {
  const btn = i.action ? `<button class="small-btn" data-adv-open="${esc(i.action)}">${esc(ADV_OPEN[i.action] || "Open")}</button>` : "";
  const link = i.link ? `<a class="small-btn" href="${esc(i.link)}" target="_blank" rel="noopener">Driver download page</a>` : "";
  const impact = i.impact && i.status !== "good" ? `<span class="tag">${esc(i.impact)} gain</span>` : "";
  return `<div class="adv-row ${esc(i.status)}"><span class="adv-dot"></span><div class="adv-body">
    <div class="adv-title"><b>${esc(i.title)}</b> ${impact}</div>
    ${i.found ? `<div class="muted small">${esc(i.found)}</div>` : ""}
    ${i.advice ? `<div class="small adv-advice">${esc(i.advice)}</div>` : ""}
    ${btn || link ? `<div class="row adv-actions">${btn}${link}</div>` : ""}</div></div>`;
}
function renderAdvisor() {
  const box = $("#adv-results");
  if (!adv || adv.none) { html(box, ""); $("#adv-when").textContent = ""; return; }
  if (!adv.ok) { html(box, `<div class="card"><div class="empty">${esc(adv.error || "The scan didn't work.")}</div></div>`); return; }
  $("#adv-when").textContent = `scanned ${tLocal(adv.ts)}${adv.game_running ? " (game running)" : ""}`;
  const items = [...adv.items].sort((a, b) => ADV_ORDER[a.status] - ADV_ORDER[b.status]);
  const pc = items.filter((i) => i.group !== "game"), game = items.filter((i) => i.group === "game");
  const count = (list) => list.reduce((n, i) => (n[i.status] = (n[i.status] || 0) + 1, n), {});
  const chips = (n) => `<div class="statchips">
    <span class="statchip bad"><b>${n.bad || 0}</b> to fix</span><span class="statchip"><b>${n.warn || 0}</b> worth changing</span>
    <span class="statchip"><b>${n.info || 0}</b> suggestions</span><span class="statchip good"><b>${n.good || 0}</b> look good</span></div>`;
  const card = (title, list, intro, emptyText) => {
    const todo = list.filter((i) => i.status !== "good"), good = list.filter((i) => i.status === "good");
    return `<div class="card"><div class="card-head"><h2>${title}</h2>${chips(count(list))}</div>${intro}
      ${todo.length ? todo.map(advRow).join("") : `<div class="empty">${emptyText}</div>`}
      ${good.length ? `<details class="adv-good"><summary>Looks good (${good.length})</summary>${good.map(advRow).join("")}</details>` : ""}</div>`;
  };
  const g = adv.game || {};
  const gameIntro = g.verdict ? `<div class="note small" style="margin-top:0"><b>${esc(g.verdict)}</b><br>
    <span class="muted">Read from the performance summaries the game writes to Game.log, ${esc(g.basis || "")}.</span></div>` : "";
  html(box, card("Your PC", pc, "", "Nothing to change - your PC is set up well for Star Citizen.")
    + (game.length ? card("Star Citizen settings", game, gameIntro, "Your game settings suit your PC.") : ""));
}
$("#adv-scan").onclick = async () => {
  const b = $("#adv-scan");
  b.disabled = true; $("#adv-status").textContent = "Scanning...";
  const r = await post("/api/advisor_scan", {});
  b.disabled = false; $("#adv-status").textContent = r && r.ok ? `Done in ${r.scan_s} s.` : "";
  if (r) { adv = r; renderAdvisor(); }
};
$("#adv-results").addEventListener("click", async (e) => {
  const b = e.target.closest("[data-adv-open]");
  if (!b) return;
  if (b.dataset.advOpen === "gamecfg") { showTab("gamecfg"); return; }
  const r = await post("/api/advisor_open", { key: b.dataset.advOpen });
  if (r && !r.ok) toast(r.error || "Couldn't open it", "bad");
});

// ---------------------------------------------- USER.cfg (Settings -> Game settings, usercfg.py)
let ucfg = null;       // what /api/usercfg answered; fetched when the Game settings sub-tab opens
async function loadUcfg() {
  ucfg = {};
  try { ucfg = await (await fetch("/api/usercfg")).json(); } catch { ucfg = { ok: false, error: "couldn't load" }; }
  renderUcfg();
}
const UCFG_TAG = { accepted: "good", "ignored by the game": "bad", "next launch": "warn" };
const ucfgTag = (st) => st ? `<span class="tag ${UCFG_TAG[st] || ""}" title="${st === "accepted" ? "The game didn't refuse it at the last launch (a misspelled or removed setting would look the same)" : ""}">${esc(st)}</span>` : "";
function ucfgControl(r) {
  const v = r.value ?? (r.kind === "range" ? r.min : r.options ? r.options[0].value : 0);
  if (r.kind === "bool") return `<input type="checkbox" class="ucfg-v" ${Number(v) ? "checked" : ""}> on`;
  if (r.kind === "choice" || r.kind === "multi") return `<select class="ucfg-v">${r.options.map((o) => `<option value="${o.value}" ${Number(v) === o.value ? "selected" : ""}>${esc(o.label)}</option>`).join("")}</select>`;
  return `<input type="range" class="ucfg-r" min="${r.min}" max="${r.max}" step="${r.step}" value="${v}" style="width:160px">
    <input type="number" class="ucfg-v" min="${r.min}" max="${r.max}" step="${r.step}" value="${v}" style="width:76px"> ${esc(r.unit || "")}`;
}
function renderUcfg() {
  const U = ucfg;
  if (!U) return;
  if (!U.ok) { html($("#ucfg"), `<tbody><tr><td class="empty">${esc(U.error || "")}</td></tr></tbody>`); return; }
  $("#ucfg-path").textContent = `${U.version || ""} · ${U.path}${U.exists ? "" : " (will be created)"}`;
  const warn = [];
  if (U.game_running) warn.push("The game is running: what you save now applies the next time you start it.");
  if (U.legacy_lines.length) warn.push(`Your USER.cfg also has launcher command-line options (${U.legacy_lines.join(" ")}), which the game doesn't take from this file. They're left as they are.`);
  $("#ucfg-warn").style.display = warn.length ? "" : "none";
  $("#ucfg-warn").textContent = warn.join(" ");
  let cat = null;
  const rows = [];
  for (const r of U.rows) {
    if (r.cat !== cat) { cat = r.cat; rows.push(`<tr class="ucfg-cat"><td colspan="4"><b>${esc(cat)}</b></td></tr>`); }
    rows.push(`<tr data-name="${esc(r.name)}">
    <td><input type="checkbox" class="ucfg-on" ${r.value != null ? "checked" : ""}></td>
    <td><b>${esc(r.label)}</b> <span class="muted small" title="${esc((r.names || [r.name]).join(", "))}">${esc(r.name)}</span>
      <span class="muted small" title="How many of the community configs we checked set it">· in ${r.src} config${r.src === 1 ? "" : "s"}</span>
      <div class="muted small">${esc(r.help)}</div>
      ${r.own != null ? `<div class="small" style="color:var(--warn)">Your own line in the file sets this too (${esc(r.own)}); the value here comes later in the file.</div>` : ""}</td>
    <td class="ucfg-ctl">${ucfgControl(r)}</td>
    <td>${r.status ? ucfgTag(r.status) : '<span class="muted small">game default</span>'}</td></tr>`);
  }
  table("#ucfg", ["Set", "Setting", "Value", "Status"], rows);
  for (const tr of $$("#ucfg tr[data-name]")) {
    const rng = $(".ucfg-r", tr), num = $(".ucfg-v", tr), on = $(".ucfg-on", tr);
    const touch = () => { on.checked = true; };
    if (rng) { rng.oninput = () => { num.value = rng.value; touch(); }; num.oninput = () => { rng.value = num.value; touch(); }; }
    else num.onchange = touch;
  }
  const ta = $("#ucfg-custom");
  if (document.activeElement !== ta) ta.value = U.custom.map((c) => c.line).join("\n");
  html($("#ucfg-custom-status"), U.custom.length ? U.custom.map((c) => `<div class="small"><code>${esc(c.line)}</code> ${ucfgTag(c.status)}</div>`).join("") : "");
}
$("#ucfg-save").onclick = async () => {
  const values = {};
  for (const tr of $$("#ucfg tr[data-name]")) {
    const v = $(".ucfg-v", tr);
    values[tr.dataset.name] = $(".ucfg-on", tr).checked ? (v.type === "checkbox" ? (v.checked ? 1 : 0) : Number(v.value)) : null;
  }
  const r = await post("/api/usercfg", { values, custom: $("#ucfg-custom").value });
  if (r && r.ok) { ucfg = r.info; renderUcfg(); $("#ucfg-msg").textContent = r.changed ? "Saved - takes effect the next time you start the game." : "Nothing changed."; }
  else toast((r && r.error) || "couldn't save", "bad");
};
$("#ucfg-reload").onclick = loadUcfg;

// ------------------------------------------------------------------- raw
function renderRaw() {
  if (view() !== "raw") return;
  const f = $("#raw-filter").value.trim().toLowerCase();
  const lines = (f ? raw.filter((l) => l.toLowerCase().includes(f)) : raw).slice(-800);
  const pre = $("#raw");
  pre.textContent = lines.join("\n");
  if ($("#raw-scroll").checked) pre.scrollTop = pre.scrollHeight;
}
$("#raw-filter").oninput = renderRaw;

// -------------------------------------------------------------- settings
function renderSettings() {
  const st = S.settings;
  for (const [id, key] of [["#set-keep", "keep_sessions"], ["#set-port", "port"]])
    if (document.activeElement !== $(id)) $(id).value = st[key];
  $("#set-sound").checked = !!st.alert_sound;
  const U = S.update || {};
  $("#update-status").textContent = `${U.status || ""}${U.available && !U.can_install ? " (running from source)" : ""}`
    + (U.available && U.can_install ? " - use 'Update now' in the control window" : "");
  $("#set-capture").checked = !!st.screen_capture;
  $("#set-namer").checked = st.server_name_ocr !== false;
  $("#set-wallet").checked = st.wallet_ocr !== false;
  renderTmSettings();
  renderPhoneSettings();
  $("#set-mining").checked = st.mining_ocr !== false;
  $("#set-rtss-close").checked = st.rtss_close_on_exit !== false;
  $("#set-capture-mode").value = st.capture_mode || "game";
  $("#set-log-scope").value = st.log_scope || "all";
  renderClips(st);
  loadBrowsers(st.browser || "");
  const LG = S.logs || {};
  $("#log-scope-info").textContent = `using ${fmtN(LG.used)} of ${fmtN(LG.total)} old logs`
    + (LG.scope === "patch" && LG.patch ? ` (patch ${LG.patch})` : LG.scope === "build" && LG.build ? ` (build ${LG.build})` : "")
    + " + the current Game.log · nothing is deleted";
  $("#set-ov-corner").value = st.overlay_corner || "top-left";
  if (document.activeElement !== $("#set-ov-size")) $("#set-ov-size").value = st.overlay_size || 16;
  $("#set-ov-server").checked = st.overlay_server !== false;
  $("#set-ov-always").checked = !!st.overlay_always;
  for (const [id, k] of OV_OPACITY) if (document.activeElement !== $(id)) ovOpacity(id, Math.round(100 * (st[k] ?? 1)));
  $("#set-ov-mode").value = st.overlay_mode || "auto";
  if (document.activeElement !== $("#set-ov-color")) $("#set-ov-color").value = (st.overlay_color || "#EFEFEF").toLowerCase();
  if (document.activeElement !== $("#set-monitor")) $("#set-monitor").value = st.capture_monitor;
}
const saveSettings = (o) => post("/api/settings", o);

// ------------------------------------------------------------------ clips (OBS replay buffer, clips.py)
// Stream overlays (obs.html): one address per overlay to paste into an OBS Browser source.
const OVERLAYS = [["ship", "Ship: hull, shields and missile warnings"], ["vitals", "Vitals: health, oxygen, water and food"],
  ["flight", "Flight: speed, height, G and fuel"], ["combat", "Combat: your latest deaths and kills"],
  ["money", "Money: how much you've made since the overlay opened"], ["deaths", "Death counter for this session"], ["jump", "Jump: where to and how long"],
  ["contract", "The contract you're tracking"], ["place", "Where you are, two minutes late so nobody can snipe you"]];
function renderOverlays() {
  const box = $("#overlay-list");
  if (box.childElementCount) return;
  html(box, OVERLAYS.map(([w, label]) => { const url = `${location.origin}/static/obs.html?w=${w}`;
    return `<div class="overlay-row"><div><b>${esc(label)}</b><div class="small muted"><code>${esc(url)}</code></div></div>
      <span class="row"><button class="small-btn" data-ovl-copy="${esc(url)}">Copy</button>
      <a class="btn-link small-btn" href="${esc(url)}&amp;solid" target="_blank" rel="noopener">Preview</a></span></div>`; }).join(""));
  box.addEventListener("click", (e) => { const b = e.target.closest("[data-ovl-copy]"); if (b) copyText(b.dataset.ovlCopy, "Overlay address"); });
}
function renderClips(st) {
  renderOverlays();
  const C = S.clips; if (!C) return;
  const keep = (id, v) => { const el = $(id); if (document.activeElement !== el) { if (el.type === "checkbox") el.checked = v; else el.value = v; } };
  keep("#clip-on", !!st.clips_on); keep("#clip-seconds", st.clip_seconds || 60); keep("#clip-quality", st.clip_quality || "Small");
  keep("#clip-hotkey", st.clip_hotkey || ""); keep("#clip-death", st.clip_on_death !== false); keep("#clip-kill", st.clip_on_kill !== false);
  keep("#clip-delay", st.clip_delay || 12);
  renderFightClips(st, C);
  $("#clip-status").textContent = !st.clips_on ? "off" : C.buffer_on ? `● ${C.status}` : C.status;
  $("#clip-status").style.color = st.clips_on ? (C.buffer_on ? "var(--good)" : "var(--warn)") : "";
  const setup = !C.obs_found ? "OBS Studio wasn't found on this PC. Install it (obsproject.com or Steam), start it once, then enable its WebSocket server."
    : !C.obs_server_enabled ? "OBS's WebSocket server is off: in OBS, Tools → WebSocket Server Settings → tick “Enable WebSocket server”." : "";
  $("#clip-setup").style.display = setup ? "" : "none"; $("#clip-setup").textContent = setup;
  const hk = C.hotkey || {};
  $("#clip-hotkey-state").textContent = !C.hotkey_supported ? "(Windows only)"
    : !st.clips_on ? "" : hk.ok === false ? "not a valid hotkey" : hk.ok
      ? (hk.presses ? `active · last pressed ${tLocal(hk.last)}` : "active · works inside the game") : "";
  $("#clip-save").disabled = !C.buffer_on;
  keep("#obs-auto", !!st.obs_autostart);
  const inst = C.obs_installs, win = Array.isArray(inst);   // OBS launching is Windows only
  $("#obs-row").style.display = win ? "" : "none"; $("#obs-auto-row").style.display = win ? "" : "none";
  $("#obs-pick-row").style.display = win && inst.length > 1 ? "" : "none";
  if (win && inst.length > 1) {
    const opts = inst.map((i) => `<option value="${esc(i.path)}">${i.steam ? "Steam" : "Regular install"}${i.version ? " " + esc(i.version) : ""} - ${esc(i.path)}</option>`).join("");
    if ($("#obs-pick").dataset.opts !== opts) { html("#obs-pick", opts); $("#obs-pick").dataset.opts = opts; }
    const cur = inst.find((i) => i.path.toLowerCase() === (st.obs_path || "").toLowerCase()) || inst[0];
    keep("#obs-pick", cur.path);
  }
  $("#obs-start").disabled = !win || !inst.length || C.obs_running;
  $("#obs-state").textContent = !win ? "" : !inst.length ? "OBS Studio isn't installed - get it free from obsproject.com"
    : C.obs_running ? "OBS is running" : `OBS isn't running${inst.length === 1 ? ` (${inst[0].steam ? "Steam" : "regular install"})` : ""}`;
  // the clip browser re-reads the folder when it changes (a new clip saved, the folder learned) or on first view
  const key = `${C.folder}|${(C.recent || []).length}|${((C.recent || [])[0] || {}).name || ""}`;
  if (clipList === null || key !== clipListKey) { clipListKey = key; loadClipList(); }
}
$("#clip-on").onchange = (e) => saveSettings({ clips_on: e.target.checked });
$("#clip-seconds").onchange = (e) => saveSettings({ clip_seconds: Number(e.target.value) || 60 });
$("#clip-quality").onchange = (e) => saveSettings({ clip_quality: e.target.value });
$("#clip-hotkey").onchange = async (e) => { const r = await saveSettings({ clip_hotkey: e.target.value.trim().toLowerCase() }); if (r && r.ok === false) toast(r.error, "bad"); };
$("#clip-death").onchange = (e) => saveSettings({ clip_on_death: e.target.checked });
$("#clip-kill").onchange = (e) => saveSettings({ clip_on_kill: e.target.checked });
$("#obs-pick").onchange = (e) => saveSettings({ obs_path: e.target.value });
$("#obs-auto").onchange = (e) => saveSettings({ obs_autostart: e.target.checked });
$("#obs-start").onclick = async () => {
  const r = await post("/api/obs_launch", {});
  toast(r && r.ok ? (r.already ? "OBS is already running" : "Starting OBS…") : (r && r.error) || "couldn't start OBS", r && r.ok ? "good" : "bad");
};
// --- Fight clips (fights.py): sliders for when a fight starts / ends, and recording markers
const FIGHT_DEFAULT = { fight_foot_dmg: 10, fight_ship_hull: 5, fight_ship_shields: 30, fight_quiet_foot: 15, fight_quiet_ship: 20, fight_gap: 2 };
function fightLabel(el) { const k = el.dataset.fset, v = Number(el.value); return k === "fight_gap" && v === 0 ? "no limit" : v + el.dataset.unit; }
function renderFightClips(st, C) {
  const F = C.fights || {};
  const keepC = (id, v) => { const el = $(id); if (document.activeElement !== el) el.checked = v; };
  keepC("#fight-on", !!st.fight_clips); keepC("#fight-gun", st.fight_gunfire !== false); keepC("#fight-mark", st.fight_markers !== false);
  $$("[data-fset]").forEach((el) => {
    if (document.activeElement !== el) el.value = st[el.dataset.fset] ?? FIGHT_DEFAULT[el.dataset.fset];
    const out = document.querySelector(`[data-fval="${el.dataset.fset}"]`); if (out) out.textContent = fightLabel(el);
  });
  $("#fight-state").textContent = !st.fight_clips ? "off" : !st.clips_on ? "turn clips on above" : !st.telemetry_on ? "needs the game's telemetry"
    : F.active ? `● fight going on (${F.active === "ship" ? "ship" : "on foot"})` : `watching${F.saved ? ` · ${F.saved} saved` : ""}`;
  $("#fight-state").style.color = st.fight_clips && F.active ? "var(--warn)" : "";
  // the gunfire test: does the game's rumble value move for hand-held guns? Shows what it saw this run.
  const seen = (x) => (x > 0.05 ? `<span class="lv-good">yes (${x})</span>` : "not yet");
  html("#fight-gun-state", `Your gunfire seen this run - on foot: ${seen(F.gun_foot || 0)} · in a ship: ${seen(F.gun_ship || 0)}.
    If it stays "not yet" on foot after you've fired, the game doesn't send it for hand-held guns.`);
  const M = C.markers || [];
  html("#fight-markers", M.length ? `<table class="tbl"><thead><tr><th>In the recording</th><th>Fight</th><th></th></tr></thead><tbody>${M.map((m) =>
    `<tr><td>${esc(m.at)}</td><td>${esc(m.label)}</td><td class="small muted">${m.chapter ? "chapter" : "time only"}</td></tr>`).join("")}</tbody></table>` : "");
}
$("#fight-on").onchange = (e) => saveSettings({ fight_clips: e.target.checked });
$("#fight-gun").onchange = (e) => saveSettings({ fight_gunfire: e.target.checked });
$("#fight-mark").onchange = (e) => saveSettings({ fight_markers: e.target.checked });
$("#fight-card").addEventListener("input", (e) => { const el = e.target.closest("[data-fset]"); if (el) document.querySelector(`[data-fval="${el.dataset.fset}"]`).textContent = fightLabel(el); });
$("#fight-card").addEventListener("change", (e) => { const el = e.target.closest("[data-fset]"); if (el) saveSettings({ [el.dataset.fset]: Number(el.value) }); });
$("#clip-delay").onchange = (e) => saveSettings({ clip_delay: Number(e.target.value) || 12 });
$("#top-clip").onclick = () => $("#clip-save").onclick();
$("#clip-save").onclick = async () => { const r = await post("/api/clip_save", {}); toast(r && r.ok ? "Saving a clip…" : (r && r.error) || "couldn't save", r && r.ok ? "good" : "bad"); };
$("#set-keep").onchange = (e) => saveSettings({ keep_sessions: Number(e.target.value) || 10 });
$("#set-port").onchange = (e) => saveSettings({ port: Number(e.target.value) || 3970 });
$("#set-sound").onchange = (e) => { saveSettings({ alert_sound: e.target.checked }); if (e.target.checked) beep(false); };
$("#test-capture").onclick = async () => {
  const r = await post("/api/test_capture", {});
  if (r && r.ok) toast("Capturing... check the Combat tab in a few seconds (click the 'Screen capture test' row).", "good");
  else if (r) toast("Can't capture: " + r.error, "bad");
};
$("#update-check").onclick = async () => { const r = await post("/api/update_check", {}); if (r) toast(r.status, r.available ? "good" : "info"); };
// ---------------------------------------------------------------- history range (Settings)
const isoDay = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
function renderHistory() {
  const H = S.history;
  $("#history-banner").style.display = H ? "" : "none";
  if (H) $("#history-banner-text").textContent =
    `Showing history ${H.from} – ${H.to}: ${H.status}. Live updates are paused.`;
  if (view() !== "history") return;
  $("#hist-state").textContent = H ? `showing ${H.from} – ${H.to} (${H.status})` : "showing your last session (live)";
  $("#hist-live").style.display = H ? "" : "none";
  for (const id of ["#hist-from", "#hist-to"]) if (!$(id).value) $(id).value = H ? H[id === "#hist-from" ? "from" : "to"] : isoDay(new Date());
}
async function loadHistory(from, to) {
  const r = await post("/api/history", { from, to });
  if (r && !r.ok) toast(r.error, "bad");
  else if (r) toast(`Loading ${from} – ${to}…`, "info");
}
$("#hist-load").onclick = () => loadHistory($("#hist-from").value, $("#hist-to").value);
$$(".hist-quick button").forEach((b) => b.onclick = () => {
  const to = new Date(), from = new Date(); from.setDate(from.getDate() - (Number(b.dataset.days) - 1));
  $("#hist-from").value = isoDay(from); $("#hist-to").value = isoDay(to);
  loadHistory(isoDay(from), isoDay(to));
});
const backToLive = async () => { await post("/api/history", { live: true }); toast("Back to your last session", "good"); };
$("#hist-live").onclick = backToLive;
$("#history-live").onclick = backToLive;
$("#set-capture").onchange = (e) => saveSettings({ screen_capture: e.target.checked });
$("#set-namer").onchange = (e) => saveSettings({ server_name_ocr: e.target.checked });
$("#set-wallet").onchange = (e) => saveSettings({ wallet_ocr: e.target.checked });
$("#set-tm-on").onchange = (e) => saveSettings({ telemetry_on: e.target.checked });
$("#set-tm-notices").onchange = (e) => saveSettings({ tm_notices: e.target.checked });
$("#set-tm-sound").onchange = (e) => saveSettings({ tm_notice_sound: e.target.checked });
$("#set-tm-voice").onchange = (e) => { saveSettings({ tm_voice: e.target.checked }); if (e.target.checked) { S.settings.tm_voice = true; say("Voice callouts on"); } };
$("#set-tm-gpws").onchange = (e) => saveSettings({ tm_gpws: e.target.checked });
$("#set-tm-land").onchange = (e) => saveSettings({ tm_land_view: e.target.checked });
for (const k of ["land", "combat", "qt"]) $(`#set-tm-voice-${k}`).onchange = (e) => saveSettings({ [`tm_voice_${k}`]: e.target.checked });
// --- Phone or tablet (phone.py): pair a phone with a one-time QR code; it then gets the Ship tab only.
let phoneSt = null, phoneQr = null, phoneAsked = false;
async function phoneCall(action, id = "") {
  const r = await post("/api/phone", { action, id });
  if (r) {
    phoneSt = r.status || phoneSt;
    if (action === "pair") phoneQr = r.ok ? { svg: r.svg, url: r.url, until: Date.now() + r.expires_in * 1000 } : null;
    if (r.ok === false && r.error) toast(r.error, "bad");
  }
  renderPhoneSettings();
}
function renderPhoneSettings() {
  const st = S.settings || {};
  $("#set-phone-on").checked = !!st.phone_access;
  if (!phoneSt) { if (!phoneAsked) { phoneAsked = true; phoneCall("status"); } return; }
  if (phoneQr && Date.now() > phoneQr.until) phoneQr = null;
  const P = phoneSt;
  $("#ph-status").textContent = !P.on ? "off" : P.running ? `on · ${P.devices.length} paired` : "couldn't start";
  if (!P.on) { html("#ph-body", P.devices.length ? `<p class="small muted">${P.devices.length} phone(s) still paired: they can connect again when you turn this back on.
    <button class="ghost small-btn" data-ph="remove_all">Remove all</button></p>` : ""); return; }
  if (!P.running) { html("#ph-body", `<p class="lv-bad small">${esc(P.error || "couldn't start")}</p>`); return; }
  const until = phoneQr ? new Date(phoneQr.until).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "";
  html("#ph-body", `<div class="ph-row">
      <div>${phoneQr ? `<div class="ph-qr">${phoneQr.svg}</div><p class="small muted">Scan this with your phone's camera. It works <b>once</b>, until ${esc(until)}.
        <br><span class="small">${esc(phoneQr.url.split("?")[0])}</span></p>`
        : `<button class="primary" data-ph="pair">Connect a phone</button>
           <p class="small muted">Shows a QR code. Your phone must be on the same Wi-Fi as this PC.</p>`}</div>
      <div><table class="tbl"><thead><tr><th>Paired</th><th>Since</th><th>Last used</th><th></th></tr></thead><tbody>
        ${P.devices.map((d) => `<tr><td>${esc(d.name)}</td><td class="small">${esc(new Date(d.added * 1000).toLocaleDateString())}</td>
          <td class="small">${esc(ago(d.seen * 1000))}</td><td><button class="ghost small-btn" data-ph="remove" data-id="${esc(d.id)}">Remove</button></td></tr>`).join("")
          || `<tr><td colspan="4" class="muted">No phone yet.</td></tr>`}
      </tbody></table>${P.devices.length > 1 ? `<button class="ghost small-btn" data-ph="remove_all">Remove all</button>` : ""}</div></div>`);
}
$("#set-phone-on").onchange = async (e) => { phoneQr = null; await saveSettings({ phone_access: e.target.checked }); phoneCall("status"); };
$("#ph-body").addEventListener("click", (e) => {
  const b = e.target.closest("[data-ph]"); if (!b) return;
  if (b.dataset.ph !== "pair" && !confirm("Remove this phone? It stops working at once (pair it again to use it).")) return;
  phoneCall(b.dataset.ph, b.dataset.id || "");
});
$("#set-tm-port").onchange = (e) => saveSettings({ telemetry_port: Number(e.target.value) || 2942 });
$("#set-tm-save").onclick = async () => {
  const el = $("#set-tm-pass"), pp = el.value.trim();
  if (!pp) { toast("Paste the passphrase from the game first", "warn"); return; }
  const r = await saveSettings({ telemetry_passphrase: pp, telemetry_on: true });
  if (r && r.ok) { el.value = ""; toast("Passphrase saved - connecting to the game", "good"); }
  else if (r) toast(r.error || "Couldn't save the passphrase", "bad");
};
$("#set-mining").onchange = (e) => saveSettings({ mining_ocr: e.target.checked });
$("#set-rtss-close").onchange = (e) => saveSettings({ rtss_close_on_exit: e.target.checked });
$("#set-ov-corner").onchange = (e) => saveSettings({ overlay_corner: e.target.value });
$("#set-ov-size").onchange = (e) => saveSettings({ overlay_size: Math.min(40, Math.max(9, Number(e.target.value) || 16)) });
$("#set-ov-server").onchange = (e) => saveSettings({ overlay_server: e.target.checked });
$("#set-ov-always").onchange = (e) => saveSettings({ overlay_always: e.target.checked });
const OV_OPACITY = [["#set-ov-opacity", "overlay_opacity"], ["#set-ov-bg", "overlay_bg_opacity"]];
function ovOpacity(id, v) { $(id).value = v; $(id + "-n").textContent = `${v}%`; }
for (const [id, k] of OV_OPACITY) {
  $(id).oninput = (e) => ovOpacity(id, e.target.value);
  $(id).onchange = (e) => saveSettings({ [k]: Number(e.target.value) / 100 });
}
$("#set-ov-mode").onchange = (e) => saveSettings({ overlay_mode: e.target.value });
$("#set-ov-color").onchange = (e) => saveSettings({ overlay_color: e.target.value.toUpperCase() });
$("#set-capture-mode").onchange =(e) => saveSettings({ capture_mode: e.target.value });
// The browsers Windows lists as installed, fetched once; the dashboard opens in the chosen one (browsers.py).
var browserList = null;   // var, not let: renderSettings may run before this line while the page loads
async function loadBrowsers(chosen) {
  if (browserList == null) {
    browserList = [];
    try { browserList = (await (await fetch("/api/browsers")).json()).browsers || []; } catch (_) { browserList = null; return; }
  }
  const sel = $("#set-browser");
  if (sel.options.length !== browserList.length + 1) {
    html("#set-browser", `<option value="">Windows' default browser</option>` + browserList.map((b) =>
      `<option value="${esc(b.path)}" title="${esc(b.path)}">${esc(b.name)}</option>`).join(""));
  }
  if (document.activeElement !== sel) sel.value = chosen;
}
$("#set-browser").onchange = (e) => saveSettings({ browser: e.target.value });
$("#set-browser-try").onclick = () => { post("/api/open_dashboard", {}); toast("Opening a dashboard tab…", "info"); };
$("#set-log-scope").onchange = (e) => { saveSettings({ log_scope: e.target.value }); ecoData = null; };
$("#set-monitor").onchange =(e) => saveSettings({ capture_monitor: Number(e.target.value) || 1 });
$("#open-session").onclick = () => post("/api/open_folder", { which: "session" });
$("#open-data").onclick = () => post("/api/open_folder", { which: "data" });

function renderInstalls(info) {
  if (!info) return;
  const sel = $("#version-select");
  sel.innerHTML = info.installs.map((i) => `<option value="${esc(i.version)}" ${i.version === info.active ? "selected" : ""}>${esc(i.version)}${i.log_exists ? "" : " (no log)"}</option>`).join("")
    || `<option>no install found</option>`;
  table("#installs", ["Version", "Folder", "Game.log", "Build"],
    info.installs.map((i) => `<tr><td>${esc(i.version)}${i.version === info.active ? ' <span class="tag good">active</span>' : ""}</td><td class="small">${esc(i.path)}</td>
      <td>${i.log_exists ? "present" : '<span class="muted">not yet</span>'}</td><td class="small muted">${esc([i.build.branch, i.build.build].filter(Boolean).join(" / "))}</td></tr>`),
    "No Star Citizen install found on any drive.");
}
$("#version-select").onchange = (e) => post("/api/version", { version: e.target.value });

async function post(url, body) {
  try {
    const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    return await r.json();
  } catch (e) { toast("Request failed: " + e.message, "bad"); }
}

// Every table in a card scrolls inside its own frame, so it fills the card and a long one doesn't stretch the page.
for (const t of $$(".card > .tbl, .card [data-sub-name] > .tbl")) { const w = document.createElement("div"); w.className = "tbl-wrap"; t.replaceWith(w); w.append(t); }
showTab(activeTab);
connect();

// ---------------------------------------------- executive hangar timer (top bar; exechangar.py has the numbers)
function tickExec() {
  const E = S && S.exec_hangar, el = $("#st-exec");
  if (!E || !el) return;
  const t = ((Date.now() - new Date(E.anchor).getTime()) % E.cycle_ms + E.cycle_ms) % E.cycle_ms;
  const open = t < E.open_ms, left = Math.round(((open ? E.open_ms : E.cycle_ms) - t) / 1000);
  const hms = `${Math.floor(left / 3600) ? Math.floor(left / 3600) + "h " : ""}${String(Math.floor(left / 60) % 60).padStart(2, "0")}m ${String(left % 60).padStart(2, "0")}s`;
  el.textContent = open ? `exec hangar: OPEN · closes in ${hms}` : `exec hangar: closed · opens in ${hms}`;
  el.className = "pill clickable " + (open ? "good" : "");
  el.title = el.title.split(" [")[0] + (E.synced_by_you ? " [synced by you]" : " [shared community timing]");
}
setInterval(tickExec, 1000);
$("#st-exec").onclick = async () => {
  if (!confirm("Did the executive hangar doors open just now?" + String.fromCharCode(10, 10) + "OK sets the timer from this moment.")) return;
  await post("/api/exec_sync", {}); toast("Executive hangar timer synced", "good");
};
$("#st-exec").oncontextmenu = async (e) => {
  e.preventDefault();
  if (!confirm("Go back to the shared community timing for the executive hangar?")) return;
  await post("/api/exec_sync", { clear: true }); toast("Executive hangar timer: shared timing", "good");
};

// ---------------------------------------------- sub-tabs for Mining and Economy (data-subtabs / data-sub-of)
// The panels keep their element ids, so the render functions fill them whether or not they're showing.
function initSubtabs(name, def) {
  const bar = document.querySelector(`[data-subtabs="${name}"]`);
  if (!bar) return;
  const show = (sub) => {
    localStorage.setItem("sub-" + name, sub);
    bar.querySelectorAll(".chip").forEach((c) => c.classList.toggle("on", c.dataset.sub === sub));
    document.querySelectorAll(`[data-sub-of="${name}"]`).forEach((el) => { el.hidden = el.dataset.subName !== sub; });
  };
  bar.onclick = (e) => { const b = e.target.closest("[data-sub]"); if (b) show(b.dataset.sub); };
  const saved = localStorage.getItem("sub-" + name);
  show(saved && bar.querySelector(`[data-sub="${saved}"]`) ? saved : def);
}
initSubtabs("mining", "live");
initSubtabs("economy", "overview");

// ---------------------------------------------- Clips tab: recent clips browser (/api/clips_list, /clipfile/<name>)
let clipList = null, clipListKey = "";
async function loadClipList() {
  try { clipList = await (await fetch("/api/clips_list")).json(); } catch { clipList = { folder: null, clips: [] }; }
  renderClipBrowser();
}
const fmtSize = (b) => b >= 1 << 30 ? (b / (1 << 30)).toFixed(1) + " GB" : (b / (1 << 20)).toFixed(0) + " MB";
function renderClipBrowser() {
  if (!clipList) return;
  $("#clips-folder").textContent = clipList.folder || "folder not known yet - connect OBS once";
  $("#clips-folder").title = clipList.folder || "";
  const q = $("#clips-search").value.trim().toLowerCase();
  const list = clipList.clips.filter((c) => !q || c.name.toLowerCase().includes(q));
  $("#c-clips").textContent = clipList.clips.length || "";
  const mkv = clipList.clips.filter((c) => !c.playable).length;
  $("#clips-mkv").hidden = !mkv;
  if (mkv) html("#clips-mkv", `⚠ ${mkv === clipList.clips.length ? "These clips" : mkv + " of these clips"} can't play here: the page only plays
    .mp4, .mov and .webm, and OBS saves .mkv by default. Use "Show in folder" to watch them in your video player.`);
  html("#clips-grid", list.length ? list.map((c) => {
    const src = "/clipfile/" + encodeURIComponent(c.name);
    return `<div class="clip-card">
      ${c.playable ? `<video src="${src}#t=0.5" preload="metadata" controls></video>`
        : `<div class="clip-noplay">⚠ Can't play .${esc(c.name.split(".").pop().toLowerCase())} here<br>(only .mp4, .mov, .webm)<br>Use "Show in folder".</div>`}
      <div class="clip-title" title="${esc(c.name)}">${esc(c.title)}</div>
      <div class="muted small">${esc(dLocal(c.mtime))} · ${fmtSize(c.size)}
        <button class="small-btn" data-show="${esc(c.name)}">Show in folder</button></div>
    </div>`;
  }).join("") : `<div class="empty">${clipList.folder ? (q ? "No clips match." : "No videos in the clips folder yet.") : "DataLink learns where OBS saves clips the first time it connects to OBS."}</div>`);
}
$("#clips-search").oninput = renderClipBrowser;
$("#clips-refresh").onclick = loadClipList;
$("#clips-grid").onclick = async (e) => {
  const b = e.target.closest("[data-show]"); if (!b) return;
  const r = await post("/api/clips_open", { name: b.dataset.show }); if (r && r.ok === false) toast(r.error, "bad");
};
$("#clips-open-folder").onclick = async () => {
  const r = await post("/api/clips_open", {}); if (r && r.ok === false) toast(r.error, "bad");
};

// ---------------------------------------------- Replay tab: the flight recorder (/api/flights, /api/flight?id=)
// The recordings stay in the app's data folder on this PC. Reading one back sends nothing anywhere.
let frList = null, frCur = null, frZoom = null, frHover = null, frBusy = false;
const durTxt = (s) => (s == null ? "-" : s >= 3600 ? `${Math.floor(s / 3600)}h ${String(Math.floor(s / 60) % 60).padStart(2, "0")}m`
  : s >= 60 ? `${Math.floor(s / 60)}m ${String(Math.floor(s % 60)).padStart(2, "0")}s` : `${Math.round(s)}s`);
const EV_GLYPH = { actor_downed: ["✚", "downed", "bad"], actor_dead: ["☠", "died", "bad"], actor_respawn: ["↺", "respawned", ""],
  actor_enter_seat: ["▲", "took a seat", ""], actor_leave_seat: ["▼", "left a seat", ""], actor_spawn: ["•", "spawned", ""] };
async function loadFlights() {
  try { frList = await (await fetch("/api/flights")).json(); } catch (_) { return; }
  renderReplay();
}
async function openFlight(id) {
  if (frBusy) return;
  frBusy = true; html("#fr-info", `<span class="muted">Reading the recording…</span>`); $("#fr-view").hidden = false;
  try {
    const r = await (await fetch("/api/flight?id=" + encodeURIComponent(id))).json();
    if (!r.ok) { toast(r.error || "Couldn't read it", "bad"); return; }
    frCur = r; frZoom = null; frHover = null;
    $("#fr-video").hidden = true; $("#fr-video").removeAttribute("src");
    renderFlight();
  } finally { frBusy = false; }
}
function renderReplay() {
  const st = S.settings || {};
  $("#fr-on").checked = !!st.tm_record;
  if (document.activeElement !== $("#fr-keep")) $("#fr-keep").value = st.tm_record_keep_mb || 1000;
  if (frList === null) { loadFlights(); return; }
  $("#fr-status").textContent = frList.recording ? "recording now" : frList.on ? "records while you play" : "off";
  $("#fr-status").className = "small " + (frList.recording ? "lv-good" : "muted");
  table("#fr-list", ["Started", "Length", "Ships", "Places", "Fights#", "Size#", ""], frList.flights.map((f) =>
    `<tr class="${frCur && frCur.flight.id === f.id ? "sel" : ""}"><td>${esc(dLocal(f.start))}${f.live ? ' <span class="tag good">recording</span>' : ""}</td>
     <td>${f.duration != null ? durTxt(f.duration) : `<span class="muted small">${f.live ? "-" : "open it once"}</span>`}</td>
     <td class="small">${esc((f.ships || []).join(", "))}</td><td class="small muted">${esc((f.places || []).join(", "))}</td>
     <td class="num">${f.fights_n ?? ""}</td><td class="num small">${f.size < 1048576 ? Math.max(1, Math.round(f.size / 1024)) + "&nbsp;KB" : (f.size / 1048576).toFixed(1) + "&nbsp;MB"}</td>
     <td><button class="small-btn primary" data-fr="view" data-id="${esc(f.id)}">Replay</button>
       <button class="small-btn ghost" data-fr="show" data-id="${esc(f.id)}">Show in folder</button>
       ${f.live ? "" : `<button class="small-btn ghost" data-fr="share" data-id="${esc(f.id)}" title="A copy without your handle, aUEC balance, contract ids or server, for sharing a fight">Save a copy to share</button>`}
       ${f.live ? "" : `<button class="small-btn ghost" data-fr="delete" data-id="${esc(f.id)}">Delete</button>`}</td></tr>`),
    frList.on ? "No recordings yet. Fly with the game's telemetry on, and your flights show up here." : "The flight recorder is off. Tick \"record my flights\" above to keep your flights for replays.");
}
// one point a second: [t, hull, shields, health, speed, warn]
function frAt(t) {
  const P = frCur.flight.points; let lo = 0, hi = P.length - 1;
  while (lo < hi) { const m = (lo + hi + 1) >> 1; if (P[m][0] <= t) lo = m; else hi = m - 1; }
  return P[lo];
}
const frLast = (list, t) => { let x = null; for (const it of list) { if (it[0] > t) break; x = it[1]; } return x; };
const clockAt = (t) => (frCur.flight.start_ms ? new Date(frCur.flight.start_ms + t * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" }) : `+${durTxt(t)}`);
function frFightStats(x) {
  const P = frCur.flight.points.filter((p) => p[0] >= x.start - 1 && p[0] <= x.end + 1);
  const span = (i) => { const v = P.map((p) => p[i]).filter((n) => n != null); return v.length ? [v[0], Math.min(...v), v[v.length - 1]] : null; };
  const ev = frCur.flight.events.filter((e) => e[0] >= x.start - 1 && e[0] <= x.end + 2).map((e) => e[1]);
  return { hull: span(1), shld: span(2), hp: span(3), downed: ev.includes("actor_downed"), died: ev.includes("actor_dead") };
}
function renderFlight() {
  if (!frCur) return;
  const F = frCur.flight, dur = Math.max(1, F.duration || 1), z = frZoom || [0, dur];
  const W = 1000, H = 230, top = 22, bot = 200, x = (t) => ((t - z[0]) / (z[1] - z[0])) * W, y = (v) => bot - (v / 100) * (bot - top);
  const line = (i) => { let d = "", pen = false;
    for (const p of F.points) { if (p[0] < z[0] - 1 || p[0] > z[1] + 1) continue;
      if (p[i] == null) { pen = false; continue; } d += `${pen ? "L" : "M"}${x(p[0]).toFixed(1)},${y(p[i]).toFixed(1)}`; pen = true; }
    return d; };
  const fights = F.fights.map((f, i) => `<rect class="fr-fight" data-fi="${i}" x="${x(f.start).toFixed(1)}" y="${top}" width="${Math.max(2, x(f.end) - x(f.start)).toFixed(1)}" height="${bot - top}"><title>${esc(f.reason || "Fight")}: ${durTxt(f.end - f.start)}</title></rect>`).join("");
  const warn = F.points.filter((p) => p[5] && p[0] >= z[0] && p[0] <= z[1]).map((p) =>
    `<rect class="fr-warn ${p[5].includes("m") ? "m" : "h"}" x="${x(p[0]).toFixed(1)}" y="${bot + 2}" width="${Math.max(1, W / (z[1] - z[0])).toFixed(1)}" height="5"></rect>`).join("");
  const evs = F.events.filter((e) => ["actor_downed", "actor_dead", "actor_respawn"].includes(e[1]) && e[0] >= z[0] && e[0] <= z[1]).map((e) =>
    `<text class="fr-ev ${EV_GLYPH[e[1]][2]}" x="${x(e[0]).toFixed(1)}" y="${bot + 22}" text-anchor="middle">${EV_GLYPH[e[1]][0]}<title>${EV_GLYPH[e[1]][1]} at ${clockAt(e[0])}</title></text>`).join("");
  const clips = (frCur.clips || []).map((c, i) => `<rect class="fr-clip" data-ci="${i}" x="${x(c.start).toFixed(1)}" y="4" width="${Math.max(3, x(c.end) - x(c.start)).toFixed(1)}" height="10"><title>Clip: ${esc(c.title)} (click to play)</title></rect>`).join("");
  const grid = [0, 25, 50, 75, 100].map((v) => `<line class="fr-grid" x1="0" x2="${W}" y1="${y(v)}" y2="${y(v)}"></line><text class="fr-axis" x="4" y="${y(v) - 2}">${v}%</text>`).join("");
  const cur = frHover != null ? `<line class="fr-cursor" x1="${x(frHover)}" x2="${x(frHover)}" y1="${top}" y2="${bot}"></line>` : "";
  html("#fr-chart", `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" class="fr-svg">${grid}${fights}${clips}
    <path class="fr-l hull" d="${line(1)}"></path><path class="fr-l shld" d="${line(2)}"></path><path class="fr-l hp" d="${line(3)}"></path>${warn}${evs}${cur}</svg>
    <div class="fr-scale small muted"><span>${clockAt(z[0])}</span><span>${clockAt((z[0] + z[1]) / 2)}</span><span>${clockAt(z[1])}</span></div>`);
  html("#fr-head", `<h2>${esc(dLocal(F.id.replace("_", "T").replace(/-(\d\d)-(\d\d)$/, ":$1:$2")))} · ${durTxt(F.duration)}${F.live ? ' <span class="tag good">still recording</span>' : ""}</h2>
    <span class="small"><span class="fr-key hull"></span>hull <span class="fr-key shld"></span>shields <span class="fr-key hp"></span>your health
    <span class="fr-key fight"></span>fight <span class="fr-key clip"></span>OBS clip
    ${frZoom ? `<button class="small-btn" data-fr="all">Whole flight</button>` : ""}${F.live ? `<button class="small-btn" data-fr="reload">Refresh</button>` : ""}</span>`);
  frInfo();
  table("#fr-fights", ["Fight", "When", "Length", "Fire", "Hull#", "Shields (lowest)#", "Your health#", ""], F.fights.map((f, i) => {
    const s = frFightStats(f), clip = (frCur.clips || []).findIndex((c) => c.start <= f.end && c.end >= f.start);
    const lost = (a) => (a ? (a[0] - a[2] > 0 ? `<span class="lv-bad">-${a[0] - a[2]}%</span>` : "no loss") : "-");
    return `<tr><td>${esc(f.reason || (s.died ? "Fight (you died)" : "Fight"))}${s.downed ? ' <span class="tag bad">downed</span>' : ""}${s.died ? ' <span class="tag bad">died</span>' : ""}</td>
      <td>${clockAt(f.start)}</td><td>${durTxt(f.end - f.start)}</td>
      <td class="small" title="${f.fire ? esc(HIT_TIP[f.fire]) : ""}">${f.fire ? esc(hitText({ kind: f.fire, from: f.side })) : `<span class="muted">-</span>`}</td><td class="num">${lost(s.hull)}</td>
      <td class="num">${s.shld ? `${s.shld[1]}%` : "-"}</td><td class="num">${lost(s.hp)}</td>
      <td><button class="small-btn" data-fr="zoom" data-fi="${i}">Zoom in</button>${clip >= 0 && frCur.clips[clip].playable ? ` <button class="small-btn primary" data-fr="clip" data-ci="${clip}" data-t="${f.start}">Play clip</button>` : ""}</td></tr>`;
  }), "No fights in this recording (by your Fight clip thresholds on the Clips tab).");
}
function frInfo() {
  const F = frCur.flight, t = frHover ?? (frZoom ? frZoom[0] : 0), p = frAt(t);
  if (!p) { html("#fr-info", ""); return; }
  const near = F.events.filter((e) => Math.abs(e[0] - t) <= 3 && EV_GLYPH[e[1]]).map((e) => EV_GLYPH[e[1]][1]);
  html("#fr-info", `<div class="tiles">${[
    tile("Time", `<span class="fr-ship">${clockAt(p[0])}</span>`, frHover != null ? "under the cursor" : "move over the chart"),
    tile("Ship", `<span class="fr-ship">${esc(frLast(F.ships, t) || "on foot")}</span>`, frLast(F.places, t) || ""),
    tile("Hull", p[1] == null ? "-" : `<span class="${lv(p[1])}">${p[1]}%</span>`, p[2] == null ? "" : `shields ${p[2]}%`),
    tile("Your health", p[3] == null ? "-" : `<span class="${cigLv("health", p[3])}">${p[3]}%</span>`, near.join(", ")),
    tile("Speed", p[4] == null ? "-" : `${fmtN(p[4])} m/s`, [p[5].includes("m") ? "missile warning" : "", p[5].includes("h") ? "taking hits" : ""].filter(Boolean).join(" · ")),
  ].join("")}</div>`);
}
function frPlayClip(ci, t) {
  const c = frCur.clips[ci], v = $("#fr-video");
  v.hidden = false; v.src = "/clipfile/" + encodeURIComponent(c.name);
  v.onloadedmetadata = () => { v.currentTime = Math.max(0, Math.min(v.duration - 1, (t ?? c.start) - c.start - 3)); v.play().catch(() => {}); };
  v.scrollIntoView({ behavior: "smooth", block: "nearest" });
}
$("#tab-replay").addEventListener("click", async (e) => {
  const b = e.target.closest("[data-fr]");
  const rect = e.target.closest(".fr-fight,.fr-clip");
  if (rect && !b) {
    if (rect.dataset.ci != null) frPlayClip(+rect.dataset.ci, frHover);
    else { const f = frCur.flight.fights[+rect.dataset.fi]; frZoom = [Math.max(0, f.start - 15), f.end + 15]; renderFlight(); }
    return;
  }
  if (!b) return;
  const id = b.dataset.id, a = b.dataset.fr;
  if (a === "view") openFlight(id);
  else if (a === "share") { const r = await post("/api/flights", { action: "share", id });
    if (r && r.ok) toast(`Saved ${r.file} without your handle, balance, contract ids or server`, "good"); else if (r) toast(r.error, "bad"); }
  else if (a === "show") { const r = await post("/api/flights", { action: "open", id }); if (r && r.ok === false) toast(r.error, "bad"); }
  else if (a === "delete") { if (!confirm("Delete this recording? This can't be undone.")) return;
    await post("/api/flights", { action: "delete", id }); if (frCur && frCur.flight.id === id) { frCur = null; $("#fr-view").hidden = true; } loadFlights(); }
  else if (a === "zoom") { const f = frCur.flight.fights[+b.dataset.fi]; frZoom = [Math.max(0, f.start - 15), f.end + 15]; renderFlight(); }
  else if (a === "all") { frZoom = null; renderFlight(); }
  else if (a === "reload") openFlight(frCur.flight.id);
  else if (a === "clip") frPlayClip(+b.dataset.ci, +b.dataset.t);
  else if (a === "refresh") loadFlights();
});
$("#fr-chart").addEventListener("mousemove", (e) => {
  if (!frCur) return;
  const svg = e.target.closest("svg"); if (!svg) return;
  const r = svg.getBoundingClientRect(), z = frZoom || [0, Math.max(1, frCur.flight.duration)];
  frHover = z[0] + ((e.clientX - r.left) / r.width) * (z[1] - z[0]);
  const c = svg.querySelector(".fr-cursor"), xx = ((frHover - z[0]) / (z[1] - z[0])) * 1000;
  if (c) { c.setAttribute("x1", xx); c.setAttribute("x2", xx); } else svg.insertAdjacentHTML("beforeend", `<line class="fr-cursor" x1="${xx}" x2="${xx}" y1="22" y2="200"></line>`);
  frInfo();
});
$("#fr-on").onchange = async (e) => { await saveSettings({ tm_record: e.target.checked }); loadFlights(); };
$("#fr-keep").onchange = (e) => saveSettings({ tm_record_keep_mb: Math.max(100, Math.min(20000, Number(e.target.value) || 1000)) });
// theme: the picker in Settings > General, then apply the saved choice (here, once everything it uses exists)
$("#set-theme").innerHTML = Object.entries(THEMES).map(([k, l]) => `<option value="${k}">${esc(l)}</option>`).join("");
$("#set-theme").onchange = (e) => setTheme(e.target.value);
applyTheme();
