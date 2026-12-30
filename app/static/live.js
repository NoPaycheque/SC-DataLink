// Loaded right after app.js (a plain script: it uses app.js's helpers and S). What runs whatever tab is open:
// your own alerts, callout limits, the braking warning, timers, themes, streamer mode, languages, player links, and the
// Ship tab's Board. All of it only shows, says or plays something. Nothing here sends anything to the game.
"use strict";

// ------------------------------------------------------------------ player links
// A name the page already shows can open that player's public page on Star Citizen's website, in your browser, when you
// click it. SC DataLink itself never opens or reads that page.
const HANDLE = /^[A-Za-z0-9_-]{3,30}$/;
function who(name, npc = false) {
  const n = String(name ?? "");
  if (!n || npc || !HANDLE.test(n) || (S && S.settings && S.settings.streamer_mode)) return esc(n);
  return `<a class="who" href="https://robertsspaceindustries.com/en/citizens/${encodeURIComponent(n)}" target="_blank" rel="noopener noreferrer" title="Open this player's public page on Star Citizen's website">${esc(n)}</a>`;
}

// ------------------------------------------------------------------ themes
// Looks (skins) are CSS files on top of style.css: the built-in ones in /static/themes, your own in the data folder's
// "themes" folder (docs/themes.md). A look works with every colour mode (dark, OLED, light).
const SKINS = { "": "Tactical (the original)", bridge: "Bridge: calm and rounded", cockpit: "Cockpit: grey metal, dark screens, real keys",
  racer: "Racer: petrol, pale blue and an orange stripe", velvet: "Velvet: deep wine, thin type, lots of space", phosphor: "Phosphor: old green terminal", glass: "Glass: see-through panels", ledger: "Ledger: quiet, made for reading" };
let skinChoice = localStorage.getItem("scc-skin") || "", ownSkins = [];
if (!(skinChoice in SKINS) && !skinChoice.startsWith("own:")) skinChoice = "";          // a look that's gone: back to the original
function applySkin() {
  let link = $("#skin-css");
  const own = skinChoice.startsWith("own:"), builtin = !own && skinChoice in SKINS;
  const href = own ? `/themes/${encodeURIComponent(skinChoice.slice(4))}.css` : builtin && skinChoice ? `/static/themes/${skinChoice}.css` : "";
  if (!href) { if (link) link.remove(); } else {
    if (!link) { link = document.createElement("link"); link.id = "skin-css"; link.rel = "stylesheet"; document.head.append(link); }
    if (link.getAttribute("href") !== href) link.href = href;
  }
  document.documentElement.dataset.skin = own ? "own" : skinChoice || "tactical";
  const sel = $("#set-skin");
  if (sel) {
    html(sel, Object.entries(SKINS).map(([k, l]) => `<option value="${k}">${esc(l)}</option>`).join("")
      + (ownSkins.length ? `<optgroup label="Your own">${ownSkins.map((n) => `<option value="own:${esc(n)}">${esc(n)}</option>`).join("")}</optgroup>` : ""));
    sel.value = skinChoice;
  }
}
function setSkin(k) { skinChoice = k; localStorage.setItem("scc-skin", k); applySkin(); lastChart = 0; }
async function loadSkins() {
  if (PHONE) return;
  try { ownSkins = (await (await fetch("/api/themes")).json()).themes || []; } catch { ownSkins = []; }
  applySkin();
}
applySkin(); loadSkins();
if (!PHONE) {
  $("#set-skin").onchange = (e) => setSkin(e.target.value);
  $("#skin-new").onclick = async () => {
    const r = await post("/api/theme_template", {});
    if (!r || !r.ok) return;
    html("#skin-msg", `Your starter file is <code>${esc(r.file)}</code> in <code>${esc(r.folder)}</code>. Change it in any text editor, then press Reload.`);
    await post("/api/open_folder", { which: "themes" });
    await loadSkins();
    setSkin("own:" + r.file.replace(/\.css$/, ""));
  };
  $("#skin-reload").onclick = async () => {
    await loadSkins();
    const l = $("#skin-css"); if (l) l.href = l.getAttribute("href").split("?")[0] + "?" + Date.now();
  };
}

