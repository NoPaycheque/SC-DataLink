// The Shipyard tab: pick a ship, swap its guns, missiles and components, and see the DPS and the rest add up.
// - The numbers are the Star Citizen Wiki's community data (/api/ships_data, app/shipyard.py), not read from the game.
// - Builds are saved on this PC (/api/ship_builds). A build leaves the PC only if the player copies its code.
// - Loaded only when the tab is opened; everything here is display: nothing is sent to the game.
//
// Layout: a ship finder and the saved builds on top; the ship's header; a summary bar that stays in view while
// scrolling; weapons on the left (pilot guns, each turret, missiles), components on the right. Each part is a card;
// clicking it opens a list of what else fits there, with each option's number and the change it makes.

import { PRESETS, effects, give, powerModel, preset, refit } from "./power.js";

let U = null;                 // the dashboard's helpers: { $, html, esc, post, toast }
let D = null;                 // { ships: {class: ship}, items: {class: item}, game_version, built, ... }
let info = null;              // /api/ships_info: current ship, builds
let ship = null, shipCls = null, fit = {}, buildId = null, buildName = "";
let openKey = null, pickFilter = "", listSel = 0;

const MISSILE = ".missile";   // a rack's missiles are kept as "<rack slot id>.missile"
const COMP_ORDER = ["shield", "power", "cooler", "qd", "radar"];
const COMP_TITLE = { shield: "Shields", power: "Power plants", cooler: "Coolers", qd: "Quantum drive", radar: "Radar" };
const n0 = (v) => (v == null || isNaN(v) ? "-" : Math.round(v).toLocaleString());
let pips = null, pipMode = "even";      // the power screen: {group: segments}, and the preset it follows ("own": set by hand)
const n1 = (v) => (v == null || isNaN(v) ? "-" : (Math.round(v * 10) / 10).toLocaleString());
const esc = (s) => U.esc(s == null ? "" : String(s));

export async function init(helpers) {
  U = helpers;
  U.html("#sy-main", `<p class="muted">Loading the ship data...</p>`);
  try {
    const [d, i] = await Promise.all([fetch("/api/ships_data").then((r) => r.json()), fetch("/api/ships_info").then((r) => r.json())]);
    D = d; info = i;
  } catch (e) {
    U.html("#sy-main", `<p class="bad-text">The ship data couldn't load: ${esc(e.message)}</p>`);
    return;
  }
  const s = U.$("#sy-search");
  s.addEventListener("input", () => { listSel = 0; drawList(); });
  s.addEventListener("focus", () => { s.select(); drawList(); });
  s.addEventListener("keydown", onSearchKey);
  s.addEventListener("blur", () => setTimeout(() => { U.$("#sy-list").hidden = true; if (ship) s.value = ship.n; }, 150));
  U.$("#sy-list").addEventListener("mousedown", (e) => {
    const b = e.target.closest("[data-ship]");
    if (b) { e.preventDefault(); pickShip(b.dataset.ship); s.blur(); }
  });
  document.addEventListener("mousedown", (e) => { if (!e.target.closest(".sy-find")) U.$("#sy-list").hidden = true; });
  U.$("#sy-builds").addEventListener("change", onBuildPick);
  const main = U.$("#sy-main");
  main.addEventListener("click", onClick);
  main.addEventListener("change", (e) => {
    if (e.target.id !== "sy-foe") return;
    const q = e.target.value.trim().toLowerCase(), c = Object.keys(D.ships).find((k) => D.ships[k].n.toLowerCase() === q);
    if (c) { foeCls = c; localStorage.setItem("scdl-sy-foe", c); draw(); }
  });
  main.addEventListener("input", (e) => { if (e.target.id === "sy-pick-q") { pickFilter = e.target.value.toLowerCase(); drawPickRows(); } });
  main.addEventListener("keydown", (e) => { if (e.key === "Escape" && openKey) { openKey = null; draw(); } });
  U.$("#sy-src").textContent = `Data: Star Citizen Wiki (api.star-citizen.wiki), game ${D.game_version || "?"}, built ${D.built || "?"}. ` +
    `Shop prices: UEX Corp (uexcorp.space). Community data, so it can be off after a patch.`;
  // Your game is a newer patch than the data (5.0 game, 4.10 data): say so above everything, the numbers can be off.
  const behind = U.$("#sy-behind");
  behind.hidden = !info.game_newer;
  if (info.game_newer) behind.textContent = `Your game is Star Citizen ${info.game_newer}, but these numbers are from ` +
    `${(D.game_version || "?").split("-")[0]}. Damage, shields and armour can be different in your game until the Star Citizen Wiki ` +
    `catches up; the app picks up the new data by itself once it's out.`;
  drawBuilds();
  const last = localStorage.getItem("scdl-sy-ship");
  pickShip((info.current && D.ships[info.current] && info.current) || (D.ships[last] && last) || firstShip());
}

export function show() { /* nothing live: the tab redraws on the player's clicks */ }

function firstShip() {
  return Object.keys(D.ships).sort((a, b) => D.ships[a].n.localeCompare(D.ships[b].n))[0] || null;
}

