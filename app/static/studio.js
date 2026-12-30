// The voice studio (docs/ship-voice.md): describe a voice, write its words, render them, and play the finished files in
// flight. A plain script after shipvoice.js. The rendering is done by the app (studio.py) before you fly; playing is all this
// does with a voice then. Nothing here sends anything to the game.
"use strict";
let ST = null, stVoice = "", stTimer = 0, stSeen = -1, stTurn = 0, stHeld = false;
const stLines = new Map(), stSound = new Map(), stLast = {};
// What the built-in callouts are called in the studio. Their words can be changed there.
const ACT_OF = { "Pull up": "pull_up", Terrain: "terrain", Missile: "missile", "Shields low": "shields_low", "Shields down": "shields_down", "Hull at fifty percent": "hull_half", "Hull critical": "hull_critical",
  "Shields powered off": "shields_off", "Check gear": "gear_check", "Sink rate": "sink_rate", Touchdown: "touchdown", 500: "h500", 100: "h100", 50: "h50", 20: "h20", 10: "h10", "Quantum ready": "qt_ready", Arriving: "qt_arriving",
  "Quantum travel complete": "qt_done", "Stop now": "stop_now", "Stop in thirty seconds": "stop_30", 5: "count_5", "Landing grade S": "grade_S", "Landing grade A": "grade_A", "Landing grade B": "grade_B", "Landing grade C": "grade_C", "Landing grade D": "grade_D" };
const NOW = new Set(["pull_up", "terrain", "missile", "shields_down", "hull_critical", "sink_rate", "stop_now"]);      // these cut in
const IDEAS = ["An older British woman with a warm, low, calm voice, slightly amused", "A gruff middle-aged American man with a gravelly deep voice, dry and tired of everything", "A young Irish woman with a bright, quick, cheeky voice, smiling as she talks",
  "A calm young man with a soft Scottish accent", "A deep, slow, elderly man who has seen everything", "A confident Australian woman, relaxed and friendly", "A cold elegant woman, quiet and exact, almost a machine"];