// ------------------------------------------------------------------ languages
// Translations come from the community (docs/languages.md): /lang/<code>.json maps the English text on the page to another
// language. A text without a translation stays English.
// Only the page's own words are looked up; names, numbers and what the game wrote are left alone.
let LANGS = { en: "English" };
let langMap = null, langNow = "en", langObs = null;
function trText(node) {
  const raw = node.nodeValue, t = raw.trim();
  if (t.length < 2 || !langMap) return;
  const to = langMap[t.replace(/\s+/g, " ")];
  if (to && to !== t) node.nodeValue = raw.replace(t, to);
}
function trTree(root) {
  if (root.nodeType === 3) { trText(root); return; }
  if (root.nodeType !== 1 || root.closest("[data-notr],script,style,code,textarea")) return;
  const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT);
  for (let n = w.currentNode; n; n = w.nextNode()) {
    if (n.nodeType === 3) trText(n);
    else for (const a of ["placeholder", "title"]) { const v = n.getAttribute(a); if (v && langMap[v]) n.setAttribute(a, langMap[v]); }
  }
}
async function setLanguage(code) {
  if (!/^[A-Za-z-]{2,12}$/.test(code) || code === langNow) return;
  if (langNow !== "en") { location.reload(); return; }     // back to English (or across): start from the original page
  try { langMap = (await (await fetch(`${PHONE ? "/static" : ""}/lang/${code}.json`)).json()).text; } catch { return; }
  langNow = code;
  document.documentElement.lang = code;
  trTree(document.body);
  langObs = new MutationObserver((list) => { for (const m of list) { if (m.type === "characterData") trText(m.target); else for (const n of m.addedNodes) trTree(n); } });
  langObs.observe(document.body, { childList: true, subtree: true });
}

function fillLangs() {
  html("#set-lang", Object.entries(LANGS).map(([k, l]) => `<option value="${esc(k)}">${esc(l)}</option>`).join(""));
  $("#set-lang").value = (S && S.settings && S.settings.language) || "en";
}
async function loadLangs() {
  try { LANGS = { en: "English", ...(await (await fetch("/api/languages")).json()).languages }; } catch { /* English stays */ }
  fillLangs();
}
if (!PHONE) {
  loadLangs();
  $("#lang-new").onclick = async () => {
    const r = await post("/api/language_template", {});
    if (!r || !r.ok) return;
    html("#lang-msg", `Fill in <code>${esc(r.file)}</code>, then pick it under Language. To share it, add it to the project on GitHub.`);
    await post("/api/open_folder", { which: "languages" });
    loadLangs();
  };
}

// ------------------------------------------------------------------ settings this file looks after
let liveSettingsKey = "";
function liveSettings() {
  const st = (S && S.settings) || {};
  document.documentElement.classList.toggle("streamer", !!st.streamer_mode);
  if (st.language && st.language !== langNow) setLanguage(st.language);
  const key = JSON.stringify([st.alerts, st.callout_limits, st.streamer_mode, st.voice_control, st.voice_key, st.hud_on, st.hud_items, st.hud_corner,
    st.hud_size, st.mqtt_on, st.mqtt_host, st.mqtt_port, st.mqtt_user, st.language, st.mem_watch]);
  if (key === liveSettingsKey || PHONE) return;
  liveSettingsKey = key;
  const set = (id, v) => { const el = $(id); if (el && document.activeElement !== el) { if (el.type === "checkbox") el.checked = !!v; else el.value = v ?? ""; } };
  set("#set-mem", st.mem_watch !== false);
  set("#set-streamer", st.streamer_mode); set("#set-voice", st.voice_control); set("#set-voice-key", st.voice_key);
  set("#set-hud", st.hud_on); set("#set-hud-corner", st.hud_corner); set("#set-hud-size", st.hud_size);
  $$("[data-hud]").forEach((b) => { b.checked = (st.hud_items || []).includes(b.dataset.hud); });
  set("#set-mqtt", st.mqtt_on); set("#set-mqtt-host", st.mqtt_host); set("#set-mqtt-port", st.mqtt_port); set("#set-mqtt-user", st.mqtt_user);
  $("#set-mqtt-pass").placeholder = st.mqtt_password_set ? "saved" : "if your broker needs one";
  fillLangs();
  renderAlertEditor();
}

// ------------------------------------------------------------------ your own alerts
const METRICS = { hull: ["Hull", "%", (v) => v.ship?.health], shields: ["Shields", "%", (v) => (v.ship?.shields_nav ? null : v.ship?.shields)], speed: ["Speed", "m/s", (v) => v.ship?.speed],
  ralt: ["Height above ground", "m", (v) => v.ship?.ralt], fuel_h: ["Hydrogen fuel", "%", (v) => v.ship?.fuel_h], fuel_q: ["Quantum fuel", "%", (v) => v.ship?.fuel_q],
  g: ["G-force", "G", (v) => v.ship?.g], boost: ["Boost", "%", (v) => v.ship?.boost], decoys: ["Decoys left", "", (v) => v.ship?.cm?.decoy],
  noise: ["Noise left", "", (v) => v.ship?.cm?.noise], health: ["Your health", "%", (v) => v.me?.health], oxygen: ["Oxygen", "%", (v) => v.me?.oxygen],
  thirst: ["Hydration", "%", (v) => v.me?.thirst], hunger: ["Food", "%", (v) => v.me?.hunger], temp: ["Body temperature", "°C", (v) => v.me?.temp],
  bpm: ["Heart rate", "bpm", (v) => v.me?.bpm], crime: ["CrimeStat", "", (v) => v.me?.crime], balance: ["Balance", "aUEC", (v) => v.me?.balance],
  server_fps: ["Server FPS", "fps", (v) => v.perf?.server_fps], ping: ["Ping", "ms", (v) => v.perf?.ping] };