// ------------------------------------------------------------ ship finder
function matches() {
  const q = (U.$("#sy-search").value || "").toLowerCase().trim();
  const all = Object.entries(D.ships);
  const hit = q && !(ship && q === ship.n.toLowerCase())
    ? all.filter(([, s]) => `${s.n} ${s.m} ${s.role || ""} ${s.career || ""}`.toLowerCase().includes(q))
    : all;
  return hit.sort((a, b) => (a[0] === info.current ? -1 : b[0] === info.current ? 1 : 0)
    || a[1].m.localeCompare(b[1].m) || a[1].n.localeCompare(b[1].n));
}

function drawList() {
  const list = matches();
  const shown = list.slice(0, 80);
  let lastMaker = null;
  const rows = shown.map(([cls, s], i) => {
    const head = s.m !== lastMaker ? `<div class="sy-list-maker">${esc(s.m || "Other")}</div>` : "";
    lastMaker = s.m;
    return head + `<div class="sy-list-row ${i === listSel ? "sel" : ""} ${cls === shipCls ? "cur" : ""}" data-ship="${esc(cls)}">
      <span>${esc(s.n)}${cls === info.current ? ` <span class="pill good">flying now</span>` : ""}</span>
      <span class="muted small">${esc([s.size ? `S${s.size}` : "", s.role].filter(Boolean).join(" · "))}</span></div>`;
  }).join("");
  U.html("#sy-list", (rows || `<div class="muted sy-list-row">No ship matches.</div>`) +
    (list.length > shown.length ? `<div class="muted small sy-list-more">${list.length - shown.length} more: type to narrow it down</div>` : ""));
  U.$("#sy-list").hidden = false;
}

function onSearchKey(e) {
  const list = matches();
  if (e.key === "ArrowDown") { listSel = Math.min(listSel + 1, Math.min(list.length, 80) - 1); drawList(); e.preventDefault(); }
  else if (e.key === "ArrowUp") { listSel = Math.max(listSel - 1, 0); drawList(); e.preventDefault(); }
  else if (e.key === "Enter") { if (list[listSel]) { pickShip(list[listSel][0]); e.target.blur(); } e.preventDefault(); }
  else if (e.key === "Escape") e.target.blur();
}

// ------------------------------------------------------------ picking a ship / build
function stockFit(s) {
  const f = {};
  for (const sl of s.slots || []) {
    f[sl.id] = sl.i || "";
    if (sl.k === "rack") f[sl.id + MISSILE] = sl.mi || "";
  }
  return f;
}

function pickShip(cls, build) {
  if (!cls || !D.ships[cls]) { U.html("#sy-main", `<p class="muted">Pick a ship.</p>`); return; }
  shipCls = cls; ship = D.ships[cls];
  localStorage.setItem("scdl-sy-ship", cls);
  fit = stockFit(ship);
  buildId = null; buildName = ""; pips = null; pipMode = "even";
  if (build) {
    if (build.power && typeof build.power === "object") { pips = { ...build.power }; pipMode = "own"; }
    else if (PRESETS[build.power]) pipMode = build.power;
    for (const [k, v] of Object.entries(build.slots || {})) if (k in fit) fit[k] = v;
    buildId = build.id || null; buildName = build.name || "";
  }
  openKey = null;
  U.$("#sy-list").hidden = true;
  U.$("#sy-search").value = ship.n;
  drawBuilds();
  draw();
}

// ------------------------------------------------------------ what fits where
function tagsOk(it, sl) {
  if (!it.tags) return true;
  const have = new Set(ship.pt || []);
  for (const t of sl.pt || []) have.add(t);
  return it.tags.every((t) => have.has(t));
}

function options(sl, missileOf) {
  const out = [];
  if (missileOf) {                                    // missiles for a rack: the rack's missile size
    const rack = D.items[fit[missileOf.id]] || {};
    const ms = rack.ms || missileOf.ms;
    for (const [c, it] of Object.entries(D.items)) if (it.k === "missile" && it.s === ms) out.push(c);
  } else {
    for (const [c, it] of Object.entries(D.items)) {
      if (it.k !== sl.k || it.s < sl.s[0] || it.s > sl.s[1] || !tagsOk(it, sl)) continue;
      out.push(c);
    }
  }
  const stock = missileOf ? missileOf.mi : sl.i;
  if (stock && !out.includes(stock) && D.items[stock]) out.push(stock);
  return out.sort((a, b) => headNum(D.items[b]) - headNum(D.items[a]) || D.items[a].n.localeCompare(D.items[b].n));
}

