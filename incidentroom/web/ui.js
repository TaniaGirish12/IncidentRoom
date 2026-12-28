// Small helpers. Text is always set as text, never as HTML, because logs are untrusted.
export function h(tag, props, ...kids) {
  const svg = ["svg", "rect", "line", "text", "g", "title"].includes(tag);
  const el = svg ? document.createElementNS("http://www.w3.org/2000/svg", tag) : document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "class") el.setAttribute("class", v);
    else if (k === "value") el.value = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  el.append(...kids.flat(9).filter((k) => k != null && k !== false).map((k) => (k instanceof Node ? k : String(k))));
  return el;
}

export class ApiError extends Error { constructor(status, message) { super(message); this.status = status; } }

export async function api(path, { method = "GET", json, form } = {}) {
  const headers = { "X-IncidentRoom": "1" };
  if (json) headers["Content-Type"] = "application/json";
  let r;
  try { r = await fetch("/api" + path, { method, headers, body: json ? JSON.stringify(json) : form }); }
  catch { throw new ApiError(0, "The server does not answer. Check that IncidentRoom is running, then try again."); }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new ApiError(r.status, typeof data.detail === "string" ? data.detail : `The request failed (${r.status}).`);
  return data;
}

let timer;
export function toast(message) {
  const el = document.getElementById("toast");
  el.textContent = message;
  clearTimeout(timer);
  timer = setTimeout(() => (el.textContent = ""), 6000);
}

export const time = (iso) => (iso ? iso.slice(0, 19).replace("T", " ") + " UTC" : "no timestamp");
export const plural = (n, word) => `${n.toLocaleString("en")} ${word}${n === 1 ? "" : "s"}`;
export const words = (s) => { const t = s.replaceAll("_", " "); return t[0].toUpperCase() + t.slice(1); };

const TONES = { plausible: "info", accepted: "good", rejected: "bad", unresolved: "warn", proposed: "", new: "", investigating: "info", in_review: "warn", resolved: "good", false_alarm: "", simulated: "good", withdrawn: "bad" };
export const tag = (s) => h("span", { class: "tag " + (TONES[s] ?? "") }, words(s));

// A form in a dialog. `submit` may throw; the message stays in the dialog and nothing typed is lost.
export function ask({ title, intro, fields, action, submit }) {
  const error = h("p", { class: "error", role: "alert" });
  const ok = h("button", { class: "primary", type: "submit" }, action);
  const form = h("form", { onsubmit: async (e) => {
    e.preventDefault(); ok.disabled = true; error.textContent = "";
    try { await submit(Object.fromEntries(new FormData(form))); dialog.close(); }
    catch (x) { error.textContent = x.message; }
    ok.disabled = false;
  } }, h("h2", {}, title), intro && h("p", { class: "muted" }, intro), fields, error,
  h("div", { class: "row" }, ok, h("button", { type: "button", onclick: () => dialog.close() }, "Cancel")));
  const dialog = h("dialog", { onclose: () => dialog.remove() }, form);
  document.body.append(dialog);
  dialog.showModal();
}

export function logList(events, { onAttach, hits = new Set() } = {}) {
  if (!events.length) return h("p", { class: "muted" }, "No lines match.");
  return h("div", { class: "log", tabindex: 0, role: "region", "aria-label": "Log lines" }, h("ol", {}, events.map((e) =>
    h("li", { id: "L" + e.line_no, class: [["WARN", "ERROR", "FATAL"].includes(e.level) && "severe", hits.has(e.line_no) && "hit"].filter(Boolean).join(" ") },
      h("span", { class: "no", title: `Event ${e.id}, ${time(e.time)}` }, "L" + e.line_no),
      h("span", { class: "txt" }, e.text, h("span", { class: "flags" },
        e.injection && h("span", { class: "tag bad" }, "Instruction-like text"),
        e.duplicate_of && h("span", { class: "tag" }, "Duplicate of L" + e.duplicate_of),
        e.time_status !== "ok" && h("span", { class: "tag warn" }, e.time_status === "missing" ? "No timestamp" : "Invalid timestamp"),
        onAttach && h("button", { class: "link", onclick: () => onAttach(e) }, "Attach")))))));
}

