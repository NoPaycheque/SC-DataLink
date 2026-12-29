// The Quantum tab (docs/quantum.md): plan stops in empty space and ways around trouble, and count you down to each stop.
// A plain script after work.js. The routes are worked out by the app (/api/quantum, app/quantum.py) on published positions.
// The countdown reads the game's own "distance left" and only speaks and shows: you end the jump yourself, always.
"use strict";
let Q = null, qAt = 0;
const qp = { system: "Stanton", start: null, ship: "", mode: "spot", spot: null, goal: null, legs: [{ to: "", left: "" }], res: null, sel: 0, picks: [], snare: { from: [], goal: "", left: "" }, lanes: null };
const QMODES = { spot: "Reach a spot", around: "Avoid trouble", quiet: "Find a quiet spot", own: "Build it myself", snare: "Set a snare" };
const gmT = (v) => (v == null ? "-" : `${Number(v).toFixed(1)} Gm`);
const minT = (s) => (s == null ? "" : s >= 60 ? `${Math.floor(s / 60)} min ${Math.round(s % 60)} s` : `${Math.round(s)} s`);
const shortP = (n) => { const m = /^([A-Z]{3}-L\d)\b/.exec(n || ""); return m ? m[1] : n || ""; };
const qPlaces = (sy = qp.system) => ((Q && Q.systems[sy]) || []);

async function loadQuantum() {
  qAt = Date.now();
  const first = !Q, d = await getJson("/api/quantum");
  if (!d || !d.systems) { html("#q-res", `<p class="bad-text">The starmap data couldn't load.</p>`); return; }
  Q = d;
  if (first) {
    if (d.here) { qp.system = d.here.system; qp.start = { here: true }; } else qp.start = { place: "Hurston" };
    qp.ship = d.flying && d.ships.some((s) => s.c === d.flying) ? d.flying : localStorage.getItem("scdl-q-ship") || "";
    qFit();
    drawQuantum();
  } else if (!$("#tab-quantum").contains(document.activeElement)) drawQuantum();
}
function renderQuantum() { if (!Q || Date.now() - qAt > 60000) loadQuantum(); drawGuide(); }
const qPost = (b) => post("/api/quantum", b);