// The one number a part is judged by, as on its card.
function headNum(it) {
  if (!it) return 0;
  return { gun: it.dps, missile: it.dmg, rack: (it.mc || 0) * 100 + (it.ms || 0), shield: it.hp, power: it.gen,
           cooler: it.cool, qd: it.qspd, radar: -(it.pw || 0) }[it.k] || 0;
}
function head(it) {
  if (!it) return ["-", ""];
  switch (it.k) {
    case "gun": return [n0(it.dps), "DPS"];
    case "missile": return [n0(it.dmg), "damage"];
    case "rack": return [`${it.mc}×`, `S${it.ms} missiles`];
    case "shield": return [n0(it.hp), "shield HP"];
    case "power": return [n1(it.gen), "power"];
    case "cooler": return [n1(it.cool), "cooling"];
    case "qd": return [n1(it.qspd), "Mm/s"];
    default: return [it.pw ? n1(it.pw) : "-", it.pw ? "power draw" : ""];
  }
}
function statLine(it) {
  const b = [];
  if (it.k === "gun") b.push(`alpha ${n1(it.alpha)}`, `${n0(it.rpm)} rpm`, `${n0(it.rng)} m`, it.spd ? `${n0(it.spd)} m/s` : "", it.ammo ? `ammo ${n0(it.ammo)}` : "");
  else if (it.k === "missile") b.push(it.sig || "", it.lock ? `lock ${n1(it.lock)} s` : "", `${n0(it.rng)} m`, it.spd ? `${n0(it.spd)} m/s` : "");
  else if (it.k === "shield") b.push(`regen ${n0(it.regen)}/s`, it.delay ? `delay ${n1(it.delay)} s` : "", it.down ? `down ${n1(it.down)} s` : "");
  else if (it.k === "qd") b.push(it.spool ? `spool ${n1(it.spool)} s` : "", it.cd ? `cooldown ${n1(it.cd)} s` : "");
  if (it.pw && it.k !== "radar") b.push(`draws ${n1(it.pw)}`);
  return b.filter(Boolean).join(" · ");
}
function dmgTags(it) {
  if (it.k !== "gun") return "";
  return Object.keys(it.dmg || {}).map((k) => `<span class="sy-tag sy-${esc(k)}">${esc(k.slice(0, 4))}</span>`).join("");
}

// ------------------------------------------------------------ totals
// What the last patch did to this build: the same parts with last patch's numbers (ships.json "prev").
function patchChange() {
  const P = D.prev; if (!P || !P.items || !P.v) return "";
  const old = { dps: 0, missiles: 0, shield: 0, cost: 0 }, t = { dps: 0, missiles: 0, shield: 0, cost: 0 };
  let known = true;
  let live = (modelOf(fit).groups.find((g) => g.k === "shield") || { units: [] }).units.map((u) => u.it);      // the generators that run
  for (const sl of ship.slots || []) {
    const cls = fit[sl.id], it = D.items[cls]; if (!it) continue;
    const was = P.items[cls]; if (!was) { known = false; continue; }
    if (it.buy && it.buy[0] && was.aUEC) { t.cost += it.buy[0][2]; old.cost += was.aUEC; }
    if (sl.k === "gun") { t.dps += it.dps || 0; old.dps += was.dps || 0; }
    if (sl.k === "shield" && live.includes(it)) { live.splice(live.indexOf(it), 1); t.shield += it.hp || 0; old.shield += was.hp || 0; }
    if (sl.k === "rack") { const m = fit[sl.id + MISSILE], n = it.mc || sl.mc || 0; if (D.items[m] && P.items[m]) { t.missiles += D.items[m].dmg * n; old.missiles += (P.items[m].dmg || 0) * n; } }
  }
  const row = (label, a, b, unit = "") => { if (!a || !b) return ""; const p = Math.round(100 * (b / a - 1));
    return `<tr><td>${label}</td><td class="num">${n0(a)}${unit}</td><td class="num"><b>${n0(b)}${unit}</b></td><td class="num ${p > 0 ? "good-text" : p < 0 ? "bad-text" : "muted"}">${p > 0 ? "+" : ""}${p}%</td></tr>`; };
  const s0 = P.ships[shipCls] || {}, short = (v) => String(v).split("-")[0];
  const rows = row("Gun DPS, all guns", old.dps, t.dps) + row("Missile damage", old.missiles, t.missiles) + row("Shield HP", old.shield, t.shield) + row("Hull HP, all parts", s0.hp, ship.hp)
    + (s0.arm && ship.arm ? row("Armour", s0.arm[0], ship.arm[0]) : "") + row("SCM speed", s0.scm, ship.scm, " m/s") + row("Price of the parts", old.cost, t.cost);
  return rows ? `<details class="card sy-more"><summary>What ${esc(short(D.game_version))} did to this build</summary><table class="tbl"><thead><tr><th></th><th class="num">${esc(short(P.v))}</th><th class="num">${esc(short(D.game_version))}</th><th class="num">Change</th></tr></thead><tbody>${rows}</tbody></table>
    ${known ? "" : `<p class="muted small">Parts that are new in this patch are left out.</p>`}</details>` : "";
}
// A rough time to kill: pilot guns, every shot hits, no shield regeneration. Shields, then armour, then the hull part that destroys it.
let foeCls = localStorage.getItem("scdl-sy-foe") || "";
function killTime(t) {
  const foe = D.ships[foeCls] || ship, dps = Object.values(t.dmg).reduce((a, b) => a + b, 0);
  let out = "This build has no pilot guns.";
  if (dps > 0) {
    const m = foe.arm || [0, 1, 1, 1], through = (t.dmg.physical || 0) * (m[1] ?? 1) + (t.dmg.energy || 0) * (m[2] ?? 1) + (t.dmg.distortion || 0) * 0;
    const a = (foe.shp || 0) / dps, b = through ? (m[0] || 0) / through : null, c = through && (foe.body || foe.hp) ? (foe.body || foe.hp) / through : null;
    out = b == null || c == null ? "These guns can't hurt its hull." : `<b class="sy-ttk">${n0(a + b + c)} s</b> <span class="muted">shields ${n0(a)} s, armour ${n0(b)} s, hull ${n0(c)} s</span>`;
  }
  return `<details class="card sy-more"><summary>How long to destroy a ship?</summary><div class="row"><label>Against <input id="sy-foe" type="text" list="sy-foes" value="${esc(foe.n)}"></label><span>${out}</span></div>
    <datalist id="sy-foes">${Object.values(D.ships).map((x) => `<option value="${esc(x.n)}">`).join("")}</datalist><p class="muted small">Rough: every shot hits, the pilot's guns only, no shield regeneration.</p></details>`;
}
const modelOf = (f) => powerModel(ship, (ship.slots || []).map((sl) => [sl.k, D.items[f[sl.id]]]));

