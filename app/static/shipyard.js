// The Shipyard tab: pick a ship, swap its guns, missiles and components, and see the DPS and the rest add up.
// - The numbers are the Star Citizen Wiki's community data (/api/ships_data, app/shipyard.py), not read from the game.
// - Builds are saved on this PC (/api/ship_builds). A build leaves the PC only if the player copies its code.
// - Loaded only when the tab is opened; everything here is display: nothing is sent to the game.

let U = null;                 // the dashboard's helpers: { $, html, esc, post, toast }
let D = null;                 // { ships: {class: ship}, items: {class: item}, game_version, built, ... }
let info = null;              // /api/ships_info: current ship, builds
let ship = null, shipCls = null, fit = {}, buildId = null, buildName = "";
let filter = "", openSlot = null;

const KIND = { gun: "Gun", rack: "Missile rack", missile: "Missile", shield: "Shield", power: "Power plant",
               cooler: "Cooler", qd: "Quantum drive", radar: "Radar" };
const n0 = (v) => (v == null || isNaN(v) ? "-" : Math.round(v).toLocaleString());
const n1 = (v) => (v == null || isNaN(v) ? "-" : (Math.round(v * 10) / 10).toLocaleString());
const MISSILE = ".missile";   // a rack's missiles are kept as "<rack slot id>.missile"

export async function init(helpers) {
  U = helpers;
  U.html("#sy-main", `<p class="muted">Loading the ship data...</p>`);
  try {
    const [d, i] = await Promise.all([fetch("/api/ships_data").then((r) => r.json()), fetch("/api/ships_info").then((r) => r.json())]);
    D = d; info = i;
  } catch (e) {
    U.html("#sy-main", `<p class="bad-text">The ship data couldn't load: ${U.esc(e.message)}</p>`);
    return;
  }
  U.$("#sy-search").addEventListener("input", (e) => { filter = e.target.value.toLowerCase(); drawPicker(); });
  U.$("#sy-picker").addEventListener("change", (e) => pickShip(e.target.value));
  U.$("#sy-main").addEventListener("click", onClick);
  U.$("#sy-main").addEventListener("change", onChange);
  U.$("#sy-builds").addEventListener("click", onBuildsClick);
  const last = localStorage.getItem("scdl-sy-ship");
  drawPicker();
  drawBuilds();
  pickShip((info.current && D.ships[info.current] && info.current) || (D.ships[last] && last) || firstShip());
}

export function show() { /* nothing live: the tab redraws on the player's clicks */ }

function firstShip() {
  return Object.keys(D.ships).sort((a, b) => D.ships[a].n.localeCompare(D.ships[b].n))[0] || null;
}

function drawPicker() {
  const { esc } = U;
  const byMaker = {};
  for (const [cls, s] of Object.entries(D.ships)) {
    if (filter && !`${s.n} ${s.m} ${s.role} ${s.career}`.toLowerCase().includes(filter)) continue;
    (byMaker[s.m || "Other"] ||= []).push([cls, s]);
  }
  const groups = Object.keys(byMaker).sort().map((m) => `<optgroup label="${esc(m)}">` +
    byMaker[m].sort((a, b) => a[1].n.localeCompare(b[1].n)).map(([cls, s]) =>
      `<option value="${esc(cls)}" ${cls === shipCls ? "selected" : ""}>${esc(s.n)}${cls === info.current ? " (flying now)" : ""}</option>`).join("") +
    `</optgroup>`).join("");
  U.html("#sy-picker", groups || `<option value="">No ship matches</option>`);
  const cnt = Object.values(byMaker).reduce((a, b) => a + b.length, 0);
  U.html("#sy-count", `${cnt} of ${Object.keys(D.ships).length}`);
  U.$("#sy-src").textContent = `Data: Star Citizen Wiki (api.star-citizen.wiki), game ${D.game_version || "?"}, built ${D.built || "?"}. ` +
    `Shop prices: UEX Corp (uexcorp.space). Community data, so it can be off after a patch.`;
}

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
  buildId = null; buildName = "";
  if (build) {
    for (const [k, v] of Object.entries(build.slots || {})) if (k in fit) fit[k] = v;
    buildId = build.id || null; buildName = build.name || "";
  }
  openSlot = null;
  U.$("#sy-picker").value = cls;
  draw();
}

