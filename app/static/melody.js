// Expressiveness: makes a voice's melody wider or flatter without changing who's speaking (docs/ship-voice.md). Finds the
// pitch of the speech, then moves each pitch period closer together or further apart (pitch-synchronous overlap-add), so
// the length, the words and the middle pitch stay as they were. Plain sums: voice-worker.js uses it, a test runs it.
const SR = 24000, HOP = 120, DEC = 4, LO = 60, HI = 400;

// [pitch in Hz or 0 where there's none], one per HOP samples.
export function pitchTrack(x) {
  const r = SR / DEC, n = Math.floor(x.length / DEC), y = new Float32Array(n);
  for (let i = 0; i < n; i++) { let s = 0; for (let k = 0; k < DEC; k++) s += x[i * DEC + k]; y[i] = s / DEC; }
  const W = Math.round(r * 0.032), a = Math.floor(r / HI), b = Math.ceil(r / LO), out = new Float32Array(Math.ceil(x.length / HOP));
  let prev = 0;
  for (let f = 0; f < out.length; f++) {
    const at = Math.round(f * HOP / DEC) - (W >> 1);
    if (at < 0 || at + W + b >= n) { prev = 0; continue; }
    let e0 = 0; for (let i = 0; i < W; i++) e0 += y[at + i] ** 2;
    if (e0 / W < 2e-5) { prev = 0; continue; }
    const c = new Float32Array(b + 1); let best = 0, lag = 0;
    for (let l = a; l <= b; l++) {
      let s = 0, e1 = 0; for (let i = 0; i < W; i++) { s += y[at + i] * y[at + i + l]; e1 += y[at + i + l] ** 2; }
      c[l] = s / Math.sqrt(e0 * e1 + 1e-9);
      const near = prev && Math.abs(Math.log2(l / prev)) < 0.25 ? 0.12 : 0, v = c[l] + near - 0.0006 * l;      // stay with the last pitch; prefer the shorter period
      if (v > best) { best = v; lag = l; }
    }
    if (!lag || c[lag] < 0.55) { prev = 0; continue; }
    const p = lag > a && lag < b ? (c[lag - 1] - c[lag + 1]) / (2 * (c[lag - 1] - 2 * c[lag] + c[lag + 1]) || 1) : 0;
    prev = lag; out[f] = r / (lag + Math.max(-0.5, Math.min(0.5, p)));
  }
  for (let f = 1; f < out.length - 1; f++) if (out[f] && !out[f - 1] && !out[f + 1]) out[f] = 0;
  return out;
}
export function middle(track) { const v = [...track].filter((p) => p).sort((p, q) => p - q); return v.length ? v[v.length >> 1] : 0; }

// amount: 0 one tone, 1 as spoken, 2 twice as lively. mid: the pitch to swing around (the whole remark's, not one sentence's).
export function melody(x, amount, mid = 0) {
  if (Math.abs(amount - 1) < 0.02) return x;
  const track = pitchTrack(x), m = mid || middle(track);
  if (!m) return x;
  const at = (i) => track[Math.min(track.length - 1, Math.round(i / HOP))];
  // One mark per pitch period, on its strongest peak; every 5 ms where there's no pitch.
  let pos = 0, neg = 0; for (const v of x) { if (v > pos) pos = v; if (-v > neg) neg = -v; }
  const sign = neg > pos ? -1 : 1, marks = [];
  for (let i = 0; i < x.length;) {
    const p = at(i), T = p ? SR / p : HOP;
    let best = Math.round(i);
    if (p) { const from = Math.max(0, Math.round(i - T * 0.2)), to = Math.min(x.length - 1, Math.round(i + T * 0.2)); let top = -9; for (let k = from; k <= to; k++) if (sign * x[k] > top) { top = sign * x[k]; best = k; } }
    if (!marks.length || best > marks.at(-1)[0]) marks.push([best, T, p]);
    i = Math.max(best, i - T * 0.2) + T;
  }
  const out = new Float32Array(x.length), sum = new Float32Array(x.length);
  let k = 0;
  for (let t = 0; t < x.length;) {
    while (k < marks.length - 1 && Math.abs(marks[k + 1][0] - t) <= Math.abs(marks[k][0] - t)) k++;
    const [c, T, p] = marks[k], w = Math.round(T), to = Math.round(t);
    for (let d = -w; d < w; d++) { const s = c + d, o = to + d; if (s < 0 || o < 0 || s >= x.length || o >= x.length) continue; const g = 0.5 + 0.5 * Math.cos(Math.PI * d / w); out[o] += x[s] * g; sum[o] += g; }
    const bend = p ? Math.max(0.55, Math.min(1.8, (p / m) ** (amount - 1))) : 1;
    t += T / bend;
  }
  for (let i = 0; i < out.length; i++) out[i] = sum[i] > 0.15 ? out[i] / Math.max(sum[i], 0.5) : out[i];
  return out;
}
