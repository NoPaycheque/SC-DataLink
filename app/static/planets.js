// The Planets tab (docs/planets.md): a map of each planet and moon with where you've been and where you haven't, day and night.
// A plain script after work.js. Everything is worked out by the app (/api/planets, app/planets.py) and stays on this PC.
"use strict";
let pl = null, plAt = 0, plTurn = 0, plSel = null, plSpot = null, plDrag = null, plTool = "move";       // plSel: the place picked, by id. plSpot: [lat, lon] for a note
const plv = { body: localStorage.getItem("scdl-pl-body") || "", box: null, show: localStorage.getItem("scdl-pl-show") || "open", q: "" };
const PL_KIND = { city: "City", outpost: "Outpost", settlement: "Settlement", place: "Place", mining: "Mining site", science: "Science site", security: "Security post", farm: "Farm", logistics: "Depot", construction: "Building site", terraformer: "Terraformer" };
const kmT = (k) => (k == null ? "" : k >= 100 ? `${fmtN(Math.round(k))} km` : `${Math.round(k)} km`);
const COMPASS = ["north", "north-east", "east", "south-east", "south", "south-west", "west", "north-west"];
const dirT = (b) => `${COMPASS[Math.round(b / 45) % 8]} (${String(Math.round(b) % 360).padStart(3, "0")}°)`;
const sunT = (s) => (!s ? "" : s.left == null ? (s.up ? "always light" : "always dark") : `${s.up ? "light" : "dark"} for ${leftTxt(s.left)}`);

async function loadPlanets(body) {
  if (body) plv.body = body;
  const mine = ++plTurn, d = await getJson(`/api/planets?body=${encodeURIComponent(plv.body)}`);
  if (mine !== plTurn) return;              // another one was picked meanwhile
  plAt = Date.now();
  if (!d || !d.bodies) { html("#pl-list", `<p class="bad-text">The planet data couldn't load.</p>`); return; }
  const changed = !pl || !pl.body || !d.body || pl.body.id !== d.body.id;
  pl = d;
  if (changed) { plv.box = null; plSel = plSpot = null; }
  if (d.body) { plv.body = d.body.id; localStorage.setItem("scdl-pl-body", d.body.id); }
  drawPlanets();
}
function renderPlanets() { if (!pl || Date.now() - plAt > (pl.on && pl.live ? 5000 : 60000)) loadPlanets(); }
setInterval(() => { if (!PHONE && S && activeTab === "planets" && visible() && !plDrag) renderPlanets(); }, 5000);

