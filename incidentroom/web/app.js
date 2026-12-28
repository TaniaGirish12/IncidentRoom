import { api, h, plural, time, toast, words, tag, ask, logList, columns } from "./ui.js";

const main = document.getElementById("main"), top_ = document.getElementById("top");
let me = null, ticket = 0;

const put = (...kids) => main.replaceChildren(...kids.flat(9).filter(Boolean));
const go = (hash) => (location.hash === hash ? route() : (location.hash = hash));
const field = (label, control) => h("label", {}, label, control);
const run = (fn) => async (...a) => { try { await fn(...a); } catch (e) { if (e.status === 401) return signIn(); toast(e.message); } };

function header() {
  const at = location.hash.split("/")[1] || "";
  const link = (path, text) => h("a", { href: "#/" + path, "aria-current": at.startsWith(path) && (path || !at) ? "page" : null }, text);
  top_.replaceChildren(h("div", { class: "bar" }, h("a", { class: "brand", href: "#/" }, h("img", { src: "icon.svg", alt: "" }), "IncidentRoom"),
    me && h("nav", { "aria-label": "Main" }, link("", "Dashboard"), me.role !== "viewer" && link("logs", "Logs"), link("cases", "Cases")),
    me && h("div", { class: "who" }, h("span", { class: "prov" }, me.provider === "gemini" ? me.model : "Offline mode"), h("span", {}, `${words(me.name)}, ${me.role}`),
      h("button", { onclick: run(async () => { await api("/logout", { method: "POST" }); me = null; signIn(); }) }, "Sign out"))));
}

function signIn() {
  me = null; ticket++; header();
  const error = h("p", { class: "error", role: "alert" });
  const form = h("form", { class: "panel login", onsubmit: async (e) => {
    e.preventDefault(); error.textContent = "";
    try { await api("/login", { method: "POST", json: Object.fromEntries(new FormData(form)) }); await start(); } catch (x) { error.textContent = x.message; }
  } }, h("h1", {}, "Sign in"), h("p", { class: "muted" }, "Local demo accounts: ana (analyst), ravi (reviewer), vera (viewer). The password is INCIDENTROOM_DEMO_PASSWORD in .env.example."),
  field("Name", h("input", { name: "name", autocomplete: "username", required: true })), field("Password", h("input", { name: "password", type: "password", autocomplete: "current-password", required: true })), error,
  h("button", { class: "primary" }, "Sign in"));
  put(form);
}

// ---- dashboard
async function dashboard(my) {
  const d = await api("/dashboard");
  if (my !== ticket) return;
  const stat = (n, label) => h("div", { class: "stat" }, h("b", {}, n), h("span", {}, label));
  if (!d.total) return put(h("div", { class: "head" }, h("h1", {}, "Dashboard")), h("div", { class: "panel empty" }, h("h2", {}, "No cases yet"),
    h("p", { class: "muted" }, me.role === "viewer" ? "Cases that a colleague shares with you appear here." : "Import a log, pick an abnormal sequence and open a case."), me.role !== "viewer" && h("a", { class: "button primary", href: "#/logs" }, "Import a log")));
  put(h("div", { class: "head" }, h("h1", {}, "Dashboard")),
    h("div", { class: "stats" }, stat(d.total, "Cases"), stat(d.total - d.closed, "Open"), stat(d.false_alarms, "False alarms"), stat(d.false_alarm_rate == null ? "–" : Math.round(d.false_alarm_rate * 100) + "%", "False alarms among closed cases"), stat("$" + d.spend.usd.toFixed(4), "Model cost")),
    h("div", { class: "two" }, h("div", { class: "stack" },
      h("section", { class: "panel" }, h("h2", {}, "Cases opened per day"), columns(d.per_day.map((x) => ({ label: x.day, quiet: x.cases - x.false_alarms, alarm: x.false_alarms })), { share: .58, names: ["Other cases", "False alarms"], label: "Cases opened per day", caption: "Cases by the day they were opened" })),
      h("section", { class: "panel" }, h("h2", {}, "Hypotheses by decision"), h("div", { class: "row" }, Object.entries(d.hypotheses).map(([k, n]) => h("span", { class: "row" }, tag(k), n))), !Object.keys(d.hypotheses).length && h("p", { class: "muted" }, "No investigation has run yet."))),
    h("section", { class: "panel" }, h("h2", {}, "Investigation history"), h("div", { class: "scroll" }, h("table", {}, h("tbody", {}, d.history.map((x) => h("tr", {}, h("td", {}, h("div", {}, words(x.action)), h("div", { class: "small muted" }, `${x.actor}, ${time(x.created)}`)), h("td", {}, h("a", { href: "#/cases/" + x.case_id }, x.title))))))))));
}