const alertState = new Map();
function alarm() {
  try {
    audioCtx = audioCtx || new AudioContext();
    for (let i = 0; i < 3; i++) {
      const o = audioCtx.createOscillator(), g = audioCtx.createGain(), t = audioCtx.currentTime + i * 0.22;
      o.type = "square"; o.frequency.setValueAtTime(880, t);
      g.gain.setValueAtTime(0.05, t); g.gain.exponentialRampToValueAtTime(0.0001, t + 0.18);
      o.connect(g).connect(speaker(audioCtx)); o.start(t); o.stop(t + 0.19);
    }
  } catch (_) { /* audio blocked until the page is clicked once */ }
}
function sayAlways(text) { if (shipSay(text)) return; try { const u = new SpeechSynthesisUtterance(text); u.rate = 1.05; u.volume = Math.min(1, volGain()); speechSynthesis.speak(u); } catch (_) { /* no voices */ } }
const alertText = (a) => a.text || `${METRICS[a.metric][0]} ${a.op === "<" ? "below" : "above"} ${a.value}${METRICS[a.metric][1] === "%" ? " percent" : ""}`;
// Says an alert once when its line is crossed, and again only after the value has come back past the line by a twentieth.
function ownAlerts(T) {
  const v = T && T.live && T.view, list = (S.settings.alerts || []).filter((a) => a.on && METRICS[a.metric]);
  if (!v) { alertState.clear(); return; }
  for (const a of list) {
    const x = METRICS[a.metric][2](v);
    if (x == null) { alertState.delete(a.id); continue; }
    const hit = a.op === "<" ? x < a.value : x > a.value, was = alertState.get(a.id);
    if (hit && was === false) {
      toast(alertText(a), "warn");
      if (a.sound === "voice") sayAlways(alertText(a)); else if (a.sound === "alarm") alarm();
      else if (a.sound === "chime") { const s = S.settings.tm_notice_sound; S.settings.tm_notice_sound = true; chime(false); S.settings.tm_notice_sound = s; }
    }
    const slack = Math.abs(a.value) * 0.05, back = a.op === "<" ? x > a.value + slack : x < a.value - slack;
    if (hit) alertState.set(a.id, true); else if (back || was === undefined) alertState.set(a.id, false);
  }
}
const LIMITS = { shields_low: ["Shields low", 25, "%"], shields_down: ["Shields down", 5, "%"], hull_half: ["Hull warning", 50, "%"], hull_critical: ["Hull critical", 25, "%"],
  sink: ["Sink rate", 8, "m/s"], gear_height: ["Check gear below", 100, "m"], brake_warn: ["Terrain: seconds before you must brake", 5, "s"],
  brake_now: ["Pull up: seconds before you must brake", 1.5, "s"], land_view: ["Landing view below", 150, "m"] };
