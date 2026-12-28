// Text -> the sound letters the ship's voice reads (docs/ship-voice.md). Plain functions, no page: voice-worker.js uses
// them, tests/test_ship_voice.py runs them. The word list is misaki's (Apache-2.0); names from the game are spelled here.
const NAMES = {
  stanton: "stˈæntən", pyro: "pˈIɹO", nyx: "nˈɪks", hurston: "hˈɜɹstən", arccorp: "ˈɑɹkkˌɔɹp", microtech: "mˈIkɹOtˌɛk", crusader: "kɹusˈAdəɹ",
  lorville: "lˈɔɹvɪl", orison: "ˈɔɹəsən", babbage: "bˈæbɪʤ", levski: "lˈɛvski", yela: "jˈɛlə", cellin: "sˈɛlɪn", daymar: "dˈAmɑɹ", aberdeen: "ˈæbəɹdˌin",
  arial: "ˈɛɹiəl", magda: "mˈæɡdə", ita: "ˈitə", wala: "wˈɑlə", lyria: "lˈɪɹiə", euterpe: "jutˈɜɹpi", calliope: "kəlˈIəpi", clio: "klˈiO",
  everus: "ˈɛvəɹəs", tressler: "tɹˈɛsləɹ", baijini: "bIʤˈini", seraphim: "sˈɛɹəfɪm", kareah: "kəɹˈiə", covalex: "kˈOvəlˌɛks", wikelo: "wˈIkəlO",
  monox: "mˈɑnɑks", ignis: "ˈɪɡnɪs", vatra: "vˈɑtɹə", vuur: "vˈʊɹ", adir: "ədˈɪɹ", fairo: "fˈɛɹO", fuego: "fwˈAɡO", orbituary: "ɔɹbˈɪʧuˌɛɹi", glaciem: "ɡlˈAsiəm",
  aegis: "ˈiʤɪs", idris: "ˈɪdɹɪs", vanduul: "vændˈul", aopoa: "AOpˈOə", banu: "bˈɑnu", esperia: "ɛspˈɪɹiə", mirai: "mˈiɹI", gatac: "ɡˈætæk", kruger: "kɹˈuɡəɹ",
  tumbril: "tˈʌmbɹɪl", railen: "ɹˈAlən", syulen: "sˈulən", ursa: "ˈɜɹsə", starfarer: "stˈɑɹfˌɛɹəɹ", starlancer: "stˈɑɹlˌænsəɹ", starlifter: "stˈɑɹlˌɪftəɹ", medivac: "mˈɛdɪvˌæk",
  auec: "ˈA jˈu ˈi sˈi", scu: "ˈɛs sˈi jˈu", mk: "mˈɑɹk", ii: "tˈu", iii: "θɹˈi", iv: "fˈɔɹ", hex: "hˈɛks", rsi: "ˈɑɹ ˈɛs ˈI", cig: "sˈi ˈI ʤˈi", misc: "mˈɪsk",
};
const VOWELS = "AIOQWYaiuæɑɐəɛɜɪɔʊʌᵻ";
const ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split(" ");
const TENS = "  twenty thirty forty fifty sixty seventy eighty ninety".split(" ");
export function numberWords(s) {
  if (s.includes(".")) { const [a, b] = s.split("."); return `${numberWords(a || "0")} point ${[...b].map((d) => ONES[+d]).join(" ")}`; }
  const n = parseInt(s, 10);
  if (s.length > 1 && s[0] === "0" || s.length > 9) return [...s].map((d) => ONES[+d]).join(" ");
  if (n < 20) return ONES[n];
  if (n < 100) return TENS[Math.floor(n / 10)] + (n % 10 ? " " + ONES[n % 10] : "");
  if (n < 1000) return `${ONES[Math.floor(n / 100)]} hundred${n % 100 ? " " + numberWords(String(n % 100)) : ""}`;
  if (n < 1e6) return `${numberWords(String(Math.floor(n / 1000)))} thousand${n % 1000 ? " " + numberWords(String(n % 1000)) : ""}`;
  return `${numberWords(String(Math.floor(n / 1e6)))} million${n % 1e6 ? " " + numberWords(String(n % 1e6)) : ""}`;
}
const ORDINAL = { one: "first", two: "second", three: "third", five: "fifth", eight: "eighth", nine: "ninth", twelve: "twelfth" };
const ordinal = (s) => numberWords(s).replace(/(\w+)$/, (w) => ORDINAL[w] || (w.endsWith("y") ? w.slice(0, -1) + "ieth" : w + "th"));