// ------------------------------------------------------------ what fits where
function shipTags() { return new Set(ship.pt || []); }
function tagsOk(it, sl) {
  if (!it.tags) return true;
  const have = shipTags();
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
  const score = (c) => { const it = D.items[c]; return it.dps || it.dmg || it.hp || it.gen || it.cool || it.qspd || it.mc || 0; };
  return out.sort((a, b) => (typeof score(b) === "number" ? score(b) : 0) - (typeof score(a) === "number" ? score(a) : 0));
}

// ------------------------------------------------------------ totals
function totals(f) {
  const t = { pilot: 0, pilotA: 0, turret: 0, turretA: 0, dmg: {}, missiles: 0, mcount: 0, shield: 0, regen: 0,
              gen: 0, cool: 0, draw: 0, qspd: null, guns: 0 };
  for (const sl of ship.slots || []) {
    const it = D.items[f[sl.id]];
    if (!it) continue;
    t.draw += it.pw || 0;
    if (sl.k === "gun") {
      t.guns++;
      const pilot = sl.g === "Pilot" || sl.pf;   // a turret the pilot can slave counts as the pilot's, as on the wiki
      t[pilot ? "pilot" : "turret"] += it.dps || 0;
      t[pilot ? "pilotA" : "turretA"] += it.alpha || 0;
      if (pilot) for (const [k, v] of Object.entries(it.dmg || {})) {
        const share = it.alpha ? (v / (Object.values(it.dmg).reduce((a, b) => a + b, 0) || 1)) * (it.dps || 0) : 0;
        t.dmg[k] = (t.dmg[k] || 0) + share;
      }
    } else if (sl.k === "rack") {
      const m = D.items[f[sl.id + MISSILE]];
      if (m) { t.missiles += (m.dmg || 0) * (it.mc || sl.mc || 0); t.mcount += it.mc || sl.mc || 0; }
    } else if (sl.k === "shield") { t.shield += it.hp || 0; t.regen += it.regen || 0; }
    else if (sl.k === "power") t.gen += it.gen || 0;
    else if (sl.k === "cooler") t.cool += it.cool || 0;
    else if (sl.k === "qd") t.qspd = it.qspd;
  }
  return t;
}

function delta(now, was, digits = 0) {
  const d = now - was;
  if (!was && !now) return "";
  if (Math.abs(d) < (digits ? 0.05 : 0.5)) return "";
  const pct = was ? ` (${d > 0 ? "+" : ""}${Math.round((100 * d) / was)}%)` : "";
  return `<span class="${d > 0 ? "good-text" : "bad-text"}">${d > 0 ? "+" : ""}${digits ? n1(d) : n0(d)}${pct}</span>`;
}

// ------------------------------------------------------------ drawing
function tile(label, value, sub) {
  return `<div class="tile"><div class="label">${U.esc(label)}</div><div class="value">${value}</div><div class="sub">${sub || ""}</div></div>`;
}

