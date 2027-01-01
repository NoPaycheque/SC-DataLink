// The Shipyard's power screen: how a ship's segments are made, shared out and spent (docs/shipyard.md, "Power").
// Plain sums on the community data, no page and no game: tests/test_shipyard.py runs this file against the wiki's own totals.
const LABEL = { guns: "Weapons", flight: "Thrusters", shield: "Shields", qd: "Quantum drive", cooler: "Coolers", radar: "Radar", life: "Life support",
  tractor: "Tractor beam", towing: "Towing beam", salvage: "Salvage", mining: "Mining laser", qed: "Quantum snare or dampener" };
const ORDER = Object.keys(LABEL), TOOLS = ["tractor", "towing", "salvage", "mining", "qed"];
const COOLED = new Set(["shield", "qd", "radar", "life", ...TOOLS]);       // need cooling of their own, on top of the power plant's share

// Several power plants don't simply add up: each gives its share of an equal split, plus its size for every other plant.
export function plantTotal(plants) {
  const n = plants.length;
  return plants.reduce((a, p) => a + Math.floor((p.gen || 0) / n + 0.5) + (p.s || 0) * (n - 1), 0);
}

// parts: [[slot kind, item], ...] as fitted.
export function powerModel(ship, parts) {
  const P = ship.pwr || { guns: -1, shields: 2, own: {} }, of = (k) => parts.filter(([s, it]) => s === k && it).map(([, it]) => it);
  const unit = (it) => { const [lo, hi, steps] = it.pr || [it.pw || 0, it.pw || 0]; return { it, min: Math.ceil(lo - 0.05), max: Math.round(hi), steps: steps || null }; };
  const groups = {};
  const add = (k, units) => { units = units.filter((u) => u.max > 0); if (units.length) groups[k] = { k, label: LABEL[k], units, max: units.reduce((a, u) => a + u.max, 0) }; };
  const shields = of("shield").sort((a, b) => (b.hp || 0) - (a.hp || 0)), live = P.shields > 0 ? shields.slice(0, P.shields) : shields;
  add("shield", live.map(unit));
  for (const k of ["cooler", "radar", "qd"]) add(k, of(k).map(unit));
  for (const [k, max] of Object.entries(P.own || {})) add(k, [{ min: k === "flight" || k === "radar" ? 1 : k === "life" ? (max > 3 ? 2 : 1) : max, max, steps: null }]);
  const want = of("gun").reduce((a, it) => a + (it.pw || 0), 0), pool = P.guns > 0 ? Math.min(want, P.guns) : want;
  if (pool > 0) add("guns", [{ min: 1, max: Math.ceil(pool - 0.05), steps: null }]);
  return { plants: of("power"), gunEm: of("gun").reduce((a, it) => a + (it.em || 0), 0), gen: plantTotal(of("power")), groups: ORDER.filter((k) => groups[k]).map((k) => groups[k]), want, pool, spare: shields.length - live.length };
}

// n segments shared inside a group: switch on as many parts as possible at their minimum, then fill them evenly.
export function share(g, n) {
  const got = g.units.map(() => 0);
  let left = n;
  g.units.forEach((u, i) => { if (u.min <= left) { got[i] = u.min; left -= u.min; } });
  while (left > 0) {
    let best = -1;
    g.units.forEach((u, i) => { if (got[i] && got[i] < u.max && (best < 0 || got[i] / u.max < got[best] / g.units[best].max)) best = i; });
    if (best < 0) break;
    got[best] += 1; left -= 1;
  }
  return got;
}
const used = (g, n) => share(g, n).reduce((a, b) => a + b, 0);
// The nearest amount the group can really use: n itself, or the next one down (up when n is below its smallest).
export function snap(g, n) {
  n = Math.max(0, Math.min(g.max, Math.round(n) || 0));
  const low = used(g, n);
  if (low || !n) return low;
  for (let i = n; i <= g.max; i++) if (used(g, i)) return used(g, i);
  return 0;
}
const least = (g) => snap(g, 1);
export const total = (pips) => Object.values(pips).reduce((a, b) => a + b, 0);

// A part below its full segments gives its share of the output, times the factor of the step it has reached.
function output(u, n) {
  if (!n) return 0;
  const step = u.steps ? u.steps.filter(([from]) => from <= n).pop() : [0, 1];
  return (n / u.max) * (step ? step[1] : 0.7);
}

export function effects(m, pips) {
  const by = Object.fromEntries(m.groups.map((g) => [g.k, g])), r = { used: total(pips), shield: 0, regen: 0, cool: 0, need: 0, full: {} };
  for (const g of m.groups) {
    const got = share(g, pips[g.k] || 0);
    r.full[g.k] = (pips[g.k] || 0) / g.max;
    if (g.k === "shield") g.units.forEach((u, i) => { if (got[i]) { r.shield += u.it.hp || 0; r.regen += (u.it.regen || 0) * output(u, got[i]); } });
    if (g.k === "cooler") g.units.forEach((u, i) => { r.cool += (u.it.cool || 0) * output(u, got[i]); });
    if (COOLED.has(g.k)) r.need += pips[g.k] || 0;
  }
  r.need += r.used;                                     // the power plant needs as much cooling as it's asked for power
  if (by.guns) r.guns = Math.min(1, (pips.guns || 0) / (m.want || 1));
  return r;
}

