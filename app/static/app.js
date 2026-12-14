"use strict";
// SC DataLink dashboard. The server is the source of truth: it pushes
//   bootstrap -> full state + feed + raw lines
//   state     -> full snapshot (throttled to ~2/s)
//   event     -> one feed item (live)
//   raw       -> batch of raw log lines (live)

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const CAT_LABEL = { esp: "sightings" };   // feed categories shown to the user ("esp" is only an internal name)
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
const SUBS = ["general", "history", "gamecfg", "perf", "raw"];
let settingsSub = localStorage.getItem("scc-sub") || "general";
if (SUBS.includes(activeTab) && activeTab !== "general") { settingsSub = activeTab; activeTab = "settings"; }
const view = () => (activeTab === "settings" ? settingsSub : activeTab);   // what's on screen
let lastAlertNames = new Set();

// ------------------------------------------------------------------ tabs
function showTab(name) {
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
  render();
}
$("#tabs").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) showTab(b.dataset.tab); });
$("#settings-tabs").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) showTab(b.dataset.sub); });

// ----------------------------------------------------------------- theme
function setTheme(t) { document.documentElement.dataset.theme = t; localStorage.setItem("scc-theme", t); lastChart = 0; if (S) renderPerf(); }
setTheme(localStorage.getItem("scc-theme") || "dark");
$("#theme-btn").onclick = () => setTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark");

