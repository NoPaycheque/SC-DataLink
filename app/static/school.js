// Beat your ghost, and flight school (docs/flight-school.md). A plain script after shipvoice.js. Your ghost is your own best
// landing in the ship you're flying (school.py). Shown while you come down; nothing here sends anything to the game.
"use strict";
let ghost = null, ghostFor = "", ghostRun = null;
async function ghostLoad(ship, place) {
  ghostFor = ship; ghost = null;
  const d = await getJson("/api/school?" + new URLSearchParams({ ship, place: place || "" }));
  if (ghostFor === ship) ghost = d && d.ghost;
}
// When the ghost was at this height, in seconds before its touchdown (negative), and how fast it was sinking.
function ghostAt(g, h) {
  const T = g.trace;
  for (let i = T.length - 1; i > 0; i--) {
    const [t1, h1, v1] = T[i], [t0, h0, v0] = T[i - 1];
    if (h0 != null && h1 != null && h0 >= h && h1 <= h) { const k = h0 === h1 ? 0 : (h0 - h) / (h0 - h1); return { t: t0 + (t1 - t0) * k, vsi: (v0 ?? 0) + ((v1 ?? 0) - (v0 ?? 0)) * k }; }
  }
  return h < (T.at(-1)[1] ?? 0) ? { t: 0, vsi: T.at(-1)[2] ?? 0 } : null;
}
function ghostHeight(g, t) {
  const T = g.trace;
  if (t >= 0) return 0;
  for (let i = 1; i < T.length; i++) if (T[i][0] >= t) { const [t0, h0] = T[i - 1], [t1, h1] = T[i]; return h0 + (h1 - h0) * ((t - t0) / Math.max(0.01, t1 - t0)); }
  return 0;
}
function ghostTick(T) {
  const v = T && T.live && T.view, sh = v && v.ship, now = performance.now() / 1000;
  if (!sh || PHONE) { ghostRun = null; ghostDraw(null); return; }
  if (sh.landed || sh.ralt == null || sh.ralt > 400) { if (ghostRun) { ghostRun = null; ghostDraw(null); } if (sh.landed) ghostFor = ""; return; }
  if (ghostFor !== sh.name && !sh.landed) ghostLoad(sh.name, v.me && (v.me.where || []).at(-1));
  if (!ghost || ghost.ship !== sh.name) { ghostDraw(null); return; }
  const top = Math.min(150, ghost.trace[0][1]);
  if (sh.ralt > top) { ghostRun = { t: now }; ghostDraw(null); return; }
  if (!ghostRun) return;                                              // you took off from under it: no fair comparison
  const start = ghostAt(ghost, top), here = ghostAt(ghost, sh.ralt);
  if (!start || !here) return;
  const mine = now - ghostRun.t, then = here.t - start.t, behind = mine - then;
  ghostDraw({ top, h: sh.ralt, gh: ghostHeight(ghost, start.t + mine), behind, sink: -(sh.vsi ?? 0) - Math.max(0, -here.vsi) });
}
function ghostDraw(x) {
  const el = $("#sh-ghost");
  if (!el || (el.hidden && !x)) return;
  el.hidden = !x;
  if (!x || activeTab !== "ship" || !visible()) return;
  const y = (h) => 100 - Math.max(0, Math.min(100, 100 * h / x.top)), a = Math.abs(x.behind).toFixed(1), s = Math.abs(x.sink).toFixed(1);
  html(el, `<div class="gh-rail" aria-hidden="true"><i class="gh-me" style="top:${y(x.h).toFixed(1)}%"></i><i class="gh-it" style="top:${y(x.gh).toFixed(1)}%"></i></div>
    <div><div class="label">YOUR GHOST: ${ghost.grade}, ${ghost.sink} m/s</div>
      <div class="gh-big ${x.behind <= 0 ? "lv-good" : ""}">${a} s ${x.behind <= 0 ? "ahead" : "behind"}</div>
      <div class="${x.sink > 0.7 ? "lv-warn" : "lv-good"}">${s < 0.3 ? "same descent" : `coming down ${s} m/s ${x.sink > 0 ? "faster" : "slower"}`}</div></div>`);
}
function onMedal(e) {
  const m = JSON.parse(e.data);
  toast(`${m.medal[0].toUpperCase() + m.medal.slice(1)} medal: ${m.title}, ${m.value}${m.unit ? " " + m.unit : ""}`, "good");
  if (S && S.settings.tm_voice) say(`${m.medal} medal. ${m.title}.`);
  schoolAt = 0;
}
// After a landing: how it compared (live.js calls this).
const ghostWord = (x) => (!x.vs ? "" : x.vs.beat ? ` You beat your ghost by ${Math.abs(x.vs.sink).toFixed(1)} m/s.` : ` Your ghost keeps its ${x.vs.grade}.`);

// ------------------------------------------------------------------ flight school (Career > Flight school)
let schoolAt = 0;
async function renderSchool() {
  if (Date.now() - schoolAt < 5000) return;
  schoolAt = Date.now();
  const d = await getJson("/api/school");
  if (!d) return;
  html("#school", d.drills.map((x) => {
    const word = (v) => (x.id === "streak" ? "BAS"[v - 1] : `${v}${x.unit ? " " + (v === 1 && x.unit === "times" ? "time" : x.unit) : ""}`);
    return `<div class="card drill ${x.medal || ""}"><div class="card-head"><h2>${esc(x.title)}</h2><span class="medal ${x.medal || "none"}">${x.medal || "no medal"}</span></div><p>${esc(x.what)}</p>
      <div class="row marks">${["bronze", "silver", "gold"].map((m, i) => `<span class="mark ${m} ${x.medal && ["bronze", "silver", "gold"].indexOf(x.medal) >= i ? "got" : ""}">${m} ${word(x.marks[i])}</span>`).join("")}</div>
      <p class="small muted">${x.best ? `Your best: <b>${word(x.best.value)}</b>${x.best.ship ? ` in the ${esc(x.best.ship)}` : ""}, ${dLocal(x.best.t)}` : "Not done yet."}</p></div>`;
  }).join(""));
}
