// The Industry, Career and Blueprints tabs (docs/industry.md, docs/career.md). A plain script after live.js: it uses
// app.js's helpers. Data comes from this app only; UEX's prices are fetched by the app when a page that shows them opens.
"use strict";
const getJson = async (u) => { try { return await (await fetch(u)).json(); } catch { return null; } };
const hrs = (h) => (h == null ? "-" : h >= 10 ? `${Math.round(h)} h` : `${h} h`);
const leftTxt = (s) => (s <= 0 ? "done" : s >= 86400 ? `${Math.floor(s / 86400)}d ${Math.floor(s / 3600) % 24}h` : s >= 3600 ? `${Math.floor(s / 3600)}h ${String(Math.floor(s / 60) % 60).padStart(2, "0")}m` : `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`);

// ================================================================== Industry
let ind = null, indAt = 0, trade = null, itemsD = null, gear = null, rock = null;
const indSub = () => localStorage.getItem("sub-industry") || "haul";
async function loadIndustry() {
  indAt = Date.now();
  const q = new URLSearchParams({ start: $("#haul-start").value, scu: $("#haul-scu").value });
  ind = await getJson("/api/industry?" + q); drawIndustry();
}
function renderIndustry() {
  if (Date.now() - indAt > 5000) loadIndustry(); else drawIndustry();
  const s = indSub();
  if (s === "trade" && !trade) { trade = {}; loadTrades(); }
  if (s === "trade" && !myRuns) loadRuns();
  if (s === "items" && !itemsD) loadItems();
  if (s === "gear" && !gear) loadGear(false);
}
const amount = (x) => (x.scu ? `${fmtN(x.scu)} SCU ` : x.count ? `${fmtN(x.count)}× ` : "");
function drawIndustry() {
  const d = ind; if (!d) return;
  if (document.activeElement !== $("#haul-scu")) $("#haul-scu").placeholder = d.plan.capacity ? `${d.plan.capacity} (${d.ship || "your ship"})` : "any";
  html("#place-list", d.places.map((p) => `<option value="${esc(p)}">`).join(""));
  html("#haul-note", d.plan.over ? `<div class="note small bad-text">At one point this is more than your ship holds. Drop something off first, or split it into two runs.</div>` : d.plan.cyclic ? `<div class="note small">Some pickups and drop-offs depend on each other, so the order is a guess.</div>` : "");
  html("#haul-plan", d.plan.stops.length ? d.plan.stops.map((s, i) => `<li><span class="n">${i + 1}</span><div class="grow"><b>${esc(s.place)}</b> <span class="muted small">${esc([s.body, s.system].filter(Boolean).join(" · "))}</span>
      ${s.load.map((x) => `<div class="small">Load ${amount(x)}${esc(x.item)}</div>`).join("")}${s.drop.map((x) => `<div class="small lv-good">Drop off ${amount(x)}${esc(x.item)}</div>`).join("")}</div>
      <span class="muted small">${s.aboard ? `${fmtN(s.aboard)} SCU aboard after` : "empty after"}</span></li>`).join("")
    : `<li class="empty">Nothing to haul. Accept a delivery contract, or add your own cargo below.</li>`);
  table("#haul-lots", ["Cargo", "SCU#", "From", "To", "Contract", ""], d.lots.map((x) => `<tr data-lot="${esc(x.id)}" class="${x.done ? "muted" : ""}"><td>${x.count ? `${fmtN(x.count)}× ` : ""}${esc(x.item)}</td>
      <td class="num"><input type="number" min="0" data-lf="scu" value="${x.scu ?? ""}" style="width:70px" aria-label="SCU"></td><td><input list="place-list" data-lf="from" value="${esc(x.from || "")}" placeholder="already aboard" aria-label="Pickup"></td><td>${esc(x.to)}</td>
      <td class="small muted">${esc(x.contract || "")}</td><td class="nowrap"><label class="toggle"><input type="checkbox" data-lf="done" ${x.done ? "checked" : ""}> done</label> <button class="small-btn ghost" data-lf="hide">Hide</button></td></tr>`),
    "Open delivery contracts from your log show up here.");
  const now = Date.now() / 1000;
  table("#timer-list", ["What", "Where", "Left#", "Ready at", ""], (S.timers || d.timers).map((t) => { const p = Math.min(100, 100 * (now - t.start) / Math.max(1, t.ends - t.start));
    return `<tr><td><span class="tag">${esc(t.kind)}</span> ${esc(t.label)}</td><td class="small muted">${esc(t.place)}</td><td class="num ${t.ends <= now ? "lv-good" : ""}" data-left="${t.ends}">${leftTxt(t.ends - now)}</td>
      <td class="small">${dLocal(t.ends * 1000)}<div class="mfd-bar"><i style="width:${p}%"></i></div></td><td><button class="small-btn ghost" data-tdel="${esc(t.id)}">Remove</button></td></tr>`; }), "No timers. Add one for a refinery job or a rental.");
  const bal = d.balance;
  html("#goal-now", d.goal ? (bal == null ? "Waiting for your balance (telemetry or the mobiGlas)." : bal >= d.goal ? `<b class="lv-good">You can afford it.</b>` : `<span class="priv">${fmtN(d.goal - bal)}</span> aUEC to go
      <div class="mfd-bar"><i style="width:${100 * bal / d.goal}%"></i></div>`) : "Set an amount to see how far you are.");
  if (document.activeElement !== $("#goal-amt")) $("#goal-amt").value = d.goal || "";
}
async function indAct(body) { const r = await post("/api/industry", body); if (r && !r.ok) toast(r.error, "warn"); await loadIndustry(); return r && r.ok; }
setInterval(() => { if (view() === "industry" && visible()) $$("[data-left]").forEach((el) => { const s = +el.dataset.left - Date.now() / 1000; el.textContent = leftTxt(s); el.classList.toggle("lv-good", s <= 0); }); }, 1000);

