// Report Studio: the Report agent's setup as one question per step, then the run on the same page.
// Loaded before app.js; uses its helpers ($, esc, api, send) only inside functions. app.js init() calls rmInit().
const RM_DESC = {
  a: "What your papers say about a topic, chapter by chapter.",
  b: "Your own project in a VTU layout. Needs a short brief of the project.",
  c: "A conference paper in IEEE format, written from your papers.",
  d: "A paper about your project in IEEE format. Needs a brief.",
  e: "Your papers side by side: methods, data and results.",
  f: "A PRISMA-style review that records how papers were searched and screened.",
  g: "What you plan to do, why it matters and how you will do it.",
  h: "A short summary for readers in a hurry.",
  i: "Each paper with a short note on what it offers.",
};
const RM_NAMES = { type: "Kind", title: "Title", brief: "Brief", template: "Layout", length: "Length",
                   people: "Names", papers: "Papers", figures: "Figures", review: "Review" };
const DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document";
const rm = { opts: null, form: null, step: 0, papers: [], pendingKey: "", draft: "" };

const rmStatus = (text, bad) => { const s = $("#rm-status"); s.textContent = text; s.classList.toggle("bad", !!bad); };
const rmType = () => rm.opts.types.find(t => t.code === rm.form.type) || rm.opts.types[0];
const rmLabel = t => t.label.split(" (")[0];
const rmNeedsBrief = () => ["b", "d"].includes(rm.form.type);
const rmWords = s => (s.trim().match(/\S+/g) || []).length;
function rmSteps() {
  const t = rmType(), layout = rm.opts.layout_intents.includes(t.intent);
  return ["type", "title", "brief", ...(layout ? ["template", "length"] : []),
          ...(t.intent === "project_report" ? ["people"] : []), "papers", "figures", "review"];
}
function rmDefaults() {
  const p = rm.opts.profile;
  return { type: "a", title: "", brief: "", brief_drafted: false, chapters: 4, template: "", diagrams: true,
           image_folder: "", papers: null, students: p.students.map(s => ({ name: s.name, usn: s.usn })),
           guide: { name: p.guide.name || "", designation: p.guide.designation || "", department: p.guide.department || "" } };
}

async function loadReportMode() {
  loadReports();
  if (busy && $("#rm-form").hidden) return;              // a report is being written: leave the page as it is
  try {
    const [opts, papers] = await Promise.all([api("/api/report/options"), api("/api/papers")]);
    rm.opts = opts;
    rm.papers = papers.filter(p => p.status === "indexed");
    const key = opts.pending ? JSON.stringify(opts.pending) : "";
    if (key && key !== rm.pendingKey) {                  // a setup waiting in chat: carry on from it
      studioShow(false);
      const p = opts.pending, files = rm.papers.map(x => x.file);
      rm.form = { ...rmDefaults(), ...p,
                  papers: p.papers || (p.excluded.length ? files.filter(f => !p.excluded.includes(f)) : null) };
      rm.draft = p.brief_drafted ? p.brief : "";
      rm.step = 0;
    } else if (!rm.form) rm.form = rmDefaults();
    rm.pendingKey = key;
    rmShow();
  } catch (e) { rmStatus(e.message, true); }
}

// ---------- one view per step ----------
const rmRadio = (name, value, checked, title, hint) =>
  `<label class="rm-choice"><input type="radio" name="${name}" value="${esc(value)}"${checked ? " checked" : ""}>` +
  `<span><b>${esc(title)}</b>${hint ? `<small>${esc(hint)}</small>` : ""}</span></label>`;
const rmStudent = (s = { name: "", usn: "" }) =>
  `<div class="rm-pair rm-student"><label>Name<input class="rm-input" data-k="name" value="${esc(s.name)}" autocomplete="off"></label>` +
  `<label>USN<input class="rm-input" data-k="usn" value="${esc(s.usn)}" placeholder="1AB23CS060" autocomplete="off"></label>` +
  `<button type="button" class="quiet rm-drop">Remove</button></div>`;

