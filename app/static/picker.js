/* Long dropdowns are search fields, like the ship finder in the Shipyard: click, type a few letters, pick. The page still
   has its normal <select>, only hidden: choosing sets it and fires its usual events, and setting it changes the field, so
   no other code has to know. Not in Settings, and not for short lists. */
"use strict";
const PICKER_MIN = 6;
const pickerPlain = (t) => t.normalize("NFD").replace(/[^\p{L}\p{N} ]/gu, "").toLowerCase();      // "arcl3" finds ARC-L3
const pickerFor = (el) => !el.multiple && !el.closest("#tab-settings") && [...el.options].filter((o) => o.value !== "").length >= PICKER_MIN;
let picker = null;                                                       // the list that's open: { sel, input, list, items, rows, i, q }

// ---------------------------------------------------------------- the field that stands in for a select
function pickerSync(sel) {
  if (!pickerFor(sel)) {
    if (sel._pick) { if (picker && picker.sel === sel) closePicker(); sel._pick.remove(); sel._pick = null; sel.classList.remove("pick-src"); }
    return;
  }
  if (!sel._pick) {
    const input = sel._pick = document.createElement("input");
    input.type = "text"; input.className = "pick-in"; input.autocomplete = "off"; input.spellcheck = false; input.dataset.notr = "";
    if (sel.id) input.id = sel.id + "-pick";
    for (const a of ["title", "aria-label"]) if (sel.hasAttribute(a)) input.setAttribute(a, sel.getAttribute(a));
    input.setAttribute("role", "combobox"); input.setAttribute("aria-expanded", "false"); input.setAttribute("aria-autocomplete", "list");
    // These are the search field's own events. The page only hears the select's.
    input.addEventListener("input", (e) => { e.stopPropagation(); if (!picker || picker.input !== input) openPicker(sel); picker.q = input.value; drawPicker(); });
    input.addEventListener("change", (e) => e.stopPropagation());
    // A click on text that's all selected would drop the selection, and typing would then land inside the old name.
    input.addEventListener("mousedown", (e) => { if (document.activeElement === input && input.value && input.selectionStart === 0 && input.selectionEnd === input.value.length) e.preventDefault(); });
    input.addEventListener("click", () => { if (!picker || picker.input !== input) openPicker(sel); if (!picker.q) input.select(); });      // typing replaces the old name
    input.addEventListener("keydown", (e) => { e.stopPropagation(); pickerKey(e, sel); });
    // Later, because a redraw takes the focus away too: by then the list has moved to the new field (pickerMoved).
    input.addEventListener("blur", () => setTimeout(() => { if (picker && picker.input === input && document.activeElement !== input) closePicker(); }));
    sel.before(input);                                                   // before it, so a label's click goes to the field
    sel.classList.add("pick-src");
    if (!sel._pickSet) {
      sel._pickSet = true;
      for (const k of ["value", "selectedIndex"]) {                      // code that sets the select shows in the field too
        const own = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, k);
        Object.defineProperty(sel, k, { configurable: true, get() { return own.get.call(this); }, set(v) { own.set.call(this, v); pickerShow(this); } });
      }
    }
    pickerMoved(sel);
  }
  sel._pick.disabled = sel.disabled; sel._pick.hidden = sel.hidden;
  pickerShow(sel);
}
function pickerShow(sel) {
  const input = sel._pick, o = sel.selectedOptions[0];
  if (!input || (picker && picker.input === input)) return;               // you're typing in it
  const t = o ? o.text.trim() : "", empty = !o || o.value === "";          // "Pick a place" is a hint, not a choice
  input.placeholder = empty && t ? t : "Search"; input.value = empty ? "" : t;
}