async function loadTrade() {
  html("#trade-msg", "Asking UEX for prices...");
  const q = new URLSearchParams({ scu: $("#tr-scu").value || "46", budget: $("#tr-budget").value, system: $("#tr-sys").value, start: $("#tr-start").value,
    same: $("#tr-same").checked ? "1" : "", illegal: $("#tr-ill").checked ? "1" : "" });
  trade = await getJson("/api/trade?" + q);
  if (!trade || !trade.ok) { html("#trade-msg", `<span class="bad-text">${esc((trade && trade.error) || "No answer")}</span>`); return; }
  html("#trade-msg", `Prices from <a href="https://uexcorp.space" target="_blank" rel="noopener noreferrer">UEX Corp</a>, reported by players. Fetched ${ago(trade.at * 1000)}.${trade.error ? ` <span class="lv-warn">${esc(trade.error)}, showing the last prices.</span>` : ""}`);
  const sys = $("#tr-sys"), cur = sys.value;
  html(sys, `<option value="">Any system</option>` + trade.systems.map((s) => `<option>${esc(s)}</option>`).join("")); sys.value = cur;
  const stop = (t) => `${esc(t[0])}<div class="small muted">${esc([t[2], t[1]].filter(Boolean).join(" · "))}</div>`;
  table("#trade-list", ["Cargo", "Buy at", "Sell at", "SCU#", "You pay#", "Profit#", "Return#", "Price age"], trade.routes.map((r) => `<tr><td><b>${esc(r.item)}</b></td><td>${stop(r.from)}</td><td>${stop(r.to)}${r.jump ? ' <span class="tag warn">other system</span>' : ""}</td>
      <td class="num">${fmtN(r.scu)}</td><td class="num">${fmtN(r.cost)}</td><td class="num lv-good"><b>${fmtN(r.profit)}</b></td><td class="num">${r.roi}%</td><td class="small muted">${ago(r.at * 1000)}</td></tr>`), "Nothing fits those limits.");
}
let tradeMode = localStorage.getItem("scdl-trade-mode") || "one", myRuns = null;
async function loadRounds() {
  html("#trade-msg", "Asking UEX for prices...");
  const q = new URLSearchParams({ scu: $("#tr-scu").value || "46", budget: $("#tr-budget").value, system: $("#tr-sys").value, start: $("#tr-start").value, same: $("#tr-same").checked ? "1" : "", illegal: $("#tr-ill").checked ? "1" : "" });
  const d = await getJson("/api/trade_rounds?" + q);
  if (!d || !d.ok) { html("#trade-msg", `<span class="bad-text">${esc((d && d.error) || "No answer")}</span>`); return; }
  html("#trade-msg", `Two places that each sell what the other buys. Prices from <a href="https://uexcorp.space" target="_blank" rel="noopener noreferrer">UEX Corp</a>, fetched ${ago(d.at * 1000)}.${d.error ? ` <span class="lv-warn">${esc(d.error)}, showing the last prices.</span>` : ""}`);
  const stop = (t) => `${esc(t[0])}<div class="small muted">${esc([t[2], t[1]].filter(Boolean).join(" · "))}</div>`, leg = (l) => `<b>${esc(l.item)}</b><div class="small muted">${fmtN(l.scu)} SCU for ${fmtN(l.cost)}, +${fmtN(l.profit)}</div>`;
  table("#trade-list", ["Start", "Carry there", "Other end", "Carry back", "You need#", "Both ways#"], d.trips.map((r) => `<tr><td>${stop(r.from)}</td><td>${leg(r.go)}</td><td>${stop(r.to)}${r.jump ? ' <span class="tag warn">other system</span>' : ""}</td><td>${leg(r.back)}</td><td class="num">${fmtN(r.cost)}</td><td class="num lv-good"><b>${fmtN(r.profit)}</b></td></tr>`), "No pair of places pays both ways within those limits.");
}
const loadTrades = () => (tradeMode === "round" ? loadRounds() : loadTrade());
async function loadRuns() {
  const d = myRuns = await getJson("/api/trade_runs"); if (!d) return;
  html("#runs-sum", d.runs.length || d.hold.length ? `<div class="tiles">${tileHtml("Trade profit", `<span class="priv">${fmtN(d.profit)}</span>`, `${fmtN(d.n)} run${d.n === 1 ? "" : "s"}`)}${d.per_hour != null ? tileHtml("An hour", `<span class="priv">${fmtN(d.per_hour)}</span>`, "from buying to selling") : ""}${tileHtml("Sold without buying", `<span class="priv">${fmtN(d.found)}</span>`, "mined, salvaged or found")}${d.hold.length ? tile("Not sold yet", fmtN(d.hold.reduce((a, h) => a + h.left, 0)) + " SCU", d.hold.map((h) => h.name).slice(0, 3).join(", ")) : ""}</div>
    ${d.best.length ? `<p class="small">Best so far: ${d.best.slice(0, 3).map((b) => `<b>${esc(b.name)}</b> ${esc(b.from)} to ${esc(b.to)} (<span class="priv">${fmtN(b.profit)}</span> in ${b.n})`).join(", ")}.</p>` : ""}` : "");
  table("#runs-list", ["When", "Cargo", "SCU#", "From", "To", "Paid#", "Sold for#", "Profit#"], d.runs.map((r) => `<tr><td class="small">${dLocal(r.ts)}</td><td>${esc(r.name)}${r.sure ? "" : ' <span class="tag" title="The game logs what you asked the counter for, not its answer, and your balance wasn\'t read around then">unconfirmed</span>'}</td><td class="num">${fmtN(r.scu)}</td><td class="small">${esc(r.from || "-")}</td><td class="small">${esc(r.to || "-")}</td>
      <td class="num priv">${r.cost == null ? "-" : fmtN(r.cost)}</td><td class="num priv">${fmtN(r.sold)}</td><td class="num priv ${r.profit == null ? "muted" : r.profit < 0 ? "lv-bad" : "lv-good"}">${r.profit == null ? "found" : fmtN(r.profit)}</td></tr>`), "Buy and sell cargo at a commodity counter and your runs show up here.");
}
async function loadItems() { html("#items-note", "Reading your logs..."); itemsD = await getJson("/api/items"); drawItems(); }
function drawItems() {
  const d = itemsD; if (!d) return;
  const q = $("#items-q").value.trim().toLowerCase();
  const hit = d.places.map((p) => ({ ...p, items: p.items.filter((i) => !q || (i.name + " " + p.name).toLowerCase().includes(q)) })).filter((p) => p.items.length);
  html("#items-note", `${fmtN(d.total)} kinds of item in ${d.places.length} places, ${d.total ? `from what you moved${d.patch ? ` in patch ${esc(d.patch)}` : ""} since ${dLocal(d.since || d.first)}` : `moved so far${d.patch ? ` in patch ${esc(d.patch)}` : ""}`}. A new patch puts everything in one place, usually your home, so what you haven't touched since isn't listed. Things sold at a kiosk still are. ${esc(d.scan)}.`);
  html("#items-list", hit.length ? hit.map((p) => `<details class="item-place" ${q || hit.length < 4 ? "open" : ""}><summary><b>${esc(p.name)}</b> <span class="muted small">${p.items.length} kinds · last moved ${dLocal(p.last)}</span></summary>
      <div class="item-grid">${p.items.map((i) => `<span title="last moved ${esc(dLocal(i.last))}">${i.n > 1 ? `<b>${fmtN(i.n)}×</b> ` : ""}${esc(i.name)}</span>`).join("")}</div></details>`).join("") : `<div class="empty">Nothing found.</div>`);
}
async function loadGear(prices) {
  if (prices) html("#gear-note", "Asking UEX where it's cheapest...");
  gear = await getJson("/api/regear" + (prices ? "?prices=1" : "")); const d = gear; if (!d) return;
  html("#gear-note", !d.items.length ? "Nothing yet: this fills in from your log after you spawn or die." : `${d.from === "death" ? `What was on you when you died ${dLocal(d.ts)}.` : "What you have on now. After a death this shows what you lost."}
    ${d.total ? ` About <b class="priv">${fmtN(d.total)}</b> aUEC to replace${d.missing ? `, ${d.missing} without a known price` : ""}.` : ""}${d.error ? ` <span class="lv-warn">${esc(d.error)}</span>` : ""}`);
  table("#gear-list", ["Item", "Qty#", "Cheapest shop", "Price#", "You paid#"], d.items.map((i) => `<tr><td>${esc(i.name)}</td><td class="num">${i.n}</td><td>${i.shop ? esc(i.shop[1]) : `<span class="muted">${prices ? "not sold, or listed under another name" : "-"}</span>`}</td>
      <td class="num">${i.shop ? fmtN(i.shop[0]) : "-"}</td><td class="num muted">${i.paid ? fmtN(i.paid) : "-"}</td></tr>`), "Nothing yet.");
}
async function loadRock() {
  rock = await getJson(`/api/rock?mass=${encodeURIComponent($("#rock-mass").value)}&res=${encodeURIComponent($("#rock-res").value)}`);
  if (!rock || !rock.ok) { html("#rock-note", esc((rock && rock.error) || "")); return; }
  const sizes = {}; for (const l of rock.lasers) (sizes[l.size] = sizes[l.size] || []).push(l);
  html("#rock-note", "Power needed is the community's rule of thumb (mass ÷ (1 − resistance) ÷ 5); the game doesn't publish the real one. Leave yourself some room.");
  table("#rock-list", ["Laser head", "Size", "Needs#", "Has#", "Load", "Verdict"], Object.values(sizes).flat().map((l) => `<tr><td>${esc(l.name)}</td><td>S${l.size ?? "?"}</td><td class="num">${fmtN(l.need)}</td><td class="num">${fmtN(l.power)}</td>
      <td><span class="mfd-bar" style="min-width:90px;display:block"><i style="width:${Math.min(100, l.pct)}%"></i></span></td><td class="${l.heads === 1 ? "lv-good" : l.heads ? "lv-warn" : "lv-bad"}">${l.heads === 1 ? "Breaks it" : l.heads ? `Needs ${l.heads} of these together` : "Too tough"}</td></tr>`), "");
  html("#rock-mods", rock.modules.filter((m) => m.pw || (m.mod && m.mod.resistance)).map((m) => `<span class="tag" title="${esc(m.act || "")}">${esc(m.n)}: ${[m.pw ? `power ${m.pw > 0 ? "+" : ""}${Math.round(m.pw * 100)}%` : "", m.mod.resistance ? `resistance ${m.mod.resistance > 0 ? "+" : ""}${m.mod.resistance}%` : ""].filter(Boolean).join(", ")}</span>`).join(" "));
}
initSubtabs("industry", "haul");
$('[data-subtabs="industry"]').addEventListener("click", () => renderIndustry());
$("#haul-start").onchange = $("#haul-scu").onchange = loadIndustry;
$("#haul-lots").addEventListener("change", (e) => { const r = e.target.closest("[data-lot]"), f = e.target.dataset.lf; if (r && f) indAct({ action: "lot_fix", id: r.dataset.lot, [f]: f === "done" ? e.target.checked : e.target.value }); });
$("#haul-lots").addEventListener("click", (e) => { if (e.target.dataset.lf === "hide") indAct({ action: "lot_fix", id: e.target.closest("[data-lot]").dataset.lot, hide: true }); });
$("#lot-add").onsubmit = async (e) => { e.preventDefault(); if (await indAct({ action: "lot_add", item: $("#lot-item").value, scu: $("#lot-scu").value, from: $("#lot-from").value, to: $("#lot-to").value })) e.target.reset(); };
$("#timer-add").onsubmit = async (e) => {
  e.preventDefault();
  const m = (+$("#ti-d").value || 0) * 1440 + (+$("#ti-h").value || 0) * 60 + (+$("#ti-m").value || 0);
  if (await indAct({ action: "timer_add", kind: $("#ti-kind").value, label: $("#ti-label").value, place: $("#ti-place").value, minutes: m })) { S.timers = ind.timers; drawIndustry(); e.target.reset(); }
};
$("#timer-list").addEventListener("click", async (e) => { const id = e.target.dataset.tdel; if (id && await indAct({ action: "timer_del", id })) { S.timers = ind.timers; drawIndustry(); } });
$("#goal-amt").onchange = (e) => indAct({ action: "goal", amount: e.target.value });
$("#trade-form").onsubmit = (e) => { e.preventDefault(); loadTrades(); loadRuns(); };
const tradeChips = () => $$("[data-tm]").forEach((b) => b.classList.toggle("on", b.dataset.tm === tradeMode));
$("#trade-mode").onclick = (e) => { const m = e.target.dataset.tm; if (!m) return; tradeMode = m; localStorage.setItem("scdl-trade-mode", m); tradeChips(); html("#trade-list", ""); loadTrades(); };
tradeChips();
$("#items-q").oninput = drawItems;
$("#items-wipe").onclick = async () => { await indAct({ action: "items_since", now: !(itemsD && itemsD.since) }); await loadItems(); };
$("#gear-prices").onclick = () => loadGear(true);
$("#rock-form").onsubmit = (e) => { e.preventDefault(); loadRock(); };