// ------------------------------------------------------------------ in flight: only files
// Which studio voice a ship speaks with: its own, else the one for all ships, else none ("quick" says none on purpose).
function stPack(cls) {
  const st = (S && S.settings) || {}, own = cls && st.ship_voices && st.ship_voices[cls] && st.ship_voices[cls].pack;
  return own === "quick" ? "" : own || st.ship_voice_default || "";
}
async function stFetch(vid) {
  if (!vid) return null;
  const at = ST ? ST.version : 0, had = stLines.get(vid);
  if (had && had.at === at) { stLoad(); return had; }          // and any line that failed to load
  const l = await getJson("/api/studio_lines?voice=" + vid);
  if (!l) return had || null;
  const v = { at, ...l };
  stLines.set(vid, v);
  for (const f of new Set([...Object.values(l.actions).flat(), ...Object.values(l.texts)])) if (!stSound.has(`${vid}/${f}`)) stSound.set(`${vid}/${f}`, null);
  stLoad(vid);
  return v;
}
// Every line decoded and waiting, so a warning plays the moment it's needed.
let stLoading = false;
async function stLoad() {
  if (stLoading) return;
  stLoading = true;
  try { for (const [k, b] of stSound) if (!b) { const r = await fetch("/studio/" + k); if (r.ok) stSound.set(k, await svDecode(await r.arrayBuffer())); else stSound.delete(k); } } catch { /* the app is restarting: next time */ }
  stLoading = false;
}
async function stGet(vid, f) {
  const k = `${vid}/${f}`;
  if (stSound.get(k)) return stSound.get(k);
  try { const r = await fetch("/studio/" + k); if (!r.ok) return null; const b = await svDecode(await r.arrayBuffer()); if (vid !== "takes") stSound.set(k, b); return b; } catch { return null; }
}
function stStart(buffer, v) {
  const c = svAudio(), n = c.createBufferSource(), rate = v ? svRate(v) : 1;
  n.buffer = buffer; n.playbackRate.value = rate; n.connect(svChain(v ? v.fx : "clean"));
  const at = Math.max(c.currentTime + 0.02, svEnds);
  n.start(at); svEnds = at + buffer.duration / rate + 0.15;
  svPlaying.add(n); n.onended = () => svPlaying.delete(n); svCheck();
}
async function stPlay(vid, f, v, cut) { const b = await stGet(vid, f); if (!b) return false; if (cut) svHush(); stStart(b, v); return true; }
// One of an action's lines, not the same one twice in a row. True if there was one ready to play.
function stAct(act, cls = svAboard()) {
  const vid = stPack(cls), l = vid && stLines.get(vid), all = ((l && l.actions[act]) || []).filter((f) => stSound.get(`${vid}/${f}`));
  if (!all.length) return false;
  const some = all.length > 1 ? all.filter((f) => f !== stLast[act]) : all, f = some[Math.floor(Math.random() * some.length)];
  stLast[act] = f;
  if (NOW.has(act)) svHush();
  stStart(stSound.get(`${vid}/${f}`), svSound(cls));
  return true;
}
// shipvoice.js asks here first. True: said in the ship's studio voice.
function stSay(text) {
  const t = String(text);
  if (ACT_OF[t]) return stAct(ACT_OF[t]);
  return false;
}
// A remark from your history, if it was made ahead of time.
async function stRemark(cls, text, v) { const vid = stPack(cls), l = vid && await stFetch(vid); return !!(l && l.texts[text]) && stPlay(vid, l.texts[text], v, false); }
// Moments that only a studio voice speaks about: gear, power, the start of a jump, the planner's count.
let stWas = null;
function stMoments(T) {
  const sh = !PHONE && T && T.live && T.view && T.view.ship, st = (S && S.settings) || {};
  if (!sh || !st.ship_talk || !st.ship_voice_all || !stPack(sh.class)) { stWas = null; return; }
  const now = { ship: sh.name, gear: sh.gear, qt: sh.qt && sh.qt.state, on: sh.power ? !!sh.power.powerplants : null }, was = stWas;
  stWas = now;
  if (!was || was.ship !== now.ship) return;
  if (now.on != null && was.on != null && now.on !== was.on) { stAct(now.on ? "power_on" : "power_off", sh.class); return; }
  if (now.gear !== was.gear) { if (now.gear === "deployed" && was.gear !== undefined) stAct("gear_down", sh.class); if (now.gear === "retracted" && was.gear !== undefined) stAct("gear_up", sh.class); }
  if (now.qt === "traveling" && was.qt !== "traveling") stAct("qt_go", sh.class);
}