// ------------------------------------------------------------------ the form
const Q_KINDS = { gateway: "Gateways", planet: "Planets", station: "Stations", moon: "Moons", asteroid: "Asteroid bases" };
function placeOptions(sel, sy) {
  return Object.entries(Q_KINDS).map(([k, l]) => {
    const r = qPlaces(sy).filter((p) => p.k === k);
    return r.length ? `<optgroup label="${l}">${r.map((p) => `<option value="${esc(p.n)}" ${p.n === sel ? "selected" : ""}>${esc(p.n)}</option>`).join("")}</optgroup>` : "";
  }).join("");
}
function modeForm(spots) {
  if (qp.mode === "spot") {
    return `<p class="small muted">Click an empty part of the map${spots.length ? ", or pick one of your saved spots" : ""}. You get the routes with the fewest jumps. Jumps can reach anything inside the dashed line.</p>
      ${spots.length ? `<label>Saved spot <select id="q-spot"><option value="">-</option>${spots.map((p) => `<option value="${p.i}" ${qp.spot && qp.spot.i === p.i ? "selected" : ""}>${esc(p.name)}</option>`).join("")}</select></label>` : ""}
      <div class="small">${qp.spot ? `Spot: <b>${esc(qp.spot.name || `${qp.spot.x.toFixed(1)}, ${qp.spot.y.toFixed(1)}`)}</b>` : "No spot picked yet."}</div>`;
  }
  if (qp.mode === "around") {
    const sy = (qp.goal && qp.goal.system) || qp.system;
    return `<div class="q-two"><label>Going to <select id="q-gsys">${Object.keys(Q.systems).map((s) => `<option ${s === sy ? "selected" : ""}>${esc(s)}</option>`).join("")}</select></label>
      <label>Place <select id="q-goal"><option value="">Pick a place</option>${placeOptions(qp.goal && qp.goal.place, sy)}</select></label></div>`;
  }
  if (qp.mode === "quiet") return `<p class="small muted">Looks for points far from the lines people fly between planets, stations and gateways.</p><button class="primary" data-q="quiet">Find quiet spots</button>`;
  if (qp.mode === "snare") return snareForm();
  return qp.legs.map((l, i) => `<div class="q-leg" data-leg="${i}"><span class="n">${i + 1}</span><select data-lf="to" aria-label="Jump ${i + 1} toward"><option value="">Jump toward...</option>${placeOptions(l.to)}</select>
      ${qp.legs.length > 1 ? `<button class="small-btn ghost" data-q="legdel" aria-label="Remove jump ${i + 1}">✕</button>` : "<span></span>"}<label>stop with <input type="number" min="0" step="0.1" data-lf="left" value="${esc(l.left)}" placeholder="all the way"> Gm left</label></div>`).join("")
    + `<div class="row"><button class="small-btn" data-q="legadd" ${qp.legs.length > 7 ? "disabled" : ""}>Add a jump</button><button class="primary small-btn" data-q="own">Show it</button></div>`;
}
// Where a Mantis sits so that ships on a route pass within its 20 km (app/snare.py). Map positions and public prices only: it doesn't
// know if anyone is coming, and nothing here reads the telemetry, so there's no countdown for these.
function snareForm() {
  const s = qp.snare, l = qp.lanes, big = {};
  for (const x of (l && l.lanes) || []) (big[x.to] = big[x.to] || []).push(x.from);
  const all = Object.entries(big).filter(([, f]) => f.length > 1).sort((a, b) => b[1].length - a[1].length)[0];
  return `<p class="small muted">Pick a route, or click places on the map: first where the ships are going, then where they come from. Add more starting places to look for one spot that covers them all.</p>
    <label>Ships going to <select id="q-sgoal"><option value="">Pick a place</option>${placeOptions(s.goal)}</select></label>
    <label>Coming from <select id="q-sfrom"><option value="">${s.from.length ? "Add another place" : "Pick a place"}</option>${placeOptions("")}</select></label>
    ${s.from.length ? `<div class="chips">${s.from.map((n, i) => `<button class="chip on" data-q="sfdel" data-i="${i}" title="Remove">${esc(shortP(n))} ✕</button>`).join("")}</div>` : ""}
    <label>Stop with <span class="row"><input type="number" id="q-sleft" min="0.1" step="0.1" value="${esc(s.left)}" placeholder="work it out"> Gm left</span></label>
    <div class="row"><button class="primary" data-q="snare" ${s.goal && s.from.length ? "" : "disabled"}>Find the spot</button><button class="small-btn" data-q="lanes" ${l && l.busy ? "disabled" : ""}>${l && l.busy ? "Asking UEX..." : "Show cargo routes that pay"}</button></div>
    ${l && l.error ? `<p class="small bad-text">${esc(l.error)}</p>` : ""}
    ${l && l.lanes ? `<details ${s.goal ? "" : "open"}><summary>Cargo routes that pay</summary><div class="q-lanes"><p class="small muted">Jumps the best-paid runs in ${esc(qp.system)} have in common, for a ${fmtN(l.scu)} SCU hold at today's UEX prices. That's where cargo pays, not where anyone is right now.</p>
      ${all ? `<button class="q-lane" data-q="laneall" data-to="${esc(all[0])}"><b>Everything into ${esc(shortP(all[0]))}</b><span class="small muted">${all[1].length} of these routes at once</span></button>` : ""}
      ${l.lanes.map((x, i) => `<button class="q-lane" data-q="lane" data-i="${i}"><b>${esc(shortP(x.from))} to ${esc(shortP(x.to))}</b><span class="small muted">${x.runs} good run${x.runs === 1 ? "" : "s"}, up to ${fmtN(x.best)} aUEC profit · ${esc(x.goods.join(", "))}</span></button>`).join("") || `<p class="small muted">None in this system.</p>`}</div></details>` : ""}`;
}
const snareHead = (w) => (w.snare.shared ? "One spot for several routes" : `On the line from ${esc(shortP(w.snare.from[0]))}`);
function snareSteps(w) {
  const s = w.snare, j = w.jumps[0], to = esc(shortP(j.to)), a = esc(shortP(s.shared ? s.toward : s.from[0]));
  return s.shared ? [`Go to <b>${a}</b> and jump to <b>${to}</b>, all the way.`, `Turn round and fly straight back toward <b>${a}</b> until ${to} is <b class="q-stop">${fmtN(s.out_km)} km</b> away.`, `Stop there and charge the snare.`]
    : [`Go to <b>${a}</b>, where the ships set off.`, `Jump toward <b>${to}</b>. <b class="q-stop">Stop with ${gmT(j.left)} left</b> <span class="muted small">(starts at ${gmT(j.shown)})</span>.`, `Stay on that line and charge the snare.`];
}
function snareCard(w, on, k) {
  const s = w.snare, j = w.jumps[0];
  return `<div class="q-way ${on ? "on" : ""}" data-way="${k}" tabindex="0" role="button" aria-pressed="${!!on}"><div class="q-way-h"><b>${snareHead(w)}</b><span class="muted small">${[gmT(w.gone), w.secs ? `about ${minT(w.secs)}` : ""].filter(Boolean).join(" · ")}</span></div>
    <ol>${snareSteps(w).map((t) => `<li>${t}</li>`).join("")}</ol>
    <div class="small muted">${s.shared ? `Covers ships from ${s.from.map((n) => esc(shortP(n))).join(", ")}. Nearer to ${esc(shortP(j.to))} covers more, further out covers less.`
      : `Reaches ships that set off within ${fmtN(s.catch_km)} km of where you did.${s.all ? "" : " Some leaving from further round will miss it: stop with less left to cover more."}`}</div>
    ${j.error ? `<div class="small bad-text">${esc(j.error)}</div>` : ""}</div>`;
}
function snareNotes(r) {
  const missed = r.ways[0].snare.shared ? qp.snare.from.filter((n) => !r.ways[0].snare.from.includes(n) && !r.skipped.some((s) => s.name === n)) : [];
  return `${r.skipped.map((s) => `<p class="small warn-text">${esc(shortP(s.name))}: ${esc(s.why)}.</p>`).join("")}
    ${missed.length ? `<p class="small warn-text">The shared spot doesn't cover ${missed.map((n) => esc(shortP(n))).join(", ")}: they come in from another side.</p>` : ""}
    ${qp.snare.from.length - r.skipped.length > 1 && !r.ways[0].snare.shared ? `<p class="small warn-text">No single spot covers two of these places: the routes come in from different sides. Pick one line.</p>` : ""}
    ${r.circles ? `<p class="small warn-text">${esc(shortP(r.goal))} circles ${esc(r.circles)}, so this line drifts. Set up right before you need it, or pick a target that stands still, like a gateway or an L station.</p>` : ""}`;
}
const SNARE_TIPS = `<details class="small" open><summary>Before you set it</summary><ul><li>Only the <b>Mantis</b> has a snare. It reaches 20 km each way and takes about 90 seconds to charge. Dampeners on other ships don't pull anyone out.</li>
  <li>It stops everyone who passes, your friends too. Tell your haulers.</li><li>It's a crime where the law is watching: expect a fine and a CrimeStat.</li><li>It won't run where it touches a station's safe zone. If it refuses, move further out along the same line.</li></ul></details>`;
function drawQuantum() {
  if (!Q) return;
  $("#q-start").closest("label").hidden = qp.mode === "snare";
  const spots = Q.spots.map((p, i) => ({ ...p, i })).filter((p) => p.system === qp.system), st = qp.start || {};
  if (st.here && (!Q.here || Q.here.system !== qp.system)) qp.start = { place: (qPlaces().find((p) => p.k === "planet") || {}).n };
  html("#q-system", Object.keys(Q.systems).map((s) => `<option ${s === qp.system ? "selected" : ""}>${esc(s)}</option>`).join(""));
  html("#q-start", (Q.here && Q.here.system === qp.system ? `<option value="@here" ${st.here ? "selected" : ""}>Where I am now (${esc(shortP(Q.here.place))})</option>` : "")
    + (spots.length ? `<optgroup label="My spots">${spots.map((p) => `<option value="@${p.i}" ${st.spot === p.i ? "selected" : ""}>${esc(p.name)}</option>`).join("")}</optgroup>` : "") + placeOptions(qp.start.place));
  html("#q-ship", `<option value="">No ship</option>` + Q.ships.map((s) => `<option value="${esc(s.c)}" ${s.c === qp.ship ? "selected" : ""}>${esc(s.n)}</option>`).join(""));
  html("#q-modes", Object.entries(QMODES).map(([k, l]) => `<button class="chip ${k === qp.mode ? "on" : ""}" data-qm="${k}">${l}</button>`).join(""));
  html("#q-form", modeForm(spots));
  html("#q-zones", Q.zones.map((z, i) => `<div class="q-zone ${z.system === qp.system ? "" : "far"}" data-z="${i}"><label class="toggle"><input type="checkbox" data-zf="on" ${z.on ? "checked" : ""}> ${esc(z.name)} <span class="muted small">${esc(z.system)}</span></label>
      <span class="nowrap"><input type="number" min="0.1" max="50" step="0.5" data-zf="r" value="${z.r}" aria-label="Radius of ${esc(z.name)} in Gm"> Gm <button class="small-btn ghost" data-q="zdel" aria-label="Remove ${esc(z.name)}">✕</button></span></div>`).join("") || `<p class="small muted">None.</p>`);
  html("#q-spots", spots.length ? spots.map((p) => `<div class="q-zone" data-s="${p.i}"><span>${esc(p.name)} <span class="muted small">${p.x.toFixed(1)}, ${p.y.toFixed(1)}</span></span><button class="small-btn ghost" data-q="sdel" aria-label="Remove ${esc(p.name)}">✕</button></div>`).join("") : `<p class="small muted">None in ${esc(qp.system)} yet. Plan a stop, name it and save it.</p>`);
  $("#q-src").textContent = `Positions: Star Citizen Wiki, game ${Q.game_version}. Ships: stock quantum drive and tank, or what your own jumps used. Only places your starmap shows are used.`;
  drawResults(); drawMap(); drawGuide();
}
function qStart() {
  const s = qp.start || {}, p = s.spot != null && Q.spots[s.spot];
  if (s.here && Q.here) return { place: Q.here.place };
  return p ? { x: p.x, y: p.y, z: p.z } : { place: s.place };
}
const startPos = () => { const s = qStart(); return s.place ? qPlaces().find((p) => p.n === s.place) : s; };

let qTurn = 0;
async function qAsk(what) {
  if (what === "spot" && !qp.spot) return;
  const turn = ++qTurn;
  qp.res = { busy: true }; drawResults();
  const body = what === "spot" ? { do: "reach", spot: { x: qp.spot.x, y: qp.spot.y, z: qp.spot.z || 0 } } : what === "quiet" ? { do: "quiet" } : what === "around" ? { do: "around", goal: qp.goal }
    : what === "snare" ? { do: "snare", ...qp.snare }
    : { do: "route", legs: qp.legs.filter((l) => l.to).map((l) => ({ to: l.to, left: l.left === "" ? null : l.left })) };
  const r = await qPost({ system: qp.system, start: qStart(), ship: qp.ship, ...body });
  if (turn !== qTurn) return;                                        // a newer question is on its way
  qp.res = { ...(r || { error: "SC DataLink didn't answer." }), kind: what }; qp.sel = 0;
  qp.picks = r && r.parts ? r.parts.map((p) => (p.ways.length ? 1 : 0)) : [];             // the first way around, where there is one
  drawResults(); drawMap();
}

// ------------------------------------------------------------------ the answers
const stepTxt = (j) => `Jump toward <b>${esc(j.to)}</b>${j.left != null ? `. <b class="q-stop">Stop with ${gmT(j.left)} left</b>` : ", all the way"}`;
function wayCard(w, on, attr, title) {
  const sp = w.spot, bad = w.jumps.flatMap((j) => [j.error, j.blocked && `${j.blocked} is in the way of the jump toward ${shortP(j.to)}.`, j.hits && `Passes ${j.hits.join(", ")}.`]).filter(Boolean);
  if (w.fuel > 100) bad.push("More than a full tank: refuel on the way or take a shorter route.");
  const facts = [gmT(w.gone), w.secs ? `about ${minT(w.secs)}` : "", w.fuel != null ? `${w.fuel}% of a full tank` : ""].filter(Boolean).join(" · ");
  return `<div class="q-way ${on ? "on" : ""}" ${attr} tabindex="0" role="button" aria-pressed="${!!on}"><div class="q-way-h"><b>${title}</b><span class="muted small">${facts}</span></div>
    <ol>${w.jumps.map((j) => `<li>${stepTxt(j)} <span class="muted small">(starts at ${gmT(j.shown)})</span></li>`).join("")}</ol>
    ${w.slip != null ? `<div class="small muted">Lands within about ${gmT(w.slip)} of the spot if you stop on time.</div>` : ""}
    ${w.angle != null ? `<div class="small muted">You arrive ${w.angle}° off the nearest usual line.</div>` : ""}
    ${sp ? `<div class="small muted">Nearest place: ${esc(shortP(sp.near))}, ${gmT(sp.near_gm)}.${sp.lane ? ` Nearest busy line: ${esc(shortP(sp.lane[0]))} to ${esc(shortP(sp.lane[1]))}, ${sp.lane_gm < 0.05 ? "right on it" : gmT(sp.lane_gm)}.` : ""}</div>` : ""}
    ${bad.map((b) => `<div class="small bad-text">${esc(b)}</div>`).join("")}</div>`;
}
function drawResults() {
  const r = qp.res;
  if (!r) { html("#q-res", `<p class="muted small">Routes show up here.</p>`); return; }
  if (r.busy) { html("#q-res", `<p class="muted">Working it out...</p>`); return; }
  if (r.error) { html("#q-res", `<p class="bad-text">${esc(r.error)}</p>`); return; }
  let out = "";
  if (r.parts) {
    out = r.parts.map((p, i) => `<h3 class="q-part">${esc(p.system)}: to ${esc(p.to)}</h3>
      ${p.inside.length ? `<p class="small muted">${esc(p.inside.join(", "))} can't be avoided on this trip, so these ways come in from an unusual angle.</p>` : ""}
      ${p.ways.length ? "" : `<p class="small muted">No better way than straight there.</p>`}
      ${[p.direct, ...p.ways].map((w, k) => wayCard(w, qp.picks[i] === k, `data-part="${i}" data-pick="${k}"`, k ? `Way around ${k}` : "Straight there")).join("")}`).join("");
  } else if (r.kind === "snare") out = snareNotes(r) + r.ways.map((w, k) => snareCard(w, k === qp.sel, k)).join("") + SNARE_TIPS;
  else out = r.ways.map((w, k) => wayCard(w, k === qp.sel, `data-way="${k}"`, r.kind === "own" ? "Your route" : `Option ${k + 1}`)).join("");
  if (r.kind === "spot") {
    const n = `${r.count} jump${r.count === 1 ? "" : "s"}`;
    out = `<p class="small ${r.moved || r.near_only ? "warn-text" : "muted"}">${r.moved ? `No number of jumps gets to that spot: every jump ends between you and a place, so you can't get outside the dashed line. These go to the closest point you can reach, ${gmT(r.moved)} away, in ${n}.`
      : r.near_only ? `Couldn't hit that spot exactly. This is the closest found, in ${n}.` : `${n}: the fewest that get there${Q.zones.some((z) => z.on && z.system === qp.system) ? " and stay out of your trouble areas" : ""}.`}</p>` + out;
  }
  const w = qPlan(), end = w && !r.parts && w[w.length - 1].left != null;
  html("#q-res", `<div class="row q-do">${r.kind === "snare" ? "" : `<button class="primary" data-q="guide">Guide me</button>`}<button class="small-btn" data-q="copy">Copy as text</button>
    ${end ? `<input id="q-name" type="text" maxlength="60" placeholder="Name this spot"><button class="small-btn" data-q="save">Save spot</button>` : ""}</div>` + out);
}
// The chosen route as one list of steps, each with its system.
function qPlan() {
  const r = qp.res;
  if (!r || r.busy) return null;
  if (r.parts) return r.parts.flatMap((p, i) => [p.direct, ...p.ways][qp.picks[i] || 0].jumps.map((j) => ({ ...j, system: p.system })));
  return r.ways && r.ways[qp.sel] ? r.ways[qp.sel].jumps.map((j) => ({ ...j, system: qp.system })) : null;
}
const planText = (steps) => steps.map((j, i) => `${i + 1}. ${j.system}: jump toward ${j.to}${j.left != null ? `, stop with ${gmT(j.left)} left` : ", all the way"} (starts at ${gmT(j.shown)})`).join("\n");

const snareText = (w) => { const d = document.createElement("div"); return `Snare, ${qp.system}: ${w.snare.from.map(shortP).join(", ")} to ${shortP(w.jumps[0].to)}\n` + snareSteps(w).map((t, i) => { d.innerHTML = t; return `${i + 1}. ${d.textContent}`; }).join("\n"); };

// ------------------------------------------------------------------ the map (seen from above)
let qv = { x: 0, y: 0, w: 140 }, qDrag = null;
function qFit() {
  const box = $("#q-map"), W = box.clientWidth || 900, H = box.clientHeight || 650, xs = qPlaces().map((p) => p.x), ys = qPlaces().map((p) => p.y);
  const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
  qv = { x: (x0 + x1) / 2, y: (y0 + y1) / 2, w: Math.min(W, H) * Math.max((x1 - x0) / Math.max(120, W - 190), (y1 - y0) / Math.max(120, H - 70)) };
}
function drawMap() {
  const box = $("#q-map");
  if (!Q || !box.clientWidth) return;
  const W = box.clientWidth, H = box.clientHeight, u = qv.w / Math.min(W, H), w = W * u, h = H * u;       // u: Gm per pixel
  const ps = qPlaces(), X = (v) => v.toFixed(4), P = (x, y) => `${X(x)} ${X(-y)}`;
  let s = `<circle class="q-star" cx="0" cy="0" r="${Math.max(0.7, 7 * u)}"/>`;
  for (const p of ps) if (p.k === "planet") s += `<circle class="q-orbit" cx="0" cy="0" r="${X(Math.hypot(p.x, p.y))}" stroke-width="${X(u)}"/>`;
  if (qp.mode === "spot") s += `<path class="q-edge" d="M${qHull([...ps.filter((p) => p.k !== "star"), startPos()].filter(Boolean)).map((p) => P(p.x, p.y)).join(" L")} Z" stroke-width="${X(1.2 * u)}" stroke-dasharray="${X(3 * u)} ${X(5 * u)}"><title>The edge of what jumps can reach</title></path>`;
  for (const z of Q.zones) {
    const c = z.system === qp.system && z.on && (z.place ? ps.find((p) => p.n === z.place) : z);
    if (c) s += `<circle class="q-danger" cx="${X(c.x)}" cy="${X(-c.y)}" r="${X(Math.max(z.r, 9 * u))}" stroke-width="${X(u)}"><title>${esc(z.name)}</title></circle>`;
  }
  const plan = (qPlan() || []).filter((j) => j.system === qp.system);
  for (const j of plan) {
    const t = ps.find((p) => p.n === j.to);
    if (t && j.left != null) s += `<path class="q-aim" d="M${P(...j.end)} L${P(t.x, t.y)}" stroke-width="${X(1.2 * u)}" stroke-dasharray="${X(5 * u)}"/>`;
    s += `<path class="q-path ${j.blocked ? "bad" : ""}" d="M${P(...j.start)} L${P(...j.end)}" stroke-width="${X(2.6 * u)}"/>`;
  }
  const taken = [], names = [], rank = { planet: 0, gateway: 1, station: 2, moon: 3, asteroid: 4 };
  const label = (x, y, text, cls) => {                                // skipped where it would cover another name
    const px = (x - qv.x) / u + W / 2 + 9, py = (qv.y - y) / u + H / 2 + 4, b = [px, py - 11, px + text.length * 6.6, py + 3];
    if (px < -40 || py < 0 || px > W || py > H + 10 || taken.some((t) => b[0] < t[2] && b[2] > t[0] && b[1] < t[3] && b[3] > t[1])) return;
    taken.push(b); names.push(`<text class="q-name ${cls}" x="${X(x + 9 * u)}" y="${X(-y + 4 * u)}" font-size="${X(11.5 * u)}">${esc(text)}</text>`);
  };
  const S0 = qp.mode === "snare" ? null : startPos();
  if (qp.mode === "snare") {
    const g = ps.find((p) => p.n === qp.snare.goal);
    for (const n of qp.snare.from) { const f = g && ps.find((p) => p.n === n); if (f) s += `<path class="q-aim" d="M${P(f.x, f.y)} L${P(g.x, g.y)}" stroke-width="${X(1.2 * u)}" stroke-dasharray="${X(5 * u)}"/>`; }
    if (g) { s += `<circle class="q-start" cx="${X(g.x)}" cy="${X(-g.y)}" r="${X(8 * u)}" stroke-width="${X(2 * u)}"/>`; label(g.x, g.y, `Going to: ${shortP(g.n)}`, "me"); }
  }
  if (S0) label(S0.x, S0.y, `Start: ${S0.n ? shortP(S0.n) : "my spot"}`, "me");
  plan.forEach((j, i) => { if (j.left != null) label(j.end[0], j.end[1], `${i + 1}: stop at ${gmT(j.left)}`, "stop"); });
  for (const p of ps.filter((x) => x.k !== "star").sort((a, b) => rank[a.k] - rank[b.k])) {
    s += `<circle class="q-pl ${p.k}" cx="${X(p.x)}" cy="${X(-p.y)}" r="${X(({ planet: 5, gateway: 4.5, station: 3.2 }[p.k] || 2.2) * u)}"><title>${esc(p.n)}</title></circle>`;
    if (p.m || qv.w < 60) label(p.x, p.y, shortP(p.n), p.k);
  }
  if (S0) s += `<circle class="q-start" cx="${X(S0.x)}" cy="${X(-S0.y)}" r="${X(8 * u)}" stroke-width="${X(2 * u)}"/>`;
  for (const j of plan) if (j.left != null) s += `<circle class="q-stopdot" cx="${X(j.end[0])}" cy="${X(-j.end[1])}" r="${X(5 * u)}"/>`;
  if (qp.mode === "spot" && qp.spot) { const { x, y } = qp.spot, k = 6 * u; s += `<path class="q-x" stroke-width="${X(2 * u)}" d="M${P(x - k, y - k)} L${P(x + k, y + k)} M${P(x - k, y + k)} L${P(x + k, y - k)}"/>`; }
  html(box, `<svg viewBox="${X(qv.x - w / 2)} ${X(-qv.y - h / 2)} ${X(w)} ${X(h)}" role="img" aria-label="Map of ${esc(qp.system)} from above">${s}${names.join("")}</svg>
    <span class="q-scale small muted"><i style="width:${Math.round(10 / u)}px"></i>10 Gm</span>`);
}
// The outline around all places: jumps can't end outside it.
function qHull(pts) {
  const p = [...pts].sort((a, b) => a.x - b.x || a.y - b.y), cross = (o, a, b) => (a.x - o.x) * (b.y - o.y) - (a.y - o.y) * (b.x - o.x);
  const half = (list) => { const h = []; for (const q of list) { while (h.length > 1 && cross(h[h.length - 2], h[h.length - 1], q) <= 0) h.pop(); h.push(q); } h.pop(); return h; };
  return [...half(p), ...half([...p].reverse())];
}
function qAtMouse(e) {
  const b = $("#q-map").getBoundingClientRect(), u = qv.w / Math.min(b.width, b.height);
  return { x: qv.x + (e.clientX - b.left - b.width / 2) * u, y: qv.y - (e.clientY - b.top - b.height / 2) * u, u };
}
function qZoom(f, at) {
  const w = Math.max(0.5, Math.min(400, qv.w * f)), k = w / qv.w;
  if (at) { qv.x = at.x + (qv.x - at.x) * k; qv.y = at.y + (qv.y - at.y) * k; }
  qv.w = w; drawMap();
}
function pickSpot(p, name, i) { qp.spot = { x: p.x, y: p.y, z: p.z || 0, name, i }; drawQuantum(); qAsk("spot"); }
function snareFrom(n) { const s = qp.snare; if (n && n !== s.goal && !s.from.includes(n) && s.from.length < 8) s.from.push(n); }
async function saveZones(z) {
  const r = await qPost({ do: "keep", zones: z });
  if (!r || !r.ok) return;
  Q.zones = r.zones; drawQuantum();
  if (qp.res && qp.res.kind) qAsk(qp.res.kind);
}
function mapClick(e) {
  const p = qAtMouse(e), near = qPlaces().filter((x) => x.k !== "star").map((x) => [Math.hypot(x.x - p.x, x.y - p.y) / p.u, x]).sort((a, b) => a[0] - b[0])[0];
  const hit = near && near[0] < 9 ? near[1].n : null;
  if (qp.adding) {
    qp.adding = false;
    saveZones([...Q.zones, hit ? { name: hit, place: hit, system: qp.system, r: 1, on: true } : { name: `Area at ${p.x.toFixed(0)}, ${p.y.toFixed(0)}`, system: qp.system, x: p.x, y: p.y, r: 2, on: true }]);
  } else if (hit && qp.mode === "around") { qp.goal = { system: qp.system, place: hit }; drawQuantum(); qAsk("around"); }
  else if (hit && qp.mode === "own") {
    let l = qp.legs.find((x) => !x.to);
    if (!l && qp.legs.length < 8) qp.legs.push(l = { to: "", left: "" });
    if (l) l.to = hit;
    drawQuantum();
  } else if (hit && qp.mode === "snare") { if (qp.snare.goal) snareFrom(hit); else qp.snare.goal = hit; qp.res = null; drawQuantum(); if (qp.snare.from.length) qAsk("snare"); }
  else if (hit) { qp.start = { place: hit }; const k = qp.res && qp.res.kind; qp.res = null; drawQuantum(); if (k) qAsk(k); }
  else if (qp.mode === "spot") pickSpot(p);
}

if (!PHONE) {
  const tab = $("#tab-quantum"), map = $("#q-map");
  map.addEventListener("wheel", (e) => { e.preventDefault(); qZoom(e.deltaY > 0 ? 1.2 : 1 / 1.2, qAtMouse(e)); }, { passive: false });
  map.addEventListener("pointerdown", (e) => { if (Q) { qDrag = { x: e.clientX, y: e.clientY, vx: qv.x, vy: qv.y, far: false }; map.setPointerCapture(e.pointerId); } });
  map.addEventListener("pointermove", (e) => {
    if (!qDrag) return;
    const dx = e.clientX - qDrag.x, dy = e.clientY - qDrag.y, u = qv.w / Math.min(map.clientWidth, map.clientHeight);
    if (!qDrag.far && Math.hypot(dx, dy) < 4) return;
    qDrag.far = true; qv.x = qDrag.vx - dx * u; qv.y = qDrag.vy + dy * u; drawMap();
  });
  map.addEventListener("pointercancel", () => { qDrag = null; });
  map.addEventListener("pointerup", (e) => { const d = qDrag; qDrag = null; if (d && !d.far) mapClick(e); });
  new ResizeObserver(() => { if (activeTab === "quantum") drawMap(); }).observe(map);
  tab.addEventListener("change", (e) => {
    const t = e.target, z = t.closest("[data-z]"), l = t.closest("[data-leg]"), again = qp.res && qp.res.kind;
    if (t.id === "q-system") {
      Object.assign(qp, { system: t.value, start: Q.here && Q.here.system === t.value ? { here: true } : { place: (qPlaces(t.value).find((p) => p.k === "gateway") || {}).n }, spot: null, res: null, goal: null, legs: [{ to: "", left: "" }], snare: { from: [], goal: "", left: "" }, lanes: null });
      qFit(); drawQuantum();
    } else if (t.id === "q-start") { const v = t.value; qp.start = v === "@here" ? { here: true } : v[0] === "@" ? { spot: +v.slice(1) } : { place: v }; qp.res = null; drawQuantum(); if (again) qAsk(again); }
    else if (t.id === "q-ship") { qp.ship = t.value; localStorage.setItem("scdl-q-ship", t.value); if (again) qAsk(again); }
    else if (t.id === "q-spot") { const p = t.value !== "" && Q.spots[+t.value]; if (p) pickSpot(p, p.name, +t.value); }
    else if (t.id === "q-gsys") { qp.goal = { system: t.value, place: "" }; drawQuantum(); }
    else if (t.id === "q-goal") { qp.goal = { system: $("#q-gsys").value, place: t.value }; drawQuantum(); if (t.value) qAsk("around"); }
    else if (t.id === "q-sgoal" || t.id === "q-sfrom" || t.id === "q-sleft") {
      if (t.id === "q-sgoal") { qp.snare.goal = t.value; qp.snare.from = qp.snare.from.filter((n) => n !== t.value); } else if (t.id === "q-sfrom") snareFrom(t.value); else qp.snare.left = t.value;
      qp.res = null; drawQuantum();
      if (qp.snare.goal && qp.snare.from.length) qAsk("snare");
    }
    else if (z && t.dataset.zf) saveZones(Q.zones.map((x, i) => (i === +z.dataset.z ? { ...x, [t.dataset.zf]: t.type === "checkbox" ? t.checked : +t.value || 1 } : x)));
    else if (l && t.dataset.lf) qp.legs[+l.dataset.leg][t.dataset.lf] = t.value;
    else if (t.id === "q-voice") localStorage.setItem("scdl-q-voice", t.checked ? "1" : "0");
  });
  tab.addEventListener("keydown", (e) => { if ((e.key === "Enter" || e.key === " ") && e.target.matches(".q-way")) { e.preventDefault(); e.target.click(); } });
  tab.addEventListener("click", async (e) => {
    const m = e.target.closest("[data-qm]"), w = e.target.closest("[data-way],[data-part]"), b = e.target.closest("[data-q]");
    if (m) { qp.mode = m.dataset.qm; qp.res = null; drawQuantum(); return; }
    if (w) { if (w.dataset.way) qp.sel = +w.dataset.way; else qp.picks[+w.dataset.part] = +w.dataset.pick; drawResults(); drawMap(); return; }
    if (!b) return;
    const k = b.dataset.q;
    if (k === "quiet" || k === "own" || k === "snare") qAsk(k);
    if (k === "sfdel") { qp.snare.from.splice(+b.dataset.i, 1); qp.res = null; drawQuantum(); if (qp.snare.from.length) qAsk("snare"); }
    if (k === "lanes") {
      const system = qp.system;
      qp.lanes = { busy: true }; drawQuantum();
      const r = await qPost({ do: "lanes", system });
      if (qp.system === system) { qp.lanes = r || { error: "SC DataLink didn't answer." }; drawQuantum(); const d = $("#q-form details"); if (d) d.open = true; }
    }
    if (k === "lane" || k === "laneall") {
      const L = qp.lanes.lanes, to = k === "lane" ? L[+b.dataset.i].to : b.dataset.to;
      qp.snare = { goal: to, from: k === "lane" ? [L[+b.dataset.i].from] : L.filter((x) => x.to === to).map((x) => x.from), left: "" };
      drawQuantum(); qAsk("snare");
    }
    if (k === "legadd") { qp.legs.push({ to: "", left: "" }); drawQuantum(); }
    if (k === "legdel") { qp.legs.splice(+b.closest("[data-leg]").dataset.leg, 1); drawQuantum(); }
    if (k === "zdel") saveZones(Q.zones.filter((_, i) => i !== +b.closest("[data-z]").dataset.z));
    if (k === "zadd") { qp.adding = true; toast("Click a place or an empty point on the map"); }
    if (k === "in" || k === "out") qZoom(k === "in" ? 1 / 1.5 : 1.5);
    if (k === "fit") { qFit(); drawMap(); }
    if (k === "copy") { try { await navigator.clipboard.writeText(qp.res.kind === "snare" ? snareText(qp.res.ways[qp.sel]) : planText(qPlan())); toast("Route copied"); } catch { toast("Couldn't copy", "warn"); } }
    if (k === "save" || k === "sdel") {
      let spots, name;
      if (k === "save") { const j = qPlan().at(-1), [x, y, z] = j.end; name = $("#q-name").value.trim() || `Spot near ${shortP(j.to)}`; spots = [...Q.spots, { name, system: j.system, x, y, z }]; }
      else { const i = +b.closest("[data-s]").dataset.s; spots = Q.spots.filter((_, n) => n !== i); if (qp.start.spot != null) qp.start = { place: qPlaces()[1].n }; if (qp.spot) qp.spot.i = null; }
      const r = await qPost({ do: "keep", spots });
      if (r && r.ok) { Q.spots = r.spots; if (name) toast(`Saved "${name}"`); drawQuantum(); }
    }
    if (k === "guide") startGuide();
    if (k === "gstop") { qg = null; saveGuide(); drawGuide(); }
    if (k === "gnext") nextStep();
    if (k === "gback" && qg && qg.i) { qg.i--; gMsg = ""; saveGuide(); drawGuide(); }
  });
}

// ------------------------------------------------------------------ the guide: counts you down to each stop
let qg = (() => { try { return JSON.parse(localStorage.getItem("scdl-q-guide")); } catch { return null; } })();
let gq = { on: false }, gMsg = "";
const saveGuide = () => localStorage.setItem("scdl-q-guide", JSON.stringify(qg));
const gSay = (t) => { if (localStorage.getItem("scdl-q-voice") !== "0") sayAlways(t); };
function startGuide() {
  const steps = qPlan();
  if (!steps) return;
  const bad = steps.find((j) => j.error || j.blocked);
  if (bad) { toast(bad.error || `${bad.blocked} is in the way of that jump`, "warn"); return; }
  qg = { steps, i: 0 };
  gMsg = ""; gq = { on: false }; saveGuide(); drawGuide();
  $("#q-guide").scrollIntoView({ block: "center", behavior: "smooth" });
}
function nextStep(msg = "") {
  if (!qg) return;
  qg.i++; gMsg = msg; gq = { on: false };
  if (qg.i >= qg.steps.length) { qg = null; gMsg = ""; toast("Route finished", "good"); gSay("Route finished"); }
  saveGuide(); drawGuide();
}
function drawGuide() {
  const el = $("#q-guide");
  el.hidden = !qg;
  if (!qg) return;
  const s = qg.steps[qg.i], prev = qg.steps[qg.i - 1], live = S && S.telemetry && S.telemetry.live;
  let big = "";
  if (gq.on && !gq.wrong) {
    big = s.left == null ? `<b class="q-count">${gmT(gq.last)}</b><span class="muted">to go, all the way</span>`
      : `<b class="q-count ${gq.secs != null && gq.secs < 12 ? "hot" : ""}">${gq.last <= s.left || (gq.secs != null && gq.secs <= 1) ? "STOP NOW" : `Stop in ${gq.secs == null ? "..." : gq.secs > 90 ? minT(gq.secs) : `${Math.ceil(gq.secs)} s`}`}</b><span class="muted">${gmT(gq.last)} left, stop at ${gmT(s.left)}</span>`;
  }
  html(el, `<div class="card-head"><h2>Step ${qg.i + 1} of ${qg.steps.length}</h2><span class="row"><label class="toggle"><input type="checkbox" id="q-voice" ${localStorage.getItem("scdl-q-voice") === "0" ? "" : "checked"}> say it out loud</label>
      <button class="small-btn ghost" data-q="gback" ${qg.i ? "" : "disabled"}>Back</button><button class="small-btn" data-q="gnext">Done, next</button><button class="small-btn ghost" data-q="gstop">End</button></span></div>
    ${prev && prev.system !== s.system ? `<p class="small">Take the jump point to ${esc(s.system)} first.</p>` : ""}<p class="q-now">${stepTxt(s)} <span class="muted small">(starts at ${gmT(s.shown)})</span></p>${big ? `<div class="q-live">${big}</div>` : ""}
    ${gMsg ? `<p class="small">${esc(gMsg)}</p>` : ""}${live ? "" : `<p class="small muted">Turn on the game's telemetry (Settings &gt; General &gt; Game telemetry) to be counted down to each stop. Without it, watch the distance on your quantum screen.</p>`}`);
}
// Called with every telemetry view (app.js). Reads the distance left; ending the jump is yours to do.
function quantumGuide(t) {
  if (!qg || PHONE) return;
  const sh = t && t.live && t.view && t.view.ship, q = sh && sh.qt, s = qg.steps[qg.i];
  if (q && q.state === "traveling" && q.km != null) {
    const gm = q.km / 1e6, now = performance.now();
    if (!gq.on) {
      gq = { on: true, t: now, last: gm, v: 0, said: 99, secs: null, wrong: Math.abs(gm - s.shown) > Math.max(0.6, s.shown * 0.06) };
      gMsg = gq.wrong ? `This jump starts at ${gmT(gm)}, but the plan expects ${gmT(s.shown)}. Is it the right place? Not counting down.` : "";
      if (gq.wrong) gSay("This isn't the planned jump");
    } else if (now - gq.t > 200) {
      const v = (gq.last - gm) / ((now - gq.t) / 1000);
      if (v > 0) gq.v = gq.v ? gq.v * 0.6 + v * 0.4 : v;
      gq.t = now; gq.last = gm;
    }
    gq.secs = gq.v > 0 && s.left != null ? (gm - s.left) / gq.v : null;
    if (!gq.wrong && gq.secs != null) {
      if (gq.secs <= 1 && gq.said > 0) { gq.said = 0; gSay("Stop now"); alarm(); }        // a second ahead: time to hear it and react
      else for (const n of [30, 10, 5]) if (gq.secs <= n + 0.4 && gq.secs > n - 3 && gq.said > n) { gq.said = n; gSay(n === 30 ? "Stop in thirty seconds" : String(n)); break; }
    }
    if (activeTab === "quantum" && visible()) drawGuide();
  } else if (gq.on) {
    const { last, wrong } = gq;
    gq = { on: false };
    if (wrong) drawGuide(); else stopped(last);
  }
}
async function stopped(left) {
  const s = qg.steps[qg.i];
  if (left - (s.left || 0) > Math.max(0.6, s.left == null ? s.shown * 0.02 : 0)) {          // ended early: same line, so the same stop still works
    s.shown = left;
    gMsg = s.left == null ? `The jump ended with ${gmT(left)} to go. Jump toward ${s.to} again.` : `Stopped early: ${gmT(left - s.left)} to go. Jump toward ${s.to} again and stop at the same distance.`;
    gSay("Stopped early"); saveGuide(); drawGuide();
    return;
  }
  if (s.left != null) { post("/api/school", { off: Math.abs(left - s.left) }); }        // On a dime (school.py)
  let n = qg.i + 1;
  while (n < qg.steps.length && qg.steps[n].system === s.system) n++;
  const rest = qg.steps.slice(qg.i + 1, n), off = Math.abs(left - (s.left || 0));
  if (s.left == null || !rest.length) { nextStep(); return; }
  const [x, y, z] = s.start, r = await qPost({ do: "after", system: s.system, start: { x, y, z }, done: { to: s.to, left: Math.max(0.01, left) }, rest: rest.map((j) => ({ to: j.to, left: j.left })), spot: qg.spot });
  if (!qg) return;
  if (!r || !r.ok || !r.jumps.length) { nextStep(); return; }
  r.jumps.forEach((j, i) => { qg.steps[qg.i + 1 + i] = { ...j, system: s.system }; });
  const nx = qg.steps[qg.i + 1];
  gSay(`Next: toward ${shortP(nx.to)}`);
  nextStep((off < 0.05 ? "Right on the mark." : `Stopped ${gmT(off)} off, so the next jump was worked out again.`) + (r.miss != null ? ` You'll land about ${gmT(r.miss)} from the spot.` : "")
    + (nx.blocked ? ` Careful: ${nx.blocked} is now in the way.` : ""));
}