// ================================================================== Career
let car = null, carAt = 0, recapD = null;
const GRADE_LV = { S: "lv-good", A: "lv-good", B: "lv-good", C: "lv-warn", D: "lv-bad" };
async function renderCareer() {
  if (Date.now() - carAt > 30000) { carAt = Date.now(); [car, recapD] = await Promise.all([getJson("/api/career"), getJson("/api/recap")]); }
  drawCareer();
}
function drawCareer() {
  const d = car; if (!d || view() !== "career") return;
  const c = d.counts, max = Math.max(0.1, ...d.by_day.map((x) => x[1]));
  html("#car-tiles", [tile("Time on servers", hrs(d.hours), `${d.days} days, ${fmtN(d.sessions)} visits`), tile("Longest visit", hrs(d.longest_h)), tile("Contracts done", fmtN(c.contracts_done || 0), `${fmtN(c.contracts_failed || 0)} failed`),
    tile("Quantum jumps", fmtN(c.jumps || 0)), tile("Deaths", fmtN(c.deaths || 0), `downed ${fmtN(c.downed || 0)} times`), tile("Blueprints", fmtN(c.blueprints || 0)), tile("Reputation", `+${fmtN(c.rep || 0)}`, "from contracts")].join(""));
  html("#car-days", `<div class="days">${d.by_day.slice(-60).map(([day, h]) => `<i style="height:${Math.max(3, 100 * h / max)}%" title="${esc(day)}: ${h} h"></i>`).join("")}</div><div class="small muted">Hours a day on a server, the last ${Math.min(60, d.by_day.length)} days you played. ${fmtN(d.logs)} logs since ${dLocal(d.since)}.</div>`);
  table("#car-ships", ["Ship", "Hours#", "Flights#", "Jumps#", "Kills#", "Lost#", "Last flown"], d.ships.map((s) => `<tr><td>${esc(s.ship)}</td><td class="num">${s.hours}</td><td class="num">${s.sessions}</td><td class="num">${s.qt}</td><td class="num">${s.kills}</td><td class="num">${s.lost}</td><td class="small">${dLocal(s.last)}</td></tr>`), "No flights yet.");
  const top = Math.max(1, ...d.places.map((x) => x[1]), 1);
  table("#car-places", ["Place", "Storage opened#", ""], d.places.map(([p, n]) => `<tr><td>${esc(p)}</td><td class="num">${fmtN(n)}</td><td>${bar(100 * n / top)}</td></tr>`), "");
  table("#car-jobs", ["Kind of contract", "Done#"], d.givers.map(([g, n]) => `<tr><td>${esc(g)}</td><td class="num">${n}</td></tr>`), "");
  table("#car-worth", ["Ship", "Came in#", "Claims and repairs#", "Net#", "Per hour#"], d.worth.map((w) => `<tr><td>${esc(w.ship)}</td><td class="num priv">${fmtN(w.income)}</td><td class="num priv">${fmtN(w.cost)}</td>
      <td class="num priv ${w.net < 0 ? "lv-bad" : "lv-good"}">${fmtN(w.net)}</td><td class="num priv">${w.per_hour == null ? "-" : fmtN(w.per_hour)}</td></tr>`), "Needs your balance: turn on the game's telemetry, or let the app read the mobiGlas.");
  renderSchool();
  // landings
  const L = d.landings, last = d.last_landing, order = "SABCD";
  html("#land-tiles", [...order].map((g) => tile(g, fmtN(L.filter((x) => x.grade === g).length), { S: "1 m/s or less", A: "up to 2", B: "up to 4", C: "up to 7", D: "harder, or gear up" }[g])).join(""));
  html("#land-last", last ? `<div class="land-card"><div class="grade ${GRADE_LV[last.grade]}">${last.grade}</div><div class="grow"><b>${esc(last.ship || "")}</b> ${last.place ? `at ${esc(last.place)}` : ""}<div class="muted small">${last.sink} m/s down, ${last.slide} m/s sideways${last.gear ? "" : ", gear up"} · ${dLocal(last.t)}</div>${landTrace(last.trace)}</div></div>`
    : `<div class="empty">Your next landing with the game's telemetry on is graded here.</div>`);
  table("#land-list", ["When", "Grade", "Ship", "Where", "Down#", "Sideways#"], L.map((x) => `<tr><td class="small">${dLocal(x.t)}</td><td class="${GRADE_LV[x.grade]}"><b>${x.grade}</b></td><td>${esc(x.ship || "")}</td><td>${esc(x.place || "")}</td><td class="num">${x.sink} m/s</td><td class="num">${x.slide} m/s</td></tr>`), "No landings yet.");
  // deaths
  const P = d.patterns;
  html("#death-pat", P.lines.length ? `<ul class="plain">${P.lines.map((l) => `<li>${esc(l)}</li>`).join("")}</ul>` : `<div class="empty">Patterns show up after ${P.need} deaths with the telemetry on. So far: ${P.n}.</div>`);
  table("#death-cards", ["When", "What your last seconds show", "Ship", "Where"], d.cards.map((x) => `<tr><td class="small">${dLocal(x.t)}</td><td>${x.clues.map(esc).join("<br>")}</td><td>${esc(x.ship || "on foot")}</td><td>${esc(x.place || "")}</td></tr>`), "Kept from now on, on this PC only.");
  // problems
  html("#prob-list", d.problems.length ? d.problems.map((p) => `<div class="prob ${p.known ? "" : "unk"}"><div class="card-head"><b>${esc(p.title)}</b><span class="muted small">${dLocal(p.ts)}</span></div><div>${esc(p.why)}</div><ul class="plain small">${p.tips.map((t) => `<li>${esc(t)}</li>`).join("")}</ul>
      <div class="muted small">${esc([p.ship, p.place, p.minutes != null ? `${p.minutes} min after joining` : "", p.detail].filter(Boolean).join(" · "))}</div><button class="small-btn ghost" data-draft="${esc(p.ts)}">Copy a bug report</button></div>`).join("") : `<div class="empty">No crashes or lost connections in your logs.</div>`);
  table("#mark-list", ["When", "Note", "Ship", "Server"], d.marks.map((m) => `<tr><td class="small">${dLocal(m.t)}</td><td>${esc(m.note)}</td><td>${esc(m.ship || "")}</td><td class="small muted">${esc(m.server || "")}</td></tr>`), "Nothing marked.");
  drawRecap();
}
function landTrace(T) {
  const P = (T || []).filter((p) => p[1] != null); if (P.length < 3) return "";
  const W = 420, H = 70, t0 = P[0][0], top = Math.max(...P.map((p) => p[1]), 1), x = (t) => ((t - t0) / -t0) * W, y = (h) => H - 3 - (h / top) * (H - 8);
  return `<svg class="land-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="Height over the last ${Math.round(-t0)} seconds"><path d="M${P.map((p) => `${x(p[0]).toFixed(1)},${y(p[1]).toFixed(1)}`).join("L")}" fill="none" stroke="var(--series)" stroke-width="2"/><text x="2" y="12">${Math.round(top)} m</text></svg>`;
}
function recapText() {
  const r = recapD, c = r.counts;
  return [`Star Citizen session, ${new Date(r.start).toLocaleDateString()}`, `${Math.floor(r.minutes / 60)}h ${r.minutes % 60}m on servers${r.ships.length ? ` in ${r.ships.map((s) => s[0]).join(", ")}` : ""}`,
    `${c.contracts_done || 0} contracts done, ${c.jumps || 0} jumps, ${r.kills} ships destroyed, ${c.deaths || 0} deaths`, r.blueprints.length ? `Blueprints: ${r.blueprints.join(", ")}` : "", r.best ? `Best landing: ${r.best.grade} (${r.best.sink} m/s) in the ${r.best.ship}` : ""].filter(Boolean).join("\n");
}
function drawRecap() {
  const r = recapD; if (!r) return; const c = r.counts;
  $("#recap").classList.remove("muted");
  html("#recap", `<div class="tiles">${[tile("On servers", `${Math.floor(r.minutes / 60)}h ${String(r.minutes % 60).padStart(2, "0")}m`, r.start ? `since ${dLocal(r.start)}` : ""), tileHtml("Money", `<span class="priv">${r.net >= 0 ? "+" : ""}${fmtN(r.net)}</span>`, `<span class="priv">${fmtN(r.income)} in, ${fmtN(r.spent)} out</span>`),
    tile("Contracts", fmtN(c.contracts_done || 0), `${c.contracts_failed || 0} failed`), tile("Ships destroyed", fmtN(r.kills)), tile("Deaths", fmtN(c.deaths || 0), r.deaths.flat().slice(0, 1).join("")), tile("Jumps", fmtN(c.jumps || 0)),
    tileHtml("Best landing", r.best ? `<span class="${GRADE_LV[r.best.grade]}">${r.best.grade}</span>` : "-", r.best ? `${r.best.sink} m/s, ${esc(r.best.ship)}` : `${r.landings} landings`)].join("")}</div>
    ${r.ships.length ? `<p class="small">Flew ${r.ships.map(([s, m]) => `<b>${esc(s)}</b> ${m} min`).join(", ")}.</p>` : ""}${r.blueprints.length ? `<p class="small">New blueprints: ${r.blueprints.map(esc).join(", ")}.</p>` : ""}
    ${r.clips.length ? `<h3 class="small muted">CLIPS FROM THIS SESSION</h3><div class="clip-grid">${r.clips.map((x) => `<div class="clip-card">${x.playable ? `<video src="/clipfile/${encodeURIComponent(x.name)}" controls preload="metadata"></video>` : ""}<div class="clip-title">${esc(x.title)}</div></div>`).join("")}</div>` : `<p class="muted small">No clips from this session.</p>`}`);
}
initSubtabs("career", "recap");
$("#recap-copy").onclick = () => recapD && copyText(recapText(), "Recap");
$("#mark-now").onclick = async () => { const r = await post("/api/career", { action: "mark", note: $("#mark-note").value }); if (r && r.ok) { $("#mark-note").value = ""; toast("Moment marked", "good"); carAt = 0; renderCareer(); } };
$("#prob-list").addEventListener("click", async (e) => { const ts = e.target.dataset.draft; if (!ts) return; const r = await post("/api/career", { action: "draft", ts }); if (r && r.ok) copyText(r.text, "Bug report"); });