function drawPlanets() {
  if (!pl || !pl.body) return;
  const b = pl.body, B = pl.bodies, row = B.find((x) => x.id === b.id);
  html("#pl-pick", [...new Set(B.map((x) => x.s))].map((s) => `<optgroup label="${esc(s)}">${B.filter((x) => x.s === s).sort((x, y) => (x.p || x.n).localeCompare(y.p || y.n) || (x.p ? 1 : 0) - (y.p ? 1 : 0)).map((x) =>
    `<option value="${x.id}" ${x.id === b.id ? "selected" : ""}>${x.p ? "  " : ""}${esc(x.n)}${x.places ? ` (${x.seen} of ${x.places} places)` : ""}</option>`).join("")}</optgroup>`).join(""));
  $("#pl-track").checked = pl.on;
  const h = b.here;
  html("#pl-now", !pl.on ? `Your places come from your logs. Turn on <b>Fill in while I fly</b> to see the ground you've covered too.`
    : !pl.live ? "Waiting for the game. This needs its telemetry (Settings &gt; General &gt; Game telemetry)."
      : pl.now_on !== b.id ? (pl.now_on ? `You're at ${esc((B.find((x) => x.id === pl.now_on) || {}).n)} now. <button class="small-btn" data-pl="go">Show it</button>` : "You're in space.")
        : h && h.at ? `You're here, give or take ${kmT(h.off)}. ${h.off > 40 ? "Fly over a named place, or paste your location, to set it right." : ""}`
          : `<b>The app doesn't know where on ${esc(b.n)} you are, so nothing is being filled in.</b> The game often names only the planet. Pick the closest place (or any spot, with the <b>Note</b> tool) and press <b>I'm here</b>, or paste your location.${h && h.waiting >= 1 ? ` Your last ${kmT(h.waiting)} of flying will be added.` : ""}`);
  html("#pl-tiles", [tile("Places visited", `${row.seen} of ${row.places}`, b.places.some((p) => p.x) ? "that the starmap shows" : "none yet"),
    b.gas ? tile("Ground seen", "-", "no ground here") : tile("Ground seen", `${row.pct}%`, `${row.hours} h flown low`),
    b.here_sun ? tile("Where you are", b.here_sun.clock, sunT(b.here_sun)) : b.sun ? tile("One day", `${b.rot} h`, "from noon to noon") : tile("Day and night", "?", "nobody has measured this one yet")].join(""));
  html("#pl-gaps", b.gaps.length ? `<ol class="plain">${b.gaps.map((g, i) => `<li class="pl-gap" data-gap="${i}"><b>${g.near ? `${kmT(g.km)} ${dirT(g.brg)} of ${esc(g.near)}` : "Anywhere"}</b><div class="muted small">nothing of yours within ${kmT(g.far)}${g.you_km != null ? `. From you: ${kmT(g.you_km)}, heading ${String(g.you_brg).padStart(3, "0")}°` : ""}</div></li>`).join("")}</ol>`
    : `<div class="empty">${b.gas ? "There's no ground to explore here." : "Go somewhere here first, then the emptiest areas show up."}</div>`);
  html("#pl-ores", b.ores.length ? plOres(b.ores) : `<div class="empty">No mining data for this one.</div>`);
  html("#pl-notes", b.notes.length ? b.notes.map((n, i) => ({ ...n, i })).reverse().slice(0, 40).map((n) => `<div class="pl-note"><span class="grow" data-note="${n.i}">${n.k === "rock" ? "&#9670; " : ""}${esc(n.text)} <span class="muted small">${dLocal(n.t * 1000)}</span></span><button class="small-btn ghost" data-pl="unnote" data-i="${n.i}" aria-label="Remove this note">✕</button></div>`).join("")
    : `<div class="empty">Pick the note tool on the map to leave one. Rocks you scan are added by themselves while the app knows where you are.</div>`);
  $("#pl-src").textContent = `Places and rotation: StarOrg Tools, Citizen Navigator and the Star Citizen Wiki, game ${pl.version}. The game never tells an app where on a planet you are, so your track is worked out from heading and speed between named places. Rovers and walking aren't tracked: the game sends no speed for them.`;
  drawPlList(); drawPlMap(); drawPlGuide();
}
// ------------------------------------------------------------------ take me there
// No app can set a route in the game. This names the closest place you can jump to, then counts you in by heading and distance.
let plg = null, plgSaid = {};
const plgSay = (t) => { if (localStorage.getItem("scdl-pl-voice") !== "0") sayAlways(t); };
const plSpoken = (b) => String(b).padStart(3, "0").split("").join(" ");
function drawPlGuide() {
  const g = plg || (pl && pl.guide), el = $("#pl-guide");
  el.hidden = !g; if (!g) return;
  const live = S && S.telemetry && S.telemetry.live, t = g.turn;
  const big = g.step === "jump" ? (g.jump ? `Jump to <b>${esc(g.jump)}</b>` : `Fly to <b>${esc(g.body_name)}</b>`) : g.step === "there" ? `<b>You should be there.</b> Look around` : `<b class="q-count">${kmT(g.km)}</b> heading <b class="q-count">${String(g.brg).padStart(3, "0")}°</b>`;
  const more = g.step === "jump" ? (g.direct ? "It's on your starmap." : g.jump ? `That's the closest place on ${esc(g.body_name)} your starmap lets you jump to. From there it's ${kmT(g.jump_km)}, heading ${String(g.jump_brg).padStart(3, "0")}°.` : "") + (g.lost ? " You're on the right world, but the app doesn't know where. Fly to a named place or paste your location." : "")
    : `${t == null || Math.abs(t) < 4 ? (g.step === "fly" && t != null ? "Straight ahead. " : "") : `Turn ${t > 0 ? "right" : "left"} ${Math.abs(t)}°. `}${g.exact ? "" : `Your position is give or take ${kmT(g.off)}. ${g.km < 30 || g.step === "there" ? "Type <code>/showlocation</code> and paste it below to be led to the exact spot." : ""}`}`;
  html(el, `<div class="card-head"><h2>To ${esc(g.name)}</h2><span class="row"><label class="toggle"><input type="checkbox" id="pl-voice" ${localStorage.getItem("scdl-pl-voice") === "0" ? "" : "checked"}> say it</label><button class="small-btn" data-pl="gstop">End</button></span></div>
    <div class="pl-now">${big}${g.step === "fly" && t != null ? `<svg viewBox="-12 -12 24 24" width="44" height="44" aria-hidden="true" style="transform:rotate(${t}deg)"><path d="M0,-10L7,8L0,4L-7,8Z" fill="currentColor"/></svg>` : ""}</div><p class="small muted" style="margin:6px 0 0">${more}${live ? "" : " The game's telemetry isn't running, so you're not being counted in."}</p>`);
}
// Called with every telemetry view (app.js)
function planetGuide(T) {
  if (PHONE) return;
  const g = T && T.live && T.view ? T.view.guide || null : null, was = plg;
  plg = g;
  if (!g) { if (was && activeTab === "planets") drawPlGuide(); return; }
  if (!was || was.name !== g.name) plgSaid = {};
  const qt = T.view.ship && T.view.ship.qt, busy = qt && qt.state === "traveling";
  if (!busy && g.step === "fly") {
    const mark = [100, 50, 20, 10, 5].find((m) => g.km <= m && g.km > m * 0.8);
    if (!plgSaid.fly) { plgSaid.fly = true; plgSaid.t = Date.now(); plgSay(`Fly heading ${plSpoken(g.brg)}, ${Math.round(g.km)} kilometers`); }
    else if (mark && !plgSaid[mark]) { plgSaid[mark] = true; plgSaid.t = Date.now(); plgSay(`${mark} kilometers`); }
    else if (g.turn != null && Math.abs(g.turn) > 12 && Date.now() - (plgSaid.t || 0) > 25000) { plgSaid.t = Date.now(); plgSay(`${g.turn > 0 ? "Right" : "Left"}, heading ${plSpoken(g.brg)}`); }
  } else if (!busy && g.step === "there" && !plgSaid.there) { plgSaid.there = true; plgSay("You should be there. Look around."); }
  if (activeTab === "planets" && visible() && !$("#pl-guide").contains(document.activeElement)) drawPlGuide();
}
async function plGo(b) {
  const r = await post("/api/planets", { do: "go", body: pl.body.id, ...b });
  if (!r || !r.ok) { toast((r && r.error) || "That didn't work", "warn"); return; }
  plgSaid = {}; plSpot = null; plSetTool("move"); await loadPlanets(); $("#pl-guide").scrollIntoView({ block: "nearest", behavior: "smooth" });
}
function plOres(L) {
  const by = {};
  for (const o of L) { const g = (by[o.how] = by[o.how] || new Map()), k = o.o; if (!g.has(k)) g.set(k, { sig: o.sig, ground: new Set() }); for (const w of (o.ground || "").split(", ")) if (w) g.get(k).ground.add(w); }
  const how = { "Ship Mining": "Ship", "Vehicle Mining": "ROC", "FPS Mining": "By hand" };
  return Object.entries(by).map(([k, m]) => `<div class="small" style="margin-bottom:8px"><b>${how[k] || esc(k)}</b> ${[...m].map(([n, x]) => `<span class="tag" title="Signature ${fmtN(x.sig)} for one rock">${esc(n.replace(/ \((Ore|Raw|R)\)/, ""))}${x.ground.size ? `: ${esc([...x.ground].join(", "))}` : ""}</span>`).join(" ")}</div>`).join("");
}
function plKm(a, b) {
  const r = Math.PI / 180, h = Math.sin((b[0] - a[0]) * r / 2) ** 2 + Math.cos(a[0] * r) * Math.cos(b[0] * r) * Math.sin((b[1] - a[1]) * r / 2) ** 2;
  return 2 * pl.body.r * Math.asin(Math.min(1, Math.sqrt(h)));
}
function drawPlList() {
  const b = pl.body, me = b.here && b.here.at, q = plv.q.toLowerCase();
  let L = b.places.filter((p) => (plv.show === "all" || (plv.show === "open") === !p.x) && (!q || p.n.toLowerCase().includes(q)));
  const d = new Map(L.map((p) => [p, me ? plKm(me, p.at) : null]));
  L.sort((x, y) => (me ? d.get(x) - d.get(y) : x.n.localeCompare(y.n)));
  html("#pl-show", [["open", "Not visited"], ["seen", "Visited"], ["all", "All"]].map(([k, l]) => `<button class="chip ${plv.show === k ? "on" : ""}" data-plshow="${k}">${l}</button>`).join(""));
  table("#pl-places", ["Place", "Kind", ...(me ? ["Away#"] : []), "Light", "Visits#", "Last"], L.slice(0, 200).map((p) => `<tr class="clickable ${plSel === p.id ? "byme" : ""}" data-place="${esc(p.id)}"><td>${esc(p.n)}</td><td class="small muted">${esc(PL_KIND[p.k] || p.k)}</td>${me ? `<td class="num">${kmT(d.get(p))}</td>` : ""}
      <td class="small ${p.sun ? (p.sun.up ? "lv-warn" : "muted") : "muted"}">${sunT(p.sun) || "-"}</td><td class="num">${p.x || "-"}</td><td class="small">${p.last ? dLocal(p.last * 1000) : ""}</td></tr>`), plv.show === "open" ? "You've been to every place the starmap shows here." : "None yet.");
}