const limit = (k) => { const v = ((S && S.settings && S.settings.callout_limits) || {})[k]; return v == null ? LIMITS[k][1] : v; };
function renderAlertEditor() {
  const box = $("#alert-list"); if (!box || !S) return;
  const L = S.settings.alerts || [];
  html(box, L.length ? L.map((a) => `<div class="alert-row" data-id="${esc(a.id)}"><input type="checkbox" data-f="on" ${a.on ? "checked" : ""} aria-label="On">
      <span class="grow">When <b>${esc(METRICS[a.metric][0])}</b> is ${a.op === "<" ? "below" : "above"} <b>${fmtN(a.value)}${METRICS[a.metric][1] === "%" ? "%" : " " + esc(METRICS[a.metric][1])}</b>${a.text ? `: "${esc(a.text)}"` : ""}</span>
      <span class="tag">${esc(a.sound)}</span><button class="small-btn ghost" data-f="del">Remove</button></div>`).join("") : `<div class="empty">No alerts of your own yet.</div>`);
  html("#al-metric", Object.entries(METRICS).map(([k, m]) => `<option value="${k}">${esc(m[0])}${m[1] ? ` (${esc(m[1])})` : ""}</option>`).join(""));
  html("#limit-list", Object.entries(LIMITS).map(([k, [l, d, u]]) => `<label>${esc(l)} <span class="row"><input type="number" step="any" data-limit="${k}" value="${limit(k)}" style="width:80px"> ${u}
      <span class="muted small">normally ${d}</span></span></label>`).join(""));
}
if (!PHONE) {
  const saveAlerts = (list) => { S.settings.alerts = list; liveSettingsKey = ""; renderAlertEditor(); saveSettings({ alerts: list }); };
  $("#alert-add").onsubmit = (e) => {
    e.preventDefault();
    const value = parseFloat($("#al-value").value);
    if (isNaN(value)) { $("#al-value").focus(); return; }
    saveAlerts([...(S.settings.alerts || []), { id: Math.random().toString(36).slice(2, 10), metric: $("#al-metric").value, op: $("#al-op").value, value,
      text: $("#al-text").value.trim(), sound: $("#al-sound").value, on: true }]);
    $("#al-value").value = ""; $("#al-text").value = "";
  };
  $("#alert-list").addEventListener("click", (e) => {
    const r = e.target.closest(".alert-row"), f = e.target.dataset.f; if (!r || !f) return;
    const L = S.settings.alerts || [];
    if (f === "del") saveAlerts(L.filter((a) => a.id !== r.dataset.id));
    if (f === "on") saveAlerts(L.map((a) => (a.id === r.dataset.id ? { ...a, on: e.target.checked } : a)));
  });
  $("#limit-list").addEventListener("change", (e) => {
    if (e.target.dataset.limit) saveSettings({ callout_limits: { ...(S.settings.callout_limits || {}), [e.target.dataset.limit]: parseFloat(e.target.value) } });
  });
  $("#al-test").onclick = () => { const s = $("#al-sound").value; if (s === "alarm") alarm(); else if (s !== "none") sayAlways($("#al-text").value || "This is how your alert sounds"); };
  const bind = (id, key, get = (el) => (el.type === "checkbox" ? el.checked : el.value)) => { $(id).onchange = async (e) => {
    const r = await saveSettings({ [key]: get(e.target) }); if (r && r.ok === false) toast(r.error, "warn"); refreshLinks(); }; };
  bind("#set-streamer", "streamer_mode"); bind("#set-voice", "voice_control"); bind("#set-voice-key", "voice_key"); bind("#set-lang", "language");
  bind("#set-hud", "hud_on"); bind("#set-hud-corner", "hud_corner"); bind("#set-hud-size", "hud_size");
  $$("[data-hud]").forEach((b) => { b.onchange = () => saveSettings({ hud_items: $$("[data-hud]").filter((x) => x.checked).map((x) => x.dataset.hud) }); });
  bind("#set-mqtt", "mqtt_on"); bind("#set-mqtt-host", "mqtt_host"); bind("#set-mqtt-port", "mqtt_port"); bind("#set-mqtt-user", "mqtt_user");
  $("#set-mqtt-pass").onchange = (e) => { saveSettings({ mqtt_password: e.target.value }); e.target.value = ""; };
}
let linksAt = 0;
async function refreshLinks() {
  if (PHONE) return;
  linksAt = Date.now();
  setTimeout(async () => {
    try {
      const [l, v] = await Promise.all([fetch("/api/links").then((r) => r.json()), fetch("/api/voice").then((r) => r.json())]);
      html("#mqtt-state", esc(l.mqtt));
      const need = !S.settings.ship_controls ? "Turn on Ship controls first (Ship tab, Controls)." : v.problem ? `Can't listen: ${v.problem}.` : "Ready.";
      html("#voice-state", esc(need));
      html("#voice-phrases", v.phrases.map(([p, a]) => `<span class="tag" title="${esc(a)}">${esc(p)}</span>`).join(" "));
    } catch (_) { /* reconnecting */ }
  }, 600);
}

// ------------------------------------------------------------------ braking warning
// How hard each ship can brake against a fall is learned from your own flying: the hardest it has slowed its descent.
// Until a ship has shown that, the simple time-to-impact warning is used.
const brakeSeen = (() => { try { return JSON.parse(localStorage.getItem("scdl-brake")) || {}; } catch { return {}; } })();
let brakeLast = null;
function learnBrake(sh, now) {
  const p = brakeLast;
  if (!sh || sh.landed || sh.vsi == null) { brakeLast = null; return; }
  if (!p || p.ship !== sh.class || now - p.t > 3000) { brakeLast = { ship: sh.class, t: now, v: sh.vsi, ring: [] }; return; }
  const dt = (now - p.t) / 1000;
  if (dt < 0.7) return;
  if (p.v < -5) { p.ring.push((sh.vsi - p.v) / dt); if (p.ring.length > 3) p.ring.shift(); }
  if (p.ring.length === 3) {               // held for about two seconds: one odd reading doesn't count
    const a = Math.min(...p.ring);
    if (a > 3 && a < 250 && a > (brakeSeen[sh.class] || 0) * 1.05) { brakeSeen[sh.class] = Math.round(a * 10) / 10; localStorage.setItem("scdl-brake", JSON.stringify(brakeSeen)); }
  }
  p.t = now; p.v = sh.vsi;
}
// seconds left before full braking must start, or null when it can't say
function brakeIn(sh) {
  const a = sh && brakeSeen[sh.class];
  const h = sh ? sh.ralt ?? sh.hgt : null;
  if (!a || h == null || sh.vsi == null || sh.vsi >= -5) return null;
  return (h - (sh.vsi * sh.vsi) / (2 * a * 0.85)) / -sh.vsi;
}