// The power screen: who gets how many of the power plant's segments, and what that does.
function powerCard(m) {
  if (!m.gen) return `<div class="card muted">The data has no power plant for this ship.</div>`;
  pips = pipMode === "own" ? refit(m, pips || {}) : preset(m, pipMode);
  const e = effects(m, pips), pc = (v) => `${Math.round(100 * v)}%`, has = (k) => m.groups.some((g) => g.k === k);
  const say = { guns: `${pc(e.guns || 0)} of what the guns can take`, shield: `${n0(e.shield)} HP, regen ${n0(e.regen)}/s`, cooler: `${n0(e.cool)} cooling` };
  const rows = m.groups.map((g) => {
    const n = pips[g.k] || 0;
    return `<div class="sy-pw-row ${n ? "" : "off"}"><span class="sy-pw-l">${esc(g.label)}</span>
      <span class="sy-pips" role="group" aria-label="${esc(g.label)}"><button data-pip="${g.k}:0" class="sy-pip0" title="Off" aria-label="${esc(g.label)} off">⏻</button>${Array.from({ length: g.max }, (_, i) =>
        `<button data-pip="${g.k}:${i + 1}" class="${i < n ? "on" : ""}" aria-label="${esc(g.label)} ${i + 1}" aria-pressed="${i < n}"></button>`).join("")}</span>
      <b class="sy-pw-n">${n}<span class="muted">/${g.max}</span></b><span class="sy-pw-t muted small">${n ? say[g.k] || pc(e.full[g.k]) : "off"}</span></div>`;
  }).join("");
  const hot = e.need > e.cool, notes = [
    m.want > m.pool + 0.05 ? `The guns could take ${n1(m.want)} segments, but this ship shares ${n0(m.pool)} between them.` : "",
    m.spare ? `Only ${n0(m.groups.find((g) => g.k === "shield").units.length)} shield generators run at once; ${m.spare} ${m.spare === 1 ? "is" : "are"} a spare.` : "",
    has("cooler") && hot ? `Too hot: ${n0(e.need)} cooling needed, ${n0(e.cool)} made. Give the coolers more or switch something off.` : ""].filter(Boolean);
  return `<div class="card sy-pw"><div class="card-head"><h3>Power</h3><span class="sy-pw-sum"><b>${e.used}</b> of ${m.gen} segments used</span>
      <span class="sy-pw-sum ${hot ? "bad-text" : ""}">cooling <b>${n0(e.need)}</b> of ${n0(e.cool)}</span>
      <span class="sy-pw-pre">${Object.entries(PRESETS).map(([k, p]) => `<button class="small-btn ${pipMode === k ? "primary" : "ghost"}" data-pre="${k}">${p.label}</button>`).join("")}</span></div>
    <div class="sy-pw-rows">${rows}</div>
    ${notes.map((x) => `<p class="small warn-text">${x}</p>`).join("")}
    <p class="muted small">Click a segment to plan your own split; it saves with the build. Output below full power is worked out from the game's data and is approximate. This only plans: it never touches your ship's power.</p></div>`;
}

function totals(f) {
  const t = { pilot: 0, pilotA: 0, turret: 0, turretA: 0, dmg: {}, missiles: 0, mcount: 0, shield: 0, regen: 0,
              gen: 0, cool: 0, draw: 0, qspd: null };
  const m = t.m = modelOf(f);
  t.gen = m.gen; t.draw = m.groups.reduce((a, g) => a + g.max, 0);
  for (const u of (m.groups.find((g) => g.k === "shield") || { units: [] }).units) { t.shield += u.it.hp || 0; t.regen += u.it.regen || 0; }
  for (const sl of ship.slots || []) {
    const it = D.items[f[sl.id]];
    if (!it) continue;
    if (sl.k === "gun") {
      const pilot = sl.g === "Pilot" || sl.pf;   // a turret the pilot can slave counts as the pilot's, as on the wiki
      t[pilot ? "pilot" : "turret"] += it.dps || 0;
      t[pilot ? "pilotA" : "turretA"] += it.alpha || 0;
      if (pilot) {
        const sum = Object.values(it.dmg || {}).reduce((a, b) => a + b, 0) || 1;
        for (const [k, v] of Object.entries(it.dmg || {})) t.dmg[k] = (t.dmg[k] || 0) + (v / sum) * (it.dps || 0);
      }
    } else if (sl.k === "rack") {
      const m = D.items[f[sl.id + MISSILE]], n = it.mc || sl.mc || 0;
      if (m) { t.missiles += (m.dmg || 0) * n; t.mcount += n; }
    } else if (sl.k === "cooler") t.cool += it.cool || 0;
    else if (sl.k === "qd") t.qspd = it.qspd;
  }
  return t;
}