// Stacked columns: quiet amount below, alarm amount above.
export function columns(rows, { names, label, caption, onpick, picked, share = 1 }) {
  // Draw at roughly the shown width, so labels keep their size on narrow screens.
  const W = Math.max(290, Math.min(1310, innerWidth - 48) * (innerWidth > 980 ? share : 1) - 40), H = 170, L = 38, B = 22, max = Math.max(1, ...rows.map((r) => r.quiet + r.alarm));
  const step = (W - L) / rows.length, y = (v) => (v / max) * (H - B - 12);
  const tip = h("div", { class: "tip", hidden: true });
  const show = (r, i) => { tip.textContent = `${r.label}: ${names[0].toLowerCase()} ${r.quiet}, ${names[1].toLowerCase()} ${r.alarm}`; tip.hidden = false; tip.style.left = Math.min(88, Math.max(12, ((L + (i + .5) * step) / W) * 100)) + "%"; tip.style.top = "6px"; };
  const marks = rows.map((r, i) => {
    const w = Math.max(1, Math.min(36, step - 2)), x = L + i * step + (step - w) / 2, q = y(r.quiet), a = y(r.alarm);
    return h("g", {}, q > 0 && h("rect", { class: "q", x, y: H - B - q, width: w, height: q, rx: a ? 0 : Math.min(3, w / 3) }),
      a > 0 && h("rect", { class: "a", x, y: H - B - q - Math.max(a, 2) - (q ? 2 : 0), width: w, height: Math.max(a, 2), rx: Math.min(3, w / 3) }),
      h("rect", { class: "hot" + (picked === i ? " sel" : ""), x: L + i * step, y: 0, width: step, height: H - B, tabindex: onpick && (r.quiet + r.alarm) ? 0 : null, role: onpick ? "button" : null, "aria-label": `${r.label}, ${r.quiet + r.alarm}`,
        onmouseenter: () => show(r, i), onmouseleave: () => (tip.hidden = true), onfocus: () => show(r, i), onblur: () => (tip.hidden = true),
        onclick: () => onpick?.(i), onkeydown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onpick?.(i); } } }));
  });
  return h("div", { class: "stack" }, h("div", { class: "legend" }, h("span", {}, h("i", { class: "lq" }), names[0]), h("span", {}, h("i", { class: "la" }), names[1])),
    h("div", { class: "chart" }, tip, h("svg", { viewBox: `0 0 ${W} ${H}`, role: onpick ? "group" : "img", "aria-label": label },
      h("line", { class: "grid", x1: L, x2: W, y1: H - B - y(max), y2: H - B - y(max) }), h("text", { x: L - 6, y: H - B - y(max) + 4, "text-anchor": "end" }, max), h("text", { x: L - 6, y: H - B, "text-anchor": "end" }, 0),
      marks, h("line", { class: "axis", x1: L, x2: W, y1: H - B, y2: H - B }),
      h("text", { x: L, y: H - 5 }, rows[0].label), rows.length > 1 && h("text", { x: W, y: H - 5, "text-anchor": "end" }, rows.at(-1).label))),
    h("details", {}, h("summary", {}, "Show as table"), h("div", { class: "scroll" }, h("table", {}, h("caption", { class: "small muted" }, caption), h("thead", {}, h("tr", {}, h("th", {}, "Period"), names.map((n) => h("th", { class: "num" }, n)))),
      h("tbody", {}, rows.filter((r) => r.quiet + r.alarm).map((r) => h("tr", {}, h("td", {}, r.label), h("td", { class: "num" }, r.quiet), h("td", { class: "num" }, r.alarm))))))));
}
