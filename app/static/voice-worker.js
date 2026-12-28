// The ship's voice, off the page's thread (docs/ship-voice.md). Kokoro (82M, Apache-2.0) on ONNX Runtime Web, on the
// processor: the graphics card stays free for the game. All files come from this app; nothing is sent anywhere.
//
// A voice is 256 numbers. The first half is how it sounds, the second how it speaks. So two voices can be blended into a
// new one. Expressiveness is done afterwards, on the sound itself (melody.js).
import * as ort from "/static/vendor/ort/ort.wasm.min.mjs";
import { toSounds } from "/static/say-words.js";
import { melody, middle, pitchTrack } from "/static/melody.js";

let base = "", session = null, vocab = null, dict = null, voices = null, busy = Promise.resolve();
const WIDTH = 256, MAX = 505;
const file = async (n) => { const r = await fetch(base + n); if (!r.ok) throw new Error(`${n}: ${r.status}`); return r; };

async function load(b, names) {
  base = b;
  ort.env.logLevel = "error";
  ort.env.wasm.numThreads = 1;
  ort.env.wasm.wasmPaths = { mjs: "/static/vendor/ort/ort-wasm-simd-threaded.mjs", wasm: base + "ort-wasm-simd-threaded.wasm" };
  const [tok, gold, silver, ...v] = await Promise.all([file("tokenizer.json").then((r) => r.json()), file("us_gold.json").then((r) => r.json()), file("us_silver.json").then((r) => r.json()),
    ...names.map((n) => file(n + ".bin").then((r) => r.arrayBuffer()))]);
  vocab = tok.model.vocab; dict = [gold, silver];
  voices = Object.fromEntries(names.map((n, i) => [n, new Float32Array(v[i])]));
  session = await ort.InferenceSession.create(await (await file("model_quantized.onnx")).arrayBuffer(), { executionProviders: ["wasm"], graphOptimizationLevel: "all" });
}
function style(v, n) {
  const at = Math.min(n, 509) * WIDTH, a = voices[v.a], b = voices[v.b], m = v.mix / 100, out = new Float32Array(WIDTH);
  for (let i = 0; i < WIDTH; i++) out[i] = a[at + i] * (1 - m) + b[at + i] * m;
  return out;
}
// Quiet at both ends is cut, so sentences follow each other naturally.
function trim(w) {
  let a = 0, b = w.length;
  while (a < b && Math.abs(w[a]) < 0.008) a++;
  while (b > a && Math.abs(w[b - 1]) < 0.008) b--;
  return w.slice(Math.max(0, a - 480), Math.min(w.length, b + 1200));
}
async function speak(id, text, v) {
  // The whole remark in one go: the model times its own pauses, and sentences made one by one sound cut apart. Only a text
  // too long for that is split, between sentences.
  const joined = [];
  for (const p of String(text).match(/[^.!?]+[.!?…]*\s*/g) || []) { if (joined.length && joined.at(-1).length + p.length < 260) joined[joined.length - 1] += p; else joined.push(p); }
  const said = joined.map((s) => [...toSounds(s, dict)].map((c) => vocab[c]).filter((x) => x != null).slice(0, MAX)).filter((x) => x.length);
  if (!said.length) { postMessage({ id, seq: 0, last: true, pcm: new Float32Array(0) }); return; }
  let mid = 0;
  for (let i = 0; i < said.length; i++) {
    const ids = said[i];
    const r = await session.run({ input_ids: new ort.Tensor("int64", BigInt64Array.from([0, ...ids, 0], BigInt), [1, ids.length + 2]),
      style: new ort.Tensor("float32", style(v, ids.length), [1, WIDTH]), speed: new ort.Tensor("float32", [v.speed], [1]) });
    let pcm = trim(r.waveform.data);
    if (v.life !== 100) { mid = mid || middle(pitchTrack(pcm)); pcm = melody(pcm, v.life / 100, mid); }
    postMessage({ id, seq: i, last: i === said.length - 1, pcm }, [pcm.buffer]);
  }
}
const dropped = new Set();
onmessage = ({ data: d }) => {
  if (d.do === "drop") { for (const id of d.ids) dropped.add(id); return; }        // asked for and no longer wanted
  busy = busy.then(async () => {
    if (d.id != null && dropped.has(d.id)) { dropped.delete(d.id); postMessage({ id: d.id, error: "stopped" }); return; }
    try {
      if (d.do === "load") { await load(d.base, d.voices); postMessage({ ready: true }); }
      if (d.do === "say") await speak(d.id, d.text, d.voice);
    } catch (e) { postMessage({ id: d.id, error: String(e && e.message || e) }); }
  });
};