function delta(now, was, digits = 0) {
  const d = (now || 0) - (was || 0);
  if (Math.abs(d) < (digits ? 0.05 : 0.5)) return "";
  return `<span class="sy-delta ${d > 0 ? "good-text" : "bad-text"}">${d > 0 ? "+" : ""}${digits ? n1(d) : n0(d)}</span>`;
}

// ------------------------------------------------------------ drawing
function stat(value, label, d, cls = "") {
  return `<div class="sy-stat ${cls}"><b>${value}</b>${d || ""}<small>${esc(label)}</small></div>`;
}

function draw() {
  if (!ship) return;
  const t = totals(fit), s0 = totals(stockFit(ship));
  const changed = Object.entries(stockFit(ship)).some(([k, v]) => fit[k] !== v);
  const hasTurrets = (ship.slots || []).some((x) => x.k === "gun" && x.g !== "Pilot" && !x.pf);
  const chips = [ship.size ? `S${ship.size}` : "", ship.career, ship.role, ship.crew ? `${ship.crew} crew` : "", ship.ground ? "ground vehicle" : ""]
    .filter(Boolean).map((c) => `<span class="sy-chip">${esc(c)}</span>`).join("");
  const shop = (rows) => (rows || []).slice(0, 5).map((r) => `<div>${esc(r[0])}${r[1] ? ` <span class="muted">(${esc(r[1])})</span>` : ""} <b>${n0(r[2])}</b></div>`).join("");
  const dmgSum = Object.values(t.dmg).reduce((a, b) => a + b, 0) || 1;
  const split = Object.entries(t.dmg).filter(([, v]) => v > 0).sort((a, b) => b[1] - a[1])
    .map(([k, v]) => `<span class="sy-dmg sy-${esc(k)}" style="flex:${v}">${esc(k)} ${Math.round((100 * v) / dmgSum)}%</span>`).join("");

  const header = `<div class="card sy-ship">
    <div class="sy-ship-l">
      <div class="muted small">${esc(ship.m)}</div>
      <h2 class="sy-ship-name">${esc(ship.n)}</h2>
      <div class="sy-chips">${chips}${changed ? `<span class="sy-chip warn">changed from stock</span>` : ""}${buildName ? `<span class="sy-chip good">${esc(buildName)}</span>` : ""}</div>
    </div>
    <div class="sy-ship-r">
      ${stat(n0(ship.hp), "hull HP")}
      ${stat(`${n0(ship.scm)}<span class="muted"> / ${n0(ship.max)}</span>`, "m/s SCM / max")}
      ${ship.cargo ? stat(n0(ship.cargo), "SCU cargo") : ""}
      ${ship.hfuel ? stat(n1(ship.hfuel), "hydrogen fuel") : ""}
      ${ship.qfuel ? stat(n1(ship.qfuel), "quantum fuel") : ""}
      ${ship.arm ? stat(n0(ship.arm[0]), "armour") : ""}
      ${ship.sig ? stat(`${n0(ship.sig[0])}<span class="muted"> / ${n0(ship.sig[2] || ship.sig[1])}</span>`, "IR / EM signature, stock") : ""}
    </div>
    ${ship.buy || ship.rent ? `<details class="sy-buy"><summary>Where to buy or rent it</summary><div class="sy-shops">
      ${ship.buy ? `<div><div class="muted small">BUY (aUEC)</div>${shop(ship.buy)}</div>` : ""}
      ${ship.rent ? `<div><div class="muted small">RENT PER DAY (aUEC)</div>${shop(ship.rent)}</div>` : ""}</div></details>` : ""}
  </div>`;

  const bar = `<div class="sy-bar">
    <div class="sy-bar-g">${stat(n0(t.pilotA), "alpha")}${stat(n0(t.pilot), "pilot DPS", delta(t.pilot, s0.pilot), "hi")}
      ${hasTurrets ? stat(n0(t.turret), "turret DPS", delta(t.turret, s0.turret)) : ""}</div>
    ${t.mcount ? `<div class="sy-bar-g">${stat(`${t.mcount}×`, "missiles")}${stat(n0(t.missiles), "missile damage", delta(t.missiles, s0.missiles))}</div>` : ""}
    <div class="sy-bar-g">${stat(n0(t.shield || ship.shp), "shield HP", delta(t.shield, s0.shield), "hi")}${stat(n0(t.regen), "regen /s", delta(t.regen, s0.regen))}</div>
    <div class="sy-bar-g">${stat(`${n0(t.gen)}<span class="muted"> / ${n0(t.draw)}</span>`, "power made / wanted by all", delta(t.gen, s0.gen))}
      ${t.qspd ? stat(n1(t.qspd), "Mm/s quantum", delta(t.qspd, s0.qspd, 1)) : ""}</div>
    ${split ? `<div class="sy-split" title="Pilot damage by type">${split}</div>` : ""}
  </div>`;

  const actions = `<div class="sy-actions">
    <input id="sy-name" type="text" maxlength="60" placeholder="Name this build" value="${esc(buildName)}">
    <button class="small-btn primary" data-sy="save">${buildId ? "Save changes" : "Save build"}</button>
    ${buildId ? `<button class="small-btn" data-sy="saveas">Save as new</button><button class="small-btn ghost" data-sy="delete">Delete</button>` : ""}
    <span class="sy-actions-r">
      <button class="small-btn ghost" data-sy="stock" ${changed ? "" : "disabled"}>Back to stock</button>
      <button class="small-btn ghost" data-sy="copy" title="A short code for this build, to paste in Discord or into another SC DataLink">Copy build code</button>
      <button class="small-btn ghost" data-sy="paste">Paste a code</button></span>
  </div>`;

  // Weapons: pilot guns, then each turret, then missiles. Components by kind on the right.
  const slots = ship.slots || [];
  const groups = {};
  for (const sl of slots) if (sl.k === "gun") (groups[sl.g] ||= []).push(sl);
  const gnames = Object.keys(groups).sort((a, b) => (a === "Pilot" ? -1 : b === "Pilot" ? 1 : a.localeCompare(b, undefined, { numeric: true })));
  const left = gnames.map((g) => {
    const dps = groups[g].reduce((a, sl) => a + ((D.items[fit[sl.id]] || {}).dps || 0), 0);
    return section(g === "Pilot" ? "Pilot guns" : g, `${n0(dps)} DPS`, groups[g].map((sl) => card(sl, null)).join(""));
  });
  const racks = slots.filter((sl) => sl.k === "rack");
  if (racks.length) {
    const dmg = racks.reduce((a, sl) => a + ((D.items[fit[sl.id + MISSILE]] || {}).dmg || 0) * ((D.items[fit[sl.id]] || {}).mc || sl.mc || 0), 0);
    left.push(section("Missiles", `${n0(dmg)} damage`, racks.map((sl) => card(sl, null)).join(""), "sy-racks"));
  }
  const right = COMP_ORDER.filter((k) => slots.some((sl) => sl.k === k)).map((k) => {
    const list = slots.filter((sl) => sl.k === k);
    const sum = { shield: t.shield, power: t.gen, cooler: t.cool }[k];
    const unit = { shield: "HP", power: "power", cooler: "cooling" }[k];
    return section(COMP_TITLE[k], sum ? `${n0(sum)} ${unit}` : "", list.map((sl) => card(sl, null)).join(""), "sy-one");
  });
  const body = slots.length ? `<div class="sy-cols"><div>${left.join("") || ""}</div><div>${right.join("")}</div></div>`
    : `<div class="card muted">This vehicle has no parts you can change in the data.</div>`;
  const wasOpen = [...U.$("#sy-main").querySelectorAll("details.sy-more")].map((d) => d.open);
  U.html("#sy-main", header + bar + actions + powerCard(t.m) + `<div class="sy-mores">${patchChange()}${killTime(t)}</div>` + body);
  U.$("#sy-main").querySelectorAll("details.sy-more").forEach((d, i) => { if (wasOpen[i]) d.open = true; });
  if (openKey) {
    drawPickRows();
    const q = U.$("#sy-pick-q");
    if (q) { q.value = pickFilter; q.focus(); }
  }
}