const RM_VIEW = {
  type: () => `<fieldset><legend><h2>What kind of report?</h2></legend><div class="rm-choices two">` +
    rm.opts.types.map(t => rmRadio("rm-type", t.code, t.code === rm.form.type, rmLabel(t), RM_DESC[t.code])).join("") +
    "</div></fieldset>",
  title: () => `<h2><label for="rm-title">What is it called?</label></h2>` +
    `<p class="muted">The title goes on the cover page and in the file name.</p>` +
    `<input id="rm-title" class="rm-input" value="${esc(rm.form.title)}" autocomplete="off" ` +
    `placeholder="For example: Packet Sniffing with Anomaly Detection">`,
  brief: () => rmNeedsBrief()
    ? `<h2><label for="rm-brief">Describe the project</label></h2><p class="muted">A few sentences: what it does, how it ` +
      `works, the tools and data used, and any results. The chapters about your project are written from this.</p>` +
      `<textarea id="rm-brief" class="rm-input" rows="10">${esc(rm.form.brief)}</textarea>` +
      `<div class="rm-row"><button type="button" class="btn" id="rm-draft">Draft it for me</button>` +
      `<span class="muted" id="rm-count"></span></div>`
    : `<h2><label for="rm-brief">Anything it should focus on?</label></h2><p class="muted">Optional. A few words on what ` +
      `to cover. Leave it empty to cover the topic as a whole.</p>` +
      `<textarea id="rm-brief" class="rm-input" rows="5">${esc(rm.form.brief)}</textarea>`,
  template: () => `<fieldset><legend><h2>Which layout?</h2></legend><div class="rm-choices">` +
    rmRadio("rm-tpl", "", !rm.form.template, "Default for this kind",
            rm.form.type === "b" ? "VTU major project, Phase 1" : "Plain research report") +
    rm.opts.templates.map(t => rmRadio("rm-tpl", t.name, t.name === rm.form.template, t.label, "")).join("") +
    `</div></fieldset><div class="rm-row"><label class="btn" for="rm-upload">Upload a Word template</label>` +
    `<input type="file" id="rm-upload" accept=".docx,${DOCX_TYPE}" class="visually-hidden">` +
    `<span class="muted">APRA measures its fonts, margins, headings and logos and keeps it for next time.</span></div>`,
  length: () => `<h2><label for="rm-chapters">How many chapters?</label></h2><p class="muted">4 is a Phase 1 report: ` +
    `Introduction, Literature Survey, Requirement Specification and System Design. More chapters add the later ones ` +
    `the layout has, up to 10.</p><select id="rm-chapters" class="rm-input short">` +
    [4, 5, 6, 7, 8, 9, 10].map(n => `<option${n === +rm.form.chapters ? " selected" : ""}>${n}</option>`).join("") + "</select>",
  people: () => `<h2>Names on the front pages</h2><p class="muted">Filled in from your last report. ` +
    `What you change here is kept for your next reports too.</p>` +
    `<fieldset><legend class="rm-label">Students</legend><div id="rm-students">${rm.form.students.map(rmStudent).join("")}</div>` +
    `<button type="button" class="btn" id="rm-add-student">Add a student</button></fieldset>` +
    `<fieldset><legend class="rm-label">Guide</legend><div class="rm-pair">` +
    `<label>Name<input class="rm-input" id="rm-guide-name" value="${esc(rm.form.guide.name)}" autocomplete="off"></label>` +
    `<label>Designation<input class="rm-input" id="rm-guide-desig" value="${esc(rm.form.guide.designation)}" ` +
    `placeholder="Assistant Professor" autocomplete="off"></label></div></fieldset>`,
  papers: () => !rm.papers.length
    ? `<h2>Which papers should it use?</h2><p class="muted">No papers are indexed yet. Add PDFs on the Papers page and ` +
      `index them first.</p>`
    : `<fieldset><legend><h2>Which papers should it use?</h2></legend><p class="muted">Untick a paper to leave it out ` +
      `of this report.</p><div class="rm-row"><button type="button" class="quiet" id="rm-all">Select all</button>` +
      `<button type="button" class="quiet" id="rm-none">Clear all</button></div><div class="rm-papers">` +
      rm.papers.map(p => `<label class="rm-choice"><input type="checkbox" value="${esc(p.file)}"` +
        `${!rm.form.papers || rm.form.papers.includes(p.file) ? " checked" : ""}><span><b>${esc(p.title || p.file)}</b>` +
        `<small>${esc([p.file, p.year].filter(Boolean).join(", "))}</small></span></label>`).join("") + "</div></fieldset>",
  figures: () => `<h2>Figures</h2><label class="switch-row rm-switch"><span><b>Draw diagrams</b><small>Flowcharts, ` +
    `architecture and other figures drawn from the text.</small></span><input type="checkbox" role="switch" ` +
    `id="rm-diagrams"${rm.form.diagrams ? " checked" : ""}><span class="switch" aria-hidden="true"></span></label>` +
    `<label for="rm-folder" class="rm-label">Picture folder (optional)</label><p class="muted">Screenshots or photos ` +
    `to caption and place in the report, for example C:\\project\\images.</p>` +
    `<input id="rm-folder" class="rm-input" value="${esc(rm.form.image_folder)}" autocomplete="off">`,
  review: () => {
    const f = rm.form, steps = rmSteps(), tpl = rm.opts.templates.find(t => t.name === f.template);
    const rows = [
      ["type", rmLabel(rmType())], ["title", f.title],
      ["brief", f.brief ? `${rmWords(f.brief)} words${f.brief_drafted ? ", drafted by APRA" : ""}` : "None"],
      ["template", tpl ? tpl.label : "Default for this kind"], ["length", `${f.chapters} chapters`],
      ["people", `${f.students.length} student${f.students.length === 1 ? "" : "s"}; guide ${f.guide.name || "not set"}`],
      ["papers", f.papers ? `${f.papers.length} of ${rm.papers.length} papers` : `All ${rm.papers.length} papers`],
      ["figures", (f.diagrams ? "Diagrams" : "No diagrams") + (f.image_folder ? `; pictures from ${f.image_folder}` : "; no pictures")],
    ].filter(([s]) => steps.includes(s));
    return `<h2>Check and generate</h2><dl class="rm-review">` + rows.map(([s, v]) =>
      `<div><dt>${RM_NAMES[s]}</dt><dd>${esc(v)}</dd><dd><button type="button" class="quiet" data-goto="${s}">Change</button>` +
      `</dd></div>`).join("") + `</dl><p class="muted">Writing takes several minutes. You can stop it at any time.</p>`;
  },
};