// ------------------------------------------------------------------ thrust and brake (Board panel)
// The hardest each ship has sped up and slowed down so far, m/s², held for about a second. It sets the ends of the bar
// and the stopping distance. Separate from brakeSeen, which is about a fall and has gravity in it.
const thrSeen = (() => { try { return JSON.parse(localStorage.getItem("scdl-thrust")) || {}; } catch { return {}; } })();
let thrLast = [];
function learnThrust(sh, now) {
  if (!sh || sh.acc == null) { thrLast = []; return; }
  if (thrLast.length && (thrLast[0].ship !== sh.class || now - thrLast[thrLast.length - 1].t > 1000)) thrLast = [];
  thrLast.push({ ship: sh.class, t: now, a: sh.acc });
  while (now - thrLast[0].t > 1100) thrLast.shift();
  if (thrLast.length < 4 || now - thrLast[0].t < 700) return;
  const held = [Math.min(...thrLast.map((x) => x.a)), Math.min(...thrLast.map((x) => -x.a))];     // [thrust, brake]
  const best = thrSeen[sh.class] || [0, 0];
  if (!held.some((a, i) => a > 3 && a < 400 && a > best[i] * 1.03)) return;
  thrSeen[sh.class] = best.map((b, i) => (held[i] > 3 && held[i] < 400 ? Math.max(b, held[i]) : b));
  localStorage.setItem("scdl-thrust", JSON.stringify(thrSeen));
}
// [seconds, metres] to a stop at the hardest braking seen, less 15% to be safe. null when standing or not known yet
function stopIn(sh) {
  const a = ((thrSeen[sh.class] || [])[1] || 0) * 0.85;
  return a && sh.speed > 5 ? [sh.speed / a, sh.speed * sh.speed / (2 * a)] : null;
}
function thrustPanel(sh) {
  const a = sh.acc, best = thrSeen[sh.class] || [0, 0], side = a < 0 ? 1 : 0;
  const w = a ? Math.min(100, 100 * Math.abs(a) / Math.max(best[side], Math.abs(a), 5)) : 0;
  const word = a == null ? "" : a > 0 ? (sh.boosting ? "BOOST" : "THRUST") : a < 0 ? "BRAKE" : "STEADY", st = stopIn(sh);
  const stop = st ? `can stop in ${st[0].toFixed(st[0] < 10 ? 1 : 0)} s, ${st[1] < 1000 ? `${fmtN(Math.round(st[1]))} m` : `${(st[1] / 1000).toFixed(1)} km`}` : sh.speed > 5 && !best[1] ? "brake hard once to learn stopping" : "";
  return `<div class="label">THRUST / BRAKE</div><div class="big ${a > 0 ? "lv-good" : a < 0 ? "lv-warn" : ""}">${a == null ? "-" : `${Math.abs(a).toFixed(0)}<small> m/s² ${word}</small>`}</div>
    <div class="thr" aria-hidden="true"><i class="br"><b style="width:${side ? w : 0}%"></b></i><i class="th"><b style="width:${side ? 0 : w}%"></b></i></div><div class="delta muted">${stop}</div>`;
}

// ------------------------------------------------------------------ quantum: what's left on arrival
// Measured on this jump: how much quantum fuel each km has cost so far, times the km still to go.
let jumpFrom = null;
function jumpFuel(sh) {
  const q = sh && sh.qt;
  if (!q || q.state !== "traveling" || q.km == null || sh.fuel_q == null) { jumpFrom = null; return null; }
  if (!jumpFrom || q.km > jumpFrom.km) jumpFrom = { km: q.km, fuel: sh.fuel_q };
  const gone = jumpFrom.km - q.km, used = jumpFrom.fuel - sh.fuel_q;
  if (gone < jumpFrom.km * 0.08 || used < 2) return null;
  return Math.max(0, Math.round(sh.fuel_q - (used / gone) * q.km));
}