function section(title, sub, inner, cls = "") {
  return `<div class="card sy-sec"><div class="sy-sec-h"><h3>${esc(title)}</h3><span class="muted small">${sub}</span></div>
    <div class="sy-grid ${cls}">${inner}</div></div>`;
}

function card(sl, missileOf) {
  const key = missileOf ? sl.id + MISSILE : sl.id;
  const cur = fit[key], it = D.items[cur];
  const stock = missileOf ? sl.mi : sl.i;
  const rack = D.items[fit[sl.id]] || {};
  const size = missileOf ? (rack.ms || sl.ms) : (sl.s[0] === sl.s[1] ? sl.s[0] : `${sl.s[0]}-${sl.s[1]}`);
  const locked = sl.lock && !missileOf;
  if (missileOf && !rack.k && !cur) return "";
  const [hv, hl] = head(it);
  const where = esc(sl.l);
  const name = it ? esc(it.n) : cur ? `${esc(cur)} <span class="muted small">(no numbers in the data)</span>` : `<span class="muted">Empty</span>`;
  const meta = it ? [it.m, it.wt || it.c].filter(Boolean).map(esc).join(" · ") : "";
  const cheapest = it && it.buy && it.buy[0] ? `<span title="Cheapest shop (UEX Corp prices)">${esc(it.buy[0][0])} · ${n0(it.buy[0][2])} aUEC</span>` : "";
  const open = openKey === key || (!missileOf && sl.k === "rack" && openKey === key + MISSILE);
  const sub = !missileOf && sl.k === "rack" ? missileRow(sl) : "";
  return `<div class="sy-card ${cur !== stock ? "changed" : ""} ${locked ? "locked" : ""} ${open ? "open" : ""} ${missileOf ? "missile" : ""}"
      ${locked ? "" : `data-open="${esc(key)}" title="Click to change"`}>
    <div class="sy-card-top">
      <span class="sy-size">S${esc(size)}</span>${it && it.g ? `<span class="sy-grade">${esc(it.g)}</span>` : ""}
      <div class="sy-card-name"><div>${name}${dmgTags(it || {})}</div><small class="muted">${meta}</small></div>
      <div class="sy-card-head"><b>${hv}</b><small>${esc(hl)}</small></div>
    </div>
    ${it && statLine(it) ? `<div class="sy-card-stats">${statLine(it)}</div>` : ""}
    ${sub}
    <div class="sy-card-foot"><span class="sy-where">${where}${cur !== stock ? ` <span class="sy-mod">changed</span>` : ""}${locked ? ` <span class="muted">· fixed on this ship</span>` : ""}</span>${cheapest}</div>
  </div>${open ? picker(sl, missileOf) : ""}`;
}