// ---- logs
async function logs(my) {
  const list = await api("/sources");
  if (my !== ticket) return;
  const error = h("p", { class: "error", role: "alert" });
  const zones = h("datalist", { id: "zones" }, ["UTC", ...Intl.supportedValuesOf("timeZone")].map((z) => h("option", { value: z })));
  const window_ = () => [field("From (optional)", h("input", { type: "datetime-local", name: "start", step: 1 })), field("To (optional)", h("input", { type: "datetime-local", name: "end", step: 1 }))];
  const busy = (form, fn) => async (e) => { e.preventDefault(); const b = form().querySelector("button"); b.disabled = true; error.textContent = ""; try { go("#/logs/" + (await fn(new FormData(form()))).id); } catch (x) { error.textContent = x.message; } b.disabled = false; };
  const up = h("form", { class: "fields", onsubmit: busy(() => up, (f) => api("/sources", { method: "POST", form: f })) },
    field("Log file", h("input", { type: "file", name: "file", accept: ".log,.txt,text/plain", required: true })), field("Time zone of the log", h("input", { name: "timezone", value: "UTC", list: "zones", required: true })), window_(), h("button", { class: "primary" }, "Import log"));
  const sm = h("form", { class: "fields", onsubmit: busy(() => sm, (f) => api("/samples/" + f.get("sample"), { method: "POST" })) },
    field("Or use a sample", h("select", { name: "sample" }, me.samples.map((s) => h("option", { value: s.id }, s.label)))), h("button", {}, "Import sample"));
  put(h("div", { class: "head" }, h("h1", {}, "Logs")),
    h("section", { class: "panel" }, h("h2", {}, "Import a log"), h("p", { class: "muted" }, `Up to ${me.limits.bytes / 1e6} MB and ${me.limits.lines.toLocaleString("en")} lines. The original file is stored unchanged. Lines without a timestamp are kept and marked.`), up, zones, sm, error),
    h("section", { class: "panel" }, h("h2", {}, "Imported logs"), list.length ? h("div", { class: "scroll" }, h("table", {}, h("thead", {}, h("tr", {}, h("th", {}, "Log"), h("th", { class: "num" }, "Lines"), h("th", { class: "num" }, "Sequences"), h("th", { class: "num" }, "Flagged"), h("th", {}, "Imported"))),
      h("tbody", {}, list.map((s) => h("tr", {}, h("td", {}, h("a", { href: "#/logs/" + s.id }, s.name)), h("td", { class: "num" }, s.stats.imported.toLocaleString("en")), h("td", { class: "num" }, s.sequences), h("td", { class: "num" }, s.flagged), h("td", {}, time(s.created))))))) : h("p", { class: "muted" }, "Nothing imported yet.")));
}