// ------------------------------------------------------------------ timers
const timerSaid = new Set();
function timersTick() {
  if (!S || PHONE) return;
  const now = Date.now() / 1000;
  for (const t of S.timers || []) {
    if (t.ends <= now && !timerSaid.has(t.id)) {
      timerSaid.add(t.id);
      if (now - t.ends < 120) { toast(`${t.label}: done`, "good"); sayAlways(`${t.label} is done`); }
    }
  }
}
setInterval(timersTick, 1000);

// ------------------------------------------------------------------ events pushed by the app
function onLanding(e) {
  const x = JSON.parse(e.data);
  toast(`Landing ${x.grade}: ${x.sink} m/s down${x.gear ? "" : ", gear up"}${x.place ? ` at ${x.place}` : ""}.${ghostWord(x)}`, x.grade <= "B" || x.grade === "S" ? "good" : "warn");
  if (S && S.settings.tm_voice && S.settings.tm_voice_land !== false) sayAlways(`Landing grade ${x.grade}`);
}
function onVoice(e) {
  const x = JSON.parse(e.data);
  if (x.state === "listening") toast("Listening...");
  else if (x.state === "sent") toast(`"${x.heard}": sent`, "good");
  else if (x.state === "unclear") toast(x.heard ? `Not sure about "${x.heard}": nothing sent` : "Didn't catch a command: nothing sent", "warn");
  else toast(`Voice: ${x.error || "failed"}`, "bad");
}

