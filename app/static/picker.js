/* Long dropdowns get a search box. The page keeps its normal <select>: only the list that opens is ours, and choosing an
   entry sets the select and fires its usual events, so no other code has to know. Not in Settings, and not for short lists. */
"use strict";
const PICKER_MIN = 6;
const pickerPlain = (t) => t.normalize("NFD").replace(/[^\p{L}\p{N} ]/gu, "").toLowerCase();      // "arcl3" finds ARC-L3
const pickerFor = (el) => el instanceof HTMLSelectElement && !el.disabled && !el.multiple && !el.closest("#tab-settings")
  && [...el.options].filter((o) => o.value !== "").length >= PICKER_MIN;
let picker = null;

function openPicker(sel, typed = "") {
  closePicker();
  // A page may redraw its select while the list is open, so remember how to find it again.
  const key = sel.id ? "#" + CSS.escape(sel.id) : "select" + [...sel.attributes].filter((a) => a.name.startsWith("data-")).map((a) => `[${a.name}="${CSS.escape(a.value)}"]`).join("");
  const at = [...document.querySelectorAll(key)].indexOf(sel);
  const items = [...sel.options].filter((o) => !o.hidden).map((o) => {
    const g = o.parentElement.tagName === "OPTGROUP" ? o.parentElement.label : "";
    return { v: o.value, t: o.text.trim(), g, off: o.disabled, on: o.selected, find: pickerPlain(`${o.text} ${g}`) + " " + pickerPlain(o.text).replace(/ /g, "") };
  });
  const box = document.createElement("div"), input = document.createElement("input"), list = document.createElement("div");
  box.className = "picker"; box.dataset.notr = "";
  input.type = "search"; input.placeholder = "Search"; input.value = typed; input.autocomplete = "off"; input.spellcheck = false;
  input.setAttribute("role", "combobox"); input.setAttribute("aria-expanded", "true"); input.setAttribute("aria-controls", "picker-list");
  input.setAttribute("aria-label", "Search this list");
  list.className = "picker-list"; list.id = "picker-list"; list.setAttribute("role", "listbox");
  box.append(input, list); document.body.append(box);
  picker = { box, input, list, items, rows: [], i: -1, find: () => (sel.isConnected ? sel : document.querySelectorAll(key)[at]) };
  placePicker(); drawPicker(!typed);
  input.focus({ preventScroll: true });
  input.oninput = () => drawPicker(false);
  input.onkeydown = (e) => {
    const n = picker.rows.length, k = e.key;
    if (k === "Escape" || k === "Tab") { e.preventDefault(); e.stopPropagation(); closePicker(true); }
    else if (k === "Enter") { e.preventDefault(); choosePicker(picker.i); }
    else if (n && ["ArrowDown", "ArrowUp", "PageDown", "PageUp"].includes(k)) {
      e.preventDefault();
      markPicker(Math.max(0, Math.min(n - 1, picker.i + { ArrowDown: 1, ArrowUp: -1, PageDown: 8, PageUp: -8 }[k])));
    }
  };
  list.onpointermove = (e) => { const r = e.target.closest("[data-i]"); if (r && +r.dataset.i !== picker.i) markPicker(+r.dataset.i, false); };
  list.onclick = (e) => { const r = e.target.closest("[data-i]"); if (r) choosePicker(+r.dataset.i); };
}
function drawPicker(atCurrent) {
  const p = picker, words = pickerPlain(p.input.value).split(" ").filter(Boolean);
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
  const cur = p.rows.findIndex((o) => o.on);
  markPicker(atCurrent && cur >= 0 ? cur : p.rows.length ? 0 : -1, atCurrent && cur > 0);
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
  const p = picker, sel = p && p.find();
  if (!p) return;
  if (!sel || !sel.getClientRects().length) { closePicker(); return; }
  const r = sel.getBoundingClientRect(), W = document.documentElement.clientWidth, H = window.visualViewport ? visualViewport.height : innerHeight;
  const w = Math.min(Math.max(r.width, 260), W - 16), below = H - r.bottom - 12, above = r.top - 12, up = below < 260 && above > below;
  Object.assign(p.box.style, { width: w + "px", left: Math.max(8, Math.min(r.left, W - w - 8)) + "px", maxHeight: Math.max(140, Math.min(420, up ? above : below)) + "px",
    top: up ? "" : r.bottom + 4 + "px", bottom: up ? innerHeight - r.top + 4 + "px" : "" });
}
function closePicker(back) {
  if (!picker) return;
  const { box, find } = picker; picker = null; box.remove();
  if (back) find()?.focus({ preventScroll: true });
}
function choosePicker(i) {
  const o = picker.rows[i], sel = picker.find();
  if (!o || o.off) return;
  closePicker(true);
  if (!sel || sel.value === o.v || ![...sel.options].some((x) => x.value === o.v)) return;
  sel.value = o.v;
  sel.dispatchEvent(new Event("input", { bubbles: true })); sel.dispatchEvent(new Event("change", { bubbles: true }));
}
document.addEventListener("mousedown", (e) => {
  if (e.button || !pickerFor(e.target)) return;
  e.preventDefault();                                                   // keeps the browser's own list shut
  if (picker && picker.find() === e.target) closePicker(true); else openPicker(e.target);
}, true);
document.addEventListener("pointerdown", (e) => { if (picker && !picker.box.contains(e.target) && picker.find() !== e.target) closePicker(); }, true);
document.addEventListener("keydown", (e) => {
  if (e.ctrlKey || e.metaKey || !pickerFor(e.target)) return;
  const letter = e.key.length === 1 && e.key !== " ";
  if (!letter && ![" ", "Enter", "F4"].includes(e.key) && !(e.altKey && e.key.startsWith("Arrow"))) return;
  e.preventDefault(); openPicker(e.target, letter ? e.key : "");
}, true);
addEventListener("resize", placePicker);
addEventListener("scroll", (e) => { if (picker && e.target !== picker.list) placePicker(); }, true);