async function log(my, id) {
  const s = await api("/sources/" + id);
  if (my !== ticket) return;
  const st = s.stats, picked = new Set(), f = { q: "", severe: false, sequence: null, bucket: null, offset: 0 };
  const lines = h("div", { class: "stack" }), chart = h("div"), open = h("button", { class: "primary", disabled: true, onclick: () => ask({ title: "Open a case", action: "Open case", intro: `${plural(picked.size, "sequence")} selected.`,
    fields: field("Title", h("input", { name: "title", required: true, maxlength: 200, value: "Abnormal sequence " + s.sequences.find((q) => picked.has(q.id)).key })),
    submit: async ({ title }) => go("#/cases/" + (await api("/cases", { method: "POST", json: { source_id: s.id, title, sequence_ids: [...picked] } })).id) }) }, "Open a case");
  let seq = 0;
  const load = run(async () => {
    const n = ++seq, p = new URLSearchParams({ q: f.q, severe: f.severe, offset: f.offset });
    if (f.sequence) p.set("sequence", f.sequence.id);
    if (f.bucket != null) { const b = s.timeline[f.bucket], iso = (t) => new Date(t * 1000).toISOString().replace("Z", "+00:00"); p.set("start", iso(b.start)); p.set("end", iso(b.end)); }
    const r = await api(`/sources/${id}/events?` + p);
    if (n !== seq) return;
    lines.replaceChildren(h("div", { class: "row small muted" }, `${plural(r.total, "line")}` + (r.total > 200 ? `, showing ${f.offset + 1} to ${Math.min(f.offset + 200, r.total)}` : ""),
      f.sequence && h("button", { class: "link", onclick: () => { f.sequence = null; f.offset = 0; load(); } }, "Clear sequence " + f.sequence.key), f.bucket != null && h("button", { class: "link", onclick: () => pick(f.bucket) }, "Clear time range"),
      f.offset > 0 && h("button", { class: "link", onclick: () => { f.offset -= 200; load(); } }, "Previous"), f.offset + 200 < r.total && h("button", { class: "link", onclick: () => { f.offset += 200; load(); } }, "Next")), logList(r.events));
  });
  const pick = (i) => { f.bucket = f.bucket === i ? null : i; f.offset = 0; draw(); load(); };
  const draw = () => s.timeline.length && chart.replaceChildren(columns(s.timeline.map((b) => ({ label: new Date(b.start * 1000).toISOString().slice(0, 16).replace("T", " "), quiet: b.normal, alarm: b.severe })), { names: ["Other events", "Warnings and errors"], label: "Events over time. Select a column to filter the lines.", caption: "Events per time bucket, UTC", onpick: pick, picked: f.bucket }));
  const facts = [["Lines in file", st.lines], ["Imported", st.imported], ["Outside the window", st.outside_window], ["Without a timestamp", st.missing_timestamps], ["Invalid timestamp", st.invalid_timestamps], ["Exact duplicates", st.duplicates], ["Instruction-like text", st.injection_like], ["Unrecognised format", st.unparsed]].filter(([, n], i) => i < 2 || n);
  const flagged = s.sequences.filter((q) => q.flagged), rest = s.sequences.filter((q) => !q.flagged);
  const table = (rows) => h("div", { class: "scroll" }, h("table", {}, h("thead", {}, h("tr", {}, h("th", {}, h("span", { class: "small" }, "Pick")), h("th", {}, "Sequence"), h("th", { class: "num" }, "Score"), h("th", { class: "num" }, "Events"), h("th", {}, "Why it stands out"))),
    h("tbody", {}, rows.map((q) => h("tr", {}, h("td", {}, h("input", { type: "checkbox", "aria-label": "Select " + q.key, onchange: (e) => { e.target.checked ? picked.add(q.id) : picked.delete(q.id); open.disabled = !picked.size || picked.size > 10; } })),
      h("td", {}, h("button", { class: "link key", onclick: () => { f.sequence = q; f.offset = 0; load(); lines.scrollIntoView({ block: "nearest" }); } }, q.key), h("div", { class: "small muted" }, time(q.first_ts))), h("td", { class: "num" }, q.score.toFixed(2)), h("td", { class: "num" }, q.n), h("td", { class: "small" }, q.reasons.length ? h("ul", { class: "plain" }, q.reasons.map((r) => h("li", {}, r))) : "Nothing unusual"))))));
  put(h("div", { class: "head" }, h("div", {}, h("h1", {}, s.name), h("p", { class: "muted small" }, `Imported ${time(s.created)} by ${s.imported_by_name}. Time zone: ${s.timezone}. SHA-256: `, h("span", { class: "key" }, s.sha256.slice(0, 16) + "…"))), h("a", { class: "button", href: `/api/sources/${id}/raw` }, "Download original")),
    h("div", { class: "stats" }, facts.map(([k, n]) => h("div", { class: "stat" }, h("b", {}, n.toLocaleString("en")), h("span", {}, k)))),
    s.timeline.length ? h("section", { class: "panel" }, h("h2", {}, "Timeline"), chart) : h("p", { class: "muted" }, "No line has a valid timestamp, so there is no timeline."),
    h("section", { class: "panel" }, h("div", { class: "head" }, h("div", {}, h("h2", {}, `Flagged sequences (${flagged.length})`), h("p", { class: "muted small" }, "A flag means unusual. It does not show a cause. Pick one or more sequences to investigate together.")), open),
      flagged.length ? table(flagged) : h("p", { class: "muted" }, "No sequence was flagged."), rest.length > 0 && h("details", {}, h("summary", {}, `Show ${rest.length} sequences that were not flagged`), table(rest)), s.sequence_count > 300 && h("p", { class: "small muted" }, `Showing the first 300 of ${s.sequence_count} sequences.`)),
    h("section", { class: "panel" }, h("h2", {}, "Log lines"), h("div", { class: "row" }, h("input", { type: "search", placeholder: "Find text", "aria-label": "Find text", oninput: (e) => { f.q = e.target.value; f.offset = 0; load(); } }), h("label", { class: "check" }, h("input", { type: "checkbox", onchange: (e) => { f.severe = e.target.checked; f.offset = 0; load(); } }), "Warnings and errors only")), lines));
  draw(); load();
}