// The missiles inside a rack card: their own click target, so the rack and its missiles change separately.
function missileRow(sl) {
  const key = sl.id + MISSILE, cur = fit[key], it = D.items[cur], rack = D.items[fit[sl.id]] || {};
  if (!rack.k && !cur) return "";
  const n = rack.mc || sl.mc || 0;
  return `<div class="sy-sub ${cur !== sl.mi ? "changed" : ""} ${openKey === key ? "open" : ""}" data-open="${esc(key)}" title="Click to change the missiles">
    <span class="sy-count">${n}×</span><span class="sy-size">S${esc(rack.ms || sl.ms)}</span>
    <div class="sy-card-name"><div>${it ? esc(it.n) : `<span class="muted">No missiles</span>`}</div>
      <small class="muted">${it ? esc([it.m, it.sig].filter(Boolean).join(" · ")) : ""}</small></div>
    <div class="sy-card-head"><b>${it ? n0((it.dmg || 0) * n) : "-"}</b><small>${it ? `damage · ${n0(it.dmg)} each` : ""}</small></div>
  </div>`;
}

function picker(sl, missileOf) {
  return `<div class="sy-pick" id="sy-pick">
    <div class="sy-pick-h"><input id="sy-pick-q" type="search" autocomplete="off" placeholder="Filter by name, maker or type...">
      <button class="small-btn ghost" data-sy="close">Close</button></div>
    <div id="sy-pick-rows"></div></div>`;
}

function drawPickRows() {
  const el = U.$("#sy-pick-rows");
  if (!el || !openKey) return;
  const isM = openKey.endsWith(MISSILE);
  const sl = (ship.slots || []).find((x) => x.id === (isM ? openKey.slice(0, -MISSILE.length) : openKey));
  if (!sl) return;
  const cur = D.items[fit[openKey]], stock = isM ? sl.mi : sl.i;
  const curN = headNum(cur);
  const opts = options(sl, isM ? sl : null).filter((c) => {
    if (!pickFilter) return true;
    const o = D.items[c];
    return `${o.n} ${o.m} ${o.wt || ""} ${o.c || ""}`.toLowerCase().includes(pickFilter);
  });
  const rows = opts.map((c) => {
    const o = D.items[c], [hv, hl] = head(o);
    const d = o.k === "rack" ? "" : delta(headNum(o), curN, o.k === "qd" || o.k === "power" || o.k === "cooler" ? 1 : 0);
    return `<tr data-pick="${esc(c)}" class="${c === fit[openKey] ? "cur" : ""}">
      <td><b>${esc(o.n)}</b>${dmgTags(o)}${c === stock ? ` <span class="sy-chip">stock</span>` : ""}<div class="muted small">${esc([o.m, o.wt || o.c].filter(Boolean).join(" · "))}</div></td>
      <td class="num">S${o.s}</td><td class="num">${esc(o.g || "")}</td>
      <td class="num"><b>${hv}</b> <span class="muted small">${esc(hl)}</span></td><td class="num">${d}</td>
      <td class="small">${o.buy && o.buy[0] ? `${esc(o.buy[0][0])}<div class="muted">${n0(o.buy[0][2])} aUEC</div>` : `<span class="muted">not sold</span>`}</td></tr>`;
  }).join("");
  U.html(el, `<table class="tbl sy-pick-t"><thead><tr><th>Part</th><th class="num">Size</th><th class="num">Grade</th>
    <th class="num">${esc(head(cur || D.items[opts[0]])[1] || "")}</th><th class="num">vs fitted</th><th>Cheapest shop</th></tr></thead><tbody>
    <tr data-pick="" class="${!fit[openKey] ? "cur" : ""}"><td class="muted" colspan="6">Leave it empty</td></tr>${rows}</tbody></table>`);
}

// ------------------------------------------------------------ clicks
function setPart(key, cls) {
  fit[key] = cls;
  if (!key.endsWith(MISSILE)) {                       // a new rack: keep the missiles only if they still fit
    const sl = (ship.slots || []).find((x) => x.id === key);
    if (sl && sl.k === "rack") {
      const rack = D.items[fit[key]], m = D.items[fit[key + MISSILE]];
      if (!rack) fit[key + MISSILE] = "";
      else if (!m || m.s !== rack.ms) fit[key + MISSILE] = options(sl, sl)[0] || "";
    }
  }
}