function known(w, dict) {
  const low = w.toLowerCase();
  if (NAMES[low]) return NAMES[low];
  let e = null;
  for (const d of dict) { e = d[low] || d[w] || d[w[0].toUpperCase() + low.slice(1)]; if (e) break; }
  return e && typeof e === "object" ? e.DEFAULT || null : e;
}
const lastOf = (p) => p.replace(/[ˈˌː]/g, "").slice(-1);
function addS(p) { const c = lastOf(p); return p + ("sʃʧzʒʤ".includes(c) ? "ᵻz" : "ptkfθ".includes(c) ? "s" : "z"); }
function addEd(p) { const c = lastOf(p); return p + (c === "t" || c === "d" ? "ᵻd" : "pkfθsʃʧ".includes(c) ? "t" : "d"); }
// A word that isn't in the list: take an ending off and look again, or cut it in two known words.
function derived(w, dict) {
  const low = w.toLowerCase(), stems = (cut, ...more) => [low.slice(0, -cut), ...more];
  const first = (list) => { for (const s of list) if (s.length > 1) { const p = known(s, dict); if (p) return p; } return null; };
  let p;
  if (/'s$/.test(low) && (p = known(low.slice(0, -2), dict) || derived(low.slice(0, -2), dict))) return addS(p);
  if (/ies$/.test(low) && (p = first([low.slice(0, -3) + "y"]))) return addS(p);
  if (/es$/.test(low) && (p = first([low.slice(0, -1), low.slice(0, -2)]))) return addS(p);
  if (/s$/.test(low) && !/ss$/.test(low) && (p = first(stems(1)) || (low.length > 4 && derived(low.slice(0, -1), dict)))) return addS(p);
  if (/ied$/.test(low) && (p = first([low.slice(0, -3) + "y"]))) return addEd(p);
  if (/ed$/.test(low) && (p = first([low.slice(0, -1), low.slice(0, -2), low.slice(0, -3)]))) return addEd(p);
  if (/ing$/.test(low) && (p = first([low.slice(0, -3), low.slice(0, -3) + "e", low.slice(0, -4)]))) return p + "ɪŋ";
  if (/ly$/.test(low) && (p = first(stems(2)))) return p + "li";
  if (/er$/.test(low) && (p = first([low.slice(0, -2), low.slice(0, -1)]))) return p + "əɹ";
  for (let i = low.length - 3; i >= 3; i--) { const a = known(low.slice(0, i), dict), b = known(low.slice(i), dict); if (a && b) return a + b.replace("ˈ", "ˌ"); }
  return null;
}
// Nothing worked: a plain reading of the letters. Rough, but better than silence.
const RULES = [["tion", "ʃən"], ["igh", "I"], ["sch", "ʃ"], ["ch", "ʧ"], ["sh", "ʃ"], ["th", "θ"], ["ph", "f"], ["ck", "k"], ["ng", "ŋ"], ["qu", "kw"], ["ee", "i"], ["ea", "i"], ["oo", "u"], ["ou", "W"], ["ow", "W"],
  ["oi", "Y"], ["oy", "Y"], ["ai", "A"], ["ay", "A"], ["au", "ɔ"], ["aw", "ɔ"], ["ar", "ɑɹ"], ["or", "ɔɹ"], ["er", "əɹ"], ["ir", "ɜɹ"], ["ur", "ɜɹ"], ["x", "ks"], ["c", "k"], ["j", "ʤ"], ["y", "i"], ["q", "k"],
  ["a", "æ"], ["e", "ɛ"], ["i", "ɪ"], ["o", "ɑ"], ["u", "ʌ"], ["g", "ɡ"], ["r", "ɹ"]];
function spelled(w) {
  let s = w.toLowerCase().replace(/[^a-z]/g, "").replace(/([a-z])\1/g, "$1"), out = "", stressed = false;
  if (s.length > 3) s = s.replace(/([^aeiou])e$/, "$1").replace(/a$/, "@");
  while (s) {
    const r = RULES.find(([k]) => s.startsWith(k)), v = s[0] === "@" ? "ə" : r ? r[1] : s[0];
    if (!stressed && VOWELS.includes(v[0]) && v !== "ə") { out += "ˈ"; stressed = true; }
    out += v; s = s.slice(r ? r[0].length : 1);
  }
  return out;
}
const letters = (w, dict) => [...w.toUpperCase()].map((c) => (dict[0][c] && typeof dict[0][c] === "string" ? dict[0][c] : spelled(c))).join(" ");

export function wordSounds(w, dict) {
  const caps = /^[A-Z]{2,4}$/.test(w) && !NAMES[w.toLowerCase()];
  if (caps && !(w.length > 3 && known(w, dict))) return letters(w, dict);
  return known(w, dict) || derived(w, dict) || (caps ? letters(w, dict) : spelled(w));
}
// "HUR-L3 is {5} km" -> one string of sound letters. dict: [gold, silver].
export function toSounds(text, dict) {
  const t = String(text).replace(/[‘’]/g, "'").replace(/%/g, " percent").replace(/\bGm\b/g, " gigameters").replace(/(\d),(?=\d{3})/g, "$1").replace(/(\d+)(st|nd|rd|th)\b/g, (_, n) => ordinal(n))
    .replace(/\d+(\.\d+)?/g, (n) => ` ${numberWords(n)} `).replace(/([a-z])([A-Z][a-z])/g, (m, a, b) => a + b).replace(/[-/_]/g, " ");
  const bits = t.match(/[A-Za-z][A-Za-z']*|[.,!?;:…—]/g) || [];
  const said = bits.map((b) => (/^[A-Za-z]/.test(b) ? wordSounds(b.replace(/'$/, ""), dict) : b));
  let out = "";
  bits.forEach((b, i) => {
    const nx = said[i + 1] || "", vowel = VOWELS.includes(nx.replace(/^[ˈˌ]/, "")[0]);
    const p = { the: vowel ? "ði" : "ðə", a: "ɐ", an: "ɐn", to: vowel ? "tʊ" : nx && !/^[.,!?;:…—]/.test(nx) ? "tə" : "tˈu", i: "ˌI", "i'm": "ˌIm", in: "ɪn", am: "ɐm" }[b.toLowerCase()] || said[i];
    out += (out && /^[A-Za-z]/.test(b) ? " " : "") + p;
  });
  return out;
}