// ---- cases
async function cases(my) {
  const list = await api("/cases");
  if (my !== ticket) return;
  put(h("div", { class: "head" }, h("h1", {}, "Cases"), me.role !== "viewer" && h("a", { class: "button", href: "#/logs" }, "Choose a log")), h("section", { class: "panel" }, list.length ? h("div", { class: "scroll" }, h("table", {}, h("thead", {}, h("tr", {}, ["Case", "Status", "Log", "Owner", "Updated"].map((x) => h("th", {}, x)))),
    h("tbody", {}, list.map((c) => h("tr", {}, h("td", {}, h("a", { href: "#/cases/" + c.id }, c.title)), h("td", {}, tag(c.status)), h("td", {}, c.source_name), h("td", {}, c.owner), h("td", {}, time(c.updated))))))) : h("p", { class: "muted" }, "No cases yet. Open one from a log's flagged sequences.")));
}

const STEPS = ["triage", "retrieve", "hypothesize", "challenge", "review", "report"];
const STEP_NAMES = { triage: "Triage", retrieve: "Gather evidence", hypothesize: "Propose causes", challenge: "Look for counter-evidence", review: "Review", report: "Write report" };
let tab = "hypotheses", draft = "";

async function caseView(my, id) {
  let c = await api("/cases/" + id), hits = new Set();
  if (my !== ticket) return;
  tab = "hypotheses"; draft = "";
  const reload = async () => { const n = await api("/cases/" + id); if (my === ticket) { c = n; draw(); poll(); } };
  const act = (path, opt, msg) => run(async () => { const r = await api(path, opt); toast(r.message || msg); await reload(); });
  let polling;
  const active = () => c.run && ["queued", "running"].includes(c.run.status);
  const poll = () => { clearTimeout(polling); if (active()) polling = setTimeout(run(async () => { if (my !== ticket) return; const before = JSON.stringify(c.run); const n = await api("/cases/" + id); if (my !== ticket) return; c = n; if (JSON.stringify(c.run) !== before) draw(); poll(); }), 700); };
  const jump = (n) => { hits = new Set([n]); drawLines(); const el = document.getElementById("L" + n), box = el?.closest(".log"); if (!el) return toast(`Line ${n} is not in this case's evidence.`); box.scrollTop = el.offsetTop - box.offsetTop - 60; if (innerWidth <= 980) el.scrollIntoView({ block: "center" }); };
  const cites = (nums, cls) => h("span", { class: "cites" }, nums.length ? nums.map((n) => h("button", { class: "cite " + cls, onclick: () => jump(n), "aria-label": "Show line " + n }, "L" + n)) : "None");
  const linesBox = h("div");
  const drawLines = () => linesBox.replaceChildren(logList(c.evidence, { hits }));

  const parse = (t) => { const parts = t.split(/[\s,]+/).filter(Boolean).map((p) => p.replace(/^L/i, "")); if (parts.some((p) => !/^\d+$/.test(p))) throw new Error("Write line numbers such as L12, L15."); return parts.map(Number); };
  const propose = () => ask({ title: "Propose a cause", action: "Add hypothesis", intro: "The review agent checks your proposal in the same way as its own.",
    fields: [field("Cause", h("select", { name: "category" }, me.causes.filter((x) => !c.hypotheses.some((y) => y.category === x.id)).map((x) => h("option", { value: x.id }, x.label)))), field("Statement", h("textarea", { name: "statement", required: true, minlength: 10, maxlength: 600 })), field("Supporting lines, such as L12, L15", h("input", { name: "lines", required: true })), field("What is still unknown", h("textarea", { name: "uncertainty", required: true, minlength: 5, maxlength: 600 }))],
    submit: async (v) => { const r = await api(`/cases/${id}/hypotheses`, { method: "POST", json: { ...v, lines: parse(v.lines) } }); toast(r.message); await reload(); } });
  const decide = (x, action) => {
    ask({ title: { accept: "Accept as the working explanation", reject: "Reject this hypothesis", revise: "Revise this hypothesis" }[action], action: { accept: "Accept", reject: "Reject and search again", revise: "Save revision" }[action],
      intro: { accept: "This records your judgement. It does not verify a root cause.", reject: "The agents will run searches they have not used on this case, and will not propose this cause again.", revise: "This saves a new version. Earlier versions stay in the record." }[action],
      fields: [action === "revise" && [field("Statement", h("textarea", { name: "statement", required: true, maxlength: 600, value: x.statement })), field("What is still unknown", h("textarea", { name: "uncertainty", required: true, maxlength: 600, value: x.uncertainty })), field("Confidence", h("select", { name: "confidence", value: x.confidence }, ["low", "medium", "high"].map((v) => h("option", { value: v, selected: v === x.confidence }, words(v)))))],
        action !== "reject" && field("Supporting lines", h("input", { name: "lines", required: true, value: x.supporting.map((n) => "L" + n).join(", ") })), field("Reason", h("textarea", { name: "reason", required: true, maxlength: 1000 }))],
      submit: async (v) => { const r = await api(`/hypotheses/${x.id}/decision`, { method: "POST", json: { action, ...v, lines: v.lines ? parse(v.lines) : null } }); toast(r.message); await reload(); } });
  };

  const hyp = (x) => h("article", { class: "hyp" }, h("div", { class: "row" }, h("h3", {}, x.label), tag(x.status), h("span", { class: "tag" }, words(x.confidence) + " confidence")), h("p", {}, x.statement),
    h("dl", {}, h("dt", {}, "Supports"), h("dd", {}, cites(x.supporting, "for")), h("dt", {}, "Against"), h("dd", {}, cites(x.contradicting, "against")), h("dt", {}, "Still unknown"), h("dd", {}, x.uncertainty)),
    (() => { const last = x.versions.at(-1).reviews.at(-1); return last && (last.objections.length > 0 || last.comment) && h("div", { class: "stack small" }, h("strong", {}, `Latest review, ${last.reviewer}: ${last.verdict.replaceAll("_", " ")}`), last.comment && h("p", {}, last.comment), h("ul", { class: "plain" }, last.objections.map((o) => h("li", {}, o.message, " ", o.lines.length > 0 && cites(o.lines, ""))))); })(),
    (x.versions.length > 1 || x.versions[0].reviews.length > 1) && h("details", {}, h("summary", {}, `History: ${plural(x.versions.length, "version")}, ${plural(x.versions.flatMap((v) => v.reviews).length, "review")}`), h("ol", { class: "plain small" }, x.versions.map((v) => h("li", {}, `${v.author}, round ${v.round}, ${words(v.confidence).toLowerCase()} confidence: ${v.statement} Lines: ${v.supporting.map((n) => "L" + n).join(", ") || "none"}.`, h("ul", { class: "plain" }, v.reviews.map((r) => h("li", {}, `${r.reviewer}: ${r.verdict.replaceAll("_", " ")}${r.comment ? ". " + r.comment : ""}`))))))),
    c.can_review && h("div", { class: "row" }, x.status !== "accepted" && h("button", { disabled: busy(), onclick: () => decide(x, "accept") }, "Accept"), h("button", { disabled: busy(), onclick: () => decide(x, "revise") }, "Revise"), x.status !== "rejected" && h("button", { disabled: busy(), onclick: () => decide(x, "reject") }, "Reject")));
  const busy = () => c.run && c.run.status !== "completed";

  const views = {
    hypotheses: () => {
      if (!c.run) return h("div", { class: "empty" }, h("h2", {}, "Not investigated yet"), h("p", { class: "muted" }, "The agents will gather evidence, propose competing causes and challenge each one."), c.can_edit && h("button", { class: "primary", onclick: act(`/cases/${id}/run`, { method: "POST" }, "Investigation started.") }, "Start investigation"));
      const order = ["accepted", "plausible", "unresolved", "proposed", "rejected"], hs = [...c.hypotheses].sort((a, b) => order.indexOf(a.status) - order.indexOf(b.status));
      return h("div", { class: "stack" }, h("p", { class: "small muted" }, "These are possible explanations, not verified root causes. Only a reviewer can accept, revise or reject them."), hs.length ? hs.map(hyp) : !active() && h("p", {}, "The evidence does not support any specific cause. Collect the missing logs, or propose a cause yourself."),
        c.can_edit && h("div", {}, h("button", { disabled: busy(), onclick: propose }, "Propose a cause")));
    },
    evidence: () => {
      const box = h("div", { class: "stack" }); let n = 0;
      const find = run(async (q) => { const k = ++n; if (q.length < 2) return box.replaceChildren(); const r = await api(`/sources/${c.source_id}/events?q=` + encodeURIComponent(q)); if (k === n) box.replaceChildren(h("p", { class: "small muted" }, plural(r.total, "line")), logList(r.events, { onAttach: c.can_edit && ((e) => act(`/cases/${id}/evidence`, { method: "POST", json: { line_no: e.line_no } }, `Line ${e.line_no} attached.`)()) })); });
      return h("div", { class: "stack" }, h("h2", {}, "Sequences in this case"), h("ul", { class: "plain" }, c.sequences.map((q) => h("li", {}, h("span", { class: "key" }, q.key), ` score ${q.score.toFixed(2)}, ${plural(q.n, "event")}, ${q.basis}. ${q.reasons.join("; ")}`))),
        h("h2", {}, "Searches"), c.searches.length ? h("div", { class: "scroll" }, h("table", {}, h("thead", {}, h("tr", {}, h("th", { class: "num" }, "Round"), h("th", {}, "Search"), h("th", { class: "num" }, "Found"), h("th", { class: "num" }, "New"))), h("tbody", {}, c.searches.map((s) => h("tr", {}, h("td", { class: "num" }, s.round), h("td", {}, words(s.strategy), h("div", { class: "small muted" }, s.reason)), h("td", { class: "num" }, s.found), h("td", { class: "num" }, s.new)))))) : h("p", { class: "muted" }, "No search has run."),
        me.role !== "viewer" && [h("h2", {}, "Find and attach a line"), h("input", { type: "search", placeholder: "Text in the imported log", "aria-label": "Find a line to attach", oninput: (e) => find(e.target.value) }), box]);
    },
    notes: () => h("div", { class: "stack" }, c.can_edit && h("form", { class: "stack", onsubmit: async (e) => { e.preventDefault(); const body = draft; await run(async () => { await api(`/cases/${id}/notes`, { method: "POST", json: { body } }); draft = ""; await reload(); })(); } }, field("Add a note", h("textarea", { required: true, maxlength: 5000, value: draft, oninput: (e) => (draft = e.target.value) })), h("div", {}, h("button", {}, "Save note"))),
      c.notes.length ? c.notes.map((n) => h("div", { class: "hyp" }, h("p", { class: "small muted" }, `${n.author}, ${time(n.created)}`), h("p", {}, n.body))) : h("p", { class: "muted" }, "No notes yet.")),
    remediation: () => h("div", { class: "stack" }, h("p", { class: "small muted" }, "Every action is simulated. IncidentRoom cannot contact or change a real system."), c.remediations.length ? c.remediations.map((r) => h("div", { class: "hyp" }, h("div", { class: "row" }, h("h3", {}, r.action), tag(r.status)), h("p", { class: "muted" }, r.outcome || "Expected result: " + r.expected), c.can_edit && r.status === "proposed" && h("div", {}, h("button", { onclick: act(`/cases/${id}/remediations/${r.id}/simulate`, { method: "POST" }, "Simulated. Nothing was changed.") }, "Simulate")))) : h("p", { class: "muted" }, "Proposals appear when a hypothesis is plausible.")),
    report: () => { const box = h("div", { class: "stack" }, h("p", { class: "muted" }, "Loading…")); if (!c.reports.length) return h("p", { class: "muted" }, "The report is written at the end of the investigation."); run(async () => { const r = await api(`/cases/${id}/report`); box.replaceChildren(...report(r)); })(); return box; },
    audit: () => { const box = h("div", { class: "stack" }, h("p", { class: "muted" }, "Loading…")); run(async () => { const a = await api(`/cases/${id}/audit`); box.replaceChildren(h("h2", {}, "Actions"), h("div", { class: "scroll" }, h("table", {}, h("tbody", {}, a.log.map((x) => h("tr", {}, h("td", { class: "small" }, time(x.created)), h("td", {}, x.actor), h("td", {}, words(x.action), h("div", { class: "small muted key" }, Object.entries(x.detail).map(([k, v]) => `${k}: ${typeof v === "object" ? JSON.stringify(v) : v}`).join(", ")))))))),
      h("h2", {}, "Agent messages"), a.messages.map((m) => h("details", {}, h("summary", {}, `Round ${m.round}, ${m.agent} (${m.provider}), ${m.status}` + (m.tokens_in + m.tokens_out ? `, ${m.tokens_in + m.tokens_out} tokens` : "")), h("div", { class: "stack" }, h("strong", { class: "small" }, "Input"), h("pre", {}, m.input), h("strong", { class: "small" }, "Output"), h("pre", {}, m.output || "None"))))); })(); return box; },
  };
  const report = (r) => {
    const list = (title, xs) => [h("h2", {}, title), xs.length ? h("ul", { class: "plain" }, xs.map((x) => h("li", {}, x))) : h("p", { class: "muted" }, "None.")];
    const decisions = (x) => x.decisions.map((d) => ` ${words(d.by)} ${d.verdict} it: ${d.reason}`);
    const exp = (x) => [h("strong", {}, x.label), `, ${x.status}, ${x.confidence} confidence. ${x.statement} `, cites(x.supporting, "for"), x.contradicting.length > 0 && ["Against: ", cites(x.contradicting, "against")], decisions(x)];
    
    return [h("div", { class: "head" }, h("div", {}, h("p", { class: "small muted" }, `Version ${r.version}, ${time(r.generated)}`), h("p", {}, r.disclaimer)), h("a", { class: "button", href: `/api/cases/${id}/report?format=md`, download: "" }, "Export Markdown")),
      list("Detected anomaly", r.anomalies.map((a) => `${a.key}: score ${a.score.toFixed(2)} from the ${a.basis}. ${a.reasons.join("; ")}`)), list("Competing explanations", r.explanations.map(exp)), list("Unresolved hypotheses", r.unresolved.map(exp)), list("Rejected hypotheses", r.rejected.map((x) => [h("strong", {}, x.label), ". ", [...new Set(x.objections.map((o) => o.message))].join(" "), decisions(x)])),
      list("Confidence limits", r.confidence_limits), list("Suggested next checks (simulated)", r.next_checks.map((x) => `${x.check} (${x.cause})`)), list("Simulated remediation", r.remediations.map((x) => `${x.action}: ${x.status}. ${x.outcome || ""}`)),
      h("details", {}, h("summary", {}, "Earlier versions"), h("div", { class: "row" }, c.reports.map((v) => h("a", { href: `/api/cases/${id}/report?format=md&version=${v.version}`, download: "" }, `Version ${v.version}`))))].flat(9);
  };

  const status = (s, title) => ask({ title, action: title, fields: field("Reason", h("textarea", { name: "reason", required: true, maxlength: 1000 })), submit: async ({ reason }) => { await api(`/cases/${id}/status`, { method: "PATCH", json: { status: s, reason } }); await reload(); } });
  const share = () => ask({ title: "Share this case", action: "Save access", intro: c.members.length ? "Has access: " + c.members.map((m) => `${m.name} (${m.permission})`).join(", ") + ". Reviewers can open every case." : "Only the owner and reviewers can open this case.", fields: [field("User name", h("input", { name: "name", required: true })), field("Access", h("select", { name: "permission" }, h("option", { value: "read" }, "Can read"), h("option", { value: "edit" }, "Can edit"), h("option", { value: "none" }, "Remove access")))], submit: async (v) => { await api(`/cases/${id}/members`, { method: "PUT", json: v }); toast("Access updated."); await reload(); } });
  const budget = () => ask({ title: "Change the budget", action: "Save budget", fields: h("div", { class: "fields" }, field("Model calls", h("input", { name: "calls", type: "number", min: 1, max: 100, value: c.budget_calls })), field("Tokens", h("input", { name: "tokens", type: "number", min: 1000, max: 1000000, value: c.budget_tokens })), field("US dollars", h("input", { name: "usd", type: "number", step: "0.01", min: 0.01, max: 5, value: c.budget_usd }))), submit: async (v) => { await api(`/cases/${id}/budget`, { method: "PUT", json: { calls: +v.calls, tokens: +v.tokens, usd: +v.usd } }); await reload(); } });

  function progress() {
    const r = c.run;
    if (!r || r.status === "completed") return null;
    if (active()) return h("div", { class: "notice" }, h("ol", { class: "steps", "aria-label": "Progress" }, STEPS.map((s) => h("li", { class: s === r.next_step ? "now" : "", "aria-current": s === r.next_step ? "step" : null }, STEP_NAMES[s]))), h("span", { class: "small" }, `Round ${r.round}`));
    const again = (provider) => act(`/runs/${r.id}/resume`, { method: "POST", json: { provider } }, "Resumed.");
    return h("div", { class: "notice " + (r.status === "failed" ? "bad" : "warn"), role: "alert" }, h("div", {}, h("strong", {}, `Stopped at: ${STEP_NAMES[r.next_step]}`), h("p", {}, r.error)), c.can_edit && h("div", { class: "row" }, h("button", { class: "primary", onclick: again(null) }, "Resume"), r.provider !== "offline" && h("button", { onclick: again("offline") }, "Continue offline")));
  }
  function draw() {
    const closed = ["resolved", "false_alarm"].includes(c.status), names = { hypotheses: "Hypotheses", evidence: "Searches", notes: `Notes (${c.notes.length})`, remediation: "Actions", report: "Report", audit: "Audit" };
    drawLines();
    put(h("div", { class: "head" }, h("div", {}, h("div", { class: "row" }, h("h1", {}, c.title), tag(c.status)), h("p", { class: "muted small" }, `Case ${c.id}, owned by ${c.owner}. Log: `, me.role === "viewer" ? c.source.name : h("a", { href: "#/logs/" + c.source_id }, c.source.name), `. Budget used: ${c.usage.calls} of ${c.budget_calls} model calls, $${c.usage.usd.toFixed(4)} of $${c.budget_usd}.`), c.status_reason && h("p", { class: "small" }, "Reason: " + c.status_reason)),
      h("div", { class: "row" }, c.can_review && h("button", { onclick: budget }, "Budget"), c.can_edit && [h("button", { onclick: share }, "Share"), closed ? h("button", { onclick: () => status("in_review", "Reopen case") }, "Reopen") : [h("button", { disabled: busy(), onclick: () => status("false_alarm", "Close as false alarm") }, "False alarm"), h("button", { disabled: busy(), onclick: () => status("resolved", "Resolve case") }, "Resolve")]])),
      progress(), h("div", { class: "two" }, h("section", { class: "panel" }, h("div", { class: "tabs", role: "tablist" }, Object.entries(names).map(([k, v]) => h("button", { role: "tab", "aria-selected": String(k === tab), onclick: () => { tab = k; draw(); } }, v))), h("div", { role: "tabpanel" }, views[tab]())),
        h("aside", { class: "panel sticky" }, h("div", {}, h("h2", {}, `Evidence (${c.evidence.length})`), h("p", { class: "small muted" }, "Original log lines. Select a line number in a hypothesis to find it here.")), c.evidence.length ? linesBox : h("p", { class: "muted small" }, "Lines appear when the investigation starts."))));
  }
  draw(); poll();
}

const route = run(async () => {
  if (!me) return signIn();
  const my = ++ticket, [, page, id] = location.hash.split("/");
  header();
  if (!main.children.length || main.querySelector(".login")) put(h("p", { class: "muted" }, "Loading…"));
  try {
    if (page === "logs" && id) await log(my, +id); else if (page === "logs") await logs(my);
    else if (page === "cases" && id) await caseView(my, +id); else if (page === "cases") await cases(my); else await dashboard(my);
  } catch (e) {
    if (e.status === 401) return signIn();
    if (my === ticket) put(h("div", { class: "panel empty", role: "alert" }, h("h1", {}, "This page could not be opened"), h("p", {}, e.message), h("div", { class: "row" }, h("button", { onclick: route }, "Try again"), h("a", { href: "#/cases" }, "Go to cases"))));
  }
  main.focus({ preventScroll: true });
  scrollTo(0, 0);
});
async function start() { me = await api("/me"); await route(); }
addEventListener("hashchange", route);
start().catch((e) => (e.status === 401 ? signIn() : put(h("div", { class: "panel empty", role: "alert" }, h("h1", {}, "IncidentRoom is not available"), h("p", {}, e.message), h("button", { onclick: () => location.reload() }, "Try again")))));
