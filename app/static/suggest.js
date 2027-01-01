// The Shipyard's suggestions: what to change next on this build, given the parts the player keeps (docs/shipyard.md, "Suggestions").
// Plain sums on the community data, no page and no game: tests/test_shipyard.py runs this file.
import { effects, powerModel, preset, refit, signature } from "./power.js";

const M = ".missile";
// What each goal weighs. A gain counts by its share (10% more DPS against 10% more shield), so big numbers don't win by being big.
const ALL = ["gun", "rack", "shield", "power", "cooler", "qd", "radar"];
export const GOALS = {
  fight: { label: "All-round fight", split: "fight", kinds: ALL, w: { dps: 1, shield: 1, aimed: 0.15, speed: 0.15, range: 0.05, cool: 5, coolNow: 3, radar: 0.1, lowEm: 0.08, lowIr: 0.08, part: 0.05, emp: 0.05 } },
  damage: { label: "Most damage", split: "fight", kinds: ["gun", "rack", "power", "cooler", "shield", "radar"], w: { dps: 1, shield: 0.15, aimed: 0.3, cool: 5, coolNow: 3, radar: 0.1 } },
  tank: { label: "Staying alive", split: "fight", kinds: ["shield", "power", "cooler", "gun", "rack", "radar"], w: { dps: 0.2, shield: 1, aimed: 0.03, cool: 5, coolNow: 3, radar: 0.03, lowEm: 0.12, lowIr: 0.12, part: 0.15, emp: 0.1 } },
  quiet: { label: "Low signature", split: "even", kinds: ALL, w: { lowEm: 1, lowIr: 0.7, dps: 0.4, shield: 0.4, aimed: 0.05, cool: 5, coolNow: 3, radar: 0.05, speed: 0.05 } },
  travel: { label: "Quantum travel", split: "travel", kinds: ["qd", "power", "cooler"], w: { speed: 1, range: 0.6, spool: 0.2, cool: 5, coolNow: 3, lowEm: 0.05 } },
};
const ENOUGH = 0.01;              // a change has to be worth about one percent, or the part stays
const SPEED_MATCH = 0.05, OFF_SPEED = 0.75, TURRET = 0.5, REGEN_S = 10;