// ---------------------------------------------------------------- the list
const pickerKeyOf = (sel) => (sel.id ? "#" + CSS.escape(sel.id) : "select" + [...sel.attributes].filter((a) => a.name.startsWith("data-")).map((a) => `[${a.name}="${CSS.escape(a.value)}"]`).join(""));
function openPicker(sel) {
  closePicker();
  const list = document.createElement("div"), key = pickerKeyOf(sel);
  list.className = "picker"; list.id = "picker-list"; list.dataset.notr = ""; list.setAttribute("role", "listbox");
  const items = [...sel.options].filter((o) => !o.hidden).map((o) => {
    const g = o.parentElement.tagName === "OPTGROUP" ? o.parentElement.label : "";
    return { v: o.value, t: o.text.trim(), g, off: o.disabled, on: o.selected, find: pickerPlain(`${o.text} ${g}`) + " " + pickerPlain(o.text).replace(/ /g, "") };
  });
  picker = { sel, input: sel._pick, list, items, rows: [], i: -1, q: "", key, at: [...document.querySelectorAll(key)].indexOf(sel) };
  picker.input.setAttribute("aria-expanded", "true"); picker.input.setAttribute("aria-controls", list.id);
  document.body.append(list);
  list.onmousedown = (e) => e.preventDefault();                          // the field keeps the focus
  list.onpointermove = (e) => { const r = e.target.closest("[data-i]"); if (r && +r.dataset.i !== picker.i) markPicker(+r.dataset.i, false); };
  list.onclick = (e) => { const r = e.target.closest("[data-i]"); if (r) choosePicker(+r.dataset.i, true); };
  placePicker(); drawPicker();
}
// The page redrew the select while its list was open: carry on with the new one.
function pickerMoved(sel) {
  const p = picker;
  if (!p || p.sel.isConnected || pickerKeyOf(sel) !== p.key || [...document.querySelectorAll(p.key)].indexOf(sel) !== p.at) return;
  const typed = p.input.value;
  p.sel = sel; p.input = sel._pick; p.input.value = typed;
  p.input.setAttribute("aria-expanded", "true"); p.input.setAttribute("aria-controls", p.list.id);
  p.input.focus({ preventScroll: true }); if (!p.q) p.input.select();
  placePicker();
}
function drawPicker() {
  const p = picker, words = pickerPlain(p.q).split(" ").filter(Boolean);
  p.rows = p.items.filter((o) => words.every((w) => o.find.includes(w)));
  // In a plain list, names with a word that starts like that come first. A grouped list keeps its groups together.
  if (words.length && !p.items.some((o) => o.g)) {
    const early = (o) => ` ${pickerPlain(o.t)}`.includes(" " + words[0]);
    p.rows = [...p.rows.filter(early), ...p.rows.filter((o) => !early(o))];
  }
  let g = "";
  p.list.replaceChildren(...p.rows.flatMap((o, i) => {
    const out = [];
    if (o.g !== g) { g = o.g; if (g) { const h = document.createElement("div"); h.className = "picker-g"; h.textContent = g; out.push(h); } }
    const d = document.createElement("div");
    d.className = "picker-o"; d.id = `picker-${i}`; d.dataset.i = i; d.textContent = o.t; d.setAttribute("role", "option"); d.setAttribute("aria-selected", o.on);
    if (o.off) d.setAttribute("aria-disabled", "true");
    out.push(d); return out;
  }));
  if (!p.rows.length) { const d = document.createElement("div"); d.className = "empty"; d.textContent = "Nothing matches."; p.list.append(d); }
  p.list.scrollTop = 0;
  const cur = words.length ? -1 : p.rows.findIndex((o) => o.on);
  markPicker(cur >= 0 ? cur : p.rows.length ? 0 : -1, cur > 0);
}
function markPicker(i, scroll = true) {
  const p = picker; p.i = i;
  p.list.querySelector(".on")?.classList.remove("on");
  const r = p.list.querySelector(`[data-i="${i}"]`);
  if (!r) { p.input.removeAttribute("aria-activedescendant"); return; }
  r.classList.add("on"); p.input.setAttribute("aria-activedescendant", r.id);
  if (scroll) r.scrollIntoView({ block: "nearest" });
}
function placePicker() {
  const p = picker;
  if (!p || !p.input.isConnected) return;
  if (!p.input.getClientRects().length) { closePicker(); return; }
  const r = p.input.getBoundingClientRect(), W = document.documentElement.clientWidth, H = window.visualViewport ? visualViewport.height : innerHeight;
  const w = Math.min(Math.max(r.width, 260), W - 16), below = H - r.bottom - 12, above = r.top - 12, up = below < 260 && above > below;
  Object.assign(p.list.style, { width: w + "px", left: Math.max(8, Math.min(r.left, W - w - 8)) + "px", maxHeight: Math.max(140, Math.min(420, up ? above : below)) + "px",
    top: up ? "" : r.bottom + 4 + "px", bottom: up ? innerHeight - r.top + 4 + "px" : "" });
}
function closePicker() {
  if (!picker) return;
  const { sel, input, list } = picker; picker = null; list.remove();
  input.setAttribute("aria-expanded", "false"); input.removeAttribute("aria-activedescendant"); input.removeAttribute("aria-controls");
  pickerShow(sel);
}
function choosePicker(i, leave) {
  const o = picker.rows[i], { sel, input } = picker;
  if (!o || o.off) return;
  closePicker();
  if (leave) input.blur();
  if (sel.value === o.v || ![...sel.options].some((x) => x.value === o.v)) return;
  sel.value = o.v;
  sel.dispatchEvent(new Event("input", { bubbles: true })); sel.dispatchEvent(new Event("change", { bubbles: true }));
}
function pickerKey(e, sel) {
  const k = e.key;
  if (!picker || picker.sel !== sel) {
    if (["Enter", "ArrowDown", "ArrowUp"].includes(k)) { e.preventDefault(); sel._pick.select(); openPicker(sel); }
    return;
  }
  const n = picker.rows.length;
  if (k === "Escape") { e.preventDefault(); closePicker(); sel._pick.select(); }
  else if (k === "Enter") { e.preventDefault(); choosePicker(picker.i); }
  else if (n && ["ArrowDown", "ArrowUp", "PageDown", "PageUp"].includes(k)) {
    e.preventDefault();
    markPicker(Math.max(0, Math.min(n - 1, picker.i + { ArrowDown: 1, ArrowUp: -1, PageDown: 8, PageUp: -8 }[k])));
  }
}
addEventListener("resize", placePicker);
addEventListener("scroll", (e) => { if (picker && e.target !== picker.list) placePicker(); }, true);

document.querySelectorAll("select").forEach(pickerSync);
new MutationObserver((changes) => {                                      // selects the page draws or refills later
  const found = new Set();
  for (const m of changes) {
    const s = m.target.closest("select");
    if (s) found.add(s);
    else for (const n of m.addedNodes) if (n.nodeType === 1) { if (n.tagName === "SELECT") found.add(n); else n.querySelectorAll("select").forEach((x) => found.add(x)); }
  }
  for (const s of found) if (s.isConnected) pickerSync(s);
  if (picker && !picker.input.isConnected) closePicker();
}).observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["disabled"] });