// ------------------------------------------------------------------ the page
async function loadStudio() {
  if (PHONE) return;
  const d = await getJson("/api/studio");
  if (!d || !d.voices) return;
  ST = d; stSeen = d.version;
  if (!d.voices.some((v) => v.id === stVoice)) stVoice = stPack(svShip) || (d.voices[0] || {}).id || "";
  if (!d.voices.some((v) => v.id === stVoice)) stVoice = (d.voices[0] || {}).id || "";
  for (const v of d.voices) if (stLines.has(v.id) || v.id === stPack(svAboard()) || v.id === stPack(svShip)) stFetch(v.id);
  drawStudio(); stPoll();
}
const stWorking = () => ST && (ST.busy || ST.done < ST.total || (ST.pack.job && !ST.pack.job.finished));
function stPoll() {
  clearTimeout(stTimer);
  if (!stWorking()) return;
  stTimer = setTimeout(async () => {
    const d = await getJson("/api/studio?short=1");
    if (d) { const fresh = d.version !== stSeen || (d.ready && !ST.ready) || !(d.busy || d.done < d.total); Object.assign(ST, d); if (fresh) { await loadStudio(); return; } drawStudioState(); }
    stPoll();
  }, 700);
}
async function stDo(b, quiet) {
  const r = await post("/api/studio", b);
  if (!r || !r.ok) { toast((r && r.error) || "That didn't work", "warn"); return null; }
  if (!quiet) await loadStudio();
  return r;
}
function drawStudioState() {
  const p = ST.pack.models[0], job = ST.pack.job, pct = job ? 100 * job.done / Math.max(1, job.total) : 0;
  html("#st-pack", !p ? "" : ST.ready ? `<p class="small">Studio installed. <button class="small-btn ghost" data-st="remove">Remove it (${(p.mb / 1000).toFixed(1)} GB)</button></p><p class="small muted">Your voices and their lines stay when you remove it: they're finished sound files.</p>`
    : job && !job.finished ? `<p class="small">Downloading: ${Math.round(pct)}% of ${(job.total / 1e9).toFixed(1)} GB <button class="small-btn" data-st="stop_download">Stop</button></p><div class="mfd-bar"><i style="width:${pct}%"></i></div>`
    : `<p>To make voices you need the studio: <b>${(p.mb / 1000).toFixed(1)} GB</b>, once, and a graphics card with about 5 GB free. It runs on your PC only. Voice files from someone else play without it.</p>${job && job.error ? `<p class="small bad-text">${esc(job.error)}</p>` : ""}<button class="primary" data-st="download">Download the studio</button>`);
  const busy = ST.busy || ST.done < ST.total;
  html("#st-busy", `${busy ? `<div class="row"><b>Making ${Math.min(ST.total, ST.done + 1)} of ${ST.total}</b><span class="small muted grow">${ST.busy ? `“${esc(ST.busy.text.slice(0, 70))}”` : ""}</span><button class="small-btn" data-st="cancel">Stop</button></div><div class="mfd-bar"><i style="width:${100 * ST.done / Math.max(1, ST.total)}%"></i></div>` : ""}
    ${ST.error ? `<p class="small bad-text">${esc(ST.error)}</p>` : ""}${busy && ST.playing ? `<p class="small warn-text">Star Citizen is running: this borrows the graphics card for a few seconds per line.</p>` : ""}`);
}
// Who speaks with a voice: "all your ships", "2 ships", or "" when nothing does.
function stUsers(vid) {
  const st = S.settings, n = Object.values(st.ship_voices || {}).filter((x) => x && x.pack === vid).length;
  return st.ship_voice_default === vid ? "all your ships" : n ? `${n} ship${n === 1 ? "" : "s"}` : "";
}
const stSize = (b) => b >= 1e9 ? `${(b / 1e9).toFixed(1)} GB` : b >= 1e5 ? `${(b / 1e6).toFixed(1)} MB` : b ? "under 0.1 MB" : "0 MB";
const stUnused = () => ST.voices.filter((v) => !stUsers(v.id));
function drawStorage() {
  const r = ST.storage, un = stUnused(), sum = (l) => l.reduce((n, v) => n + (r.voices[v.id] || 0), 0);
  const line = (name, more, size, btn) => `<div class="st-store"><div><b>${name}</b><div class="small muted">${more}</div></div><span class="num">${stSize(size)}</span><div class="st-store-do">${btn}</div></div>`;
  $("#st-room").hidden = !(ST.voices.length || r.clean || r.shared);
  html("#st-store", `<p class="small" style="margin-top:0">Your voices use <b>${stSize(sum(ST.voices))}</b>.${r.studio ? ` The studio itself is ${stSize(r.studio)}: remove it above when you're done making voices. They keep working.` : ""}</p>
    ${ST.voices.map((v) => { const made = Object.values(v.said).flat().some((x) => x.ok); return line(esc(v.name), stUsers(v.id) ? `Used by ${stUsers(v.id)}` : "Not used by any ship", r.voices[v.id] || 0,
      `${made ? `<button class="small-btn ghost" data-st="delete_lines" data-v="${v.id}">Delete lines</button>` : ""}${v.memories ? `<button class="small-btn ghost" data-st="forget" data-v="${v.id}">Delete ${v.memories} remark${v.memories === 1 ? "" : "s"}</button>` : ""}<button class="small-btn ghost" data-st="delete" data-v="${v.id}">Delete voice</button>`); }).join("")}
    ${r.clean ? line("Takes and tries", "Old takes and sound booth lines. Cleared when the app starts, too", r.clean, `<button class="small-btn ghost" data-st="clean">Delete</button>`) : ""}
    ${r.shared ? line("Files you shared", "Copies made by Share it as a file", r.shared, `<button class="small-btn ghost" data-st="delete_shared">Delete</button>`) : ""}
    ${un.length ? `<button class="small-btn" data-st="delete_unused" style="margin-top:10px">Delete ${un.length} unused voice${un.length === 1 ? "" : "s"} (${stSize(sum(un))})</button>` : ""}`);
}
// The page's own copies go too, or a line made again would play the old sound.
function stForgetSounds(vid) { stLines.delete(vid); for (const k of [...stSound.keys()]) if (k.startsWith(vid + "/")) stSound.delete(k); }
function drawStudio() {
  if (!ST || !SV || !S || !$("#st-pack") || stHeld) return;
  drawStudioState(); drawStorage();
  const vid = stPack(svShip), own = ((S.settings.ship_voices || {})[svShip] || {}).pack || "", names = ST.voices.map((v) => `<option value="${v.id}">${esc(v.name)}</option>`).join("");
  html("#st-pick", `<option value="">${S.settings.ship_voice_default ? "Same as my other ships" : "Quick voice"}</option>${S.settings.ship_voice_default ? `<option value="quick">Quick voice</option>` : ""}${names ? `<optgroup label="Studio voices">${names}</optgroup>` : ""}`);
  $("#st-pick").value = own;
  $("#st-all").checked = !!vid && S.settings.ship_voice_default === vid; $("#st-all").disabled = !vid;
  html("#st-ideas", IDEAS.map((t, i) => `<button class="chip" data-idea="${i}">${esc(t.split(",")[0].replace(/ with .*| who .*/, ""))}</button>`).join(""));
  html("#st-takes", ST.takes.length ? [...ST.takes].reverse().map((t, i) => `<div class="bt-row"><button class="small-btn" data-st="hear" data-v="takes" data-f="${t.f}" aria-label="Play take ${ST.takes.length - i}">&#9654;</button><div class="grow"><b>Take ${ST.takes.length - i}</b><div class="small muted">${esc(t.desc)}</div></div><button class="small-btn primary" data-st="use" data-f="${t.f}">Keep this voice</button><button class="small-btn ghost" data-st="drop_take" data-f="${t.f}" aria-label="Delete this take">✕</button></div>`).join("") : "");
  const v = ST.voices.find((x) => x.id === stVoice);
  $("#st-words").hidden = !v;
  if (!v) return;
  html("#st-which", ST.voices.map((x) => `<option value="${x.id}" ${x.id === stVoice ? "selected" : ""}>${esc(x.name)}</option>`).join(""));
  html("#st-info", `<span class="small muted">“${esc(v.desc)}”</span><label class="st-act-pick">When a line is urgent or quick <select data-st-act><option value="">stay the same person</option><option value="1" ${v.act ? "selected" : ""}>act it out (the voice can change)</option></select></label>`);
  html("#st-do", `<button class="primary" data-st="render" ${v.missing && ST.ready ? "" : "disabled"}>${v.missing ? `Render ${v.missing} line${v.missing === 1 ? "" : "s"}` : "Everything is rendered"}</button><button class="small-btn" data-st="hear" data-v="${v.id}" data-f="ref.wav">&#9654; The voice</button>
    <button class="small-btn" data-st="rename">Rename</button><button class="small-btn" data-st="export">Share it as a file</button><button class="small-btn ghost" data-st="delete">Delete</button>
    <button class="small-btn ghost" data-st="memories" title="Lines about your own history, made while you're not playing">${v.memories} remark${v.memories === 1 ? "" : "s"} ready. Make more</button>`);
  if ($("#st-list").contains(document.activeElement) && document.activeElement.tagName === "INPUT") {      // you're typing in it: only the buttons change
    for (const row of $$("#st-list .st-row")) {
      const r = v.said[row.closest("[data-a]").dataset.a][+row.dataset.i];
      if (!r) continue;
      const b = row.querySelector("[data-st=line]");
      b.innerHTML = stPlayText(r); b.disabled = !(r.ok || ST.ready); row.querySelector("[data-st=again]").disabled = !(r.ok && ST.ready);
    }
    return;
  }
  const groups = {}, open = new Set($$("#st-list details").filter((d) => d.open).map((d) => d.dataset.g));
  for (const [a, x] of Object.entries(ST.actions)) (groups[x.group] ||= []).push([a, x.when]);
  html("#st-list", Object.entries(groups).map(([g, acts], gi) => `<details data-g="${g}" ${open.size ? (open.has(g) ? "open" : "") : gi ? "" : "open"}><summary>${g}</summary>${acts.map(([a, when]) => `<div class="st-act" data-a="${a}"><div class="st-when">${esc(when)}${v.own.includes(a) ? ` <button class="small-btn ghost" data-st="builtin" title="Back to the built-in words">Reset</button>` : ""}</div>
      <div class="st-rows">${v.said[a].map((r, i) => `<div class="st-row" data-i="${i}"><button class="small-btn" data-st="line" ${r.ok || ST.ready ? "" : "disabled"} title="Play these words. New ones are made first">${stPlayText(r)}</button>
        <input data-k="text" maxlength="240" value="${esc(r.text)}" aria-label="Words"><input data-k="how" maxlength="120" value="${esc(r.how)}" placeholder="how? urgent, calm, amused..." aria-label="How to say it">
        <button class="small-btn ghost" data-st="again" title="Make it again, a little different" ${r.ok && ST.ready ? "" : "disabled"}>&#8635;</button><button class="small-btn ghost" data-st="drop" aria-label="Remove this line">✕</button></div>`).join("") || `<p class="small muted">Says nothing.</p>`}
      <button class="small-btn ghost" data-st="add" ${v.said[a].length >= 8 ? "disabled" : ""}>Add another way to say it</button></div></div>`).join("")}</details>`).join(""));
}
const stPlayText = (r) => r.ok ? "&#9654;" : "Make";
const stSaid = (a) => ST.voices.find((x) => x.id === stVoice).said[a];
// An action's lines as the boxes show them now, saved or not: two quick changes mustn't undo each other.
function stRows(a) {
  return stSaid(a).map(({ text, how, n }, i) => {
    const box = (k) => $(`#st-list [data-a="${a}"] .st-row[data-i="${i}"] input[data-k=${k}]`), t = box("text") ? box("text").value : text, h = box("how") ? box("how").value : how;
    return t === text && h === how ? { text, how, n } : { text: t, how: h, n: 0 };
  });
}
// Plays what the boxes say: saves a change and makes the line first when it's new.
async function stHearRow(a, i, again) {
  const vid = stVoice, rows = stRows(a), mine = ++stTurn;
  if (!rows[i]) return;
  svAudio(); svHush();
  if (again) rows[i].n += 1;
  if (rows.some((r, j) => { const s = stSaid(a)[j]; return r.text !== s.text || r.how !== s.how || r.n !== s.n; }) && !(await stKeep(a, rows))) return;
  const r = stVoice === vid && stSaid(a)[i];
  if (!r) return;
  if (!r.ok) {
    if (!ST.ready) { toast("Download the studio to make this line", "warn"); return; }
    if (!(await stDo({ do: "line", voice: vid, f: r.f })) || !(await stMade(vid, r.f, r.text))) return;
    await loadStudio();
  }
  if (mine === stTurn && !(await stPlay(vid, r.f, svSound(svShip), true))) toast("That file is gone", "warn");      // unless you pressed another one meanwhile
}
// Waits for a line that's being made. A file can be there and still be thrown away for being too long or short, so its job has to be over.
async function stMade(vid, f, text) {
  for (let i = 0; i < 400; i++) {
    await new Promise((ok) => setTimeout(ok, 400));
    const h = await fetch(`/studio/${vid}/${f}`).catch(() => null), d = await getJson("/api/studio?short=1");
    if (!d) continue;
    if (h && h.ok && !(d.busy && d.busy.text === text)) return true;
    if (!(h && h.ok) && !d.busy && d.done >= d.total) return false;                  // stopped or failed: the page says why
  }
  return false;
}
const stKeep = (a, rows) => stDo({ do: "edit", voice: stVoice, phrases: { [a]: rows } });
// Saves settings and uses them at once, without waiting for the app to send them back.
async function stSet(x) { const r = await saveSettings(x); if (r && r.ok === false) toast(r.error, "warn"); else if (S) Object.assign(S.settings, x); return r; }
async function stShip(pack) {      // this ship speaks with that voice
  await stSet({ ship_voices: { ...(S.settings.ship_voices || {}), [svShip]: { ...(svSound(svShip) || {}), ...(svDraft || {}), pack: pack || undefined } } });
  stPrepareAboard(); drawShipVoice(); drawStudio();
}
function stPrepareAboard() { const v = stPack(svAboard()); if (v) stFetch(v); }
if (!PHONE) {
  const box = $("#sub-shipvoice");
  // Pressing a button right after typing saves first. Drawing the page anew in the middle of the press would lose the click.
  box.addEventListener("pointerdown", (e) => { stHeld = !!e.target.closest("[data-st]"); });
  for (const k of ["pointerup", "pointercancel"]) addEventListener(k, () => { if (stHeld) setTimeout(() => { stHeld = false; drawStudio(); }, 0); });
  box.addEventListener("change", async (e) => {
    const t = e.target, row = t.closest(".st-row");
    if (t.id === "sv-ship") { stVoice = stPack(svShip) || stVoice; drawStudio(); }
    if (t.id === "st-pick") { if (t.value && t.value !== "quick") stVoice = t.value; await stShip(t.value); }
    if (t.id === "st-all") { const v = stPack(svShip); await stSet({ ship_voice_default: t.checked ? v : "" }); if (!t.checked) await stShip(v); else await stShip(""); }
    if (t.matches("[data-st-act]")) { stForgetSounds(stVoice); if (await stDo({ do: "edit", voice: stVoice, act: !!t.value })) toast("Its lines need rendering again now."); }
    if (t.id === "st-which") { stVoice = t.value; drawStudio(); }
    if (row && t.dataset.k) { const a = row.closest("[data-a]").dataset.a, rows = stRows(a); t.blur(); stKeep(a, rows); }
  });
  box.addEventListener("click", async (e) => {
    const idea = e.target.closest("[data-idea]"), b = e.target.closest("[data-st]");
    if (idea) { $("#st-desc").value = IDEAS[+idea.dataset.idea]; return; }
    if (!b || !ST) return;
    const k = b.dataset.st, act = b.closest("[data-a]"), a = act && act.dataset.a, row = b.closest(".st-row"), i = row ? +row.dataset.i : -1, v = ST.voices.find((x) => x.id === stVoice), f = b.dataset.f;
    if (k === "hear") { svHush(); if (!(await stPlay(b.dataset.v, f, b.dataset.v === "takes" || f === "ref.wav" ? null : svSound(svShip), true))) toast("That file is gone", "warn"); return; }
    if (k === "takes") { svAudio(); await stDo({ do: "takes", desc: $("#st-desc").value }); }
    if (k === "use") {
      const name = $("#st-name").value.trim(), r = await stDo({ do: "use", f, name }, true); if (!r) return;
      stVoice = r.voice; await stShip(r.voice); await loadStudio();
      if (ST.voices.length === 1) { await stSet({ ship_voice_default: r.voice }); await stShip(""); }       // your first voice speaks for every ship
      toast("Kept. Now check its words below, then press Render."); $("#st-words").scrollIntoView({ behavior: "smooth", block: "start" });
    }
    if (k === "render") stDo({ do: "render", voice: stVoice });
    if (k === "line" || k === "again") stHearRow(a, i, k === "again");
    if (k === "add") { const rows = stRows(a); rows.push({ text: "New line.", how: rows.length ? rows[0].how : "", n: 0 }); await stKeep(a, rows); const inp = $$(`[data-a="${a}"] input[data-k=text]`).at(-1); if (inp) { inp.focus(); inp.select(); } }
    if (k === "drop") { const rows = stRows(a); rows.splice(i, 1); stKeep(a, rows); }
    if (k === "builtin") { const r = await post("/api/studio", { do: "edit", voice: stVoice, phrases: { [a]: (await getJson("/api/studio?defaults=1")).defaults[a] } }); if (r && r.ok) loadStudio(); }
    if (k === "rename") { const n = prompt("Name this voice", v.name); if (n) stDo({ do: "edit", voice: stVoice, name: n }); }
    const on = ST.voices.find((x) => x.id === b.dataset.v) || v, again = ST.ready ? "You can render them again." : "Without the studio you can't make them again.";
    if (k === "delete") {
      const who = stUsers(on.id);
      if (!confirm(`Delete "${on.name}" and all its lines? This can't be undone.${who ? ` It speaks for ${who}.` : ""}`)) return;
      const st = S.settings;
      if (who) await stSet({ ship_voices: Object.fromEntries(Object.entries(st.ship_voices || {}).map(([c, x]) => [c, x.pack === on.id ? { ...x, pack: undefined } : x])), ...(st.ship_voice_default === on.id ? { ship_voice_default: "" } : {}) });
      stForgetSounds(on.id); await stDo({ do: "delete", voice: on.id }); drawShipVoice();
    }
    if (k === "delete_unused") {
      const un = stUnused();
      if (!un.length || !confirm(`Delete ${un.map((x) => `"${x.name}"`).join(", ")} and all their lines? This can't be undone.`)) return;
      un.forEach((x) => stForgetSounds(x.id)); stDo({ do: "delete", voices: un.map((x) => x.id) });
    }
    if (k === "delete_lines") { if (!confirm(`Delete the finished lines of "${on.name}"? The voice and its words stay. ${again}`)) return; stForgetSounds(on.id); stDo({ do: k, voice: on.id }); }
    if (k === "forget") { if (!confirm(`Delete the remarks "${on.name}" has ready? New ones are made while you're not playing, as long as a ship uses this voice.`)) return; stForgetSounds(on.id); stDo({ do: k, voice: on.id }); }
    if (k === "drop_take") stDo({ do: k, f });
    if (k === "clean" || k === "delete_shared") { if (k === "delete_shared" && !confirm("Delete the voice files you made for sharing? Your voices stay.")) return; if (await stDo({ do: k })) { if (k === "clean") { btRows = btRows.filter((x) => !x.file); btDraw(""); } toast("Deleted"); } }
    if (k === "export") { const r = await stDo({ do: "export", voice: stVoice }, true); if (r) toast(`Saved as ${r.file}. It holds the voice and its words, not your history.`); }
    if (k === "packs") { const r = await stDo({ do: "packs" }); if (r) toast(r.got.length ? `Added: ${r.got.join(", ")}` : "Put a .scvoice file in the folder that just opened, then press this again."); }
    if (k === "memories") { const r = await stDo({ do: "memories" }); if (r) toast(r.n ? `Making ${r.n} remarks` : "Nothing new to say yet"); }
    if (["download", "stop_download", "remove", "cancel"].includes(k)) { if (k === "remove" && !confirm("Remove the studio? Your voices stay.")) return; stDo({ do: k }); }
  });
  loadStudio();
}
// The sound booth with a studio voice: your words, made on the spot.
async function stBooth(vid, text, how) {
  const r = await stDo({ do: "try", voice: vid, text, how });
  if (!r) return null;
  return await stMade("takes", r.f, text) ? r.f : null;
}