// What the ship gives off with this split: IR (heat: the coolers', by how hard they work) and EM (every powered part, and the
// power plant by the segments in use). The armour lets through its own share. This is the wiki's sum, with the real split.
export function signature(ship, m, pips, used = total(pips)) {
  const [irm, emm] = ship.sm || [1, 1], e = effects(m, pips), by = Object.fromEntries(m.groups.map((g) => [g.k, g]));
  let em = ship.oem || 0, ir = 0, full = 0;
  for (const k of ["shield", "cooler", "radar", "qd"]) {
    const g = by[k]; if (!g) continue;
    const got = share(g, pips[k] || 0);
    g.units.forEach((u, i) => { if (u.it) em += (u.it.em || 0) * output(u, got[i]); if (k === "cooler") { ir += u.it.ir || 0; full += u.it.cool || 0; } });
  }
  if (pips.guns) em += m.gunEm * Math.min(1, pips.guns / (m.want || 1));
  if (m.gen) em += used * m.plants.reduce((a, p) => a + (p.em || 0), 0) / m.gen;
  return { em: em * emm, ir: full ? ir * ((e.need - e.used + used) / full) * irm : 0, emMul: emm, irMul: irm };
}

export const PRESETS = {
  even: { label: "Balanced", first: ["life", "cooler", "flight", "shield", "guns", "radar"], then: null, off: ["qd", ...TOOLS] },
  fight: { label: "Fight", first: ["life", "cooler", "flight", "shield", "guns", "radar"], then: ["shield", "guns", "flight", "cooler", "radar"], off: ["qd", ...TOOLS] },
  run: { label: "Get away", first: ["life", "cooler", "flight", "qd", "shield", "radar"], then: ["flight", "shield", "cooler", "radar"], off: ["guns", ...TOOLS] },
  travel: { label: "Travel", first: ["life", "cooler", "qd", "flight", "radar"], then: ["cooler", "flight", "radar"], off: ["guns", "shield", ...TOOLS] },
  quiet: { label: "Low signature", first: ["life", "cooler", "flight", "radar"], then: [], off: ["guns", "shield", "qd", ...TOOLS] },
};

export function preset(m, name) {
  const p = PRESETS[name] || PRESETS.even, by = Object.fromEntries(m.groups.map((g) => [g.k, g])), pips = {};
  const set = (k, n) => { const g = by[k]; if (!g) return false; const s = snap(g, n), d = s - (pips[k] || 0); if (d <= 0 || total(pips) + d > m.gen) return false; pips[k] = s; return true; };
  const step = (k) => { const g = by[k]; if (!g) return false; for (let n = (pips[k] || 0) + 1; n <= g.max; n++) if (snap(g, n) > (pips[k] || 0)) return set(k, n); return false; };
  for (const k of p.first) if (by[k]) set(k, least(by[k]));
  if (p.then) for (const k of p.then) while (step(k)) { /* fill it up */ }
  else {
    for (let open = p.first.filter((k) => by[k]); open.length;) {        // one each, the emptiest first
      open.sort((a, b) => (pips[a] || 0) / by[a].max - (pips[b] || 0) / by[b].max);
      if (!step(open[0])) open.shift();
    }
  }
  // Too hot? Move segments from the last in line to the coolers, one at a time.
  const give = [...(p.then || p.first)].reverse().filter((k) => k !== "cooler" && k !== "life");
  for (let i = 0; by.cooler && i < 60; i++) {
    const e = effects(m, pips);
    if (e.need <= e.cool || (pips.cooler || 0) >= by.cooler.max) break;
    if (step("cooler")) continue;
    const k = give.find((x) => by[x] && (pips[x] || 0) > least(by[x]));
    if (!k) break;
    pips[k] = snap(by[k], pips[k] - 1);
  }
  return pips;
}

// A click on a segment: as much as asked for, as far as the power plant goes.
export function give(m, pips, k, n) {
  const g = m.groups.find((x) => x.k === k); if (!g) return pips;
  const free = m.gen - total(pips) + (pips[k] || 0);
  let s = snap(g, n);
  while (s > free) { const low = used(g, s - 1); s = low < s ? low : 0; }
  return { ...pips, [k]: s };
}

// After a part changes: keep the player's setting where it still fits.
export function refit(m, pips) {
  let out = {};
  for (const g of m.groups) out = give(m, out, g.k, pips[g.k] || 0);
  return out;
}