// ------------------------------------------------------------------ the Board: your own layout on the Ship tab
const G = (label, big, cls = "", sub = "") => `<div class="label">${esc(label)}</div><div class="big ${cls}">${big}</div><div class="delta muted">${sub}</div>`;
const WIDGETS = {
  hull: ["Hull", (v, s) => s && G("HULL", pct(s.health), lv(s.health))], shields: ["Shields", (v, s) => s && G("SHIELDS", pct(s.shields), lv(s.shields))],
  faces: ["Shield faces", (v, s) => s && `<div class="label">SHIELD FACES</div>${shieldShip(s)}`],
  speed: ["Speed", (v, s) => s && G("SPEED", `${fmtN(s.speed)}<small> m/s</small>`, "", s.g != null ? `${s.g} G` : "")],
  height: ["Height above ground", (v, s) => s && G("ABOVE GROUND", s.ralt == null ? "-" : `${fmtN(s.ralt)}<small> m</small>`, "", s.vsi ? `${s.vsi > 0 ? "+" : ""}${s.vsi} m/s` : "")],
  brake: ["Brake in", (v, s) => { const b = brakeIn(s); return s && G("BRAKE IN", b == null ? "-" : `${Math.max(0, b).toFixed(0)}<small> s</small>`, b == null ? "" : b < limit("brake_now") ? "lv-bad" : b < limit("brake_warn") ? "lv-warn" : "lv-good", brakeSeen[s.class] ? `brakes at ${brakeSeen[s.class]} m/s²` : "learning this ship"); }],
  thrust: ["Thrust and brake", (v, s) => s && thrustPanel(s)],
  gear: ["Landing gear", (v, s) => s && G("GEAR", s.gear === "deployed" ? "DOWN" : s.gear === "retracted" ? "UP" : esc(tmWord(s.gear) || "-").toUpperCase(), s.gear === "deployed" ? "lv-good" : "")],
  fuel: ["Hydrogen fuel", (v, s) => s && G("HYDROGEN", pct(s.fuel_h), lv(s.fuel_h), esc(fuelLeft(s)))], qfuel: ["Quantum fuel", (v, s) => s && G("QUANTUM FUEL", pct(s.fuel_q), lv(s.fuel_q))],
  jump: ["Quantum jump", (v, s) => { const q = s && s.qt, a = jumpFuel(s); return s && G("JUMP", q && q.eta != null ? fmtEta(q.eta) : esc(tmWord(q && q.state) || "-"), "", [q && esc(qtDest(q)), a != null ? `about ${a}% fuel on arrival` : ""].filter(Boolean).join(" · ")); }],
  boost: ["Boost", (v, s) => s && G("BOOST", pct(s.boost), lv(s.boost))], cm: ["Countermeasures", (v, s) => s && s.cm && G("DECOYS / NOISE", `${s.cm.decoy ?? 0} / ${s.cm.noise ?? 0}`)],
  guns: ["Guns ready", (v, s) => s && s.guns && G("GUNS READY", s.guns.join(" / "), s.guns[0] < s.guns[1] ? "lv-warn" : "lv-good", esc(s.preset || ""))],
  warn: ["Warnings", (v, s) => s && `<div class="label">WARNINGS</div>` + mfdAnn(s)], systems: ["Power", (v, s) => s && MFD_RENDER.power(v, s)],
  assists: ["Flight assists", (v, s) => s && MFD_RENDER.flight(v, s)], weapons: ["Weapons", (v, s) => s && MFD_RENDER.weapons(v, s)], nav: ["Nav", (v, s) => s && MFD_RENDER.nav(v, s)],
  health: ["Your health", (v) => v.me && G("HEALTH", pct(v.me.health), lv(v.me.health), esc(capTxt(v.me)))], oxygen: ["Oxygen", (v) => v.me && G("OXYGEN", pct(v.me.oxygen), lv(v.me.oxygen))],
  food: ["Water and food", (v) => v.me && G("WATER / FOOD", `${pct(v.me.thirst)} / ${pct(v.me.hunger)}`, lv(Math.min(v.me.thirst ?? 100, v.me.hunger ?? 100)))],
  place: ["Place", (v) => v.me && G("PLACE", esc((v.me.where || []).slice(-1)[0] || "-"), "txt", esc([v.me.law, v.me.armistice ? "armistice" : ""].filter(Boolean).join(" · ")))],
  contract: ["Contract", (v) => v.contract && G("CONTRACT", esc(v.contract.title), "txt", [esc(v.contract.objective || ""), v.contract.ends ? cdSpan(v.contract.ends) : ""].filter(Boolean).join(" · "))],
  money: ["Balance", (v) => v.me && G("BALANCE", `<span class="priv">${fmtN(v.me.balance)}</span>`, "txt", "aUEC")],
  server: ["Server and ping", (v) => v.perf && G("SERVER FPS", v.perf.server_fps ?? "-", v.perf.server_fps < 10 ? "lv-bad" : "", `you ${v.perf.fps ?? "-"} fps · ping ${v.perf.ping ?? "-"} ms`)],
  clock: ["Clock", () => G("TIME", new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }))],
};
const BOARD_DEFAULT = [["hull", 4, 2], ["shields", 4, 2], ["faces", 4, 2], ["speed", 3, 1], ["height", 3, 1], ["fuel", 3, 1], ["cm", 3, 1], ["thrust", 3, 1], ["warn", 6, 1], ["jump", 3, 1]];
let boards = (() => { try { return JSON.parse(localStorage.getItem("scdl-boards")) || {}; } catch { return {}; } })();
let boardEdit = false, boardDrag = null, boardSig = "";
const boardKey = (sh) => (sh && boards["ship:" + sh.class] ? "ship:" + sh.class : "all");
const boardOf = (k) => (boards[k] || boards.all || BOARD_DEFAULT).filter(([w]) => WIDGETS[w]);
const saveBoards = () => { localStorage.setItem("scdl-boards", JSON.stringify(boards)); boardSig = ""; renderShip(); };
function renderBoard(v) {
  const box = $("#sh-board"), sh = v && v.ship, k = boardKey(sh), L = boardOf(k);
  const sig = JSON.stringify([k, L, boardEdit, sh && sh.name]);
  if (sig !== boardSig) {
    boardSig = sig;
    box.innerHTML = `<div class="bd-bar"><button class="small-btn ${boardEdit ? "primary" : "ghost"}" data-bd="edit">${boardEdit ? "Done" : "Arrange"}</button>
      ${boardEdit ? `<select data-bd="add" aria-label="Add a panel"><option value="">Add a panel...</option>${Object.entries(WIDGETS).filter(([w]) => !L.some((x) => x[0] === w)).map(([w, [n]]) => `<option value="${w}">${esc(n)}</option>`).join("")}</select>
      ${sh ? `<label class="toggle"><input type="checkbox" data-bd="own" ${k !== "all" ? "checked" : ""}> its own layout for the ${esc(sh.name)}</label>` : ""}
      <button class="small-btn ghost" data-bd="reset">Start over</button><span class="muted small">Drag a panel to move it. The buttons change its size.</span>` : ""}</div>
      <div class="bd-grid">${L.map(([w, cw, ch], i) => `<div class="bd ${boardEdit ? "edit" : ""}" data-i="${i}" ${boardEdit ? 'draggable="true"' : ""} style="grid-column:span ${cw};grid-row:span ${ch}">
        ${boardEdit ? `<div class="bd-tools"><button data-sz="w-" aria-label="Narrower">&#8722;</button><button data-sz="w+" aria-label="Wider">+</button><button data-sz="h" aria-label="Taller or shorter">&#8597;</button><button data-sz="x" aria-label="Remove">&times;</button></div>` : ""}
        <div class="bd-body" data-w="${w}"></div></div>`).join("")}</div>`;
  }
  $$(".bd-body", box).forEach((b) => html(b, (v && WIDGETS[b.dataset.w][1](v, sh)) || `<div class="label">${esc(WIDGETS[b.dataset.w][0].toUpperCase())}</div><div class="big muted">-</div>`));
}
{
  const box = $("#sh-board"), cur = () => { const sh = S.telemetry && S.telemetry.view && S.telemetry.view.ship, k = boardKey(sh); return [k, boardOf(k).map((x) => [...x]), sh]; };
  box.addEventListener("click", (e) => {
    const b = e.target.closest("[data-bd],[data-sz]"); if (!b) return;
    const [k, L] = cur();
    if (b.dataset.bd === "edit") { boardEdit = !boardEdit; boardSig = ""; renderShip(); }
    if (b.dataset.bd === "reset") { delete boards[k]; saveBoards(); }
    if (b.dataset.sz) {
      const i = +b.closest(".bd").dataset.i, x = L[i], w = [2, 3, 4, 6, 8, 12];
      if (b.dataset.sz === "x") L.splice(i, 1);
      if (b.dataset.sz === "w+") x[1] = w[Math.min(w.length - 1, w.indexOf(x[1]) + 1)];
      if (b.dataset.sz === "w-") x[1] = w[Math.max(0, w.indexOf(x[1]) - 1)];
      if (b.dataset.sz === "h") x[2] = x[2] % 3 + 1;
      boards[k] = L; saveBoards();
    }
  });
  box.addEventListener("change", (e) => {
    const [k, L, sh] = cur();
    if (e.target.dataset.bd === "add" && e.target.value) { L.push([e.target.value, 3, 1]); boards[k] = L; saveBoards(); }
    if (e.target.dataset.bd === "own" && sh) { if (e.target.checked) boards["ship:" + sh.class] = L; else delete boards["ship:" + sh.class]; saveBoards(); }
  });
  box.addEventListener("dragstart", (e) => { const d = e.target.closest(".bd"); if (d) { boardDrag = +d.dataset.i; e.dataTransfer.effectAllowed = "move"; } });
  box.addEventListener("dragover", (e) => { if (boardDrag != null && e.target.closest(".bd")) e.preventDefault(); });
  box.addEventListener("drop", (e) => {
    const d = e.target.closest(".bd"); if (!d || boardDrag == null) return;
    e.preventDefault();
    const [k, L] = cur(), [m] = L.splice(boardDrag, 1);
    L.splice(+d.dataset.i, 0, m); boardDrag = null; boards[k] = L; saveBoards();
  });
}