async function onClick(e) {
  const pip = e.target.closest("[data-pip]"), pre = e.target.closest("[data-pre]");
  if (pip) {
    const [k, n] = pip.dataset.pip.split(":"), m = modelOf(fit), before = pips[k] || 0;
    pips = give(m, pips, k, +n);
    if ((pips[k] || 0) === before && +n > before) U.toast("No free segments: take some from another system first", "warn");
    pipMode = "own"; draw(); return;
  }
  if (pre) { pipMode = pre.dataset.pre; draw(); return; }
  const pick = e.target.closest("tr[data-pick]");
  if (pick && openKey) { setPart(openKey, pick.dataset.pick); openKey = null; draw(); return; }
  const b = e.target.closest("button[data-sy]");
  if (!b) {
    const c = e.target.closest("[data-open]");
    if (c && !e.target.closest(".sy-pick")) {
      openKey = openKey === c.dataset.open ? null : c.dataset.open;
      pickFilter = "";
      draw();
      if (openKey) U.$("#sy-pick")?.scrollIntoView({ block: "nearest", behavior: "smooth" });
    }
    return;
  }
  const a = b.dataset.sy;
  if (a === "close") { openKey = null; draw(); return; }
  if (a === "stock") { fit = stockFit(ship); openKey = null; draw(); return; }
  if (a === "save" || a === "saveas") {
    const name = (U.$("#sy-name").value || "").trim() || `${ship.n} build`;
    const r = await U.post("/api/ship_builds", { action: "save", build: { id: a === "save" ? buildId : null, name, ship: shipCls, slots: diffFromStock(), power: pipMode === "own" ? pips : pipMode } });
    if (!r || !r.ok) { U.toast((r && r.error) || "Couldn't save the build", "bad"); return; }
    buildId = r.build.id; buildName = r.build.name;
    U.toast(`Saved "${buildName}"`);
    await reloadBuilds();
    draw();
    return;
  }
  if (a === "delete") {
    if (!buildId || !confirm(`Delete the build "${buildName}"? The ship keeps these parts until you change them.`)) return;
    await U.post("/api/ship_builds", { action: "delete", id: buildId });
    buildId = null; buildName = "";
    await reloadBuilds();
    draw();
    return;
  }
  if (a === "copy") {
    const code = "SCDL1:" + btoa(unescape(encodeURIComponent(JSON.stringify({ s: shipCls, n: U.$("#sy-name").value || "", f: diffFromStock(), p: pipMode === "own" ? pips : pipMode }))));
    try { await navigator.clipboard.writeText(code); U.toast("Build code copied"); }
    catch (_) { prompt("Copy this build code:", code); }
    return;
  }
  if (a === "paste") {
    const code = prompt("Paste a build code (it starts with SCDL1:)");
    if (code) loadCode(code.trim());
  }
}

function diffFromStock() {
  const st = stockFit(ship), out = {};
  for (const [k, v] of Object.entries(fit)) if (st[k] !== v) out[k] = v;
  return out;
}

function loadCode(code) {
  try {
    if (!code.startsWith("SCDL1:")) throw new Error("not a build code");
    const j = JSON.parse(decodeURIComponent(escape(atob(code.slice(6)))));
    if (!j || !D.ships[j.s]) throw new Error("that ship isn't in the data");
    const slots = {};
    for (const [k, v] of Object.entries(j.f || {})) {          // only real slots, only parts that exist
      if (typeof k === "string" && typeof v === "string" && (v === "" || D.items[v])) slots[k] = v;
    }
    const power = typeof j.p === "string" ? j.p : j.p && typeof j.p === "object" ? Object.fromEntries(Object.entries(j.p).filter(([, v]) => Number.isInteger(v) && v >= 0 && v < 200)) : undefined;
    pickShip(j.s, { slots, power, name: String(j.n || "").slice(0, 60) });
    buildId = null;
    draw();
    U.toast("Build loaded: save it to keep it");
  } catch (e) { U.toast(`That code didn't work: ${e.message}`, "bad"); }
}

// ------------------------------------------------------------ saved builds
async function reloadBuilds() {
  const r = await U.post("/api/ship_builds", { action: "list" });
  if (r && r.builds) info.builds = r.builds;
  drawBuilds();
}

function drawBuilds() {
  const list = (info.builds || []).filter((b) => D.ships[b.ship]);
  const opts = list.map((b) => `<option value="${esc(b.id)}" ${b.id === buildId ? "selected" : ""}>${esc(b.name)} · ${esc(D.ships[b.ship].n)}</option>`).join("");
  U.html("#sy-builds", `<option value="" ${buildId ? "" : "selected"}>${list.length ? `Your builds (${list.length})` : "No saved builds yet"}</option>${opts}`);
  U.$("#sy-builds").disabled = !list.length;
}

function onBuildPick(e) {
  const b = (info.builds || []).find((x) => x.id === e.target.value);
  if (b) pickShip(b.ship, b);
}