function draw() {
  const { esc } = U;
  const t = totals(fit), s0 = totals(stockFit(ship));
  const changed = Object.entries(stockFit(ship)).some(([k, v]) => fit[k] !== v);
  const dmgSum = Object.values(t.dmg).reduce((a, b) => a + b, 0) || 1;
  const split = Object.entries(t.dmg).filter(([, v]) => v > 0).sort((a, b) => b[1] - a[1])
    .map(([k, v]) => `<span class="sy-dmg sy-${esc(k)}" style="flex:${v}">${esc(k)} ${Math.round((100 * v) / dmgSum)}%</span>`).join("");
  const buy = (rows) => (rows || []).slice(0, 4).map((r) => `${esc(r[0])}${r[1] ? ` (${esc(r[1])})` : ""}: ${n0(r[2])} aUEC`).join("<br>");
  const head = `<div class="card">
    <div class="card-head"><h2>${esc(ship.n)} <span class="count">${esc(ship.m)}</span></h2>
      <span class="row">${changed ? `<span class="pill warn">changed from stock</span>` : `<span class="pill">stock loadout</span>`}
      ${buildName ? `<span class="pill good">${esc(buildName)}</span>` : ""}</span></div>
    <p class="muted small">${esc([ship.career, ship.role].filter(Boolean).join(" · "))}${ship.size ? ` · size ${ship.size}` : ""}${ship.crew ? ` · crew ${ship.crew}` : ""}${ship.ground ? " · ground vehicle" : ""}</p>
    <div class="tiles">
      ${tile("Pilot DPS", n0(t.pilot), `${delta(t.pilot, s0.pilot)} alpha ${n0(t.pilotA)}`)}
      ${(ship.slots || []).some((x) => x.k === "gun" && x.g !== "Pilot" && !x.pf) ? tile("Turret DPS", n0(t.turret), `${delta(t.turret, s0.turret)} alpha ${n0(t.turretA)}`) : ""}
      ${t.mcount ? tile("Missiles", `${t.mcount}`, `${n0(t.missiles)} damage in all ${delta(t.missiles, s0.missiles)}`) : ""}
      ${tile("Shields", n0(t.shield || ship.shp), `${delta(t.shield, s0.shield)} regen ${n0(t.regen)}/s`)}
      ${tile("Hull", n0(ship.hp), "")}
      ${tile("Speed", `${n0(ship.scm)} / ${n0(ship.max)}`, "m/s SCM / max")}
      ${t.qspd ? tile("Quantum", `${n1(t.qspd)} Mm/s`, delta(t.qspd, s0.qspd || 0, 1)) : ""}
      ${tile("Power", `${n1(t.draw)} / ${n1(t.gen)}`, `the parts below draw / power plants make ${t.draw > t.gen ? `<span class="bad-text">over</span>` : ""}`)}
      ${ship.cargo ? tile("Cargo", `${n0(ship.cargo)} SCU`, "") : ""}
    </div>
    ${split ? `<div class="sy-split" title="Pilot damage by type">${split}</div>` : ""}
    <div class="row sy-actions">
      <input id="sy-name" type="text" maxlength="60" placeholder="Build name" value="${esc(buildName)}">
      <button class="small-btn primary" data-sy="save">${buildId ? "Save changes" : "Save build"}</button>
      ${buildId ? `<button class="small-btn" data-sy="saveas">Save as new</button>` : ""}
      <button class="small-btn ghost" data-sy="stock" ${changed ? "" : "disabled"}>Back to stock</button>
      <button class="small-btn ghost" data-sy="copy" title="A short code for this build, to paste in Discord or into another SC DataLink">Copy build code</button>
      <button class="small-btn ghost" data-sy="paste">Paste a build code</button>
    </div>
    ${ship.buy || ship.rent ? `<details class="muted small"><summary>Where to buy or rent this ship</summary>
      <div class="sy-shops">${ship.buy ? `<div><b>Buy</b><br>${buy(ship.buy)}</div>` : ""}${ship.rent ? `<div><b>Rent (per day)</b><br>${buy(ship.rent)}</div>` : ""}</div></details>` : ""}
  </div>`;
  const groups = {};
  for (const sl of ship.slots || []) (groups[sl.g] ||= []).push(sl);
  const order = Object.keys(groups).sort((a, b) => rank(a) - rank(b) || a.localeCompare(b));
  const body = order.map((g) => `<div class="card"><div class="card-head"><h2>${esc(g)}</h2></div>
    <table class="tbl sy-slots"><thead><tr><th>Slot</th><th class="num">Size</th><th>Fitted</th><th>Numbers</th><th>Cheapest shop</th></tr></thead><tbody>
    ${groups[g].map((sl) => slotRows(sl)).join("")}</tbody></table></div>`).join("");
  U.html("#sy-main", head + (body || `<div class="card muted">This vehicle has no parts you can change in the data.</div>`));
}