// ------------------------------------------------------------------ backup (Settings > General, app/backup.py)
async function loadBackups() {
  const d = await post("/api/backup", { do: "list" }); if (!d || !d.ok) return;
  html("#bu-list", d.files.length ? d.files.map((f) => `<div class="row" data-bu="${esc(f.name)}" style="justify-content:space-between;padding:5px 0"><span class="small">${esc(f.name)} <span class="muted">${f.mb} MB</span></span><button class="small-btn" data-bu-do="look">Restore...</button></div>`).join("") : `<div class="muted small">No backups yet.</div>`);
}
if (!PHONE) {
  $("#set-mem").onchange = (e) => saveSettings({ mem_watch: e.target.checked });
  $("#bu-make").onclick = async (e) => { e.target.disabled = true; const r = await post("/api/backup", { do: "make" }); e.target.disabled = false; toast(r && r.ok ? `Saved ${r.name}` : (r && r.error) || "The backup failed", r && r.ok ? "good" : "bad"); loadBackups(); };
  $("#bu-open").onclick = () => post("/api/open_folder", { which: "backups" });
  $("#bu-list").addEventListener("click", async (e) => {
    const row = e.target.closest("[data-bu]"), name = row && row.dataset.bu, k = e.target.dataset.buDo; if (!k) return;
    if (k === "no") { loadBackups(); return; }
    if (k === "look") {
      const r = await post("/api/backup", { do: "look", name });
      if (!r || !r.ok) { toast((r && r.error) || "That file can't be read", "bad"); return; }
      html(row, `<div class="note small"><b>From ${dLocal(r.made * 1000)}</b>, version ${esc(r.version)}: ${[r.settings ? "settings" : "", r.voices ? `${r.voices} voices` : "", r.looks ? `${r.looks} looks` : "", r.records.length ? `${r.records.length} kinds of records` : ""].filter(Boolean).join(", ")}. It replaces what you have now. A copy of that is kept in the data folder, under restore-old.
        <div class="row" style="margin-top:8px"><button class="small-btn primary" data-bu-do="yes">Restore it</button><button class="small-btn ghost" data-bu-do="no">Leave it</button></div></div>`);
      return;
    }
    const r = await post("/api/backup", { do: "restore", name });
    if (r && r.ok) html(row, `<div class="note small"><b>Ready.</b> Close SC DataLink and start it again to finish.</div>`); else toast((r && r.error) || "That didn't work", "bad");
  });
  loadBackups();
}