// ---------- read a step's answers back; the text is a problem to fix ----------
const RM_READ = {
  type: () => { rm.form.type = $("input[name=rm-type]:checked").value; },
  title: () => { rm.form.title = $("#rm-title").value.trim(); return rm.form.title.length < 3 ? "Give the report a title." : ""; },
  brief: () => {
    rm.form.brief = $("#rm-brief").value.trim();
    rm.form.brief_drafted = !!rm.draft && rm.form.brief === rm.draft;
    return rmNeedsBrief() && rmWords(rm.form.brief) < 15
      ? "Write a few sentences about the project (at least 15 words), or press Draft it for me." : "";
  },
  template: () => { rm.form.template = $("input[name=rm-tpl]:checked").value; },
  length: () => { rm.form.chapters = +$("#rm-chapters").value; },
  people: () => {
    rm.form.students = [...document.querySelectorAll(".rm-student")].map(r => ({
      name: $("[data-k=name]", r).value.trim(), usn: $("[data-k=usn]", r).value.trim().toUpperCase() }))
      .filter(s => s.name || s.usn);
    rm.form.guide = { ...rm.form.guide, name: $("#rm-guide-name").value.trim(), designation: $("#rm-guide-desig").value.trim() };
    const bad = rm.form.students.find(s => !s.name || !/^[0-9][A-Z0-9]{5,}$/.test(s.usn));
    return bad ? `Give ${bad.name || "each student"} a name and a USN, for example 1AB23CS060.` : "";
  },
  papers: () => {
    if (!rm.papers.length) return "Index some papers first, on the Papers page.";
    const on = [...document.querySelectorAll(".rm-papers input:checked")].map(i => i.value);
    rm.form.papers = on.length === rm.papers.length ? null : on;
    return on.length ? "" : "Pick at least one paper.";
  },
  figures: () => { rm.form.diagrams = $("#rm-diagrams").checked; rm.form.image_folder = $("#rm-folder").value.trim(); },
  review: () => "",
};

