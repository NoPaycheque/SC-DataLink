// Dead drops (docs/quantum.md): hide a note at a spot in empty space and give someone the code. A plain script after
// quantum.js, on the Quantum tab. The spot is the one you picked on the map or saved, never where you are. The app sends a
// code to nobody: you copy it.
"use strict";
let dropTrail = [], dropCode = "", dropOpen = null, dropWord = "", dropFrom = "";
const dropSpot = () => qp.spot ? { system: qp.system, x: qp.spot.x, y: qp.spot.y, z: qp.spot.z || 0 } : null;
const dropPost = (b) => post("/api/drop", b);
function drawDrops() {
  if (PHONE || !Q) return;
  const sp = dropSpot(), at = sp ? `${sp.system} ${sp.x.toFixed(1)}, ${sp.y.toFixed(1)}` : "";
  if (dropFrom !== at) { dropFrom = at; html("#dr-spot", sp ? `Hidden at: <b>${esc(at)}</b>${qp.spot.name ? ` (${esc(qp.spot.name)})` : ""}` : "Pick a spot first: <b>Reach a spot</b>, then click the map."); $("#dr-add").disabled = $("#dr-make").disabled = !sp; }
  html("#dr-trail", dropTrail.length ? `<p class="small muted">Trail so far, in order:</p><ol class="small">${dropTrail.map((d, i) => `<li>${esc(d.title || "Dead drop")} (${esc(d.system)})${d.word ? ", locked" : ""} <button class="small-btn ghost" data-dr="del" data-i="${i}" aria-label="Remove drop ${i + 1}">✕</button></li>`).join("")}</ol>` : "");
  html("#dr-code", dropCode ? `<p class="small">Your code${dropTrail.length > 1 ? " (it opens the first drop; each note holds the next)" : ""}:</p><textarea readonly rows="3" aria-label="Drop code">${esc(dropCode)}</textarea><div class="row"><button class="primary small-btn" data-dr="copy">Copy</button><button class="small-btn ghost" data-dr="new">Start another</button></div>` : "");
  const o = dropOpen;
  html("#dr-found", !o ? "" : `<div class="q-way on">${o.clue ? `<p>“${esc(o.clue)}”</p>` : ""}${o.locked ? `<p class="small">It's locked. What's the word?</p><div class="row"><input id="dr-word" type="text" maxlength="60" aria-label="The word"><button class="primary small-btn" data-dr="unlock">Open</button></div>`
    : `<div class="q-way-h"><b>${esc(o.title)}</b><span class="muted small">${o.steps > 1 ? `drop ${o.step} of ${o.steps} · ` : ""}${esc(o.system)}</span></div>
      ${o.note != null ? `<p class="dr-note">${esc(o.note || "Nothing here but stars.")}</p>${o.next ? `<button class="primary small-btn" data-dr="next">Go to the next drop</button>` : o.steps > 1 ? `<p class="small">That was the last one.</p>` : ""}`
      : `<div class="row"><button class="primary small-btn" data-dr="go">Plan the way there</button><button class="small-btn" data-dr="there">I'm there: open the note</button></div>`}`}</div>`);
}
async function dropRead(there = false) {
  const r = await dropPost({ do: "read", code: $("#dr-in").value, word: dropWord, there });
  if (!r || !r.ok) { toast((r && r.error) || "That didn't work", "warn"); return; }
  dropOpen = r.drop; drawDrops();
}
function dropGo() {
  const o = dropOpen;
  if (qp.system !== o.system) { qp.system = o.system; qp.start = Q.here && Q.here.system === o.system ? { here: true } : { place: (qPlaces().find((p) => p.k === "gateway") || {}).n }; qFit(); }
  qp.mode = "spot"; pickSpot(o, o.title);
  $("#q-res").scrollIntoView({ block: "nearest", behavior: "smooth" });
}
// The guide got you to a planned spot: if that's the open drop, its note opens by itself.
function dropArrived(spot) {
  const o = dropOpen;
  if (spot && o && !o.locked && o.note == null && Math.hypot(spot.x - o.x, spot.y - o.y, (spot.z || 0) - o.z) < 0.6) { toast("You found it", "good"); dropRead(true); }
}
if (!PHONE) {
  $("#dr-card").addEventListener("click", async (e) => {
    const b = e.target.closest("[data-dr]"); if (!b) return;
    const k = b.dataset.dr, form = () => ({ title: $("#dr-title").value, clue: $("#dr-clue").value, note: $("#dr-note").value, word: $("#dr-lock").value, ...dropSpot() });
    const clear = () => { for (const id of ["title", "clue", "note", "lock"]) $("#dr-" + id).value = ""; };
    if (k === "add") { if (dropTrail.length >= 10) { toast("A trail can have 10 drops at most", "warn"); return; } dropTrail.push(form()); clear(); toast("Added. Pick the next spot on the map."); }
    if (k === "del") dropTrail.splice(+b.dataset.i, 1);
    if (k === "make") {
      const last = form(), typed = last.title || last.clue || last.note, steps = typed || !dropTrail.length ? [...dropTrail, last] : dropTrail;
      const r = await dropPost({ do: "make", steps });
      if (!r || !r.ok) { toast((r && r.error) || "That didn't work", "warn"); return; }
      dropTrail = steps; dropCode = r.code; clear();
    }
    if (k === "copy") { try { await navigator.clipboard.writeText(dropCode); toast("Code copied"); } catch { $("#dr-code textarea").select(); } }
    if (k === "new") { dropTrail = []; dropCode = ""; }
    if (k === "open") { dropWord = ""; dropRead(); return; }
    if (k === "unlock") { dropWord = $("#dr-word").value; dropRead(); return; }
    if (k === "there") { dropRead(true); return; }
    if (k === "go") dropGo();
    if (k === "next") { $("#dr-in").value = dropOpen.next; dropWord = ""; dropRead(); return; }
    drawDrops();
  });
}