// ------------------------------------------------------------------- sse
function connect() {
  if (new URLSearchParams(location.search).has("static")) {  // one-shot snapshot (screenshots / debugging)
    fetch("/api/bootstrap").then((r) => r.json()).then(applyBootstrap);
    return;
  }
  const es = new EventSource("/events");
  es.addEventListener("bootstrap", (e) => {
    const b = JSON.parse(e.data);
    // Reconnected to a different SC DataLink (an update, or a rebuild with the same version)? Reload to get its page.
    const build = `${b.app.version}/${b.app.build || ""}`;
    if (loadedBuild && build !== loadedBuild) { location.reload(); return; }
    loadedBuild = build;
    loadedVersion = b.app.version;
    applyBootstrap(b);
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
  es.addEventListener("raw", (e) => {
    raw.push(...JSON.parse(e.data)); if (raw.length > 1500) raw = raw.slice(-1500);
    if (view() === "raw" && visible()) renderRaw();
  });
  es.onerror = () => {
    setConn(false);
    // Browsers retry on their own, but give up for good on some errors - then retry ourselves,
    // so a tab left open always comes back when SC DataLink starts again.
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
  renderInstalls(b.installs);
  setConn(true);
  renderAll();
}
function setConn(ok) { const p = $("#st-conn"); p.textContent = ok ? "live" : "reconnecting..."; p.className = "pill " + (ok ? "good" : "bad"); }

// ---------------------------------------------------------------- alerts
let audioCtx = null;
function beep(hostile) {
  if (!S || !S.settings.alert_sound) return;
  try {
    audioCtx = audioCtx || new AudioContext();
    const o = audioCtx.createOscillator(), g = audioCtx.createGain();
    o.type = "square"; o.frequency.value = hostile ? 880 : 620;
    g.gain.setValueAtTime(0.06, audioCtx.currentTime);
    g.gain.exponentialRampToValueAtTime(0.0001, audioCtx.currentTime + 0.35);
    o.connect(g).connect(audioCtx.destination); o.start(); o.stop(audioCtx.currentTime + 0.36);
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
function renderAll() { renderStatus(); render(); renderFeed(); renderRaw(); }
// Hidden tab (minimised / another tab in front): nothing is drawn; catch up once when it shows again.
document.addEventListener("visibilitychange", () => { if (visible() && S) { lastChart = 0; renderAll(); } });
function render() {
  if (!S) return;
  renderEspBadge();
  renderGroupBadge();
  renderHistory();
  ({ group: renderGroup, overview: renderOverview, combat: renderCombat, esp: renderEsp, flyers: renderFlyers, servers: renderServers, economy: renderEconomy, blueprints: renderBlueprints,
     perf: renderPerf, mining: renderMining, raw: renderRaw, general: renderSettings, history: renderSettings,
     gamecfg: () => { if (ucfg === null) loadUcfg(); },
     clips: () => renderClips(S.settings) }[view()] || (() => {}))();
}

function renderStatus() {
  if (!S) return;
  $("#top-clip").hidden = !(S.clips && S.clips.buffer_on);   // only while OBS's replay buffer is recording
  const g = $("#st-game");
  g.textContent = S.game.running ? `game: running${S.game.ram_mb ? ` · ${(S.game.ram_mb / 1024).toFixed(1)} GB` : ""}` : "game: not running";
  g.className = "pill " + (S.game.running ? "good" : "");
  $("#st-player").textContent = `player: ${S.me.name || "-"}`;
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
  const my = S.my, eco = S.economy, esp = S.esp;
  const nearH = esp.filter((p) => p.status === "hostile" && p.active).length;
  const nearU = esp.filter((p) => p.status === "unknown" && p.active).length;
  html("#tiles", [
    tile("Ships destroyed (all)", fmtN(S.combat.kills.filter((k) => k.full).length), `${fmtN(S.combat.kills.length)} destruction events`),
    tile("Your ship kills", fmtN(my.kills || 0), `${fmtN(my.pvp_kills || 0)} PvP · ${fmtN(my.pve_kills || 0)} PvE · ${fmtN(my.disables || 0)} disabled`),
    tile("Your deaths", fmtN(my.deaths || 0), `${fmtN(my.foot_deaths || 0)} on foot · ${fmtN(my.downs || 0)} downed · ${fmtN(my.injuries || 0)} injuries · ${fmtN(my.ships_lost || 0)} ships lost`),
    tile("Hostiles nearby", fmtN(nearH), `${fmtN(nearU)} unknown nearby`),
    tile("Players seen", fmtN(esp.length), "this session"),
    tile("Spent", fmtN(eco.spent), "aUEC in shops"),
    tile("Received", fmtN(eco.received + eco.payouts), `transfers + payouts${eco.sent ? " · " + fmtN(eco.sent) + " sent" : ""}`),
    tile("Contracts done", fmtN(eco.contracts_done), `+${fmtN(eco.rep)} rep`),
    tile("Blueprints", fmtN(S.blueprints.session.length), `${fmtN(S.blueprints.all.length)} all-time`),
  ].join(""));
}

function renderFeed(fresh = false) {
  const list = feed.filter((f) => feedCat === "all" || f.cat === feedCat).slice(-300).reverse();
  html("#feed", list.length ? list.map((f, i) => `<li class="${f.alert ? "alert" : ""} ${fresh && i === 0 ? "fresh" : ""}">
      <span class="t">${tLocal(f.ts)}</span><span class="sev ${esc(f.sev)}"></span>
      <span>${esc(f.title)}${f.detail ? ` <span class="muted small">${esc(f.detail)}</span>` : ""}</span>
      <span class="cat">${esc(CAT_LABEL[f.cat] || f.cat)}</span></li>`).join("")
    : `<li class="empty">Nothing yet. Events show up here as soon as the game writes them.</li>`);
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
    const near = (d.nearby || []).slice(0, 4).map((p) => `<span class="pchip ${esc(p.status)}">${p.past_killer ? "⚠ " : ""}${esc(p.name)}</span>`).join("");
    items.push({ ts: d.ts, html: `<div class="prow ${d.kind === "death" ? "hostile" : "unknown"}">
      <div class="prow-top"><b>${DEATH_ICON[d.kind] || "🩹"} ${esc(d.how)}</b>${d.killer ? ` <b class="bad-text">${esc(d.killer)}</b>` : ""}
        <span class="muted small">${tLocal(d.ts)}${d.server ? " · " + esc(d.server) : ""}</span></div>
      ${near ? `<div class="prow-tags"><span class="muted small">nearby:</span> ${near}</div>` : ""}</div>` });
  }
  for (const k of S.combat.kills.slice(0, 40)) {
    if (!k.mine && !k.by_me && k.killer_npc && k.reason !== "Combat") continue;   // background noise
    const cls = k.mine ? "hostile" : k.by_me ? "friendly" : "";
    items.push({ ts: k.ts, html: `<div class="prow ${cls}">
      <div class="prow-top">${k.mine ? '<span class="tag bad">your ship</span>' : k.by_me ? '<span class="tag good">by you</span>' : ""}
        <b>${esc(k.ship)}</b> ${k.full ? "destroyed" : "disabled"} by <b>${esc(k.killer)}</b>${k.killer_npc ? ' <span class="tag">NPC</span>' : ""}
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
      <div><b>${esc(r.name)}</b> ${r.npc ? '<span class="tag">NPC</span>' : '<span class="tag warn">player</span>'}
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
    const chips = (d.nearby || []).slice(0, 5).map((p) => `<span class="pchip ${esc(p.status)}" title="${esc(p.why)} · ${Math.round(p.ago_s / 60)} min before">${p.past_killer ? "⚠ " : ""}${esc(p.name)}</span>`).join("")
      + ((d.nearby || []).length > 5 ? ` <span class="muted small">+${d.nearby.length - 5}</span>` : "");
    const sc = d.screen;
    const scr = !sc ? '<span class="muted small">-</span>' : sc.pending ? '<span class="muted small">reading…</span>'
      : sc.error ? `<span class="tag warn" title="${esc(sc.error)}">capture failed</span>`
      : sc.names && sc.names.length ? sc.names.map((n) => `<span class="pchip hostile" title="${esc(n.why)}">${esc(n.name)}</span>`).join("")
      : '<span class="muted small">no names</span>';
    drows.push(`<tr class="incident" data-id="${esc(key)}"><td>${tLocal(d.ts)}</td><td>${icon} ${esc(d.how)}${d.killer ? ` <b>${esc(d.killer)}</b>` : ""}</td>
      <td class="small">${esc(d.server || "")}</td><td>${chips || '<span class="muted small">none logged</span>'}</td><td>${scr}</td></tr>`);
    if (openIncidents.has(key)) {
      drows.push(`<tr class="detail"><td colspan="5">
        ${(d.nearby || []).length ? `<div>Players nearby: ${d.nearby.map((p) => `${esc(p.name)} (${esc(p.status)}${p.past_killer ? ", has destroyed your ship before" : ""}; ${esc(p.why)}, ${Math.round(p.ago_s / 60)} min before)`).join(" · ")}</div>` : ""}
        ${(d.gear || []).length ? `<div>Gear left on your body: ${(d.gear_named || d.gear).map(esc).join(", ")}${d.gear_value && d.gear_value.priced
          ? ` - <b>~${aUEC(d.gear_value.value)}</b> <span class="muted small">(${d.gear_value.priced} of ${d.gear_value.count} items priced from your purchases)</span>` : ""}</div>` : ""}
        ${sc && sc.area ? `<div>Captured: ${esc(sc.area)}</div>` : ""}
        ${sc && sc.text ? `<div>Text read off your screen:</div><div class="ocr">${esc(sc.text)}</div>` : ""}
        ${sc && sc.files ? `<div class="thumbs">${sc.files.map((f) => `<a href="/captures/${encodeURIComponent(f)}" target="_blank"><img src="/captures/${encodeURIComponent(f)}" loading="lazy" alt="screenshot"></a>`).join("")}</div>` : ""}
      </td></tr>`);
    }
  }
  table("#deaths", ["Time", "What happened", "Server", "Players nearby", "Screen"], drows, "No deaths, downs or injuries this session.");
}

function renderKillLog() {
  const kills = S.combat.kills.filter((k) => killFilter === "all" || (killFilter === "mine" && k.mine) || (killFilter === "by_me" && k.by_me)
    || (killFilter === "combat" && k.reason === "Combat") || (killFilter === "players" && !k.killer_npc));
  table("#kills", ["Time", "Ship", "Result", "Reason", "Killer"],
    kills.slice(0, 400).map((k) => `<tr class="${k.mine ? "mine" : k.by_me ? "byme" : ""}"><td>${tLocal(k.ts)}</td><td>${esc(k.ship)}${k.mine ? ' <span class="tag bad">yours</span>' : ""}</td>
      <td>${k.full ? "destroyed" : "disabled"}</td><td>${esc(k.reason)}</td>
      <td>${esc(k.killer)} ${k.killer_npc ? '<span class="tag">NPC</span>' : k.by_me ? '<span class="tag good">you</span>' : ""}</td></tr>`),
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

// ------------------------------------------------------------------- esp
function renderEspBadge() {
  const n = S.esp.filter((p) => p.active && p.status === "hostile").length;
  $("#esp-badge").textContent = n ? String(n) : "";
}
const SRC_LABEL = { nearby: "nearby", close: "on foot, close", target: "targeted", "ship lost": "lost ship", shared: "shared", "ship kill": "kill", party: "party", friend: "friend", crew: "crew", quantum: "QT", money: "money", lift: "elevator", tram: "elevator", death: "death", kill: "kill", killed: "killed" };
function memberChips(P) {
  const members = P.members || [];
  return P.state !== "on" ? `<div class="muted small">${esc(P.state || "")}</div>`
    : members.length ? `<div>${members.map((m) => m.refused
        ? `<span class="pchip hostile">${esc(m.handle)} - KEY CHANGED <button data-forget="${esc(m.handle)}">Trust new key</button></span>`
        : `<span class="pchip ${m.online ? "friendly" : ""}" title="${m.online ? "heard from in the last 15 min" : "heard from earlier this session"}">${esc(m.handle)}${m.app
            ? ` <span class="muted small">v${esc(m.app)}${loadedVersion && m.app !== loadedVersion && verLess(m.app, loadedVersion) ? " · outdated" : ""}</span>` : ""}</span>`).join("")}</div>`
      : `<div class="muted small">Connected. Members show up here when they start SC DataLink.</div>`;
}
function partyLine(P) {
  const online = (P.members || []).filter((m) => m.online).length;
  return P.state === "on"
    ? `${P.connection === "connected" ? "connected" : P.connection} · ${online} online · ${fmtN(P.sent || 0)} messages sent this session`
    : (P.state || "");
}
function renderParty() {
  const P = S.party || {};
  $("#party-state").textContent = partyLine(P);
  html("#party-links", memberChips(P));
}
for (const sel of ["#party-links", "#grp-members"]) $(sel).addEventListener("click", (e) => {
  const b = e.target.closest("button[data-forget]"); if (!b) return;
  if (confirm(`Trust ${b.dataset.forget}'s new key? Only do this if they reinstalled SC DataLink or changed PC.`))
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
// ---------------------------------------------- group intel (Sightings tab, intel.py)
function renderIntel() {
  const I = S.intel;
  if (!I) return;
  table("#threats", ["When", "Who", "What happened", "Where", "Server"], I.threats.map((r) => `<tr>
    <td>${esc(ago(r.ts))}</td><td><b class="bad-text">${esc(r.foe)}</b></td>
    <td>${esc(r.what)} ${esc(r.by)}'s ${esc(r.ship || "ship")}</td><td>${esc(r.place || "-")}</td>
    <td>${esc(r.server || "-")}${r.shard && r.shard === S.shard ? ' <span class="tag bad">your server</span>' : ""}</td></tr>`),
    "Quiet: nobody in your group lost a ship to a player in the last 30 minutes.");
  const q = $("#dossier-search").value.trim().toLowerCase();
  const pairs = (l) => (l || []).map(([n, c]) => `${esc(n)}${c > 1 ? " ×" + c : ""}`).join(", ");
  const rows = I.dossier.filter((d) => !q || d.name.toLowerCase().includes(q)
    || (d.victims || []).some(([n]) => n.toLowerCase().includes(q)));
  table("#dossier", ["Player", "Hits#", "Hit", "Ships they took", "We got them#", "They fly", "Where", "Last seen"], rows.map((d) => `<tr>
    <td><b>${esc(d.name)}</b></td>
    <td class="num" title="${d.destroyed} destroyed, ${d.hits - d.destroyed} disabled">${d.hits}</td>
    <td>${pairs(d.victims)}</td><td>${pairs(d.our_ships)}</td>
    <td class="num">${d.lost_to_us || ""}</td><td>${pairs(d.their_ships) || '<span class="muted">-</span>'}</td>
    <td>${pairs(d.places) || "-"}</td>
    <td>${esc(ago(d.last))}${d.last_place ? `<div class="muted small">${esc(d.last_place)}${d.last_server ? " · " + esc(d.last_server) : ""}</div>` : ""}</td></tr>`),
    q ? "Nobody on the dossier matches." : "Nobody has hit your group yet (or nobody in it runs SC DataLink 0.17.6+).");
}
$("#dossier-search").oninput = () => renderIntel();

// Sightings tab: sub-tabs (main / dossier / group), one player list on the left, ships + Global chat on the right
let sightSub = localStorage.getItem("sight-sub") || "main";
function showSightSub(sub) {
  sightSub = sub; localStorage.setItem("sight-sub", sub);
  if (S) renderEsp();
}
$("#sight-tabs").onclick = (e) => { const b = e.target.closest("[data-sub]"); if (b) showSightSub(b.dataset.sub); };

function sightQuery() { return $("#esp-search").value.trim().toLowerCase(); }

function renderThreatStrip() {
  const T = (S.intel && S.intel.threats) || [];
  const el = $("#threat-strip");
  el.hidden = !T.length;
  if (!T.length) return;
  html(el, T.slice(0, 3).map((r) => `<div><b>THREAT</b> ${esc(r.foe)} ${esc(r.what)} ${esc(r.by)}'s ${esc(r.ship || "ship")}${r.place ? " at " + esc(r.place) : ""}
    <span class="muted small">· ${esc(ago(r.ts))}${r.shard && r.shard === S.shard ? " · your server" : ""}</span></div>`).join("")
    + (T.length > 3 ? `<div class="small"><a href="#" data-sub="dossier">${T.length - 3} more on the threat board</a></div>` : ""));
}
$("#threat-strip").onclick = (e) => { const a = e.target.closest("[data-sub]"); if (a) { e.preventDefault(); showSightSub(a.dataset.sub); } };

function renderShips() {
  const q = sightQuery(), showParked = $("#ships-parked").checked, onlyActive = $("#esp-active-only").checked;
  const all = S.ships_near || [];
  const active = all.filter((s) => s.active && !s.parked);
  const byType = {};
  for (const s of active) byType[s.ship] = (byType[s.ship] || 0) + 1;
  $("#ships-summary").textContent = Object.entries(byType).sort((a, b) => b[1] - a[1]).map(([t, n]) => `${n} × ${t}`).join(" · ")
    || "none nearby right now";
  $("#c-ships").textContent = active.length || "";
  const list = all.filter((s) => (showParked || !s.parked) && (!onlyActive || s.active) && (!q || s.ship.toLowerCase().includes(q))).slice(0, 60);
  html("#ships-near", list.length ? list.map((s) => `<div class="srow ${s.active ? "" : "stale"}">
      <div><b>${esc(s.ship)}</b>${s.active ? ' <span class="now">● now</span>' : ""}</div>
      <div class="muted small">${s.by.map((b) => b === "you" ? "near you" : "near " + esc(b)).join(", ")}${s.place ? " · " + esc(s.place) : ""} · ${tLocal(s.first)}${s.parked ? " · parked" : ""}${s.here ? "" : " · another server"}</div>
    </div>`).join("") : '<div class="empty">No ships yet - they show up as they load in around you (and from your group).</div>');
}
$("#ships-parked").onchange = () => renderShips();

function renderChat() {
  const C = S.chat || { players: [], here: {} }, h = C.here || {}, q = sightQuery();
  $("#chat-here").textContent = h.total ? `${h.total} player${h.total === 1 ? "" : "s"} known on this server (${h.friendly || 0} friendly)` : "";
  $("#c-chat").textContent = (C.players || []).length || "";
  const list = (C.players || []).filter((p) => !q || p.name.toLowerCase().includes(q));
  html("#chat-players", list.length ? list.map((p) => `<div class="srow ${p.status}">
      <div><span class="sdot"></span><b>${esc(p.name)}</b>${p.nearby ? ' <span class="tag">also nearby</span>' : ""}</div>
      <div class="muted small">${esc(p.status)} · last heard ${tLocal(p.last)}</div></div>`).join("")
    : `<div class="empty">${S.settings.hud_ocr === false ? "Reading Global chat is off (Settings)." : "Nobody has talked on Global yet (read while the game is in front)."}</div>`);
}

const STATUS_RANK = { hostile: 0, unknown: 1, friendly: 2 };
function renderPlayers() {
  const q = sightQuery(), onlyActive = $("#esp-active-only").checked;
  const list = S.esp.filter((p) => (!q || p.name.toLowerCase().includes(q)) && (!onlyActive || p.active));
  list.sort((a, b) => (STATUS_RANK[a.status] ?? 1) - (STATUS_RANK[b.status] ?? 1) || (b.active - a.active)
    || String(b.last_seen).localeCompare(String(a.last_seen)));
  const n = { hostile: 0, unknown: 0, friendly: 0 };
  for (const p of list) n[p.status in n ? p.status : "unknown"]++;
  $("#c-players").textContent = list.length || "";
  html("#players-split", `<span class="bad-text">${n.hostile} hostile</span> · ${n.unknown} unknown · <span class="good-text">${n.friendly} friendly</span>`);
  html("#esp-list", list.length ? list.slice(0, 200).map((p) => {
    const last = p.events[p.events.length - 1] || {};
    const fl = Object.keys(p.flies || {}).length ? `flies ${shipList(p.flies)}` : "";
    const hurt = [p.killed_me ? `destroyed your ship ×${p.killed_me}` : "", p.disabled_me ? `disabled your ship ×${p.disabled_me}` : ""].filter(Boolean).join(" · ");
    return `<div class="prow ${p.status} ${p.active ? "" : "stale"}">
      <div class="prow-top"><span class="sdot"></span><b class="pname">${esc(p.name)}</b> ${orgHtml(p.org, S.settings.org_lookup)}
        ${p.active ? '<span class="now">● nearby now</span>' : `<span class="muted small">${esc(ago(p.last_seen))}</span>`}
        <span class="btns">
          <button data-name="${esc(p.name)}" data-st="friendly" title="Mark friendly">Friendly</button>
          <button data-name="${esc(p.name)}" data-st="hostile" title="Mark hostile">Hostile</button>
          ${p.manual ? `<button data-name="${esc(p.name)}" data-st="" title="Back to automatic">Reset</button>` : ""}</span></div>
      <div class="prow-detail">${esc(last.detail || "")} <span class="muted small">${tLocal(last.ts)}${p.first_seen && p.first_seen !== p.last_seen ? " · first seen " + dLocal(p.first_seen) : ""}</span></div>
      ${hurt ? `<div class="small bad-text">${hurt}</div>` : ""}
      <div class="prow-tags">${fl ? `<span class="muted small">${fl}</span> ` : ""}${Object.entries(p.sources).map(([s, k]) => `<span class="tag">${esc(SRC_LABEL[s] || s)}${k > 1 ? " ×" + k : ""}</span>`).join("")}
        ${p.manual ? '<span class="tag">set by you</span>' : ""}${(p.via || []).map((v) => `<span class="tag good" title="shared by a group member">via ${esc(v)}</span>`).join("")}</div>
    </div>`;
  }).join("") : `<div class="empty">No players${onlyActive ? " nearby right now" : q ? " match" : " yet this session"}.</div>`);
}

function renderEsp() {
  $$("#sight-tabs .chip").forEach((c) => c.classList.toggle("on", c.dataset.sub === sightSub));
  for (const k of ["main", "dossier", "group"]) $("#sub-" + k).hidden = k !== sightSub;
  $("#c-dossier").textContent = (S.intel && S.intel.dossier.length) || "";
  $("#c-group").textContent = ((S.party && S.party.members) || []).length || "";
  if (sightSub === "main") { renderThreatStrip(); renderPlayers(); renderShips(); renderChat(); }
  else if (sightSub === "dossier") renderIntel();
  else renderParty();
}
$("#tab-esp").addEventListener("click", (e) => {
  const b = e.target.closest("button[data-name]"); if (!b) return;
  post("/api/contact", { name: b.dataset.name, status: b.dataset.st || null });
});
$("#esp-search").oninput = renderEsp;
$("#esp-active-only").onchange = renderEsp;

// ---------------------------------------------------------------- flyers
function orgHtml(o, lookupOn = true) {
  if (!o) return `<span class="org">${lookupOn ? "looking up..." : "-"}</span>`;
  switch (o.status) {
    case "visible": return `<span class="org"><b>${esc(o.org)}</b> [${esc(o.sid)}]${o.rank ? " · " + esc(o.rank) : ""}</span>`;
    case "hidden": return `<span class="org">org hidden</span>`;
    case "redacted": return `<span class="org">org redacted</span>`;
    case "none": return `<span class="org">no org</span>`;
    case "not_found": return `<span class="org">no RSI profile</span>`;
    default: return `<span class="org">?</span>`;
  }
}
const openFlyers = new Set();
const shipList = (o) => Object.entries(o).map(([s, n]) => `${esc(s)}${n > 1 ? " ×" + n : ""}`).join(", ");
let flyerFilter = "all";
function renderFlyers() {
  const F = S.flyers, st = S.settings, t = F.totals;
  const kd = t.killed_me ? (t.i_killed / t.killed_me).toFixed(2) : t.i_killed ? "∞" : "-";
  $("#fl-help").title = `Players you keep running into, across this session and all your old logs. Fights are ship destructions between you and them (current builds don't log on-foot kills). "You destroyed" relies on the game naming the ship's owner elsewhere in the log, so it can undercount. Orgs come from each player's public RSI profile (cached 7 days). A player is listed after ${st.flyer_min_fights}+ fights or on ${st.flyer_min_days}+ different days.`;
  const chip = (n, label, cls = "") => `<span class="statchip ${cls}"><b>${n}</b> ${label}</span>`;
  html("#flyer-stats", [
    chip(fmtN(t.fought || 0), "players fought"), chip(fmtN(t.i_killed || 0), "ships destroyed", "good"),
    chip(fmtN(t.killed_me || 0), "ships lost to players", t.killed_me ? "bad" : ""), chip(kd, "PvP K/D"),
    chip(`${fmtN(S.my.pvp_kills || 0)} / ${fmtN(S.my.pve_kills || 0)}`, "PvP / PvE this session"),
  ].join(""));
  const q = $("#fl-search").value.trim().toLowerCase();
  const rows = F.rows.filter((r) => (flyerFilter === "all" || (flyerFilter === "fought" && r.fights > 0) || (flyerFilter === "hostile" && r.status === "hostile"))
    && (!q || (r.name + " " + (r.org?.org || "") + " " + (r.org?.sid || "")).toLowerCase().includes(q)));
  $("#c-flyers").textContent = rows.length || "";
  html("#flyers", rows.length ? rows.map((r) => {
    const kdCls = r.kd == null ? "" : r.kd >= 1 ? "kd-good" : "kd-bad";
    const kdTxt = r.kd == null ? (r.i_killed ? "∞" : "-") : r.kd;
    const status = r.status === "hostile" || r.status === "friendly" ? r.status : "unknown";
    const fights = r.killed_me || r.i_killed || r.disabled_me || r.i_disabled
      ? `<span class="bad-text">${r.killed_me} lost to them</span>${r.disabled_me ? ` (+${r.disabled_me} disabled)` : ""} · <span class="good-text">${r.i_killed} destroyed</span>${r.i_disabled ? ` (+${r.i_disabled} disabled)` : ""} · K/D <span class="${kdCls}">${kdTxt}</span>`
      : '<span class="muted">no fights</span>';
    const open = openFlyers.has(r.name);
    return `<div class="prow flyer ${status}" data-name="${esc(r.name)}">
      <div class="prow-top"><span class="sdot"></span><b class="pname">${esc(r.name)}</b> ${orgHtml(r.org, F.org_lookup)}
        <span class="muted small" style="margin-left:auto">met ${r.days} day${r.days === 1 ? "" : "s"} · seen ${r.seen}× · last ${esc(dLocal(r.last))}</span></div>
      <div class="prow-detail small">${fights}</div>
      ${open ? `<div class="flyer-more small">
        ${Object.keys(r.my_ships_lost).length ? `<div>Your ships they destroyed: ${shipList(r.my_ships_lost)}</div>` : ""}
        ${Object.keys(r.their_ships).length ? `<div>Their ships you destroyed: ${shipList(r.their_ships)}</div>` : ""}
        ${Object.keys(r.flies || {}).length ? `<div>Seen flying: ${shipList(r.flies)}</div>` : ""}
        <div>First met ${dLocal(r.first)} · servers: ${r.shards.map(esc).join(", ") || "-"}${r.org && r.org.enlisted ? ` · RSI enlisted ${esc(r.org.enlisted)}` : ""}</div>
        ${r.events.length ? `<div>Recent: ${r.events.map((e) => `${dLocal(e.ts)} ${esc(e.what)}${e.shard ? " (" + esc(e.shard) + ")" : ""}`).join(" · ")}</div>` : ""}
        <div class="btns" style="margin-top:6px"><button data-contact="${esc(r.name)}" data-st="friendly">Mark friendly</button>
          <button data-contact="${esc(r.name)}" data-st="hostile">Mark hostile</button>
          <a href="https://robertsspaceindustries.com/citizens/${encodeURIComponent(r.name)}" target="_blank" rel="noopener">RSI profile ↗</a></div>
      </div>` : ""}
    </div>`;
  }).join("") : `<div class="empty">${flyerFilter === "fought" ? "No ship fights with other players recorded yet." : flyerFilter === "hostile" ? "No hostile frequent flyers." : q ? "Nobody matches." : "No frequent flyers yet."}</div>`);
  // side: top rivals (most fights either way) and the orgs you run into most
  const rivals = F.rows.filter((r) => r.fights > 0).sort((a, b) => b.fights - a.fights || b.killed_me - a.killed_me).slice(0, 8);
  html("#fl-rivals", rivals.length ? rivals.map((r) => `<div class="srow ${r.status}"><span class="sdot"></span><b>${esc(r.name)}</b>
      <span class="muted small" style="float:right"><span class="bad-text">${r.killed_me}</span> / <span class="good-text">${r.i_killed}</span></span></div>`).join("")
    : '<div class="empty">No ship fights with other players yet.</div>');
  const orgs = {};
  for (const r of F.rows) {
    if (!r.org || r.org.status !== "visible" || !r.org.sid) continue;
    const o = orgs[r.org.sid] || (orgs[r.org.sid] = { name: r.org.org, sid: r.org.sid, players: 0, fights: 0, hostile: 0 });
    o.players++; o.fights += r.fights || 0; o.hostile += r.status === "hostile" ? 1 : 0;
  }
  const ol = Object.values(orgs).sort((a, b) => b.players - a.players || b.fights - a.fights).slice(0, 10);
  html("#fl-orgs", ol.length ? ol.map((o) => `<div class="srow"><b>${esc(o.name)}</b> <span class="muted small">[${esc(o.sid)}]</span>
      <span class="muted small" style="float:right">${o.players} player${o.players === 1 ? "" : "s"}${o.fights ? ` · ${o.fights} fight${o.fights === 1 ? "" : "s"}` : ""}${o.hostile ? ` · <span class="bad-text">${o.hostile} hostile</span>` : ""}</span></div>`).join("")
    : `<div class="empty">${F.org_lookup ? "No org info yet (looked up from public RSI profiles)." : "Org lookup is off (Settings)."}</div>`);
}
$("#flyers").addEventListener("click", (e) => {
  const c = e.target.closest("button[data-contact]");
  if (c) { post("/api/contact", { name: c.dataset.contact, status: c.dataset.st }); return; }
  if (e.target.closest("a")) return;
  const row = e.target.closest(".flyer"); if (!row) return;
  const n = row.dataset.name; openFlyers.has(n) ? openFlyers.delete(n) : openFlyers.add(n); renderFlyers();
});
$("#fl-search").oninput = renderFlyers;
$("#fl-filters").onclick = (e) => {
  const b = e.target.closest("[data-f]"); if (!b) return;
  flyerFilter = b.dataset.f; $$("#fl-filters .chip").forEach((c) => c.classList.toggle("on", c === b)); renderFlyers();
};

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
    wal && wal.balance ? tile("Balance", fmtN(wal.balance.value), `read from your mobiGlas ${session ? tLocal(wal.balance.ts) : dLocal(wal.balance.ts)}`) : "",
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
    "Nothing yet. Open your mobiGlas before and after a claim, a repair or a refuel - the change in your balance shows up here.");
  table("#eco-ships", ["Ship", "Destroyed#", "Disabled#", "Claims#", "Claim cost#", "Last lost", "Killed by"],
    (d.ships || []).map((r) => `<tr><td>${esc(r.ship)}</td><td class="num">${r.lost}</td><td class="num">${r.disabled}</td>
      <td class="num">${r.claims}</td><td class="num">${r.claim_cost ? fmtN(r.claim_cost) : '<span class="muted">-</span>'}</td>
      <td class="small">${r.last_lost ? (session ? tLocal(r.last_lost) : dLocal(r.last_lost)) : ""}</td>
      <td class="small muted">${r.by.map(esc).join(", ")}</td></tr>`),
    "None of your ships lost or claimed in this range.");
  table("#transfers", ["When", "From / to", "Amount#"],
    d.transfers.map((t) => `<tr><td class="small">${session ? tLocal(t.ts) : dLocal(t.ts)}</td><td>${t.to ? "to " + esc(t.to) : esc(t.from)}</td><td class="num ${t.amount < 0 ? "bad-text" : ""}">${fmtN(t.amount)}</td></tr>`),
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
function renderPerf() {
  if (!S || view() !== "perf") return;
  renderPerfOptions();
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
  try { minePlaces = (await (await fetch("/api/mining_places")).json()).places; } catch { minePlaces = []; }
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
  const hi = (d, n) => n >= d.cluster[0] && n <= d.cluster[1];
  table("#mine-chart", ["Deposit", "Kind", "Odds#", "Cluster#", "1#", "2#", "3#", "4#", "5#", "6#", "7#", "8#"],
    M.chart.map((d) => `<tr><td>${esc(d.label)} ${rarityTag(d.rarity)}</td><td class="small muted">${esc(d.group)}</td>
      <td class="num">${d.p}%</td><td class="num">${d.cluster[0]}-${d.cluster[1]}</td>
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
    ? `Everyone in your group with SC DataLink shares how much they mine (worked out from their cargo hold). A rock with an ore of quality ${G.min_q}+ goes in the rock log once it's mined, with the SCU they actually got from it. Shared encrypted, like sightings; members who were offline catch up within 30 min.`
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
let oreFind = null;      // last /api/mining_find answer
async function loadOreFind() {
  const ore = $("#ore-pick").value, kind = $("#ore-kind").value;
  try { oreFind = await (await fetch(`/api/mining_find?ore=${encodeURIComponent(ore)}&group=${encodeURIComponent(kind)}`)).json(); }
  catch { oreFind = { ores: [], rows: [] }; }
  renderOreFind();
}
function renderOreFind() {
  if (oreFind === null) { oreFind = { ores: [], rows: [] }; loadOreFind(); return; }
  // the picker lists what the chosen kind of mining can find (all kinds: one group each)
  const sel = $("#ore-pick"), want = $("#ore-kind").value, cur = sel.value;
  const KIND = { "Ship Mining": "Ship mining", "Vehicle Mining": "ROC (vehicle) mining", "FPS Mining": "Hand (FPS) mining" };
  const by = oreFind.by_group || {};
  const opts = `<option value="">Pick an ore...</option>` + Object.entries(by).filter(([g]) => !want || g === want)
    .map(([g, ores]) => `<optgroup label="${esc(KIND[g] || g)}">${ores.map((o) => `<option>${esc(o)}</option>`).join("")}</optgroup>`).join("");
  if (sel.dataset.sig !== opts) {
    sel.innerHTML = opts; sel.dataset.sig = opts;
    sel.value = [...sel.options].some((o) => o.value === cur) ? cur : "";
  }
  const kind = { "Ship Mining": "ship", "Vehicle Mining": "ROC", "FPS Mining": "hand" };
  table("#ore-find", ["Place", "Kind", "Mostly#", "Some#", "Best quality#", "Rocks it's in"], oreFind.rows.map((r) => r.note
    ? `<tr><td colspan="6"><b>${esc(r.name)}</b>${r.system ? ` <span class="muted small">${esc(r.system)}</span>` : ""}
       <span class="muted small"> · ${esc(kind[r.group] || r.group)} · not in the game's spawn data, so no odds or quality</span></td></tr>`
    : `<tr class="clickable" data-slug="${esc(r.slug)}" title="Make this your mining location">
    <td><b>${esc(r.name)}</b> <span class="muted small">${esc([r.type, r.parent && r.parent !== r.system ? r.parent : "", r.system].filter(Boolean).join(" · "))}</span></td>
    <td>${esc(kind[r.group] || r.group)}</td><td class="num">${r.main ? r.main + "%" : "-"}</td><td class="num">${r.any}%</td>
    <td class="num">${r.q || "-"}</td><td class="small">${esc(r.rocks.join(", "))}</td></tr>`),
    $("#ore-pick").value ? "That ore doesn't spawn for this kind of mining." : "Pick an ore to see where it spawns.");
  $("#ore-find-note").textContent = `${(oreFind.ores || []).length} ores in the game data (${S.mining ? S.mining.data_version : "?"})`;
}
$("#ore-pick").onchange = loadOreFind;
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
  for (const [id, key] of [["#set-esp", "esp_active_minutes"], ["#set-keep", "keep_sessions"], ["#set-port", "port"]])
    if (document.activeElement !== $(id)) $(id).value = st[key];
  $("#set-sound").checked = !!st.alert_sound;
  if (document.activeElement !== $("#set-autoclose")) $("#set-autoclose").value = st.auto_close_minutes ?? 60;
  $("#set-orgs").checked = !!st.org_lookup;
  const U = S.update || {};
  $("#update-status").textContent = `${U.status || ""}${U.available && !U.can_install ? " (running from source)" : ""}`
    + (U.available && U.can_install ? " - use 'Update now' in the control window" : "");
  $("#set-capture").checked = !!st.screen_capture;
  $("#set-namer").checked = st.server_name_ocr !== false;
  $("#set-hud").checked = st.hud_ocr !== false;
  $("#set-wallet").checked = st.wallet_ocr !== false;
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
  $("#set-ov-mode").value = st.overlay_mode || "auto";
  if (document.activeElement !== $("#set-ov-color")) $("#set-ov-color").value = (st.overlay_color || "#EFEFEF").toLowerCase();
  if (document.activeElement !== $("#set-monitor")) $("#set-monitor").value = st.capture_monitor;
  for (const [id, key] of [["#set-fl-fights", "flyer_min_fights"], ["#set-fl-days", "flyer_min_days"]])
    if (document.activeElement !== $(id)) $(id).value = st[key];
  table("#contacts", ["Player", "Status", "Why", "Since"],
    Object.entries(S.contacts).map(([n, c]) => `<tr><td>${esc(n)}</td><td><span class="tag ${c.status === "hostile" ? "bad" : "good"}">${esc(c.status)}</span>
      ${c.origin === "manual" ? '<span class="tag">by you</span>' : ""}</td><td class="small muted">${esc(c.reason || "")}</td><td class="small">${dLocal(c.since)}</td></tr>`),
    "No saved contacts yet. Party members, friends and crew are saved automatically; anyone who destroys your ship is saved as hostile.");
}
const saveSettings = (o) => post("/api/settings", o);

// ------------------------------------------------------------------ clips (OBS replay buffer, clips.py)
function renderClips(st) {
  const C = S.clips; if (!C) return;
  const keep = (id, v) => { const el = $(id); if (document.activeElement !== el) { if (el.type === "checkbox") el.checked = v; else el.value = v; } };
  keep("#clip-on", !!st.clips_on); keep("#clip-seconds", st.clip_seconds || 60); keep("#clip-quality", st.clip_quality || "Small");
  keep("#clip-hotkey", st.clip_hotkey || ""); keep("#clip-death", st.clip_on_death !== false); keep("#clip-kill", st.clip_on_kill !== false);
  keep("#clip-delay", st.clip_delay || 12); keep("#clip-mp4", !!st.clip_mp4);
  $("#clip-status").textContent = !st.clips_on ? "off" : C.buffer_on ? `● ${C.status}` : C.status;
  $("#clip-status").style.color = st.clips_on ? (C.buffer_on ? "var(--good)" : "var(--warn)") : "";
  const setup = !C.obs_found ? "OBS Studio wasn't found on this PC. Install it (obsproject.com or Steam), start it once, then enable its WebSocket server."
    : !C.obs_server_enabled ? "OBS's WebSocket server is off: in OBS, Tools → WebSocket Server Settings → tick “Enable WebSocket server”." : "";
  $("#clip-setup").style.display = setup ? "" : "none"; $("#clip-setup").textContent = setup;
  const hk = C.hotkey || {};
  $("#clip-hotkey-state").textContent = !C.hotkey_supported ? "(Windows only - on Linux, set a hotkey in OBS: Settings → Hotkeys → Save Replay)"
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
$("#clip-mp4").onchange = (e) => saveSettings({ clip_mp4: e.target.checked });
$("#clip-delay").onchange = (e) => saveSettings({ clip_delay: Number(e.target.value) || 12 });
$("#top-clip").onclick = () => $("#clip-save").onclick();
$("#clip-save").onclick = async () => { const r = await post("/api/clip_save", {}); toast(r && r.ok ? "Saving a clip…" : (r && r.error) || "couldn't save", r && r.ok ? "good" : "bad"); };
$("#set-autoclose").onchange = (e) => saveSettings({ auto_close_minutes: Math.max(0, Number(e.target.value) || 0) });
$("#set-esp").onchange = (e) => saveSettings({ esp_active_minutes: Number(e.target.value) || 15 });
$("#set-keep").onchange = (e) => saveSettings({ keep_sessions: Number(e.target.value) || 10 });
$("#set-port").onchange = (e) => saveSettings({ port: Number(e.target.value) || 3970 });
$("#set-sound").onchange = (e) => { saveSettings({ alert_sound: e.target.checked }); if (e.target.checked) beep(false); };
$("#set-orgs").onchange = (e) => saveSettings({ org_lookup: e.target.checked });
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
$("#set-hud").onchange = (e) => saveSettings({ hud_ocr: e.target.checked });
$("#set-namer").onchange = (e) => saveSettings({ server_name_ocr: e.target.checked });
$("#set-wallet").onchange = (e) => saveSettings({ wallet_ocr: e.target.checked });
$("#set-mining").onchange = (e) => saveSettings({ mining_ocr: e.target.checked });
$("#set-rtss-close").onchange = (e) => saveSettings({ rtss_close_on_exit: e.target.checked });
$("#set-ov-corner").onchange = (e) => saveSettings({ overlay_corner: e.target.value });
$("#set-ov-size").onchange = (e) => saveSettings({ overlay_size: Math.min(40, Math.max(9, Number(e.target.value) || 16)) });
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
$("#set-fl-fights").onchange = (e) => saveSettings({ flyer_min_fights: Number(e.target.value) || 2 });
$("#set-fl-days").onchange = (e) => saveSettings({ flyer_min_days: Number(e.target.value) || 3 });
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

showTab(activeTab);
connect();
setInterval(() => { if (S && activeTab === "esp" && visible()) renderEsp(); }, 30000);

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
  const mkv = clipList.clips.filter((c) => !c.playable).length, st = S.settings;
  $("#clips-mkv").hidden = !mkv || st.clip_mp4;
  if (mkv && !st.clip_mp4) html("#clips-mkv", `${mkv} of these are MKV files (OBS's default), which a browser can't play.
    <button id="clips-to-mp4" class="small-btn">Save new clips as MP4</button> <span class="muted">- switches OBS to fragmented MP4, as crash-safe as MKV;
    applies the next time SC DataLink talks to OBS with clips on. Existing MKVs stay as they are ("Show in folder").</span>`);
  html("#clips-grid", list.length ? list.map((c) => {
    const src = "/clipfile/" + encodeURIComponent(c.name);
    return `<div class="clip-card">
      ${c.playable ? `<video src="${src}#t=0.5" preload="metadata" controls></video>`
        : `<div class="clip-noplay">${esc(c.name.split(".").pop().toUpperCase())} file - the browser can't play it here.<br>Use "Show in folder".</div>`}
      <div class="clip-title" title="${esc(c.name)}">${esc(c.title)}</div>
      <div class="muted small">${esc(dLocal(c.mtime))} · ${fmtSize(c.size)}
        <button class="small-btn" data-show="${esc(c.name)}">Show in folder</button></div>
    </div>`;
  }).join("") : `<div class="empty">${clipList.folder ? (q ? "No clips match." : "No videos in the clips folder yet.") : "SC DataLink learns where OBS saves clips the first time it connects to OBS."}</div>`);
}
$("#clips-search").oninput = renderClipBrowser;
$("#clips-mkv").onclick = async (e) => {
  if (!e.target.closest("#clips-to-mp4")) return;
  await saveSettings({ clip_mp4: true }); toast("New clips will be saved as MP4", "good"); renderClipBrowser();
};
$("#clips-refresh").onclick = loadClipList;
$("#clips-grid").onclick = async (e) => {
  const b = e.target.closest("[data-show]"); if (!b) return;
  const r = await post("/api/clips_open", { name: b.dataset.show }); if (r && r.ok === false) toast(r.error, "bad");
};
$("#clips-open-folder").onclick = async () => {
  const r = await post("/api/clips_open", {}); if (r && r.ok === false) toast(r.error, "bad");
};