function rmShow() {
  const steps = rmSteps();
  rm.step = Math.min(rm.step, steps.length - 1);
  const now = steps[rm.step];
  $("#rm-progress").innerHTML = steps.map((s, i) =>
    `<li class="${i < rm.step ? "done" : ""}"${i === rm.step ? ' aria-current="step"' : ""}>${RM_NAMES[s]}</li>`).join("");
  $("#rm-body").innerHTML = RM_VIEW[now]();
  $("#rm-back").hidden = rm.step === 0;
  $("#rm-next").textContent = now === "review" ? "Generate report" : "Next";
  rmStatus("");
  rmCount();
  const body = $("#rm-body"), first = body.querySelector("input:checked") ||
    body.querySelector("input:not([type=file]), textarea, select");
  if (first) first.focus();
}
function rmCount() {
  const c = $("#rm-count"), b = $("#rm-brief");
  if (c && b) c.textContent = `${rmWords(b.value)} words`;
}
function rmMove(by) {
  const steps = rmSteps(), problem = RM_READ[steps[rm.step]]() || "";
  if (by > 0 && problem) return rmStatus(problem, true);
  if (by > 0 && steps[rm.step] === "review") return rmGenerate();
  rm.step = Math.max(0, rm.step + by);
  rmShow();
}

async function rmDraft(btn) {
  btn.disabled = true; btn.textContent = "Drafting, about a minute…";
  try {
    const r = await api("/api/report/brief", { title: rm.form.title });
    $("#rm-brief").value = rm.draft = r.brief; rmCount();
    rmStatus("Here is a draft. Change anything that is not right about your project.");
  } catch (e) { rmStatus(e.message, true); }
  btn.disabled = false; btn.textContent = "Draft it again";
}
async function rmUpload(file) {
  if (!file) return;
  rmStatus(`Reading ${file.name}…`);
  try {
    const r = await fetch("/api/templates/upload", { method: "POST", body: file,
      headers: { "Content-Type": DOCX_TYPE, "X-Filename": encodeURIComponent(file.name) } });
    const data = await r.json();
    if (!r.ok) throw new Error(data.error || "Upload failed.");
    rm.opts.templates = data.templates; rm.form.template = data.name;
    rmShow(); rmStatus(`Saved ${file.name} as a layout. It is selected.`);
  } catch (e) { rmStatus(e.message, true); }
}

async function rmGenerate() {
  const f = rm.form, t = rmType(), report = { ...f };
  if (t.intent !== "project_report") { delete report.students; delete report.guide; }
  $("#rm-form").hidden = $("#rm-progress").hidden = true;
  $("#rm-after").hidden = true;
  $("#rm-run").innerHTML = "";
  const ev = await send(`Report Studio: ${rmLabel(t)} on "${f.title}"`, report);
  const made = ev && (ev.outputs || []).find(o => o.path);
  if (made) {                                  // open the new report, with the run's answer at the top of its chat
    const run = $("#rm-run .msg:last-child");
    rm.form = rmDefaults(); rm.step = 0; rm.draft = "";
    $("#rm-form").hidden = $("#rm-progress").hidden = false; rmShow();
    await loadReports();
    if (rvOpen(made.path.split(/[\\/]/).pop(), run)) { $("#rm-run").innerHTML = ""; return; }
  }
  $("#rm-after").hidden = false;                // stopped, refused or failed: the settings stay
  $("#rm-edit").focus();
}

