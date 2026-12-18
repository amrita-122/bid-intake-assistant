// Bid Intake Assistant front end. Plain JS, no build step.
const $ = (s) => document.querySelector(s);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const label = (s) => esc(String(s ?? "").replace(/_/g, " "));

let pending = [];
let current = null;
let activeTab = "overview";

// ---------- upload ----------
const drop = $("#drop");
$("#files").addEventListener("change", (e) => addFiles(e.target.files));
["dragenter", "dragover"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add("over"); }));
["dragleave", "drop"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
drop.addEventListener("drop", (e) => addFiles(e.dataTransfer.files));

function addFiles(list) {
  for (const f of list) pending.push(f);
  renderFiles();
}
function renderFiles() {
  $("#filelist").innerHTML = pending
    .map((f, i) => `<li><span>${esc(f.name)} <span class="muted small">${(f.size / 1e6).toFixed(1)} MB</span></span><button data-i="${i}" aria-label="Remove">✕</button></li>`)
    .join("");
  $("#filelist").querySelectorAll("button").forEach((b) => b.addEventListener("click", () => { pending.splice(+b.dataset.i, 1); renderFiles(); }));
}

$("#run").addEventListener("click", () => {
  const fd = new FormData();
  pending.forEach((f) => fd.append("files", f));
  fd.append("email_text", $("#email").value);
  fd.append("profile", $("#profile").value);
  process(fetch("api/extract", { method: "POST", body: fd }));
});
$("#sample").addEventListener("click", () => process(fetch(`api/extract-sample?profile=${encodeURIComponent($("#profile").value)}`, { method: "POST" })));

async function process(req) {
  showError("");
  setBusy(true);
  const start = Date.now();
  const timer = setInterval(() => ($("#elapsed").textContent = `${Math.round((Date.now() - start) / 1000)}s`), 1000);
  try {
    const res = await req;
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Something went wrong");
    pending = []; renderFiles(); $("#email").value = "";
    activeTab = "overview";
    showBid(data);
    loadHistory();
  } catch (e) {
    showError(e.message);
    $("#working").hidden = true;
    $(current ? "#result" : "#empty").hidden = false;
  } finally {
    clearInterval(timer);
    setBusy(false);
  }
}
function setBusy(b) {
  $("#run").disabled = $("#sample").disabled = b;
  if (b) { $("#empty").hidden = $("#result").hidden = true; $("#working").hidden = false; }
}
function showError(msg) { $("#err").hidden = !msg; $("#err").textContent = msg; }

// ---------- history ----------
async function loadHistory() {
  const bids = await (await fetch("api/bids")).json();
  $("#history").innerHTML = bids.length
    ? bids.map((b) => `<li data-id="${esc(b.id)}" class="${current?.id === b.id ? "active" : ""}">
        <div><div class="name">${esc(b.project_name)}</div><div class="muted small">${esc(b.issuer || "")}${b.bid_due ? " · due " + esc(b.bid_due) : ""}</div></div>
        <span>${decisionChip(b.decision)}<span class="chip">${esc(b.fit_score ?? "–")}/5</span></span></li>`).join("")
    : `<li class="muted small">No bids yet.</li>`;
  $("#history").querySelectorAll("li[data-id]").forEach((li) =>
    li.addEventListener("click", async () => { activeTab = "overview"; showBid(await (await fetch(`api/bids/${li.dataset.id}`)).json()); loadHistory(); }));
}

// ---------- rendering helpers ----------
function decisionChip(d) {
  if (!d) return "";
  const label = d.decision === "bid" ? "Bid" : "No bid";
  const who = [d.decided_by, d.decided_at && d.decided_at.slice(0, 10), d.comments].filter(Boolean).join(" · ");
  return `<span class="chip decision ${esc(d.decision)}" title="${esc(who)}">${label}</span> `;
}
// ---------- addenda ----------
const SECTION = { key_dates: "Date", key_facts: "Fact", scope_items: "Scope", requirements: "Requirement", risks: "Risk", conflicts: "Conflict", bid_fit: "Fit" };
function versionsLine(bid) {
  const vs = bid.versions || [];
  if (vs.length < 2) return "";
  return `<div class="meta small">History: ${vs.map((v) => `${esc(v.label)} <span class="muted">${esc(v.created_at.slice(0, 10))}</span>`).join(" → ")}</div>`;
}
function changesBanner(bid) {
  const vs = bid.versions || [];
  if (bid.duplicate) return `<div class="banner info"><h3>Already in this bid</h3>These documents were already processed, so nothing changed.</div>`;
  if (vs.length < 2) return "";
  const last = vs[vs.length - 1], ch = last.changes || [];
  const row = (c) => {
    const what = c.kind === "changed" ? `<s class="muted">${esc(c.before)}</s> → <b>${esc(c.after)}</b>`
      : c.kind === "removed" ? `<span class="chip unverified">removed</span> <s class="muted">${esc(c.before)}</s>`
      : `<span class="chip partial">new</span>${c.after && ["key_dates", "key_facts"].includes(c.section) ? " " + esc(c.after) : ""}`;
    return `<tr><td class="muted small">${SECTION[c.section] || label(c.section)}</td><td><b>${esc(c.item)}</b></td><td>${what}</td><td>${src(c.source)}</td></tr>`;
  };
  return `<div class="banner info"><h3>📎 What changed in ${esc(last.label)} <span class="muted small">(${esc(last.documents.map(shortDoc).join(", "))})</span></h3>
    ${ch.length ? `<table class="changes"><tbody>${ch.map(row).join("")}</tbody></table>` : "<p>No changes to dates, facts, scope or requirements.</p>"}</div>`;
}

function src(ref) {
  if (!ref) return "";
  const page = ref.verified_page || ref.page;
  const marks = { verified: "✓", partial: "≈", unverified: "✕", not_checkable: "?" };
  const titles = { verified: "Quote found in source", partial: "Quote partly matches source", unverified: "Quote NOT found in source - check manually", not_checkable: "No text layer (scanned); model read it visually" };
  const moved = ref.verified_page && ref.page && ref.verified_page !== ref.page ? ` (model said p.${ref.page})` : "";
  return `<span class="src" tabindex="0"><span class="mark ${esc(ref.verification)}" title="${esc(titles[ref.verification] || "")}">${marks[ref.verification] || "·"}</span>
    ${esc(shortDoc(ref.document))}${page ? " p." + esc(page) : ""}
    <span class="q">“${esc(ref.quote)}”<br><span class="muted small">${esc(titles[ref.verification] || "")}${esc(moved)}</span></span></span>`;
}
const shortDoc = (d) => (d || "").replace(/\.(pdf|eml|txt)$/i, "").slice(0, 28);
function daysUntil(iso) {
  if (!iso) return null;
  const d = new Date(iso + "T00:00:00"); const t = new Date(); t.setHours(0, 0, 0, 0);
  return Math.round((d - t) / 86400000);
}
const fmtDate = (iso) => iso ? new Date(iso + "T00:00:00").toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" }) : "Not stated";
const relDays = (n) => n == null ? "" : n === 0 ? "today" : n > 0 ? `in ${n} day${n === 1 ? "" : "s"}` : `${-n} day${n === -1 ? "" : "s"} ago`;

function runLine(bid) {
  const r = bid.run || {};
  const parts = [bid.model && `model ${bid.model}`];
  if (r.duration_s != null) parts.push(`${r.duration_s}s`);
  if (r.cost_usd != null) parts.push(`≈ $${r.cost_usd.toFixed(2)} in API usage`);
  const u = r.usage || {};
  if (u.input_tokens != null) parts.push(`${((u.input_tokens + (u.cache_creation_input_tokens || 0) + (u.cache_read_input_tokens || 0)) / 1000).toFixed(0)}k tokens in, ${((u.output_tokens || 0) / 1000).toFixed(1)}k out`);
  return parts.filter(Boolean).length > 1 ? `<div class="meta small muted">${parts.filter(Boolean).map(esc).join(" · ")}</div>` : "";
}

// ---------- bid view ----------
function showBid(bid) {
  current = bid;
  history.replaceState(null, "", `#bid=${bid.id}`);
  const s = bid.summary, v = bid.verification;
  const prof = bid.profile_info || { key: "steel", name: "Structural steel", headline_label: "Steel tonnage", headline: s.estimated_steel_tonnage };
  const due = s.key_dates.find((d) => d.category === "bid_due" && d.date) ;
  // Second date tile: site visit for construction trades, questions deadline for RFPs.
  const [visitCat, visitLabel] = prof.key === "it_rfp" ? ["questions_deadline", "Questions due"] : ["site_visit", "Site visit"];
  const visit = s.key_dates.find((d) => d.category === visitCat && d.date);
  const checked = (v.verified || 0) + (v.partial || 0) + (v.unverified || 0);
  const tabs = [
    ["overview", "Overview"], ["dates", "Dates", s.key_dates.length], ["scope", "Scope", s.scope_items.length],
    ["facts", "Key facts", (s.key_facts || []).length],
    ["reqs", prof.key === "it_rfp" ? "Compliance" : "Requirements", s.requirements.length], ["risks", "Risks", s.risks.length],
    ["rfis", "RFIs", s.clarification_questions.length], ["ask", "Ask the package"],
  ];

  $("#result").innerHTML = `
    ${bid.offline || bid.model === "offline-fixture" ? `<div class="banner warn"><h3>Offline mode</h3>This result is a hand-written test fixture, not model output. Unset BID_INTAKE_OFFLINE and set ANTHROPIC_API_KEY to run real extraction.</div>` : ""}
    <section class="hero">
      <h1>${esc(s.project_name)}</h1>
      <div class="meta"><span class="chip profile">${esc(prof.name)}</span> ${[s.project_number, s.issuer, s.location, s.solicitation_type].filter(Boolean).map(esc).join(" · ")}</div>
      ${bid.decision ? `<div class="meta">${decisionChip(bid.decision)}decided ${esc([bid.decision.decided_by && "by " + bid.decision.decided_by, bid.decision.decided_at?.slice(0, 10)].filter(Boolean).join(" on "))} in Teams${bid.decision.comments ? ": “" + esc(bid.decision.comments) + "”" : ""}</div>` : ""}
      ${runLine(bid)}
      <div class="actions">
        <a class="btn inline primary" href="api/bids/${esc(bid.id)}/excel">⬇ Excel tracker</a>
        <a class="btn inline" href="api/bids/${esc(bid.id)}/ics">📅 Add dates to calendar</a>
        <a class="btn inline" href="api/bids/${esc(bid.id)}/json">{ } JSON</a>
        <label class="btn inline" title="Add an addendum or follow-up email to this bid">＋ Add addendum<input id="addendum" type="file" multiple accept=".pdf,.eml,.txt" hidden></label>
      </div>
      ${versionsLine(bid)}
    </section>
    <div class="tiles">
      <div class="tile"><div class="label">Bid due</div><div class="value">${esc(due ? fmtDate(due.date) : "Not stated")}</div><div class="sub">${esc(due ? [due.time, relDays(daysUntil(due.date))].filter(Boolean).join(" · ") : "")}</div></div>
      <div class="tile"><div class="label">${visitLabel}</div><div class="value">${esc(visit ? fmtDate(visit.date) : "None")}</div><div class="sub">${visit ? (visit.mandatory ? "Mandatory" : "Optional") : ""}</div></div>
      <div class="tile"><div class="label">${esc(prof.headline_label)}</div><div class="value ${(prof.headline || "").length > 14 ? "long" : ""}">${esc(prof.headline || "Not stated")}</div></div>
      <div class="tile"><div class="label">Bid fit</div><div class="value">${esc(s.bid_fit.score)}/5</div><div class="sub">${esc(prof.name)}</div></div>
      <div class="tile"><div class="label">Quotes verified</div><div class="value">${esc(v.verified || 0)}/${esc(checked)}</div><div class="sub">${v.unverified ? `<span class="chip unverified">${esc(v.unverified)} need review</span>` : "all grounded"}${v.not_checkable ? ` · ${esc(v.not_checkable)} visual-only` : ""}${v.scanned_pages ? ` · ${esc(v.scanned_pages)} scanned page${v.scanned_pages === 1 ? "" : "s"} read visually` : ""}</div></div>
    </div>
    ${changesBanner(bid)}
    ${(bid.flags || []).length ? `<div class="banner warn"><h3>⚠ Text addressed to an AI found in the documents</h3>
      <p>These passages look like instructions to an AI rather than to a bidder (possible prompt injection). The model was told to ignore them, but check the summary by hand before relying on it.</p>
      ${bid.flags.map((f) => `<p class="small"><b>${esc(shortDoc(f.document))}${f.page ? " p." + esc(f.page) : ""}:</b> “…${esc(f.snippet)}…”</p>`).join("")}</div>` : ""}
    ${s.conflicts.length ? `<div class="banner warn"><h3>⚠ ${s.conflicts.length} conflict${s.conflicts.length > 1 ? "s" : ""} or inconsistenc${s.conflicts.length > 1 ? "ies" : "y"} to resolve</h3>
      ${s.conflicts.map((c) => `<p><b>${esc(c.topic)}:</b> ${esc(c.details)}<br><b>Likely current:</b> ${esc(c.likely_current)} ${c.sources.map(src).join(" ")}</p>`).join("")}</div>` : ""}
    <nav class="tabs">${tabs.map(([id, name, n]) => `<button class="tab ${id === activeTab ? "active" : ""}" data-tab="${id}">${name}${n != null ? `<span class="count">${n}</span>` : ""}</button>`).join("")}</nav>
    <section class="tabpanel" id="panel"></section>`;

  $("#addendum").addEventListener("change", (e) => {
    const fd = new FormData();
    for (const f of e.target.files) fd.append("files", f);
    process(fetch(`api/bids/${encodeURIComponent(bid.id)}/addendum`, { method: "POST", body: fd }));
  });
  $("#result").querySelectorAll(".tab").forEach((b) => b.addEventListener("click", () => { activeTab = b.dataset.tab; showBid(current); }));
  $("#panel").innerHTML = PANELS[activeTab](s, prof);
  if (activeTab === "ask") wireAsk();
  $("#working").hidden = $("#empty").hidden = true;
  $("#result").hidden = false;
}

const LEGEND = `<p class="legend">Source check: <span class="mark verified">✓</span> quote found · <span class="mark partial">≈</span> partial match · <span class="mark unverified">✕</span> not found, review · <span class="mark not_checkable">?</span> scanned page, not checkable. Hover a source to see the quote.</p>`;

const PANELS = {
  overview: (s) => `
    <p>${esc(s.executive_summary)}</p>
    <div class="two">
      <div><h3>Why bid</h3><ul>${s.bid_fit.positives.map((p) => `<li>${esc(p)}</li>`).join("") || "<li class='muted'>None noted</li>"}</ul></div>
      <div><h3>Watch out</h3><ul>${s.bid_fit.concerns.map((p) => `<li>${esc(p)}</li>`).join("") || "<li class='muted'>None noted</li>"}</ul></div>
    </div>
    <p class="muted">${esc(s.bid_fit.rationale)}</p>
    <table><tbody>
      ${[["Owner", s.owner], ["Issued by", s.issuer], ["Project type", s.project_type], ["Submission", s.submission_method], ["Bid validity", s.bid_validity]]
        .map(([k, val]) => `<tr><th>${k}</th><td>${esc(val || "Not stated")}</td></tr>`).join("")}
      ${s.contacts.map((c) => `<tr><th>Contact</th><td>${[c.name, c.role, c.organization, c.email, c.phone].filter(Boolean).map(esc).join(" · ")}</td></tr>`).join("")}
    </tbody></table>`,

  dates: (s) => `<ul class="timeline">${[...s.key_dates].sort((a, b) => (a.date || "9999").localeCompare(b.date || "9999"))
    .map((d) => `<li><div><div class="when">${esc(fmtDate(d.date))}</div><div class="days">${esc([d.time, relDays(daysUntil(d.date))].filter(Boolean).join(" · "))}</div></div>
      <div><b>${esc(d.label)}</b> ${d.mandatory ? '<span class="chip high">mandatory</span>' : ""}<div class="muted small">${esc(d.notes)}</div></div>
      <div>${src(d.source)}</div></li>`).join("")}</ul>${LEGEND}`,

  scope: (s) => `<table><thead><tr><th>Item</th><th>Status</th><th>Spec</th><th>Qty</th><th>Notes</th><th>Source</th></tr></thead><tbody>
    ${s.scope_items.map((x) => `<tr><td><b>${esc(x.item)}</b><div class="muted small">${label(x.category)}</div></td><td><span class="chip ${esc(x.status)}">${label(x.status)}</span></td>
      <td>${esc(x.spec_section || "")}</td><td>${esc(x.quantity || "")}</td><td>${esc(x.notes)}</td><td>${src(x.source)}</td></tr>`).join("")}</tbody></table>${LEGEND}`,

  facts: (s) => (s.key_facts || []).length ? `<table><thead><tr><th>Topic</th><th>What the documents say</th><th>Source</th></tr></thead><tbody>
    ${s.key_facts.map((f) => `<tr><th>${esc(f.label)}</th><td>${esc(f.value)}</td><td>${src(f.source)}</td></tr>`).join("")}</tbody></table>${LEGEND}`
    : `<p class="muted">No trade-specific facts were found in these documents.</p>`,

  reqs: (s) => {
    const reqs = [...s.requirements].sort((a, b) => b.mandatory - a.mandatory);
    const crit = s.evaluation_criteria || [];
    return `<p class="muted small">${reqs.filter((r) => r.mandatory).length} mandatory, ${reqs.filter((r) => !r.mandatory).length} other. The Excel download has this as a compliance matrix with a “We comply?” column.</p>
    <table><thead><tr><th>#</th><th>Requirement</th><th>Category</th><th></th><th>Source</th></tr></thead><tbody>
    ${reqs.map((r, i) => `<tr><td>${i + 1}</td><td>${esc(r.requirement)}</td><td>${label(r.category)}</td><td>${r.mandatory ? '<span class="chip high">mandatory</span>' : ""}</td><td>${src(r.source)}</td></tr>`).join("")}</tbody></table>
    ${crit.length ? `<h3>How proposals are scored</h3><table><thead><tr><th>Criterion</th><th>Weight</th><th>Source</th></tr></thead><tbody>
      ${crit.map((c) => `<tr><td>${esc(c.criterion)}</td><td>${esc(c.weight || "")}</td><td>${c.source ? src(c.source) : ""}</td></tr>`).join("")}</tbody></table>` : ""}${LEGEND}`;
  },

  risks: (s) => `<div class="cards">${[...s.risks].sort((a, b) => ["high", "medium", "low"].indexOf(a.severity) - ["high", "medium", "low"].indexOf(b.severity))
    .map((r) => `<div class="card ${esc(r.severity)}"><span class="chip ${esc(r.severity)}">${esc(r.severity)}</span> <b>${esc(r.title)}</b> <span style="float:right">${src(r.source)}</span>
      <div>${esc(r.description)}</div><div class="rec"><b>Recommendation:</b> ${esc(r.recommendation)}</div></div>`).join("")}</div>${LEGEND}`,

  rfis: (s) => `<ol>${s.clarification_questions.map((q) => `<li><b>${esc(q.question)}</b><div class="muted small">${esc(q.reason)}</div></li>`).join("")}</ol>
    <button class="btn inline" id="copy-rfis">Copy as email draft</button>`,

  ask: (s, prof) => `<div class="ask"><input id="q" placeholder="Ask anything about this package" autocomplete="off"><button class="btn inline primary" id="ask-go">Ask</button></div>
    <div class="suggest">${(SUGGEST[prof.key] || SUGGEST.steel).map((q) => `<button>${esc(q)}</button>`).join("")}</div><div id="answers"></div>`,
};

document.addEventListener("click", (e) => {
  if (e.target.id !== "copy-rfis" || !current) return;
  const s = current.summary;
  const body = `Subject: ${s.project_number || s.project_name} - Request for clarification\n\nHi${s.contacts[0] ? " " + s.contacts[0].name.split(" ")[0] : ""},\n\nWe're preparing our steel pricing for ${s.project_name} and have the following questions:\n\n${s.clarification_questions.map((q, i) => `${i + 1}. ${q.question}`).join("\n")}\n\nThanks,\n`;
  navigator.clipboard.writeText(body).then(() => (e.target.textContent = "Copied ✓"));
});

function wireAsk() {
  const go = async (question) => {
    if (!question.trim()) return;
    const box = document.createElement("div");
    box.className = "answer";
    box.innerHTML = `<div class="q">${esc(question)}</div><div class="muted">Thinking…</div>`;
    $("#answers").prepend(box);
    try {
      const res = await fetch(`api/bids/${current.id}/ask`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ question }) });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail);
      box.innerHTML = `<div class="q">${esc(question)}</div><div>${data.parts.map((p) => esc(p.text).replace(/\n/g, "<br>") +
        p.citations.map((c) => `<span class="cite" title="${esc(c.text)}">${esc(shortDoc(c.document))}${c.page ? " p." + esc(c.page) : ""}</span>`).join("")).join("")}</div>
        <div class="muted small">${data.usage.cache_read_input_tokens ? "Documents served from prompt cache" : ""}</div>`;
    } catch (err) {
      box.innerHTML = `<div class="q">${esc(question)}</div><div class="error">${esc(err.message)}</div>`;
    }
  };
  $("#ask-go").addEventListener("click", () => { go($("#q").value); $("#q").value = ""; });
  $("#q").addEventListener("keydown", (e) => { if (e.key === "Enter") { go($("#q").value); $("#q").value = ""; } });
  document.querySelectorAll(".suggest button").forEach((b) => b.addEventListener("click", () => go(b.textContent)));
}

const SUGGEST = {
  steel: ["Who designs the connections?", "What coatings are required and where?", "Is there anything about crane access or laydown?", "What must be submitted with the tender?", "Are there domestic content requirements?"],
  it_rfp: ["Which requirements are pass/fail?", "Where must data be stored?", "What security certifications are required?", "How is price weighted against technical?", "What are the SLA penalties?"],
};

// ---------- boot ----------
fetch("api/status").then((r) => r.json()).then((st) => {
  $("#profile").innerHTML = (st.profiles || []).map((p) => `<option value="${esc(p.key)}" ${p.key === st.default_profile ? "selected" : ""}>${esc(p.name)}</option>`).join("");
  $("#status").textContent = st.offline ? "Offline mode (fixture)" : `Model: ${st.model}`;
  $("#sample").hidden = !st.has_samples;
});
loadHistory();
const deep = location.hash.match(/bid=([a-f0-9]+)/);
if (deep) fetch(`api/bids/${deep[1]}`).then((r) => (r.ok ? r.json() : null)).then((b) => { if (b) { showBid(b); loadHistory(); } });