function rank(g) { return g === "Pilot" ? 0 : g === "Missiles" ? 2 : g === "Components" ? 3 : 1; }

function slotRows(sl) {
  const row = slotRow(sl, null);
  return sl.k === "rack" ? row + slotRow(sl, sl) : row;
}

function slotRow(sl, missileOf) {
  const { esc } = U;
  const key = missileOf ? sl.id + MISSILE : sl.id;
  const cur = fit[key], it = D.items[cur];
  const stock = missileOf ? sl.mi : sl.i;
  const size = missileOf ? `S${(D.items[fit[sl.id]] || {}).ms || sl.ms}` : (sl.s[0] === sl.s[1] ? `S${sl.s[0]}` : `S${sl.s[0]}-${sl.s[1]}`);
  const label = missileOf ? `<span class="muted">&nbsp;&nbsp;missiles ×${(D.items[fit[sl.id]] || {}).mc || sl.mc}</span>` : esc(sl.l);
  let pick;
  if (sl.lock && !missileOf) pick = `${esc(it ? it.n : cur || "empty")} <span class="muted small">(can't be changed)</span>`;
  else {
    const opts = options(sl, missileOf);
    const nodata = cur && !it ? `<option value="${esc(cur)}" selected>${esc(cur)} (no numbers in the data)</option>` : "";
    pick = `<select data-slot="${esc(key)}"><option value="">(empty)</option>${nodata}${opts.map((c) => {
      const o = D.items[c];
      return `<option value="${esc(c)}" ${c === cur ? "selected" : ""}>${esc(o.n)} · S${o.s}${o.g ? ` ${esc(String(o.g))}` : ""}${optHint(o)}${c === stock ? " (stock)" : ""}</option>`;
    }).join("")}</select>`;
  }
  const shop = it && it.buy && it.buy[0] ? `${esc(it.buy[0][0])}: ${n0(it.buy[0][2])}` : `<span class="muted">-</span>`;
  return `<tr class="${cur !== stock ? "sy-changed" : ""}"><td>${label}</td><td class="num">${size}</td><td>${pick}</td>
    <td class="small">${it ? numbers(it) : ""}</td><td class="small">${shop}</td></tr>`;
}

function optHint(o) {
  if (o.k === "gun") return ` · ${n0(o.dps)} DPS`;
  if (o.k === "missile") return ` · ${n0(o.dmg)} dmg`;
  if (o.k === "shield") return ` · ${n0(o.hp)} HP`;
  if (o.k === "rack") return ` · ${o.mc}× S${o.ms}`;
  return "";
}

function numbers(it) {
  const { esc } = U;
  const bits = [];
  if (it.k === "gun") {
    bits.push(`${esc(it.wt || "")}`, `${n0(it.dps)} DPS`, `alpha ${n1(it.alpha)}`, `${n0(it.rpm)} rpm`,
              `range ${n0(it.rng)} m`, it.spd ? `${n0(it.spd)} m/s` : "", it.ammo ? `ammo ${n0(it.ammo)}` : "",
              Object.keys(it.dmg || {}).join("+"));
  } else if (it.k === "missile") bits.push(`${n0(it.dmg)} damage`, esc(it.sig || ""), it.lock ? `lock ${n1(it.lock)} s` : "", `range ${n0(it.rng)} m`);
  else if (it.k === "rack") bits.push(`${it.mc}× S${it.ms} missiles`);
  else if (it.k === "shield") bits.push(`${n0(it.hp)} HP`, `regen ${n0(it.regen)}/s`, it.delay ? `delay ${n1(it.delay)} s` : "");
  else if (it.k === "power") bits.push(`makes ${n1(it.gen)} power`);
  else if (it.k === "cooler") bits.push(`${n1(it.cool)} cooling`);
  else if (it.k === "qd") bits.push(`${n1(it.qspd)} Mm/s`, it.spool ? `spool ${n1(it.spool)} s` : "", it.cd ? `cooldown ${n1(it.cd)} s` : "");
  if (it.pw) bits.push(`draws ${n1(it.pw)}`);
  const meta = [it.m, it.c, it.g ? `grade ${it.g}` : ""].filter(Boolean).map(esc).join(" · ");
  return bits.filter(Boolean).join(" · ") + (meta ? `<br><span class="muted">${meta}</span>` : "");
}

