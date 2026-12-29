// The Reputation tab (docs/standing.md): your rank with each guild and faction, what the next one needs, and which contracts pay the most
// for it. A plain script after planets.js. The numbers are added up by the app from your own logs (/api/standing).
"use strict";
let sta = null, staAt = 0, staOpen = null;
async function renderStanding() {
  if (!sta || Date.now() - staAt > 30000) { staAt = Date.now(); sta = (await getJson("/api/standing")) || sta; }
  if (sta && !$("#tab-standing").contains(document.activeElement)) drawStanding();
  else if (sta && !$("#sta-list").innerHTML) drawStanding();
}
function staBar(r) {
  if (!r.ranks.length) return "";
  const lo = r.from, hi = r.next ? r.next[1] : r.v, p = r.top ? 100 : 100 * (r.v - lo) / Math.max(1, hi - lo);
  return `<span class="mfd-bar" style="display:block"><i style="width:${Math.max(2, Math.min(100, p))}%"></i></span>`;
}
const staTitle = (t) => t.replace(/\[(\w+?)(\|\w+)?\]/g, (_, w) => `[${w.replace(/([a-z])([A-Z])/g, "$1 $2").toLowerCase()}]`);
function staRow(r) {
  const open = staOpen === r.key, left = r.next ? r.next[1] - r.v : 0;
  const best = r.offers.find((o) => !o.lacks.length);
  return `<div class="card sta ${open ? "open" : ""}" data-sta="${esc(r.key)}"><button class="sta-h" aria-expanded="${open}"><span><b>${esc(r.n)}</b> <span class="muted small">${esc(r.what)}</span></span><span class="sta-rank">${esc(r.rank || (r.ranks.length ? "No rank yet" : ""))}</span></button>
    ${staBar(r)}<div class="small sta-n"><span>${r.typed ? "" : r.v ? "at least " : ""}<b>${fmtN(r.v)}</b> rep</span><span>${r.top ? "highest rank" : r.next ? `<b>${fmtN(left)}</b> more to ${esc(r.next[0])}${best ? `, about ${fmtN(Math.ceil(left / best.rep))} × ${esc(best.n.replace(/: \[.*$/, ""))}` : ""}` : ""}</span></div>
    ${open ? `<form class="row sta-set"><label>What the mobiGlas says <input type="number" min="0" max="10000000" value="${r.typed ? r.v : ""}" placeholder="${r.v}" style="width:130px"></label><button class="small-btn primary">Save</button>${r.typed ? `<button type="button" class="small-btn ghost" data-stax="1">Count from my logs again</button>` : ""}</form>
      ${r.ranks.length ? `<div class="small muted" style="margin:8px 0">${r.ranks.map((x) => `<span class="tag ${x[1] <= r.v ? "good" : ""}">${esc(x[0])} ${fmtN(x[1])}</span>`).join(" ")}</div>` : ""}
      ${r.offers.length ? `<table class="tbl"><thead><tr><th>What you can take now first, by rep</th><th class="num">Rep</th><th class="num">aUEC</th><th>Asks for</th><th>Where</th></tr></thead><tbody>${r.offers.map((o) => `<tr class="${o.lacks.length ? "muted" : ""}"><td>${esc(staTitle(o.n))}${o.bp ? ' <span class="tag good">blueprint</span>' : ""}${o.ill ? ' <span class="tag warn">illegal</span>' : ""}${o.also.map((x) => ` <span class="tag">+${fmtN(x[1])} ${esc(x[0])}</span>`).join("")}</td>
        <td class="num">${fmtN(o.rep)}</td><td class="num">${o.pay ? fmtN(o.pay) : "-"}</td><td class="small">${o.lacks.length ? o.lacks.map((q) => `<span class="lv-warn">${esc(q[2])} with ${esc(q[0])}, ${fmtN(q[3])} to go</span>`).join("<br>") : o.asks.length ? `<span class="lv-good">you qualify</span>` : "nothing"}</td><td class="small">${esc(o.sys.join(", ") || "-")}</td></tr>`).join("")}</tbody></table>${r.n_offers > r.offers.length ? `<p class="muted small">${r.offers.length} of ${r.n_offers} shown.</p>` : ""}` : ""}` : ""}</div>`;
}
function drawStanding() {
  const q = $("#sta-q").value.trim().toLowerCase(), all = $("#sta-all").checked;
  const L = sta.rows.filter((r) => (all || r.guild || r.v || r.typed) && (!q || r.n.toLowerCase().includes(q) || r.offers.some((o) => o.n.toLowerCase().includes(q))));
  const G = L.filter((r) => r.guild), F = L.filter((r) => !r.guild);
  html("#sta-list", `${G.length ? `<h3 class="muted small">GUILDS</h3><div class="sta-grid">${G.map(staRow).join("")}</div>` : ""}<h3 class="muted small">FACTIONS</h3>${F.length ? `<div class="sta-grid">${F.map(staRow).join("")}</div>` : `<div class="empty">Finish a contract, or tick <b>show all</b>.</div>`}`);
  $("#sta-src").textContent = `Ranks and rewards: Star Citizen Wiki, game ${String(sta.game_version).split("-")[0]}. The game doesn't write your reputation in its log, so this adds up the contracts in the logs you still have, since 4.8. Type in what your mobiGlas says and it counts on from there.`;
}
if (!PHONE) {
  $("#sta-q").oninput = drawStanding; $("#sta-all").onchange = drawStanding;
  $("#sta-list").addEventListener("click", async (e) => {
    const c = e.target.closest("[data-sta]"); if (!c) return;
    if (e.target.dataset.stax) { await post("/api/standing", { key: c.dataset.sta, value: null }); sta = null; document.activeElement.blur(); renderStanding(); return; }
    if (e.target.closest(".sta-h")) { staOpen = staOpen === c.dataset.sta ? null : c.dataset.sta; drawStanding(); }
  });
  $("#sta-list").addEventListener("submit", async (e) => {
    e.preventDefault();
    const c = e.target.closest("[data-sta]"), r = await post("/api/standing", { key: c.dataset.sta, value: e.target.querySelector("input").value });
    if (r && r.ok) { sta = null; document.activeElement.blur(); toast("Saved. New contracts count on from there.", "good"); renderStanding(); } else toast("Type in a number", "warn");
  });
}