// ------------------------------------------------------------------ the map: longitude across, latitude up
function plNight(sun) {
  const r = Math.PI / 180, dec = Math.abs(sun[0]) < 0.5 ? (sun[0] < 0 ? -0.5 : 0.5) : sun[0], P = [];
  for (let x = -180; x <= 180; x += 4) P.push([x, Math.atan(-Math.cos((x - sun[1]) * r) / Math.tan(dec * r)) / r]);
  const edge = dec > 0 ? -90 : 90;
  return `M-180,${-edge}L${P.map(([x, y]) => `${x},${(-y).toFixed(1)}`).join("L")}L180,${-edge}Z`;
}
function drawPlMap() {
  const b = pl.body, V = plv.box || (plv.box = [-180, -90, 360, 180]), z = V[2] / 360, k = 1.5 * z ** 0.75, dense = b.places.length > 80;
  const top = Math.max(120, ...b.cells.map((c) => c[4]));
  const cells = b.cells.map((c) => `<rect x="${(c[1] - c[3] / 2).toFixed(2)}" y="${(-c[0] - c[2] / 2).toFixed(2)}" width="${c[3]}" height="${c[2]}" fill-opacity="${(0.22 + 0.7 * Math.log1p(c[4]) / Math.log1p(top)).toFixed(2)}"><title>${Math.max(1, Math.round(c[4] / 60))} min here</title></rect>`).join("");
  const lines = [-60, -30, 0, 30, 60].map((a) => `<path d="M-180,${a}H180"/>`).join("") + [-120, -60, 0, 60, 120].map((a) => `<path d="M${a},-90V90"/>`).join("");
  const dots = b.places.map((p) => { const on = plSel === p.id, name = on || p.k === "city" || z < (dense ? 0.12 : 0.45) || (p.x && !dense);
    return `<g class="pl-p ${p.x ? "seen" : ""} ${on ? "on" : ""}" data-place="${esc(p.id)}"><circle cx="${p.at[1]}" cy="${-p.at[0]}" r="${(p.k === "city" || p.k === "settlement" ? 1.35 : 1) * k}"/><title>${esc(p.n)}${p.x ? `, ${p.x} visits` : ", not visited"}</title>${name ? `<text x="${p.at[1] + (p.at[1] > V[0] + V[2] * 0.82 ? -1.7 : 1.7) * k}" y="${-p.at[0] + 1.1 * k}" font-size="${3.1 * k}" ${p.at[1] > V[0] + V[2] * 0.82 ? 'text-anchor="end"' : ""}>${esc(p.n)}</text>` : ""}</g>`; }).join("");
  const notes = b.notes.map((n, i) => `<path class="pl-n" data-note="${i}" d="M${n.at[1]},${-n.at[0] - 1.6 * k}l${1.3 * k},${1.6 * k}l${-1.3 * k},${1.6 * k}l${-1.3 * k},${-1.6 * k}Z"><title>${esc(n.text)}</title></path>`).join("");
  const gaps = b.gaps.map((g, i) => `<g class="pl-g" data-gap="${i}"><circle cx="${g.at[1]}" cy="${-g.at[0]}" r="${3.4 * k}"/><text x="${g.at[1]}" y="${-g.at[0] + 1.2 * k}" font-size="${3.4 * k}" text-anchor="middle">${i + 1}</text></g>`).join("");
  const me = b.here && b.here.at, off = me ? Math.min(60, b.here.off / b.r * 57.3) : 0;
  const goal = pl.guide && pl.guide.body === b.id && pl.guide.at ? pl.guide.at : null;
  const way = goal ? `<path class="pl-way" d="M${(me || goal)[1]},${-(me || goal)[0]}L${goal[1]},${-goal[0]}" stroke-width="${0.5 * k}" stroke-dasharray="${1.4 * k} ${k}"/><circle class="pl-goal" cx="${goal[1]}" cy="${-goal[0]}" r="${2.2 * k}" stroke-width="${0.6 * k}"/>` : "";
  const you = me ? `<ellipse class="pl-off" cx="${me[1]}" cy="${-me[0]}" rx="${Math.min(170, off / Math.max(0.1, Math.cos(me[0] / 57.3)))}" ry="${off}"/><circle class="pl-you" cx="${me[1]}" cy="${-me[0]}" r="${1.8 * k}"/>` : "";
  const reg = b.regions.map((r) => `<text class="pl-r" x="${r[3]}" y="${-r[2]}" font-size="${5 * Math.max(0.35, z)}" text-anchor="middle">${esc(r[0].toUpperCase())}<tspan x="${r[3]}" dy="1.2em">${esc(r[1])}</tspan></text>`).join("");
  html("#pl-map", `<svg viewBox="${V.join(" ")}" preserveAspectRatio="xMidYMid meet" role="img" aria-label="Map of ${esc(b.n)}"><rect class="pl-ground" x="-180" y="-90" width="360" height="180"/><g class="pl-lines" stroke-width="${0.25 * z}">${lines}</g><g class="pl-cells">${cells}</g>
    ${b.sun ? `<path class="pl-night" d="${plNight(b.sun)}"/>` : ""}${reg}${gaps}${way}${dots}${notes}${you}${plSpot ? `<circle class="pl-pick" cx="${plSpot[1]}" cy="${-plSpot[0]}" r="${1.6 * k}"/>` : ""}</svg>`);
  const s = b.places.find((p) => p.id === plSel);
  if (plSpot && $("#pl-noteform")) return;                 // you're typing a note: leave the box alone
  html("#pl-sel", s ? `<b>${esc(s.n)}</b> <span class="muted">${esc(PL_KIND[s.k] || s.k)}</span> · ${s.x ? `visited ${s.x} time${s.x > 1 ? "s" : ""}, last ${dLocal(s.last * 1000)}` : "not visited"}${s.sun ? ` · ${s.sun.clock} there, ${sunT(s.sun)}` : ""}${me ? ` · ${kmT(plKm(me, s.at))} away` : ""}${s.qt ? "" : " · not on your starmap"}${s.jump && !s.qt ? ` · closest jump: ${esc(s.jump.n)}, ${kmT(s.jump.km)} off` : ""} <button class="small-btn primary" data-pl="goplace">Take me there</button>${pl.live && pl.now_on === b.id ? ` <button class="small-btn" data-pl="hereplace">I'm here</button>` : ""}`
    : plSpot ? `<form class="row" id="pl-noteform"><label class="grow">Note here <input type="text" id="pl-notetext" maxlength="120" placeholder="copper everywhere, landing is flat"></label><button class="primary small-btn">Save</button><button type="button" class="small-btn" data-pl="gospot">Take me there</button>${pl.live && pl.now_on === b.id ? `<button type="button" class="small-btn" data-pl="herespot">I'm here</button>` : ""}<button type="button" class="small-btn ghost" data-pl="nonote">Cancel</button></form>` : `<span class="muted">${plTool === "note" ? "Click the spot your note is about, or where you are." : "Drag to move, scroll to zoom, click a place to pick it."} Bright squares: ground you've flown over low. Filled dots: places you've been. Numbered circles: the emptiest areas.</span>`);
}
function plZoom(f, x, y) {
  const V = plv.box, w = Math.max(6, Math.min(360, V[2] * f)), h = w / 2, cx = x ?? V[0] + V[2] / 2, cy = y ?? V[1] + V[3] / 2;
  plv.box = plClamp([cx - (cx - V[0]) * w / V[2], cy - (cy - V[1]) * h / V[3], w, h]);
  drawPlMap();
}
const plClamp = (b) => [Math.max(-180, Math.min(180 - b[2], b[0])), Math.max(-90, Math.min(90 - b[3], b[1])), b[2], b[3]];
function plPoint(e) {
  const m = $("#pl-map svg"), p = m.createSVGPoint(); p.x = e.clientX; p.y = e.clientY;
  const q = p.matrixTransform(m.getScreenCTM().inverse()); return [q.x, q.y];
}
// Brings a point into view: the map only moves when it's outside, and never further than needed.
function plShow(at) {
  const [x, y, w, h] = plv.box, m = w * 0.08, into = (v, lo, len) => (v < lo + m ? v - m : v > lo + len - m ? v - len + m : lo);
  plv.box = plClamp([into(at[1], x, w), into(-at[0], y, h), w, h]);
}
function plSetTool(t) {
  plTool = t; if (t === "move") plSpot = null;
  $$("[data-pltool]").forEach((b) => { b.classList.toggle("on", b.dataset.pltool === t); b.setAttribute("aria-pressed", String(b.dataset.pltool === t)); });
  $("#pl-map").dataset.tool = t;
  if (pl && pl.body) { html("#pl-sel", ""); drawPlMap(); }
}
function plFocus(at, w = 60) { const v = Math.min(plv.box[2], w); plv.box = plClamp([at[1] - v / 2, -at[0] - v / 4, v, v / 2]); }

if (!PHONE) {
  const box = $("#pl-map");
  box.addEventListener("wheel", (e) => { if (!pl || !pl.body) return; e.preventDefault(); const [x, y] = plPoint(e); plZoom(e.deltaY > 0 ? 1.25 : 0.8, x, y); }, { passive: false });
  box.addEventListener("pointerdown", (e) => { if (!pl || !pl.body || e.button) return; e.preventDefault(); plDrag = { x: e.clientX, y: e.clientY, box: [...plv.box], moved: false, el: e.target }; box.setPointerCapture(e.pointerId); });
  box.addEventListener("pointermove", (e) => {
    if (!plDrag) return;
    const dx = e.clientX - plDrag.x, dy = e.clientY - plDrag.y;
    if (!plDrag.moved && Math.hypot(dx, dy) < 5) return;
    plDrag.moved = true; box.classList.add("moving");
    const f = plDrag.box[2] / box.clientWidth;
    plv.box = plClamp([plDrag.box[0] - dx * f, plDrag.box[1] - dy * f, plDrag.box[2], plDrag.box[3]]); drawPlMap();
  });
  box.addEventListener("pointerup", (e) => {
    const d = plDrag; plDrag = null; box.classList.remove("moving");
    if (!d || d.moved) return;
    if (plTool === "note") {
      const [x, y] = plPoint(e); if (Math.abs(x) > 180 || Math.abs(y) > 90) return;
      plSel = null; plSpot = [-y, x]; drawPlList(); drawPlMap(); $("#pl-notetext").focus();
      return;
    }
    const p = d.el.closest("[data-place]");
    plSel = p ? p.dataset.place : null; drawPlList(); drawPlMap();
  });
  box.addEventListener("pointercancel", () => { plDrag = null; box.classList.remove("moving"); });
  $("#pl-pick").onchange = (e) => loadPlanets(e.target.value);
  $("#pl-track").onchange = async (e) => { await saveSettings({ planet_track: e.target.checked }); loadPlanets(); };
  $("#tab-planets").addEventListener("change", (e) => { if (e.target.id === "pl-voice") localStorage.setItem("scdl-pl-voice", e.target.checked ? "1" : "0"); });
  $("#pl-q").oninput = (e) => { plv.q = e.target.value; drawPlList(); };
  $("#pl-paste").onsubmit = async (e) => {
    e.preventDefault();
    const r = await post("/api/planets", { do: "paste", text: $("#pl-loc").value });
    if (!r || !r.ok) { toast((r && r.error) || "That didn't work", "warn"); return; }
    $("#pl-loc").value = ""; toast(`You're on ${r.name}`, "good"); await loadPlanets(r.body); if (pl.body.here && pl.body.here.at) { plFocus(pl.body.here.at); drawPlMap(); }
  };
  $("#tab-planets").addEventListener("submit", async (e) => {
    if (e.target.id !== "pl-noteform") return;
    e.preventDefault();
    const r = await post("/api/planets", { do: "note", body: pl.body.id, lat: plSpot[0], lon: plSpot[1], text: $("#pl-notetext").value });
    if (r && r.ok) { plSetTool("move"); loadPlanets(); }
  });
  $("#tab-planets").addEventListener("click", async (e) => {
    const t = e.target, c = t.closest("[data-plshow]"), k = t.dataset.pl;
    if (c) { plv.show = c.dataset.plshow; localStorage.setItem("scdl-pl-show", plv.show); drawPlList(); return; }
    if (k === "in" || k === "out") { plZoom(k === "in" ? 0.6 : 1.7); return; }
    if (k === "fit") { plv.box = null; drawPlMap(); return; }
    if (k === "goplace") { plGo({ id: plSel }); return; }
    if (k === "gospot") { plGo({ lat: plSpot[0], lon: plSpot[1], text: $("#pl-notetext").value }); return; }
    if (k === "hereplace" || k === "herespot") {
      const r = await post("/api/planets", { do: "here", body: pl.body.id, ...(k === "hereplace" ? { id: plSel } : { lat: plSpot[0], lon: plSpot[1] }) });
      if (!r || !r.ok) { toast((r && r.error) || "That didn't work", "warn"); return; }
      toast("Got it. The map fills in from here", "good"); plSpot = null; plSetTool("move"); loadPlanets(); return;
    }
    if (k === "gstop") { await post("/api/planets", { do: "stop" }); plg = null; if (pl) pl.guide = null; drawPlGuide(); return; }
    if (k === "nonote") { plSetTool("move"); return; }
    if (t.closest("[data-pltool]")) { plSetTool(t.closest("[data-pltool]").dataset.pltool); return; }
    if (k === "go") { loadPlanets(pl.now_on); return; }
    if (k === "unnote") { await post("/api/planets", { do: "unnote", body: pl.body.id, i: +t.dataset.i }); loadPlanets(); return; }
    if (k === "forget") { if (confirm(`Clear your ${pl.body.n} map? The places in your logs stay.`)) { await post("/api/planets", { do: "forget", body: pl.body.id }); loadPlanets(); } return; }
    if (t.closest("#pl-map")) return;
    const r = t.closest("[data-place]"), g = t.closest("[data-gap]"), n = t.closest("[data-note]");
    if (r) { plSel = r.dataset.place; plSpot = null; plShow(pl.body.places.find((p) => p.id === plSel).at); drawPlList(); drawPlMap(); }
    else if (g) { plShow(pl.body.gaps[+g.dataset.gap].at); drawPlMap(); }
    else if (n) { plShow(pl.body.notes[+n.dataset.note].at); drawPlMap(); }
  });
}

// ------------------------------------------------------------------ sunset and sunrise where you are (Overview, Ship tab, Board)
let sunHere = null, sunAt = 0;
setInterval(async () => {
  if (PHONE || !S || !S.telemetry || !S.telemetry.live || !visible() || !["overview", "ship"].includes(activeTab)) return;
  sunHere = await getJson("/api/daylight"); sunAt = Date.now();
}, 30000);
function sunTile() {
  if (!sunHere || !sunHere.ok || Date.now() - sunAt > 90000) return "";
  const left = sunHere.left == null ? null : Math.max(0, sunHere.left - (Date.now() - sunAt) / 1000);
  return tile(sunHere.up ? "Daylight" : "Night", left == null ? (sunHere.up ? "always" : "all day") : leftTxt(left), `until ${sunHere.up ? "sunset" : "sunrise"} · ${sunHere.clock} at ${sunHere.place || sunHere.body}`);
}