// ---------- the reports list, one report and its chat ----------
let reportCache = [], rvKey = "";
const rKey = r => r.id || r.files.md || r.folder;
async function loadReports() {
  try { reportCache = await api("/api/reports"); showReports(); }
  catch (e) { $("#report-list").innerHTML = `<li class="muted">${esc(e.message)}</li>`; }
}
function showReports() {
  const kind = $("#report-kind").value;
  const list = reportCache.filter(r => !kind || (kind === "doc" ? !["Analysis", "Note"].includes(r.type) : r.type === kind));
  $("#report-list").innerHTML = list.length ? list.map(r =>
    `<li><button type="button" data-open="${esc(rKey(r))}" aria-current="${rKey(r) === rvKey}">` +
    `<span>${esc(r.title)}</span><small>${esc(r.type)}, ${when(r.when)}</small></button></li>`).join("") :
    '<li class="muted">No reports yet. Press New report to set one up.</li>';
}
function studioShow(view) {
  $("#rs-setup").hidden = view; $("#rs-view").hidden = !view;
  if (!view) { rvKey = ""; showReports(); }
}
// key: the report's folder name (or a note's file); intro: an answer to show first in its chat. -> found?
function rvOpen(key, intro) {
  const r = reportCache.find(x => rKey(x) === key);
  if (!r) return false;
  const changed = key !== rvKey;
  rvKey = key; showReports(); studioShow(true);
  $("#rv-title").textContent = r.title;
  $("#rv-meta").textContent = `${r.type}, ${when(r.when)}`;
  const f = [];
  if (r.files.pdf) f.push(`<a class="btn" href="${fileUrl(r.files.pdf, true)}" target="_blank" rel="noopener">Open PDF</a>`);
  if (r.files.docx) f.push(`<a class="btn" href="${fileUrl(r.files.docx)}">Word</a>`);
  if (r.files.md) f.push(`<button type="button" class="btn" data-read="md">Read</button>`);
  for (const s of r.slides || []) f.push(`<a class="btn" href="${fileUrl(s.path)}">${esc(s.name)}</a>`);
  const tpls = (rm.opts && rm.opts.slide_templates) || [];
  if (r.editable && tpls.length)                // Stage X4: a deck from this report
    f.push(`<span class="rv-slides"><select id="rv-slide-tpl" aria-label="Slide template">` +
      tpls.map(t => `<option>${esc(t)}</option>`).join("") +
      `</select><button type="button" class="btn" data-slides="1">Make slides</button></span>`);
  if (r.id) f.push(`<button type="button" class="btn" data-reveal="${esc(r.folder)}">Show folder</button>`);
  $("#rv-files").innerHTML = f.join("");
  $("#rv-checks").innerHTML = r.checks.map((c, j) => `<button type="button" class="quiet" data-read="${j}">${esc(c.name)}</button>`).join("");
  if (changed) $("#rv-log").innerHTML = "";
  if (intro) $("#rv-log").append(intro);
  for (const id of ["#rv-form", "#rv-examples", "#rv-contents"]) $(id).hidden = !r.editable;
  $("#rv-noedit").hidden = !!r.editable;
  if (r.editable) { rvContents(r.id); $("#rv-input").focus(); }
  return true;
}
async function rvContents(id) {
  try {
    const d = await api("/api/report/detail?id=" + encodeURIComponent(id));
    $("#rv-font-rows").innerHTML = d.fonts.map(f => `<label class="rv-font"><span>${esc(f.label)}</span>` +
      `<input type="number" min="8" max="28" step="0.5" value="${f.size ?? ""}" data-key="${f.key}" data-was="${f.size ?? ""}" ` +
      `data-label="${esc(f.label)}"><small>pt${f.template != null && f.size != f.template ? `, template ${f.template}` : ""}</small></label>`).join("");
    $("#rv-sections").innerHTML = d.sections.map(s => `<li class="lv${Math.min(s.level, 3)}">${esc(s.text)}</li>`).join("");
    $("#rv-items").innerHTML = d.items.length ? d.items.map(i =>
      `<li><b>${esc(i.label)}</b> <span>${esc(i.caption)}</span></li>`).join("") : '<li class="muted">None.</li>';
  } catch (e) { $("#rv-sections").innerHTML = `<li class="muted">${esc(e.message)}</li>`; $("#rv-items").innerHTML = ""; }
}
async function rvFonts() {                      // the changed sizes, sent as one message in the report's chat
  const changed = [...document.querySelectorAll("#rv-font-rows input")].filter(i => i.value && i.value !== i.dataset.was);
  if (!changed.length) return;
  $("#rv-input").value = "Text sizes: " + changed.map(i => `${i.dataset.label} ${i.value} pt`).join(", ");
  rvSend();
}
async function rvSend() {
  const input = $("#rv-input"), text = input.value.trim(), key = rvKey;
  if (!text || busy) return;
  input.value = "";
  await send(text, null, key);
  await loadReports();                         // new files, new time; the report stays open
  if (rvKey === key) rvOpen(key);
}