// ------------------------------------------------------------ clicks
function onChange(e) {
  const sel = e.target.closest("select[data-slot]");
  if (!sel) return;
  const key = sel.dataset.slot;
  fit[key] = sel.value;
  if (!key.endsWith(MISSILE)) {                       // a new rack: keep the missiles only if they still fit
    const sl = (ship.slots || []).find((x) => x.id === key);
    if (sl && sl.k === "rack") {
      const rack = D.items[fit[key]], m = D.items[fit[key + MISSILE]];
      if (!rack) fit[key + MISSILE] = "";
      else if (!m || m.s !== rack.ms) fit[key + MISSILE] = options(sl, sl)[0] || "";
    }
  }
  draw();
}

async function onClick(e) {
  const b = e.target.closest("button[data-sy]");
  if (!b) return;
  const a = b.dataset.sy;
  if (a === "stock") { fit = stockFit(ship); draw(); return; }
  if (a === "save" || a === "saveas") {
    const name = (U.$("#sy-name").value || "").trim() || `${ship.n} build`;
    const r = await U.post("/api/ship_builds", { action: "save", build: { id: a === "save" ? buildId : null, name, ship: shipCls, slots: diffFromStock() } });
    if (!r || !r.ok) { U.toast((r && r.error) || "Couldn't save the build", "bad"); return; }
    buildId = r.build.id; buildName = r.build.name;
    U.toast(`Saved "${buildName}"`);
    await reloadBuilds();
    draw();
    return;
  }
  if (a === "copy") {
    const code = "SCDL1:" + btoa(unescape(encodeURIComponent(JSON.stringify({ s: shipCls, n: U.$("#sy-name").value || "", f: diffFromStock() }))));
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
    for (const [k, v] of Object.entries(j.f || {})) {          // only real slots, only items that exist
      if (typeof k === "string" && typeof v === "string" && (v === "" || D.items[v])) slots[k] = v;
    }
    pickShip(j.s, { slots, name: String(j.n || "").slice(0, 60) });
    buildId = null;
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
  const { esc } = U;
  const list = (info.builds || []).filter((b) => D.ships[b.ship]);
  U.html("#sy-builds", list.length ? `<table class="tbl">${list.map((b) => `<tr><td><a href="#" data-load="${esc(b.id)}">${esc(b.name)}</a>
      <div class="muted small">${esc(D.ships[b.ship].n)} · ${esc(b.saved || "")}</div></td>
      <td class="num"><button class="small-btn ghost" data-del="${esc(b.id)}" title="Delete this build">✕</button></td></tr>`).join("")}</table>`
    : `<p class="muted small">No saved builds yet. Change a part and press <i>Save build</i>.</p>`);
}

async function onBuildsClick(e) {
  const l = e.target.closest("[data-load]"), d = e.target.closest("[data-del]");
  if (l) {
    e.preventDefault();
    const b = (info.builds || []).find((x) => x.id === l.dataset.load);
    if (b) pickShip(b.ship, b);
  } else if (d) {
    const b = (info.builds || []).find((x) => x.id === d.dataset.del);
    if (!b || !confirm(`Delete the build "${b.name}"?`)) return;
    await U.post("/api/ship_builds", { action: "delete", id: b.id });
    if (buildId === b.id) { buildId = null; buildName = ""; draw(); }
    reloadBuilds();
  }
}
