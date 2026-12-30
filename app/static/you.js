// The You tab (docs/you.md): your own HUD readings, what you wear, and what's stored where. A plain script after standing.js.
// Readings come from the game's telemetry, gear and storage from your log (/api/you). It only shows things.
"use strict";
let youD = null, youAt = 0, youBusy = false;
async function renderYou() {
  drawYouHud();
  if (youBusy || Date.now() - youAt < 15000) return;
  youBusy = true; youAt = Date.now();
  youD = (await getJson("/api/you")) || youD; youBusy = false;
  if (youD) { drawWorn(); drawStore(); } else html("#you-worn", `<div class="empty">Couldn't read your gear. Trying again in a moment.</div>`);
}
function drawYouHud() {
  const T = S.telemetry, v = T && T.live && T.view, me = v && v.me;
  if (!me) {
    html("#you-hud", `<div class="card empty">${v ? "You're not in the game world yet. Your health and the rest show up once you've spawned." : "No live readings. Start the game, and turn telemetry on under Settings, General, to see your health, food, place and more here."}</div>`);
    return;
  }
  const sh = v.ship, c = v.contract, q = sh && sh.qt, W = Object.keys((sh && sh.warn) || {}).filter((k) => WARN_NAME[k]);
  const doing = sh ? `In your ${sh.name || "ship"}` : me.on === "eva" ? "EVA" : me.on === "seated" ? "Seated" : "On foot";
  const where = [...new Set([...(me.where || [])].reverse())].slice(0, 3).join(", ");
  const t = [];
  if (me.balance != null) t.push(tileHtml("Balance", `<span class="priv">${fmtN(me.balance)}</span>`, "aUEC"));
  if (c) t.push(tileHtml("Contract", esc(c.total ? `${c.done}/${c.total}` : "tracked"), [esc(c.title), esc(c.objective), c.ends ? `ends in ${cdSpan(c.ends)}` : ""].filter(Boolean).join(" · ")));
  if (sh) {
    if (sh.health != null) t.push(tile("Hull", `<span class="${lv(sh.health)}">${pct(sh.health)}</span>`, sh.shields_nav ? "shields off in NAV" : sh.shields != null ? `shields ${pct(sh.shields)}` : ""));
    if (sh.speed != null) t.push(tile("Speed", `${fmtN(sh.speed)} m/s`, sh.ralt != null ? `${fmtN(sh.ralt)} m above ground` : ""));
    if (sh.fuel_h != null) t.push(tile("Fuel", `<span class="${lv(sh.fuel_h)}">${pct(sh.fuel_h)}</span>`, sh.fuel_q != null ? `quantum ${pct(sh.fuel_q)}` : ""));
    if (q && q.state && q.state !== "idle") t.push(tile("Quantum", q.eta != null ? fmtEta(q.eta) : esc(tmWord(q.state)), qtDest(q)));
  }
  html("#you-hud", `<div class="you-head"><h2>${esc(doing)}</h2><span class="muted">${esc([where, me.law, me.armistice ? "armistice" : ""].filter(Boolean).join(" · "))}</span></div>
    <div class="ship-alerts">${meAlerts(me)}${W.map((k) => `<div class="ship-alert bad">${WARN_NAME[k]}</div>`).join("")}</div>
    <div class="ship-main me-main">${meGauge("HEALTH", me.health, capTxt(me))}${meGauge("BLOOD OXYGEN", me.oxygen, me.breathable === false ? "the air here isn't breathable" : "", "oxygen")}</div>
    <div class="tiles">${meTiles(me)}${t.join("")}</div>`);
}
function drawWorn() {
  const w = youD.worn, L = (i) => `<span title="${esc(i.item)}">${i.count > 1 ? `<b>${i.count}×</b> ` : ""}${esc(i.name)}</span>`;
  $("#you-since").textContent = w.since ? `Follows what you put on and put away since you spawned at ${tLocal(w.since)}. The game doesn't log what you drop, and never lists your pockets or backpack.` : "";
  html("#you-worth", w.priced ? `about <b class="priv">${fmtN(w.value)}</b> aUEC, ${w.priced} of ${w.count} priced from what you paid` : "");
  html("#you-worn", w.groups.length ? w.groups.map((g) => `<div class="you-g"><h3 class="muted small">${esc(g.group.toUpperCase())}</h3>${g.items.map(L).join("")}</div>`).join("") : `<div class="empty">${w.since ? "Nothing on you: it's all in storage." : "Your gear shows up here once you spawn."}</div>`);
  html("#you-moves", youD.moves.length ? `<h3 class="muted small">IN AND OUT OF STORAGE</h3>${youD.moves.map((m) => `<div class="small"><span class="muted">${tLocal(m.ts)}</span> ${m.put ? "Put away" : "Took"} ${m.n > 1 ? `${fmtN(m.n)}× ` : ""}<b>${esc(m.name)}</b>${m.place ? ` ${m.put ? "at" : "from"} ${esc(m.place)}` : ""}</div>`).join("")}` : "");
}
function drawStore() {
  const q = $("#you-q").value.trim().toLowerCase(), here = youD.here;
  const P = youD.places.map((p) => ({ ...p, items: p.items.filter((i) => !q || `${i.name} ${p.name}`.toLowerCase().includes(q)) })).filter((p) => p.items.length)
    .sort((a, b) => (b.id === here) - (a.id === here));
  $("#you-note").textContent = youD.places.length ? `${youD.patch ? `Only what you moved in patch ${youD.patch}` : "Only what you moved"}, since ${dLocal(youD.first)}. A new patch puts everything in one place, usually your home, so what you haven't touched since isn't listed. Things sold at a kiosk still are.` : "";
  html("#you-store", P.length ? P.map((p) => `<details class="item-place" ${q || p.id === here || P.length < 4 ? "open" : ""}><summary><b>${esc(p.name)}</b>${p.id === here ? ` <span class="tag good">you're here</span>` : ""} <span class="muted small">${p.items.length} kind${p.items.length === 1 ? "" : "s"}, last moved ${dLocal(p.last)}</span></summary>
      <div class="item-grid">${p.items.map((i) => `<span>${i.n > 1 ? `<b>${fmtN(i.n)}×</b> ` : ""}${esc(i.name)}</span>`).join("")}</div></details>`).join("") : `<div class="empty">${q ? "Nothing found." : "Nothing yet: put something into a storage in the game and it shows up here."}</div>`);
}
if (!PHONE) $("#you-q").addEventListener("input", () => { if (youD) drawStore(); });