// ================================================================== Blueprints: what you have and what's missing
let craft = null, craftLoading = false, bpOpen = null;
async function loadCraft() {
  if (craft || craftLoading) return;
  craftLoading = true;
  const d = await getJson("/api/craft_data"); craftLoading = false;
  if (!d || !d.blueprints) return;
  const from = {};
  (d.contracts || []).forEach((c, i) => c.pools.forEach(([ch, ids]) => ids.forEach((u) => (from[u] = from[u] || []).push([i, ch, ids.length]))));
  craft = { ...d, from, list: Object.entries(d.blueprints).filter(([, b]) => b.n && !b.n.startsWith("<")).map(([u, b]) => ({ u, ...b, key: b.n.toLowerCase() })).sort((a, b) => a.n.localeCompare(b.n)) };
  renderBpBook();
}
function bpOwned() { return new Set((S.blueprints.all || []).map((b) => b.name.toLowerCase())); }
function renderBpBook() {
  if (!cplan) loadCraftPlan();
  if (!craft) { loadCraft(); return; }
  const own = bpOwned(), q = $("#bk-q").value.trim().toLowerCase(), t = $("#bk-type").value, show = $("#bk-show").value;
  // "Made with": only blueprints that need this material, by its exact name ("gold" isn't "Golden ...")
  const oreSel = $("#bk-ore"), ore = oreSel.value, amt = (b) => { const i = b.ing.find((x) => x[0] === ore); return i ? i[1] || i[2] || 0 : 0; };
  if (!craft.mats) { craft.mats = {}; for (const b of craft.list) for (const n of new Set(b.ing.map((i) => i[0]))) craft.mats[n] = (craft.mats[n] || 0) + 1; }
  html(oreSel, `<option value="">Any material</option>` + Object.keys(craft.mats).sort((a, b) => a.localeCompare(b)).map((n) => `<option value="${esc(n)}">${esc(n)} (${fmtN(craft.mats[n])})</option>`).join("")); oreSel.value = ore;
  const pool = ore ? craft.list.filter((b) => b.ing.some((i) => i[0] === ore)) : craft.list, mine = (b) => own.has(b.key) || !!b.def;
  const types = {}; if (t) types[t] = [0, 0];
  for (const b of pool) { const x = (types[b.t] = types[b.t] || [0, 0]); x[1]++; if (own.has(b.key) || b.def) x[0]++; }
  const cur = t; html("#bk-type", `<option value="">All kinds</option>` + Object.entries(types).sort((a, b) => b[1][1] - a[1][1]).map(([k, [h, n]]) => `<option value="${esc(k)}">${esc(k)} (${h} of ${n})</option>`).join("")); $("#bk-type").value = cur;
  const have = craft.list.filter((b) => own.has(b.key) || b.def).length;
  html("#bk-sum", `You have <b>${fmtN(have)}</b> of ${fmtN(craft.list.length)} blueprints. ${bar(100 * have / craft.list.length)} <span class="muted small">Star Citizen Wiki data for ${esc(String(craft.game_version).split("-")[0])}. Counted from your logs, so older ones may be missing.</span>`);
  const L = pool.filter((b) => (!t || b.t === t) && (!q || b.key.includes(q) || b.ing.some((i) => i[0].toLowerCase().includes(q))) && (show === "all" || (own.has(b.key) || !!b.def) === (show === "have")));
  if (ore) L.sort((a, b) => mine(b) - mine(a) || amt(b) - amt(a));       // what you can make first, then the most of it
  $("#bk-ore-n").hidden = !ore;
  if (ore) {
    const A = pool.map(amt).filter(Boolean), unit = pool.some((b) => b.ing.some((i) => i[0] === ore && i[1])) ? " SCU" : " pieces", lo = Math.min(...A), hi = Math.max(...A);
    html("#bk-ore-n", `<b>${fmtN(pool.length)}</b> blueprint${pool.length === 1 ? " needs" : "s need"} <b>${esc(ore)}</b>, and you have ${fmtN(pool.filter(mine).length)} of them.${A.length ? ` Each takes ${lo === hi ? lo : `${lo} to ${hi}`}${unit}.` : ""}`);
  }
  $("#bk-n").textContent = `${fmtN(L.length)} found${L.length > 200 ? ", showing 200" : ""}`;
  table("#bk-list", ["Blueprint", "Kind", "Needs", "From", ""], L.slice(0, 200).map((b) => {
    const f = (craft.from[b.u] || []).slice().sort((x, y) => y[1] / y[2] - x[1] / x[2]);
    return `<tr class="clickable ${own.has(b.key) ? "byme" : ""}" data-bp="${b.u}"><td><b>${esc(b.n)}</b>${own.has(b.key) ? ' <span class="tag good">have it</span>' : b.def ? ' <span class="tag">everyone has it</span>' : ""}</td><td class="small muted">${esc(b.t)}</td>
      <td class="small">${b.ing.slice().sort((x, y) => (y[0] === ore) - (x[0] === ore)).map(([n, scu, c]) => { const m = `${esc(n)} ${scu ? `${scu} SCU` : `×${c}`}`; return n === ore ? `<b>${m}</b>` : m; }).join(", ")}</td><td class="small">${f.length ? `${f.length} contract${f.length > 1 ? "s" : ""}` : '<span class="muted">not from contracts</span>'}</td><td>${cplan && cplan.picks[b.u] ? '<span class="tag good">on your list</span>' : `<button class="small-btn" data-cpick="${b.u}">Make it</button>`}</td></tr>`
      + (bpOpen === b.u ? `<tr><td colspan="5">${f.length ? `<div class="small">${f.slice(0, 12).map(([i, ch, n]) => { const c = craft.contracts[i]; return `<div class="bk-from"><b>${esc(c.n)}</b> <span class="muted">${esc([c.g, c.sys.join(", "), c.rank && !c.rank.includes("PLACEHOLDER") ? `rank ${c.rank}` : "", c.ill ? "illegal" : ""].filter(Boolean).join(" · "))}</span>
        <span class="tag">${ch == null ? "?" : `${Math.round(100 * ch)}% to get one of ${n}`}</span></div>`; }).join("")}</div>` : "No contract in the wiki's data awards this one."}${b.sec ? `<div class="muted small">Takes ${Math.round(b.sec / 60)} minutes to craft.</div>` : ""}</td></tr>` : ""); }), "Nothing matches.");
}
// ------------------------------------------------------------------ what I want to make: materials added up, and where to mine them
let cplan = null, cpLoading = false;
async function loadCraftPlan() { if (cpLoading) return; cpLoading = true; cplan = await getJson(`/api/craft_plan?system=${encodeURIComponent($("#cp-sys").value)}`); cpLoading = false; drawCraftPlan(); }
async function cpAct(b) { const r = await post("/api/craft_plan", b); if (r && r.ok) { await loadCraftPlan(); renderBpBook(); } return r && r.ok; }
function drawCraftPlan() {
  const d = cplan; if (!d) return;
  const how = { "Ship Mining": "with a ship", "Vehicle Mining": "with a ROC", "FPS Mining": "by hand" };
  $("#cp-clear").hidden = !d.items.length;
  if (!d.items.length) { html("#cp-body", `<p class="muted small" style="margin:0">Click <b>Make it</b> on a blueprint below. The materials are added up here, with the fewest places to mine what you're missing.</p>`); return; }
  const secs = d.items.reduce((a, i) => a + i.sec, 0);
  html("#cp-body", `<div class="cp-items">${d.items.map((i) => `<span class="tag">${esc(i.n)} <input type="number" min="0" max="99" value="${i.k}" data-cpn="${i.id}" aria-label="How many ${esc(i.n)}"><button class="small-btn ghost" data-cpx="${i.id}" aria-label="Remove ${esc(i.n)}">✕</button></span>`).join(" ")}</div>
    <div class="grid2"><div><h3 class="small muted">MATERIALS${secs ? `, ${Math.round(secs / 60)} min of crafting` : ""}</h3>${d.materials.map((m) => `<label class="toggle cp-mat ${m.have ? "muted" : ""}"><input type="checkbox" data-cph="${esc(m.name)}" ${m.have ? "checked" : ""}> <b>${m.scu ? `${m.scu} SCU` : `${m.n}×`}</b> ${esc(m.name)}${!m.mined ? ' <span class="tag">not mined</span>' : !m.places ? ' <span class="tag warn">not in this system</span>' : ""}</label>`).join("")}<p class="muted small">Tick what you have. Refining loses some, so bring more ore than this.</p></div>
      <div><h3 class="small muted">WHERE TO GO</h3>${d.trip.length ? `<ol class="route">${d.trip.map((t) => `<li><b>${esc(t.name)}</b> <span class="muted small">${esc([t.parent && t.parent !== t.system ? t.parent : "", t.system].filter(Boolean).join(" · "))}</span><div class="small">${t.gets.map((g) => `${esc(g.name)} <span class="muted">${esc(how[g.how] || "")}${g.main ? `, ${g.main}% of those rocks` : ""}${g.ground ? ` on ${esc(g.ground)}` : ""}</span>`).join("<br>")}</div></li>`).join("")}</ol>` : `<div class="empty">${d.materials.every((m) => m.have) ? "You have everything." : "Nothing here can be mined."}</div>`}
      ${d.missing.length ? `<p class="small">Buy, salvage or find: ${d.missing.map(esc).join(", ")}.</p>` : ""}</div></div>`);
}
$("#cp-sys").onchange = loadCraftPlan;
$("#cp-clear").onclick = () => cpAct({ do: "clear" });
$("#cp-body").addEventListener("change", (e) => { const t = e.target; if (t.dataset.cph) cpAct({ do: "have", name: t.dataset.cph, on: t.checked }); else if (t.dataset.cpn) cpAct({ do: "pick", id: t.dataset.cpn, n: +t.value || 0 }); });
$("#cp-body").addEventListener("click", (e) => { if (e.target.dataset.cpx) cpAct({ do: "pick", id: e.target.dataset.cpx, n: 0 }); });
$("#bk-ore").onchange = (e) => { if (e.target.value && $("#bk-show").value === "missing") $("#bk-show").value = "all"; const o = e.target.value, t = $("#bk-type").value; if (o && t && craft && !craft.list.some((b) => b.t === t && b.ing.some((i) => i[0] === o))) $("#bk-type").value = ""; renderBpBook(); };     // also those you have
$("#bk-q").oninput = $("#bk-type").onchange = $("#bk-show").onchange = renderBpBook;
$("#bk-list").addEventListener("click", (e) => { if (e.target.dataset.cpick) { cpAct({ do: "pick", id: e.target.dataset.cpick }); return; } const r = e.target.closest("[data-bp]"); if (r) { bpOpen = bpOpen === r.dataset.bp ? null : r.dataset.bp; renderBpBook(); } });