// Where a part comes from: {shop, price, old} , {bp: true} or null (event, capital ship and alien versions nobody can get).
export function source(cls, it, prev, blueprints) {
  if (it.buy && it.buy[0]) return { shop: it.buy[0][0], price: it.buy[0][2] };
  // A "(...)" version has its plain part's price by mistake. Behring's plain racks are the exception: they all share a name.
  const was = prev && prev[cls], plain = !it.tags && (!/\(/.test(it.n) || /^MRCK_S\d\d_BEHR_(Single|Dual|Quad|Octo)_S\d\d$/.test(cls));
  if (was && was.aUEC && plain) return { price: was.aUEC, old: true };
  return blueprints.has(cls.toLowerCase()) ? { bp: true } : null;
}

const usual = new WeakMap();      // items -> the middle range of each gun size
function usualRange(items, size) {
  let by = usual.get(items);
  if (!by) {
    by = {};
    for (const it of Object.values(items)) if (it.k === "gun" && !it.tags && it.rng) (by[it.s] ||= []).push(it.rng);
    for (const k in by) by[k] = by[k].sort((a, b) => a - b)[by[k].length >> 1];
    usual.set(items, by);
  }
  return by[size] || 0;
}

// Everything the goals look at, for one fit. `split` is the power preset the ship is judged at.
// `lock`: the missile lock the player wants ("Infrared"...); missiles with another one count half.
// `own`: the player's power split, a preset's name or {system: segments}: cooling has to keep up there too.
export function measure(ship, items, fit, split = "fight", lock = "", own = null) {
  const slots = ship.slots || [], r = { pilot: 0, turret: 0, dps: 0, hp: 0, regen: 0, shield: 0, missiles: 0, speed: 0, range: 0, spool: 0, cool: 1, coolNow: 1, gen: 0, gunPower: 1, want: 0, aimed: 0, em: 0, ir: 0, radar: 0, aim: 0, part: 0, emp: 0 };
  const m = powerModel(ship, slots.map((sl) => [sl.k, items[fit[sl.id]]])), pips = preset(m, split), e = effects(m, pips);
  r.gen = m.gen; r.want = m.want;
  const s = signature(ship, m, pips);
  r.em = s.em; r.ir = s.ir; r.lowEm = s.em > 0 ? 1 / s.em : 0; r.lowIr = s.ir > 0 ? 1 / s.ir : 0;
  r.gunPower = m.groups.some((g) => g.k === "guns") ? e.guns || 0 : 1;
  const mine = [];
  for (const sl of slots) {
    const it = items[fit[sl.id]];
    if (!it) continue;
    if (sl.k !== "shield") { r.part += it.php || 0; r.emp += it.emp || 0; }
    if (sl.k === "radar") { r.aim = Math.max(r.aim, it.aim || 0); r.radar = Math.max(r.radar, (it.aim || 0) * (it.sens || [1]).reduce((a, x) => a + (x || 0), 0) / (it.sens || [1]).length); }
    if (sl.k === "gun") {
      const pilot = sl.g === "Pilot" || !!sl.pf, d = it.dmg || {}, all = Object.values(d).reduce((a, b) => a + b, 0) || 1, ref = usualRange(items, it.s);
      r[pilot ? "pilot" : "turret"] += it.dps || 0;
      // What it does to a hull: distortion does none, energy only what its power allows, guns with under three quarters of the usual range count for less.
      let v = (it.dps || 0) * (((d.physical || 0) + (d.energy || 0) * r.gunPower) / all) * (ref ? Math.min(1, (it.rng || 0) / (0.75 * ref)) ** 2 : 1);
      if (pilot) mine.push([it.spd || 0, v]); else r.dps += TURRET * v;
    } else if (sl.k === "rack") {
      const x = items[fit[sl.id + M]];
      if (x) { const d = (x.dmg || 0) * (it.mc || sl.mc || 0); r.missiles += d; r.aimed += d * (lock && x.sig !== lock ? 0.5 : 1); }
    } else if (sl.k === "qd") {
      r.speed = (it.qspd || 0) * (split !== "travel" || pips.qd ? 1 : 0.5); r.range = it.fuel ? 1 / it.fuel : 0; r.spool = it.spool ? 1 / it.spool : 0;
    }
  }
  // Guns with one projectile speed share an aim point: count the best matching set in full, the others for less.
  r.dps += Math.max(0, ...mine.map(([s]) => mine.reduce((a, [t, v]) => a + v * (Math.abs(t - s) <= SPEED_MATCH * s ? 1 : OFF_SPEED), 0)));
  const live = m.groups.find((g) => g.k === "shield");
  for (const u of live ? live.units : []) { r.hp += u.it.hp || 0; r.regen += u.it.regen || 0; r.part += u.it.php || 0; r.emp += u.it.emp || 0; }
  r.shield = e.shield + REGEN_S * e.regen;
  if (m.groups.some((g) => g.k === "cooler") && e.need > e.cool) r.cool = e.cool / e.need;
  const at = own ? effects(m, typeof own === "object" ? refit(m, own) : preset(m, own)) : e;
  const cg = m.groups.find((g) => g.k === "cooler");
  if (cg && own) {                                       // two questions: is it cool right now, and could these coolers do it at full power?
    const now = typeof own === "object" ? refit(m, own) : preset(m, own), most = cg.units.reduce((a, u) => a + (u.it.cool || 0), 0), want = at.need + cg.max - (now.cooler || 0);
    r.heat = [at.need, at.cool, now.cooler || 0, cg.max];
    r.coolNow = at.need > at.cool ? at.cool / at.need : 1;
    if (want > most) r.cool = Math.min(r.cool, most / want);
  }
  return r;
}

function scorer(ship, items, goal, refs) {
  const top = {};
  for (const k of Object.keys(goal.w)) top[k] = refs.map((r) => r[k]).find((v) => v > 0) || 0;
  return (r) => Object.entries(goal.w).reduce((a, [k, w]) => a + (top[k] ? w * Math.log(0.02 + r[k] / top[k]) : 0), 0);
}

// args: { ship, items, fit, stock, kept: Set of slot keys, options: (slot, rackClass | null) => classes that fit, source: (class) => source, goal, shopOnly, lock, split }
// Gives { steps: [{ slots, from: [class], fromMissile: [class], to, missile, before, after }], fit, before, after }: best next step first.
export function suggest({ ship, items, fit, stock, kept, options, source: from, goal, shopOnly, lock = "", split = null }) {
  const G = GOALS[goal] || GOALS.fight, slots = (ship.slots || []).filter((sl) => G.kinds.includes(sl.k) && !sl.lock);
  const can = (c, own) => { if (own) return true; const s = from(c); return !!s && (!shopOnly || !s.bp); };
  const price = (c) => { const s = c && from(c); return s && s.price != null ? s.price : 1e12; };
  const part = (f, sl) => `${f[sl.id] || ""}|${sl.k === "rack" ? f[sl.id + M] || "" : ""}`;

  // Slots that take the same parts change together, or the part of them that holds the same thing now.
  const sets = new Map();
  for (const sl of slots) {
    const keepM = sl.k === "rack" && kept.has(sl.id + M), keepS = kept.has(sl.id);
    if (sl.k === "rack" ? keepM && keepS : keepS) continue;
    const pilot = sl.k === "gun" && (sl.g === "Pilot" || sl.pf);
    const key = [sl.k, pilot, sl.s, (sl.pt || []).join(), items[sl.i] && from(sl.i) ? "" : sl.i, keepS && fit[sl.id], keepM && fit[sl.id + M]].join("|");
    if (!sets.has(key)) sets.set(key, { slots: [], opts: null, keepS, keepM });
    sets.get(key).slots.push(sl);
  }
  for (const s of sets.values()) {
    const sl = s.slots[0], seen = new Set(), add = (c, m = "") => { const k = `${c}|${m}`; if (!seen.has(k)) { seen.add(k); s.opts.push([c, m]); } };
    s.opts = [];
    const parts = s.keepS ? [fit[sl.id]] : options(sl, null).filter((c) => items[c].wt !== "Rocket Pod" && can(c, c === sl.i));
    for (const c of parts.sort((a, b) => price(a) - price(b))) {
      if (sl.k !== "rack") { add(c); continue; }
      if (!items[c]) continue;
      const ms = s.keepM ? [fit[sl.id + M]].filter((m) => items[m] && items[m].s === items[c].ms)
        : options(sl, c).filter((m) => can(m, m === sl.mi && items[m].s === items[c].ms) && (!m.startsWith("GMISL") || m === sl.mi));      // ground launchers' missiles
      const best = ms.filter((m) => !lock || s.keepM || items[m].sig === lock).sort((a, b) => (items[b].dmg || 0) - (items[a].dmg || 0) || price(a) - price(b))[0];
      if (best) add(c, best);
    }
  }
  const groups = [...sets.values()].filter((s) => s.opts.length);
  const put = (f, list, [c, m]) => { const g = { ...f }; for (const sl of list) { g[sl.id] = c; if (sl.k === "rack") g[sl.id + M] = m; } return g; };
  const see = (f) => measure(ship, items, f, G.split, lock, split);

  const plain = (it) => ({ gun: it.dps, shield: it.hp, power: it.gen, cooler: it.cool, qd: it.qspd, radar: it.aim, rack: 0 }[it.k] || 0);
  let strong = fit;
  for (const g of groups) {
    const top = [...g.opts].sort((a, b) => plain(items[b[0]]) - plain(items[a[0]]) || ((items[b[1]] || {}).dmg || 0) * (items[b[0]].mc || 0) - ((items[a[1]] || {}).dmg || 0) * (items[a[0]].mc || 0))[0];
    strong = put(strong, g.slots, top);
  }
  const now = see(fit), rate = scorer(ship, items, G, [see(stock), see(strong), now]), worth = (f) => rate(see(f));

  const climb = (f) => {
    let s = worth(f);
    for (let pass = 0; pass < 5; pass++) {
      let moved = false;
      for (const g of groups) {
        const same = new Map();
        for (const sl of g.slots) { const k = part(f, sl); if (!same.has(k)) same.set(k, []); same.get(k).push(sl); }
        for (const list of same.size > 1 ? [g.slots, ...same.values()] : [g.slots]) {
          let best = null, bs = s + ENOUGH / 5;
          for (const o of g.opts) { const t = put(f, list, o), v = worth(t); if (v > bs + 1e-9) { best = t; bs = v; } }
          if (best) { f = best; s = bs; moved = true; }
        }
      }
      if (!moved) break;
    }
    return [f, s];
  };
  let [goalFit, gs] = climb(fit);
  const [other, os] = climb(strong);
  if (os > gs + ENOUGH) { goalFit = other; gs = os; }

  // The difference, as changes of like for like; drop the ones that hardly matter, then the most useful first.
  const changes = (f) => {
    const out = new Map();
    for (const g of groups) for (const sl of g.slots) {
      const a = part(fit, sl), b = part(f, sl);
      if (a === b) continue;
      const k = [sl.k, sl.k === "gun" && !!(sl.g === "Pilot" || sl.pf), b].join("#");
      if (!out.has(k)) out.set(k, { slots: [], to: f[sl.id], missile: sl.k === "rack" ? f[sl.id + M] : "" });
      out.get(k).slots.push(sl);
    }
    return [...out.values()];
  };
  const all = changes(goalFit), kinds = [...new Set(all.map((c) => c.slots[0].k))];      // a whole kind first: two gun swaps can need each other and still gain nothing
  for (const c of [...kinds.map((k) => ({ slots: all.filter((x) => x.slots[0].k === k).flatMap((x) => x.slots) })), ...all]) {
    let t = { ...goalFit };
    for (const sl of c.slots) { t[sl.id] = fit[sl.id]; if (sl.k === "rack") t[sl.id + M] = fit[sl.id + M]; }
    const v = worth(t);
    if (v > gs - ENOUGH) { goalFit = t; gs = v; }
  }
  for (const sl of groups.flatMap((g) => (g.slots[0].k === "shield" ? g.slots : [])).reverse()) {      // a spare generator never runs: leave it
    const t = { ...goalFit, [sl.id]: fit[sl.id] };
    if (worth(t) > gs - 1e-9) goalFit = t;
  }
  const left = changes(goalFit), steps = [];
  let cur = fit, seen = now;
  while (left.length) {
    let bi = 0, bv = -Infinity, bf = null;
    left.forEach((c, i) => { const t = put(cur, c.slots, [c.to, c.missile]), v = worth(t); if (v > bv) { bi = i; bv = v; bf = t; } });
    const c = left.splice(bi, 1)[0], after = see(bf), sl = c.slots[0];
    steps.push({ ...c, from: [...new Set(c.slots.map((x) => fit[x.id] || ""))], fromMissile: sl.k === "rack" ? [...new Set(c.slots.map((x) => fit[x.id + M] || ""))] : [], before: seen, after });
    cur = bf; seen = after;
  }
  return { steps, fit: cur, before: now, after: seen };
}
