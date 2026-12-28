// Stream overlays for OBS (Browser source): /static/obs.html?w=ship | vitals | flight | combat
// Options: &bare (no panel behind the text), &solid (dark page, to preview it in a browser).
// Reads this app's own live feed (/events on 127.0.0.1): the game's telemetry for ship / vitals / flight, and the
// Game.log feed for combat (your own deaths and kills, as on the Combat tab). Display only: nothing here talks to the
// game, and nothing leaves the PC except what OBS itself streams.
"use strict";
const Q = new URLSearchParams(location.search);
const W = ["ship", "vitals", "flight", "combat", "money", "deaths", "jump", "contract", "place"].includes(Q.get("w")) ? Q.get("w") : "ship";
if (Q.has("bare")) document.body.classList.add("bare");
if (Q.has("solid")) document.body.classList.add("solid");
const out = document.getElementById("out");
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const lv = (v) => (v == null ? "" : v >= 60 ? "good" : v >= 30 ? "warn" : "bad");
const fmt = (n) => (n == null ? "-" : Number(n).toLocaleString(undefined, { maximumFractionDigits: 0 }));
let tm = null, feed = [], last = "", state = null, money0 = null;
// Where you are is shown late (&delay=seconds, 120 unless you change it), so viewers can't come and find you.
const DELAY = Math.max(0, Math.min(3600, Number(Q.get("delay") ?? 120) || 0)) * 1000, places = [];
const card = (label, big, sub = "") => `<div class="w"><div class="h">${label}</div><div class="nums"><div><b>${big}</b>${sub ? `<small>${sub}</small>` : ""}</div></div></div>`;
const clock = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
const FEED_KINDS = new Set(["vehicle_destroyed", "actor_dead", "actor_death", "downed", "fatal_collision"]);
const FEED_SHOW = 5, FEED_FADE_MS = 45000;

function bar(label, v) {
  return `<div class="row"><span class="l">${label}</span><div class="bar"><i class="${lv(v)}" style="width:${Math.max(0, Math.min(100, v ?? 0))}%"></i></div>
    <span class="v ${lv(v)}">${v == null ? "-" : v + "%"}</span></div>`;
}
function draw() {
  const v = tm && tm.live ? tm.view : null, sh = v && v.ship, me = v && v.me;
  let s;
  if (W === "combat") {
    const now = Date.now();
    const items = feed.filter((it) => it.cat === "combat" && FEED_KINDS.has(it.kind)).slice(-FEED_SHOW);
    s = `<div class="feed">${items.map((it) => `<div class="${it.sev === "bad" ? "bad" : it.sev === "good" ? "good" : ""} ${now - new Date(it.ts) > FEED_FADE_MS ? "old" : ""}">${esc(it.title)}</div>`).join("")}</div>`;
  } else if (W === "deaths") {
    const n = ((state && state.combat && state.combat.deaths) || []).filter((d) => d.kind === "death").length;
    s = card("Deaths", n);
  } else if (W === "place") {
    const here = me && (me.where || []).slice(-1)[0], now = Date.now();
    if (here && (!places.length || places[places.length - 1][1] !== here)) places.push([now, here]);
    while (places.length > 1 && places[1][0] <= now - DELAY) places.shift();
    s = places.length && places[0][0] <= now - DELAY ? `<div class="w"><div class="name">${esc(places[0][1])}</div></div>` : "";
  } else if (!v) {
    s = Q.has("solid") ? `<div class="w"><span class="off">Waiting for the game's telemetry</span></div>` : "";
  } else if (W === "ship") {
    if (!sh) s = "";
    else {
      const F = sh.faces || [], names = F.length >= 4 ? ["F", "B", "L", "R"] : ["F", "B"];
      const alerts = [sh.warn && sh.warn.misl ? "MISSILE" : "", sh.hits && sh.hits.kind === "hull" ? "HULL HITS" : ""].filter(Boolean);
      s = `<div class="w"><div class="name">${esc(sh.name || "Ship")}</div>${bar("HULL", sh.health)}${sh.shields != null ? bar("SHIELDS", sh.shields) : ""}
        ${F.length > 1 ? `<div class="faces">${F.map((x, i) => `<span class="${lv(x)}">${names[i] || ""} ${x}%</span>`).join("")}</div>` : ""}
        ${alerts.map((a) => `<div class="alert">${a}</div>`).join("")}</div>`;
    }
  } else if (W === "vitals") {
    s = me ? `<div class="w"><div class="h">Vitals</div>${bar("HEALTH", me.health)}${bar("OXYGEN", me.oxygen)}${bar("WATER", me.thirst)}${bar("FOOD", me.hunger)}</div>` : "";
  } else if (W === "money") {
    if (me && me.balance != null && money0 == null) money0 = me.balance;
    const d = me && me.balance != null ? me.balance - money0 : null;
    s = d == null ? "" : card("This stream", `<span class="${d < 0 ? "bad" : "good"}">${d >= 0 ? "+" : ""}${fmt(d)}</span>`, "aUEC");
  } else if (W === "jump") {
    const q = sh && sh.qt;
    s = q && q.state === "traveling" ? card("Quantum jump", q.eta != null ? clock(q.eta) : "...", esc(q.dest || "")) : "";
  } else if (W === "contract") {
    const c = v.contract;
    s = c ? `<div class="w" style="max-width:420px"><div class="h">Contract</div><div class="name">${esc(c.title)}</div>${c.objective ? `<div>${esc(c.objective)}</div>` : ""}${c.ends ? `<div class="warn">${clock(Math.max(0, (c.ends - Date.now()) / 1000))} left</div>` : ""}</div>` : "";
  } else {   // flight
    s = sh ? `<div class="w"><div class="nums"><div><b>${fmt(sh.speed)}</b><small>M/S</small></div>
        ${sh.ralt != null ? `<div><b>${fmt(sh.ralt)}</b><small>M AGL</small></div>` : sh.alt != null ? `<div><b>${fmt(sh.alt)}</b><small>M ALT</small></div>` : ""}
        ${sh.g != null ? `<div><b>${sh.g}</b><small>G</small></div>` : ""}
        ${sh.fuel_h != null ? `<div><b class="${lv(sh.fuel_h)}">${sh.fuel_h}%</b><small>FUEL</small></div>` : ""}</div>
        ${sh.qt && sh.qt.state === "traveling" ? `<div class="h">Quantum${sh.qt.dest ? " · " + esc(sh.qt.dest) : ""}${sh.qt.eta != null ? " · " + sh.qt.eta + " s" : ""}</div>` : ""}</div>` : "";
  }
  if (s !== last) { out.innerHTML = s; last = s; }
}
function connect() {
  const es = new EventSource("/events?overlay=1");
  es.addEventListener("bootstrap", (e) => { const b = JSON.parse(e.data); state = b.state; tm = b.state && b.state.telemetry; feed = b.feed || []; draw(); });
  es.addEventListener("state", (e) => { const st = JSON.parse(e.data); state = st; if (st.telemetry !== undefined) tm = st.telemetry; draw(); });
  es.addEventListener("tm", (e) => { tm = JSON.parse(e.data); if (W !== "combat") draw(); });
  es.addEventListener("event", (e) => { feed.push(JSON.parse(e.data)); if (feed.length > 100) feed.shift(); if (W === "combat") draw(); });
  es.onerror = () => { if (es.readyState === EventSource.CLOSED) { es.close(); setTimeout(connect, 3000); } };
}
setInterval(() => { if (W === "place") draw(); }, 1000);
setInterval(() => { if (W === "combat") { last = ""; draw(); } }, 5000);    // fade old lines
connect();