function rmInit() {
  $("#rs-new").onclick = () => { studioShow(false); rmShow(); };
  $("#report-kind").onchange = showReports;
  $("#report-list").addEventListener("click", e => {
    const b = e.target.closest("[data-open]");
    if (b) rvOpen(b.dataset.open);
  });
  $("#rs-view").addEventListener("click", e => {
    const r = reportCache.find(x => rKey(x) === rvKey), b = e.target.closest("button");
    if (!r || !b) return;
    if (b.dataset.read === "md") openReader(r.title, r.files.md);
    else if (b.dataset.read !== undefined) openReader(`${r.title}: ${r.checks[+b.dataset.read].name}`, r.checks[+b.dataset.read].path);
    else if (b.dataset.reveal) api("/api/reveal", { path: b.dataset.reveal }).catch(err => { b.title = err.message; });
    else if (b.dataset.slides) { $("#rv-input").value = `Make slides using ${$("#rv-slide-tpl").value}`; rvSend(); }
    else if (b.closest("#rv-examples")) { const i = $("#rv-input"); i.value = b.textContent; i.focus(); }
  });
  $("#rv-form").addEventListener("submit", e => { e.preventDefault(); rvSend(); });
  $("#rv-fonts").addEventListener("submit", e => { e.preventDefault(); rvFonts(); });
  $("#rv-input").addEventListener("keydown", e => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); rvSend(); }
  });
  $("#rm-form").addEventListener("submit", e => { e.preventDefault(); rmMove(1); });
  $("#rm-back").onclick = () => rmMove(-1);
  $("#rm-edit").onclick = () => { $("#rm-form").hidden = $("#rm-progress").hidden = false; $("#rm-after").hidden = true; rmShow(); };
  $("#rm-new").onclick = () => {
    rm.form = rmDefaults(); rm.step = 0; rm.draft = "";
    $("#rm-run").innerHTML = ""; $("#rm-after").hidden = true;
    $("#rm-form").hidden = $("#rm-progress").hidden = false; rmShow();
  };
  $("#rm-stop").querySelector("button").onclick = () => stopNow && stopNow();
  const body = $("#rm-body");
  body.addEventListener("input", e => { if (e.target.id === "rm-brief") rmCount(); });
  body.addEventListener("change", e => {
    if (e.target.id === "rm-upload") rmUpload(e.target.files[0]);
    if (e.target.name === "rm-type") rm.form.type = e.target.value;     // the steps after it depend on the kind
  });
  body.addEventListener("click", e => {
    const b = e.target.closest("button");
    if (!b) return;
    if (b.id === "rm-draft") {
      if (!rm.form.title) return rmStatus("Give the report a title first.", true);
      rmDraft(b);
    } else if (b.id === "rm-add-student") {
      $("#rm-students").insertAdjacentHTML("beforeend", rmStudent());
      $("#rm-students .rm-student:last-child input").focus();
    } else if (b.classList.contains("rm-drop")) b.closest(".rm-student").remove();
    else if (b.id === "rm-all" || b.id === "rm-none")
      document.querySelectorAll(".rm-papers input").forEach(i => { i.checked = b.id === "rm-all"; });
    else if (b.dataset.goto) { rm.step = rmSteps().indexOf(b.dataset.goto); rmShow(); }
  });
}
