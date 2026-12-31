"use strict";
// APRA web UI: pages, themes, sessions, and the chat stream (newline-delimited JSON from /api/ask).

const $ = (s, el = document) => el.querySelector(s);
const THEMES = [
  ["neu-light", "Neumorphism light"], ["neu-dark", "Neumorphism dark"],
  ["glass-light", "Glass light"], ["glass-dark", "Glass dark"], ["clean", "Clean"],
  ["glass-lilac", "Lilac Mist"], ["glass-nebula-dark", "Nebula Night"], ["studio", "Studio"],
];
const AGENTS = { coordinator: "Coordinator", retrieval: "Retrieval", citation: "Citation", report: "Report",
                 orchestrator: "Orchestrator", chat: "Chat" };
// one small icon per agent in the workflow dropdown, drawn for what each one does
const AGENT_ICONS = {
  screening: '<path d="M4 5h16l-6 7.5V19l-4-2v-4.5z"/>',                                            // a filter
  coordinator: '<circle cx="5" cy="12" r="2"/><path d="M7 12h4M11 12c3 0 3-6 7-6M11 12c3 0 3 6 7 6M11 12h7"/>' +
               '<path d="M16 4l2 2-2 2M16 16l2 2-2 2"/>',                                                   // one request, routed
  orchestrator: '<circle cx="12" cy="12" r="2.6"/><circle cx="12" cy="4" r="1.6"/><circle cx="5" cy="17.5" r="1.6"/>' +
                '<circle cx="19" cy="17.5" r="1.6"/><path d="M12 9.4V5.6M9.8 13.4l-3.4 3M14.2 13.4l3.4 3"/>', // hub and its agents
  retrieval: '<path d="M6 3h7l4 4v5"/><path d="M6 3v18h6"/><circle cx="16" cy="16" r="3"/><path d="M18.2 18.2L21 21"/>', // search a page
  citation: '<path d="M8 4H5v16h3M16 4h3v16h-3"/><path d="M9 12.5l2 2 4-4.5"/>',                      // a checked [ ]
  chat: '<path d="M4 5h16v11H9l-5 4z"/>',                                                         // a speech bubble
  report: '<path d="M6 3h8l4 4v6"/><path d="M6 3v18h5"/><path d="M9 9h5M9 13h3"/><path d="M14 20l1-3 5-5 2 2-5 5z"/>', // page and pen
};
const agentIcon = who => {
  const key = Object.keys(AGENT_ICONS).find(k => who.toLowerCase().startsWith(k) || who.toLowerCase().startsWith("prompt " + k));
  return `<span class="agent-ico ${key || "other"}" aria-hidden="true"><svg viewBox="0 0 24 24">${key ? AGENT_ICONS[key] : '<circle cx="12" cy="12" r="3"/>'}</svg></span>`;
};
let busy = false;

// ---------- markdown renderer (HTML is escaped first, so answers cannot inject markup) ----------
const esc = s => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
const LABEL = /^\s*(?:\*\*)?([A-Z][A-Za-z0-9 /&()+.'-]{0,28}?)(?:\*\*)?:(?:\*\*)?\s+(\S.*)$/;   // "Scope: ...", "**Tools:** ..."
const ITEM = /^(\s*)([-*+]|\d{1,2}[.)])\s+(.*)$/;
const FENCE = /^\s*```/;
function inline(s) {
  return esc(s)
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/__([^_]+)__/g, "<strong>$1</strong>")
    .replace(/(^|[^*\w])\*([^*\s][^*]*)\*/g, "$1<em>$2</em>")
    .replace(/!\[([^\]]*)\]\((https?:\/\/[^\s)]+)\)/g, '<img src="$2" alt="$1" loading="lazy">')
    .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>')
    .replace(/(^|[\s(])(https?:\/\/[^\s<)]+[^\s<).,;:])/g, '$1<a href="$2" target="_blank" rel="noopener">$2</a>')
    .replace(/\[(\d+(?:[,–-]\s?\d+)*)\]/g, '<span class="cite">$1</span>')
    .replace(PATH, (all, pre, p) => pre + pathLink(p));
}
// a Windows path in an answer (C:\...\file.md): open it, or show it in File Explorer
const PATH = /(^|[\s(>'"])([A-Za-z]:\\[^\s<>"'|?*]*[^\s<>"'|?*.,;:)])/g;
function pathLink(p) {
  const file = /\.[A-Za-z0-9]{1,6}$/.test(p.split("\\").pop());
  const folder = '<svg viewBox="0 0 24 24"><path d="M3 7a2 2 0 012-2h4l2 2h8a2 2 0 012 2v8a2 2 0 01-2 2H5a2 2 0 01-2-2z"/></svg>';
  if (!file) return `<a class="path reveal" href="#" data-path="${p}" title="Open in File Explorer">${p}<span class="reveal-btn">${folder}</span></a>`;
  return `<a class="path" href="/api/file?inline=1&amp;path=${encodeURIComponent(p)}" target="_blank" rel="noopener">${p}</a>` +
    `<button type="button" class="reveal reveal-btn" data-path="${p}" title="Show in File Explorer" aria-label="Show ${p} in File Explorer">${folder}</button>`;
}
function labelled(line) {               // "Level: Advanced" -> a labelled line; levels get a badge
  const m = line.match(LABEL);
  const v = m[2].trim(), lvl = /^(level|difficulty)$/i.test(m[1]) && /^(beginner|intermediate|advanced|easy|medium|hard)\b/i.exec(v);
  return `<div class="kv"><span class="k">${esc(m[1])}</span> ${lvl ? `<span class="lvl lvl-${lvl[1].toLowerCase()}">${esc(v)}</span>` : inline(v)}</div>`;
}
function dedent(lines) {
  const n = Math.min(...lines.filter(l => l.trim()).map(l => l.match(/^\s*/)[0].length));
  return lines.map(l => l.slice(Math.min(n, l.match(/^\s*/)[0].length)));
}
function listBlock(lines, i) {
  const first = lines[i].match(ITEM), base = first[1].length, ordered = /\d/.test(first[2]), items = [];
  while (i < lines.length) {
    const l = lines[i], m = l.match(ITEM);
    if (m && m[1].length === base && /\d/.test(m[2]) === ordered) { items.push({ head: m[3], body: [] }); i++; continue; }
    if (!l.trim()) {                                   // a blank line ends the list unless it goes on below
      const nx = lines[i + 1] || "", nm = nx.match(ITEM);
      if ((nm && nm[1].length >= base) || /^\s{2,}\S/.test(nx)) { items[items.length - 1].body.push(""); i++; continue; }
      break;
    }
    if (/^\s{2,}\S/.test(l) && l.match(/^\s*/)[0].length > base || (m && m[1].length > base) ||
        (LABEL.test(l) && !m)) { items[items.length - 1].body.push(l); i++; continue; }
    break;
  }
  const t = ordered ? "ol" : "ul";
  const html = items.map(it => {
    const body = it.body.some(x => x.trim()) ? markdown(dedent(it.body).join("\n")) : "";
    const titled = body && /^\*\*[^*]+\*\*[:.]?\s*(?:[-–—]\s*.*)?$/.test(it.head.trim());
    return titled ? `<li class="titled"><div class="li-title">${inline(it.head)}</div>${body}</li>`
                  : `<li>${inline(it.head)}${body}</li>`;
  }).join("");
  return [`<${t}${ordered && +first[2] > 1 ? ` start="${parseInt(first[2])}"` : ""}>${html}</${t}>`, i];
}
const SOURCE = /^\s*\[(\d+)\]\s+(.+?)\s*$/;
let paperInfo = {};                     // file -> {title, authors, year} from /api/papers, for the source cards
function titleCards(root = document) {  // put real titles on cards drawn before the papers list arrived
  root.querySelectorAll(".src-card[data-file]").forEach(c => {
    const p = paperInfo[c.dataset.file];
    if (!p || !p.title) return;
    c.querySelectorAll(".page b, .src-t h4").forEach(x => { x.textContent = p.title; x.title = p.title; });
    const who = [p.authors && p.authors[0] && p.authors[0].split(" ").pop() + (p.authors.length > 1 ? " et al." : ""), p.year]
      .filter(Boolean).join(", ");
    if (who) c.querySelector(".src-who").textContent = who;
  });
}
async function loadPaperInfo() {
  try { (await api("/api/papers")).forEach(p => { paperInfo[p.file] = p; }); titleCards(); } catch (e) { /* cards keep file names */ }
}
function sourceCards(list) {            // "[1] realm.pdf, p. 8" / "[2] Title - https://..." -> a row of cards
  return '<div class="sources">' + list.map(([n, rest], i) => {
    const web = rest.match(/^(.*?)\s+[-–]\s+(https?:\/\/\S+)$/), pdf = rest.match(/^(.+?\.pdf)(?:,\s*(.+))?$/i);
    const name = web ? web[1] : pdf ? pdf[1].replace(/\.pdf$/i, "").replace(/_/g, " ") : rest;
    const where = web ? new URL(web[2]).hostname.replace(/^www\./, "") : pdf ? pdf[1] : "";
    const href = web ? web[2] : pdf ? "/api/file?inline=1&path=" + encodeURIComponent(pdf[1]) : "";
    return `<article class="src-card c${i % 4}"${pdf ? ` data-file="${esc(pdf[1])}"` : ""}><div class="cover" aria-hidden="true"><div class="page"><b>${esc(name)}</b>` +
      "<i></i><i class=\"hl\"></i><i></i><i></i><i class=\"hl\"></i></div></div><div class=\"src-body\">" +
      `<div class="src-t"><h4>${esc(name)}</h4><span>${pdf && pdf[2] ? esc(pdf[2]) : ""}</span></div><div class="src-who"></div>` +
      `<div class="src-row"><span class="src-n">${n}</span><span class="src-where">${esc(where)}</span>` +
      (href ? `<a href="${esc(href)}" target="_blank" rel="noopener" aria-label="Open ${esc(where)}">↗</a>` : "") +
      "</div></div></article>";
  }).join("") + "</div>";
}
function markdown(src) {
  const lines = String(src).replace(/\r/g, "").split("\n"), out = [];
  let i = 0;
  while (i < lines.length) {
    const l = lines[i];
    if (FENCE.test(l)) {
      const lang = l.replace(/^\s*```/, "").trim(), code = [];
      for (i++; i < lines.length && !FENCE.test(lines[i]); i++) code.push(lines[i]);
      out.push(`<div class="code"><div class="code-head"><span>${esc(lang || "code")}</span>` +
               `<button type="button" class="quiet copy-code">Copy</button></div><pre><code>${esc(code.join("\n"))}</code></pre></div>`);
      i++; continue;
    }
    const h = l.match(/^\s*(#{1,6})\s+(.*?)\s*#*$/);
    if (h) { const n = Math.min(h[1].length + 1, 5); out.push(`<h${n}>${inline(h[2])}</h${n}>`); i++; continue; }
    if (/^\s*\|.*\|\s*$/.test(l) && i + 1 < lines.length && /^\s*\|?\s*:?-{2,}/.test(lines[i + 1])) {
      const row = r => r.trim().replace(/^\||\|$/g, "").split("|").map(c => inline(c.trim()));
      const head = row(l), body = [];
      for (i += 2; i < lines.length && /^\s*\|/.test(lines[i]); i++) body.push(row(lines[i]));
      out.push(`<div class="table"><table><thead><tr>${head.map(c => `<th>${c}</th>`).join("")}</tr></thead><tbody>` +
        body.map(r => `<tr>${r.map(c => `<td>${c}</td>`).join("")}</tr>`).join("") + "</tbody></table></div>");
      continue;
    }
    if (ITEM.test(l)) { const [html, j] = listBlock(lines, i); out.push(html); i = j; continue; }
    if (/^\s*>\s?/.test(l)) {
      const q = [];
      for (; i < lines.length && /^\s*>\s?/.test(lines[i]); i++) q.push(lines[i].replace(/^\s*>\s?/, ""));
      out.push(`<blockquote>${markdown(q.join("\n"))}</blockquote>`); continue;
    }
    if (/^\s*([-*_])\s*\1\s*\1[\s\1]*$/.test(l)) { out.push("<hr>"); i++; continue; }
    if (!l.trim()) { i++; continue; }
    if (/^\s*(\*\*)?Sources?:?(\*\*)?:?\s*$/i.test(l) && SOURCE.test(lines[i + 1] || "")) {
      const list = [];
      for (i++; i < lines.length && SOURCE.test(lines[i]); i++) { const m = lines[i].match(SOURCE); list.push([m[1], m[2]]); }
      out.push('<p class="sources-h">Sources</p>' + sourceCards(list)); continue;
    }
    if (LABEL.test(l)) { out.push(labelled(l)); i++; continue; }
    const next = lines[i + 1] || "";             // a short line over "Scope: ..." lines is a block title
    if (l.trim().length <= 90 && !/[.,;]$/.test(l.trim()) && LABEL.test(next)) {
      out.push(`<h4 class="block-title">${inline(l.trim().replace(/^\*\*|\*\*$/g, ""))}</h4>`); i++; continue;
    }
    const p = [];
    for (; i < lines.length && lines[i].trim() && !FENCE.test(lines[i]) && !ITEM.test(lines[i]) &&
           !/^\s*(#{1,6}\s|>|\|)/.test(lines[i]) && !(p.length && LABEL.test(lines[i])); i++) p.push(inline(lines[i]));
    out.push(`<p>${p.join("<br>")}</p>`);
  }
  return out.join("");
}

// ---------- api ----------
async function api(path, body) {
  const r = await fetch(path, body === undefined ? {} :
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const data = await r.json();
  if (!r.ok) throw new Error(data.error || "Request failed.");
  return data;
}

// ---------- pages ----------
function route() {
  let page = (location.hash.match(/^#\/(\w+)/) || [, "chat"])[1];
  if (page === "reports") page = "report";            // the Reports page now lives in Report Studio
  const known = ["chat", "report", "papers", "memory", "health", "settings"].includes(page) ? page : "chat";
  document.querySelectorAll(".page").forEach(p => p.hidden = p.id !== "page-" + known);
  document.querySelectorAll(".rail a").forEach(a =>
    a.dataset.page === known ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current"));
  if (known === "health") loadHealth();
  if (known === "settings") loadModels();
  if (known === "memory") loadMemory();
  if (known === "papers") loadPapers();
  if (known === "report") loadReportMode();
  if (known === "chat") $("#input").focus();
}

// ---------- themes ----------
function setTheme(t) {
  document.documentElement.dataset.theme = t;
  localStorage.setItem("apra-theme", t);
  document.querySelectorAll(".theme-card").forEach(c => c.setAttribute("aria-checked", c.dataset.theme === t));
}
function buildThemes() {
  const box = $("#themes"), now = document.documentElement.dataset.theme;
  for (const [id, name] of THEMES) {
    const b = document.createElement("button");
    b.className = "theme-card"; b.dataset.theme = id; b.setAttribute("role", "radio");
    b.setAttribute("aria-checked", id === now);
    b.innerHTML = `<span class="preview p-${id}"><b></b></span><span class="name">${name}</span>`;
    b.onclick = () => setTheme(id);
    box.append(b);
  }
}

// ---------- health ----------
async function loadHealth() {
  const ul = $("#health");
  try {
    const rows = (await api("/api/health")).sort((a, b) => b.required - a.required || a.ok - b.ok);
    const missing = rows.filter(r => r.required && !r.ok).length;
    ul.innerHTML = `<li class="summary ${missing ? "bad" : "ok"}">${missing ?
      `${missing} required part${missing > 1 ? "s are" : " is"} missing. The fix is under each one.` :
      "Everything APRA needs is ready."}</li>` + rows.map(r => {
      const cls = r.ok ? "ok" : r.required ? "bad" : "note", mark = r.ok ? "✓" : r.required ? "✕" : "!";
      return `<li><span class="${cls}" aria-label="${r.ok ? "ready" : "missing"}">${mark}</span><span>${esc(r.what)}</span>` +
        (r.ok || !r.fix ? "" : `<span class="fix">${esc(r.fix)}</span>`) + "</li>";
    }).join("");
  } catch (e) { ul.innerHTML = `<li class="muted">${esc(e.message)}</li>`; }
}

// ---------- sessions ----------
function when(iso) {
  const d = new Date(iso), today = new Date();
  return d.toDateString() === today.toDateString()
    ? d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })
    : d.toLocaleDateString([], { day: "numeric", month: "short" });
}
function listSessions(s) {
  const ul = $("#session-list");
  ul.innerHTML = "";
  for (const x of s.sessions) {
    const li = document.createElement("li"), b = document.createElement("button");
    b.innerHTML = `<span>${esc(x.title)}</span><small>${when(x.started)}${x.outputs ? ` — ${x.outputs} file${x.outputs > 1 ? "s" : ""}` : ""}</small>`;
    b.setAttribute("aria-current", x.id === s.session);
    b.onclick = () => openSession(x.id);
    li.append(b); ul.append(li);
  }
  if (!s.sessions.length) ul.innerHTML = '<li class="muted">None yet.</li>';
  const cur = s.sessions.find(x => x.id === s.session);
  $("#session-title").textContent = cur ? cur.title : "New conversation";
  $("#rename-session").hidden = !cur;
  $("#mode").value = s.mode;
  showSettings(s);
}
function showState(s) {
  listSessions(s);
  if (s.busy && !busy) {                         // a run from before a reload: this page can only stop it
    $("#rm-stop").hidden = false;
    stopNow = () => { api("/api/stop", {}).catch(() => {}); $("#rm-stop").hidden = true; stopNow = null; };
    const watch = setInterval(() => api("/api/state").then(n => {   // the bar goes when that run ends
      if (n.busy || busy) return;
      clearInterval(watch);
      $("#rm-stop").hidden = true; stopNow = null;
      showState(n);                                // and its answer appears
    }).catch(() => {}), 3000);
  }
  const box = $("#messages");
  box.querySelectorAll(".msg").forEach(m => m.remove());
  $("#empty").hidden = s.history.length > 0;
  for (const m of s.history) m.role === "user" ? addUser(m.text) : addApra(false).answer(m.text);
  box.scrollTop = box.scrollHeight;
}
async function openSession(id) {
  if (busy) return;
  try { showState(await api(id ? "/api/session/open" : "/api/session/new", id ? { id } : {})); }
  catch (e) { addApra(false).fail(e.message); }
  closeDrawer();
}
function renameSession() {                       // the title becomes an input: Enter saves, Esc cancels
  const h = $("#session-title"), was = h.textContent;
  const input = document.createElement("input");
  input.className = "rename"; input.value = was; input.maxLength = 80;
  input.setAttribute("aria-label", "Conversation name");
  h.replaceChildren(input); input.focus(); input.select();
  let done = false;
  const finish = async save => {
    if (done) return; done = true;
    const title = input.value.trim();
    if (!save || !title || title === was) { h.textContent = was; return; }
    try { listSessions(await api("/api/session/rename", { title })); }
    catch (e) { h.textContent = was; addApra(false).fail(e.message); }
  };
  input.onkeydown = e => { if (e.key === "Enter") finish(true); if (e.key === "Escape") finish(false); };
  input.onblur = () => finish(true);
}
const closeDrawer = () => { $("#sessions").classList.remove("open"); $("#scrim").hidden = true; };

// ---------- messages ----------
function addUser(text, box = $("#messages")) {
  const d = document.createElement("div");
  d.className = "msg user"; d.textContent = text;
  if (box.id === "messages") $("#empty").hidden = true;
  box.append(d);
}
// One answer. live: a "Thinking" dropdown above it shows the Coordinator, the Orchestrator and every agent step.
function addApra(live = true, box = $("#messages")) {
  const d = document.createElement("article");
  d.className = "msg apra surface";
  d.innerHTML = (live ? '<details class="work"><summary><span class="spin" aria-hidden="true"></span>' +
    '<span class="work-label">Thinking</span><span class="work-time"></span></summary><ol class="steps"></ol></details>' : "") +
    '<div class="slot"></div>';
  box.append(d);
  const slot = $(".slot", d), work = $(".work", d), steps = work && $(".steps", work), rows = {}, agents = new Set();
  const t0 = Date.now();
  const secs = () => Math.max(1, Math.round((Date.now() - t0) / 1000));
  const label = t => { if (work) $(".work-label", work).textContent = t; };
  const timer = live ? setInterval(() => { $(".work-time", work).textContent = secs() + " s"; }, 1000) : null;
  const scroll = () => { if (box.id === "messages") box.scrollTop = box.scrollHeight; else d.scrollIntoView({ block: "end" }); };
  const add = (who, what, state = "done", key) => {
    const li = document.createElement("li");
    li.className = "step " + state;
    li.innerHTML = `<span class="who">${agentIcon(who)}${esc(who)}</span><span class="what">${esc(what)}</span><span class="took"></span>`;
    steps.append(li);
    if (key) rows[key] = li;
    return li;
  };
  const detail = (li, text) => { if (text) li.insertAdjacentHTML("beforeend", `<span class="detail">${esc(text)}</span>`); };
  const stop = text => {
    if (!work) return;
    clearInterval(timer);
    work.classList.add("finished");
    $(".work-time", work).textContent = "";
    label(text);
  };
  return {
    event(ev) {
      if (!work) return;
      const agent = AGENTS[ev.agent] ? AGENTS[ev.agent] + " Agent" : ev.agent;
      if (rows.phase) { rows.phase.className = "step done"; delete rows.phase; }   // the next event ends a phase
      if (ev.kind === "phase") {          // work between the agent steps: reading the message, writing the answer
        add(agent, ev.text, "active", "phase");
        label(`${agent}: ${ev.text}`);
      } else if (ev.kind === "screen") {
        add("Prompt screening", "Understood as " + ev.text);
        label("Coordinator Agent: deciding what to do");
      }
      else if (ev.kind === "intent") {
        agents.add("Coordinator");
        add("Coordinator Agent", `Intent: ${ev.intent.replace(/_/g, " ")} (${ev.method === "rules" ? "matched by rules" : "chosen by the model"})`);
        label("Coordinator Agent: deciding what to do");
      } else if (ev.kind === "plan") {
        const li = add("Coordinator Agent", `Plan for the Orchestrator: ${ev.steps.length} step${ev.steps.length > 1 ? "s" : ""}, ` +
          (ev.minutes < 1 ? "under a minute" : `about ${Math.round(ev.minutes)} min`));
        detail(li, ev.text);
        // the Orchestrator runs the plan: its row stays active until the run finishes
        add("Orchestrator Agent", `Running the plan: ${ev.steps.length} step${ev.steps.length > 1 ? "s" : ""}, ` +
          "one agent at a time, checking each result", "active", "orch");
        ev.steps.forEach(st => add(`${AGENTS[st.agent] || st.agent} Agent`, st.description, "pending", st.step_id));
      } else if (ev.kind === "start") {
        agents.add("Orchestrator"); agents.add(agent);
        (rows[ev.step_id] || add(agent, ev.description, "pending", ev.step_id)).className = "step active";
        label(`Orchestrator → ${agent}: ${ev.description}`);
      } else if (ev.kind === "done" && rows[ev.step_id]) {
        const li = rows[ev.step_id];
        li.className = "step " + ({ completed: "done", partial: "partial", failed: "failed" }[ev.status] || "done");
        $(".took", li).textContent = ev.seconds + " s";
        detail(li, ev.details);
      } else if (ev.kind === "blocked" && rows[ev.step_id]) {
        rows[ev.step_id].className = "step failed";
        detail(rows[ev.step_id], "Skipped: a step it depends on failed.");
      } else if (ev.kind === "retry") add("Orchestrator Agent", `Step ${ev.step_id} failed, retry ${ev.retries} of ${ev.max_retries}`, "partial");
      else if (ev.kind === "recovery") add("Orchestrator Agent", "Not enough support yet: adding another retrieval round", "partial");
      else if (ev.kind === "finish") {
        if (rows.orch) { rows.orch.className = "step " + ({ completed: "done", partial: "partial" }[ev.status] || "failed"); delete rows.orch; }
        add("Orchestrator Agent", `Run ${ev.status}: ${ev.steps} steps, ${ev.seconds} s of agent work`);
        label(`Orchestrator Agent: run ${ev.status}`);
      }
      else if (ev.kind === "confirm") this.confirm(ev.minutes);
    },
    confirm(minutes) {
      label("Waiting for you");
      slot.innerHTML = `<div class="confirm"><span>This takes about ${Math.max(1, Math.round(minutes))} min.</span>` +
        '<button class="btn primary">Run it</button><button class="btn">Cancel</button></div>';
      const [run, cancel] = slot.querySelectorAll("button");
      const reply = ok => { api("/api/confirm", { run: ok }); slot.innerHTML = ""; label(ok ? "Starting" : "Cancelling"); };
      run.onclick = () => reply(true); cancel.onclick = () => reply(false);
      run.focus();
    },
    answer(text, outputs = [], suggest = []) {
      if (rows.phase) { rows.phase.className = "step done"; delete rows.phase; }
      if (work && !steps.children.length) { clearInterval(timer); work.remove(); }
      else stop(agents.size > 1 ? `Worked ${secs()} s with ${agents.size} agents` : `Answered in ${secs()} s`);
      slot.innerHTML = `<div class="answer">${markdown(text)}</div>`;
      titleCards(slot);
      if (outputs.length) {
        const f = document.createElement("div");
        f.className = "files";
        for (const o of outputs) {
          const a = document.createElement("a");
          a.className = "chip"; a.href = "/api/file?path=" + encodeURIComponent(o.path);
          a.textContent = "Download " + (o.path.split(/[\\/]/).pop());
          f.append(a);
        }
        slot.append(f);
      }
      d._raw = text;
      slot.insertAdjacentHTML("beforeend", '<div class="answer-actions"><button type="button" class="quiet copy-answer">Copy</button></div>');
      if (suggest.length) {
        document.querySelectorAll(".suggest").forEach(x => x.remove());       // only under the latest answer
        slot.insertAdjacentHTML("beforeend", '<div class="suggest" aria-label="Suggested follow-ups">' +
          suggest.map(t => `<button type="button" class="chip">${esc(t)}</button>`).join("") + "</div>");
      }
      scroll();
    },
    fail(text) { stop("Stopped"); d.classList.add("error"); slot.innerHTML = `<p>${esc(text)}</p>`; scroll(); },
    halted() {
      stop("Stopped");
      if (work && !steps.children.length) work.remove();
      slot.innerHTML = '<p class="muted stopped-note">You stopped this answer.</p>'; scroll();
    },
  };
}

// ---------- composer: attach PDFs, Deep / Fast and reasoning ----------
const attached = [];                 // {name, state: adding | indexing | ready | failed}
function showAttached() {
  const box = $("#attached");
  box.hidden = !attached.length;
  box.innerHTML = attached.map((a, i) => `<span class="file-chip ${a.state}"><span>${esc(a.name)}</span><small>${
    { adding: "Adding", indexing: "Indexing", ready: "Ready", failed: a.error || "Failed" }[a.state]}</small>` +
    `<button type="button" data-drop="${i}" aria-label="Remove ${esc(a.name)} from this message">×</button></span>`).join("");
  const working = attached.some(a => a.state === "adding" || a.state === "indexing");
  $("#send").disabled = working || busy;
  $("#send").title = working ? "Wait until the attached papers are indexed" : "";
}
async function attach(files) {
  const mine = [...files].map(f => ({ file: f, name: f.name, state: "adding" }));
  attached.push(...mine); showAttached();
  for (const a of mine) {
    try {
      const r = await fetch("/api/papers/upload", { method: "POST", body: a.file,
        headers: { "Content-Type": "application/pdf", "X-Filename": encodeURIComponent(a.name) } });
      const data = await r.json();
      if (!r.ok) throw new Error(data.error);
      a.name = data.saved; a.state = "indexing";
    } catch (e) { a.state = "failed"; a.error = e.message || "Not added"; }
    showAttached();
  }
  if (!mine.some(a => a.state === "indexing")) return;
  try { await api("/api/papers/ingest", {}); mine.forEach(a => { if (a.state === "indexing") a.state = "ready"; }); }
  catch (e) { mine.forEach(a => { if (a.state === "indexing") { a.state = "failed"; a.error = "Not indexed"; } }); }
  showAttached();
}
function showSettings(s) {
  $("#deep").checked = $("#set-deep").checked = s.quality === "DEEP";
  $("#reasoning").checked = $("#set-reasoning").checked = s.reasoning;
  $("#pills").innerHTML = (s.quality === "DEEP" ? '<span class="pill">Deep</span>' : '<span class="pill">Fast</span>') +
    (s.reasoning ? '<span class="pill">Reasoning</span>' : "");
}
async function changeSettings(e) {
  const fromPage = e && e.target.id.startsWith("set-");          // the Settings page or the composer menu
  const deep = $(fromPage ? "#set-deep" : "#deep").checked, reasoning = $(fromPage ? "#set-reasoning" : "#reasoning").checked;
  try { showSettings(await api("/api/settings", { quality: deep ? "DEEP" : "FAST", reasoning })); }
  catch (err) { addApra(false).fail(err.message); }
}

// ---------- models (Settings) ----------
const CAPS = { tools: "tools", vision: "pictures", thinking: "reasoning", embedding: "embeddings", completion: "text" };
function modelOk(m, needs) { return !m.capabilities.length ? !/embed|minilm/i.test(m.name) : m.capabilities.includes(needs); }
async function loadModels() {
  const roles = $("#model-roles");
  try {
    const d = await api("/api/models");
    if (!d.installed.length) {
      roles.innerHTML = '<li class="muted">Ollama is not answering. Start the Ollama app, then open this page again.</li>';
      return;
    }
    roles.innerHTML = d.roles.map(r => {
      const usable = d.installed.filter(m => modelOk(m, r.needs));
      const opts = usable.map(m => `<option value="${esc(m.name)}"${m.name === r.model ? " selected" : ""}>${esc(m.name)}` +
        `${m.params ? ` (${esc(m.params)})` : ""}</option>`).join("") +
        (usable.some(m => m.name === r.model) ? "" : `<option selected value="${esc(r.model)}">${esc(r.model)} (not installed)</option>`);
      return `<li class="row surface"><div><h3>${esc(r.label)}</h3><div class="meta">Needs ${CAPS[r.needs] || r.needs} support</div></div>` +
        `<div class="links"><label class="visually-hidden" for="m-${r.role}">${esc(r.label)} model</label>` +
        `<select class="model-pick" id="m-${r.role}" data-role="${r.role}">${opts}</select></div></li>`;
    }).join("") + `<li class="row surface"><div><h3>Paper search (embeddings)</h3><div class="meta">${esc(d.embedding)}. ` +
      "Fixed here: another embedding model needs every paper indexed again.</div></div></li>";
    $("#model-list").innerHTML = d.installed.map(m => `<li class="row surface"><div><h3>${esc(m.name)}</h3><div class="meta">` +
      `${[m.params, m.size_gb ? m.size_gb + " GB" : ""].filter(Boolean).join(", ")}</div></div><div class="links">` +
      m.capabilities.map(c => `<span class="pill">${esc(CAPS[c] || c)}</span>`).join("") + "</div></li>").join("");
  } catch (e) { roles.innerHTML = `<li class="muted">${esc(e.message)}</li>`; }
}
async function pickModel(e) {
  if (!e.target.matches(".model-pick")) return;
  const st = $("#models-status");
  try {
    await api("/api/models", { role: e.target.dataset.role, model: e.target.value });
    st.classList.remove("bad"); st.textContent = `${e.target.value} now does: ${e.target.closest(".row").querySelector("h3").textContent}.`;
  } catch (err) { st.classList.add("bad"); st.textContent = err.message; loadModels(); }
}
function toggleTools(open) {
  const menu = $("#tools-menu"), b = $("#tools");
  open = open === undefined ? menu.hidden : open;
  menu.hidden = !open; b.setAttribute("aria-expanded", open);
  if (open) $("#deep").focus();
}

let stopNow = null;                  // ends the answer being generated (the Stop button, Esc)
// report: Report Studio's answers; edit: a report folder name (Report Studio's chat). Both show on that page.
// Returns the final event ({kind: "answer", outputs, ...}) or null.
async function send(text, report = null, edit = null) {
  text = text.trim();
  if (!text || busy || (!report && attached.some(a => a.state === "adding" || a.state === "indexing"))) return;
  if (!report) {
    const ready = attached.filter(a => a.state === "ready").map(a => a.name);
    if (ready.length) text += ` (attached paper${ready.length > 1 ? "s" : ""}: ${ready.join(", ")})`;
    attached.length = 0; showAttached();
  }
  busy = true; $("#send").disabled = true;
  const box = report ? $("#rm-run") : edit ? $("#rv-log") : $("#messages");
  if (!report) { if (!edit) document.querySelectorAll(".suggest").forEach(x => x.remove()); addUser(text, box); }
  const msg = addApra(true, box), ctrl = new AbortController();
  let final = null;
  stopNow = () => { ctrl.abort(); api("/api/stop", {}).catch(() => {}); };
  $("#send").hidden = true; $("#stop").hidden = $("#rm-stop").hidden = false;
  $("#rv-send").disabled = true;
  try {
    const r = await fetch("/api/ask", { method: "POST", headers: { "Content-Type": "application/json" },
                                        body: JSON.stringify(report ? { text, report } : edit ? { text, edit } : { text }),
                                        signal: ctrl.signal });
    if (!r.ok) throw new Error((await r.json()).error || "Request failed.");
    const reader = r.body.getReader(), dec = new TextDecoder();
    let buf = "", ended = false;
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let nl;
      while ((nl = buf.indexOf("\n")) >= 0) {
        const ev = JSON.parse(buf.slice(0, nl)); buf = buf.slice(nl + 1);
        if (ev.kind === "answer") { msg.answer(ev.text, ev.outputs, report || edit ? [] : ev.suggestions || []); ended = true; final = ev; }
        else if (ev.kind === "error") { msg.fail(ev.text); ended = true; }
        else if (ev.kind === "stopped") { msg.halted(); ended = true; }
        else msg.event(ev);
      }
    }
    if (!ended) msg.fail("The connection to APRA closed before an answer came back. Is it still running?");
  } catch (e) {
    if (e.name === "AbortError") msg.halted();
    else msg.fail(e.message === "Failed to fetch" ? "APRA is not running. Start it with: python main.py ui" : e.message);
  } finally {
    busy = false; stopNow = null; showAttached();
    $("#stop").hidden = $("#rm-stop").hidden = true; $("#send").hidden = false; $("#rv-send").disabled = false;
    api("/api/state").then(listSessions).catch(() => {});   // new title / file count, conversation untouched
  }
  return final;
}

// ---------- papers ----------
const fileUrl = (path, inline) => "/api/file?path=" + encodeURIComponent(path) + (inline ? "&inline=1" : "");
const status = (text, bad) => { const s = $("#papers-status"); s.textContent = text; s.classList.toggle("bad", !!bad); };
function paperRow(p) {
  const who = p.authors.length > 2 ? p.authors[0] + " et al." : p.authors.join(" and ");
  const about = [who, p.venue, p.year].filter(Boolean).join(", ");
  const size = p.status === "indexed" ? `${p.pages} pages, ${p.chunks} passages indexed` :
               p.status === "failed" ? "Indexing failed. Index again to retry." : "Not indexed yet.";
  return `<li class="row surface"><div><h3>${esc(p.title || p.file)}<span class="badge ${p.status}">${
    { indexed: "Indexed", new: "New", failed: "Failed" }[p.status]}</span></h3>
    <div class="meta">${esc(about ? about + ". " : "")}${esc(p.file)}. ${size}</div></div>
    <div class="links"><a class="btn" href="${fileUrl(p.path, true)}" target="_blank" rel="noopener">Open PDF</a>` +
    `<button type="button" class="quiet remove-paper" data-file="${esc(p.file)}">Remove</button></div></li>`;
}
async function removePaper(file) {
  if (!confirm(`Remove ${file} from your papers?\n\nIt leaves the search index and reports. The PDF is moved to ` +
               "research_library\\removed_papers, so you can put it back later.")) return;
  try {
    const r = await api("/api/papers/delete", { file });
    status(r.text); loadPaperInfo(); loadPapers();
  } catch (e) { status(e.message, true); }
}
async function loadPapers() {
  try {
    const list = await api("/api/papers");
    list.forEach(p => { paperInfo[p.file] = p; });
    $("#paper-list").innerHTML = list.length ? list.map(paperRow).join("") :
      '<li class="muted">No papers yet. Add PDFs, then index them.</li>';
    const fresh = list.filter(p => p.status !== "indexed").length;
    $("#ingest").textContent = fresh ? `Index ${fresh} new paper${fresh > 1 ? "s" : ""}` : "Index new papers";
  } catch (e) { $("#paper-list").innerHTML = `<li class="muted">${esc(e.message)}</li>`; }
}
async function upload(files) {
  const done = [], failed = [];
  for (const f of files) {
    status(`Adding ${f.name}…`);
    const r = await fetch("/api/papers/upload", { method: "POST", body: f,
      headers: { "Content-Type": "application/pdf", "X-Filename": encodeURIComponent(f.name) } });
    const d = await r.json().catch(() => ({ error: "Upload failed." }));
    r.ok ? done.push(d.saved) : failed.push(d.error);
  }
  status([done.length ? `Added ${done.join(", ")}. Index them to search and cite them.` : "", ...failed].filter(Boolean).join("\n"),
         failed.length > 0);
  loadPapers();
}
async function ingest() {
  const b = $("#ingest");
  b.disabled = true; status("Indexing. New papers take about a minute each; unchanged ones are skipped.");
  try {
    const r = await api("/api/papers/ingest", {});
    status(r.text.split("\n").filter(l => l.trim()).slice(-3).join("\n"));
    loadPapers();
  } catch (e) { status(e.message, true); }
  b.disabled = false;
}
async function search(q) {
  const box = $("#hits");
  if (!q.trim()) { box.innerHTML = ""; return; }
  box.innerHTML = '<p class="thinking">Searching</p>';
  try {
    const hits = await api("/api/papers/search?q=" + encodeURIComponent(q));
    box.innerHTML = hits.length ? hits.map(h => `<div class="hit surface"><div class="where">${esc(h.file)}, page ${h.page}${
      h.section ? ", " + esc(h.section) : ""}</div><p>${esc(h.text.replace(/[#*_]{2,}|^#+\s*/gm, ""))}</p></div>`).join("") :
      '<p class="muted">Nothing in your papers matches that.</p>';
  } catch (e) { box.innerHTML = `<p class="status bad">${esc(e.message)}</p>`; }
}

// ---------- reader (reports, checks, notes) ----------
let readerFrom = null;
async function openReader(title, path) {
  readerFrom = document.activeElement;
  $("#reader-title").textContent = title;
  $("#reader-download").href = fileUrl(path);
  $("#reader-body").innerHTML = '<p class="thinking">Opening</p>';
  $("#reader").hidden = false; $("#reader-close").focus();
  try {
    const r = await fetch(fileUrl(path, true));
    if (!r.ok) throw new Error("That file is no longer there.");
    $("#reader-body").innerHTML = markdown(await r.text());
  } catch (e) { $("#reader-body").innerHTML = `<p>${esc(e.message)}</p>`; }
}
function closeReader() { $("#reader").hidden = true; if (readerFrom) readerFrom.focus(); }

// ---------- memory ----------
const GROUPS = [["About you", ["personal", "preference"]], ["Projects", ["project"]],
                ["Saved findings", ["research"]], ["Reports written", ["report"]]];
let memoryCache = [];
const memStatus = (t, bad) => { const s = $("#memory-status"); s.textContent = t; s.classList.toggle("bad", !!bad); };
function memoryRow(m) {
  const meta = [m.project && `project ${m.project}`, m.source !== "you" && m.source, `saved ${when(m.updated)}`,
                m.edited && "edited"].filter(Boolean).join(", ");
  return `<li class="row surface" data-id="${m.id}"><div><p class="mem-text">${esc(m.text)}</p>
    <div class="meta">#${m.id}, ${esc(meta)}</div></div>
    <div class="links"><button class="btn" data-act="edit">Edit</button><button class="quiet" data-act="delete">Delete</button></div></li>`;
}
function showMemory() {
  const box = $("#memory-groups");
  if (!memoryCache.length) { box.innerHTML = '<p class="muted">Nothing saved yet. Tell APRA something above, or say "remember …" in Chat.</p>'; return; }
  box.innerHTML = GROUPS.map(([title, kinds]) => {
    const items = memoryCache.filter(m => kinds.includes(m.kind));
    return items.length ? `<h2>${title} <span class="count">${items.length}</span></h2><ul class="rows">${items.map(memoryRow).join("")}</ul>` : "";
  }).join("");
}
async function loadMemory() {
  try { memoryCache = await api("/api/memory"); showMemory(); }
  catch (e) { $("#memory-groups").innerHTML = `<p class="status bad">${esc(e.message)}</p>`; }
}
async function memoryAction(e) {
  const b = e.target.closest("button[data-act]");
  if (!b) return;
  const row = b.closest("[data-id]"), id = +row.dataset.id, m = memoryCache.find(x => x.id === id);
  const links = $(".links", row), text = $(".mem-text", row);
  const act = b.dataset.act;
  if (act === "edit") {
    text.outerHTML = `<textarea class="mem-edit" rows="2" aria-label="Edit memory #${id}">${esc(m.text)}</textarea>`;
    links.innerHTML = '<button class="btn primary" data-act="save">Save</button><button class="quiet" data-act="back">Cancel</button>';
    $(".mem-edit", row).focus();
  } else if (act === "delete") {
    links.innerHTML = '<span class="ask">Delete this memory?</span><button class="btn danger" data-act="really">Delete</button>' +
                      '<button class="quiet" data-act="back">Keep</button>';
    $("[data-act=really]", row).focus();
  } else if (act === "back") {
    row.outerHTML = memoryRow(m);
  } else {
    try {
      if (act === "save") { await api("/api/memory/edit", { id, text: $(".mem-edit", row).value }); memStatus(`Changed #${id}. The old text is kept in its history.`); }
      else { await api("/api/memory/delete", { id }); memStatus(`Deleted #${id}.`); }
      loadMemory();
    } catch (err) { memStatus(err.message, true); }
  }
}
async function rememberIt(e) {
  e.preventDefault();
  const input = $("#remember-text");
  try {
    const r = await api("/api/memory/add", { text: input.value });
    input.value = "";
    memStatus(`Saved: ${r.saved}` + (r.replaced.length ? ` This replaces: ${r.replaced.join("; ")}` : ""));
    loadMemory();
  } catch (err) { memStatus(err.message, true); }
}

// ---------- wiring ----------
function init() {
  buildThemes();
  loadPaperInfo();
  window.addEventListener("hashchange", route);
  rmInit();
  route();
  const input = $("#input");
  const grow = () => { input.style.height = "auto"; input.style.height = input.scrollHeight + "px"; };
  input.addEventListener("input", grow);
  input.addEventListener("keydown", e => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("#composer").requestSubmit(); }
  });
  $("#stop").onclick = () => stopNow && stopNow();
  document.addEventListener("keydown", e => { if (e.key === "Escape" && stopNow) stopNow(); });
  $("#composer").addEventListener("submit", e => { e.preventDefault(); const t = input.value; input.value = ""; grow(); send(t); });
  $("#messages").addEventListener("click", e => {
    if (e.target.matches(".suggest .chip") && e.target.textContent === "Open Report Studio") return (location.hash = "#/report");
    if (e.target.matches(".starters .chip, .suggest .chip")) return send(e.target.textContent);
    const shown = e.target.closest(".reveal");
    if (shown) {
      e.preventDefault();
      api("/api/reveal", { path: shown.dataset.path }).catch(err => { shown.title = err.message; shown.classList.add("bad"); });
      return;
    }
    const copy = e.target.closest(".copy-answer, .copy-code");
    if (!copy) return;
    const text = copy.matches(".copy-code") ? copy.closest(".code").querySelector("code").textContent
                                            : copy.closest(".msg")._raw;
    navigator.clipboard.writeText(text).then(() => {
      copy.textContent = "Copied"; setTimeout(() => { copy.textContent = "Copy"; }, 1500);
    }, () => { copy.textContent = "Copy failed"; });
  });
  $("#new-session").onclick = () => openSession(null);
  $("#rename-session").onclick = renameSession;
  $("#open-sessions").onclick = () => { $("#sessions").classList.add("open"); $("#scrim").hidden = false; };
  $("#scrim").onclick = closeDrawer;
  document.addEventListener("keydown", e => {
    if (e.key === "Escape") { closeDrawer(); closeReader(); if (!$("#tools-menu").hidden) { toggleTools(false); $("#tools").focus(); } }
  });
  $("#upload").onchange = e => { upload([...e.target.files]); e.target.value = ""; };
  $("#ingest").onclick = ingest;
  $("#paper-list").addEventListener("click", e => {
    const b = e.target.closest(".remove-paper");
    if (b) removePaper(b.dataset.file);
  });
  $("#search").addEventListener("submit", e => { e.preventDefault(); search($("#q").value); });
  $("#reader-close").onclick = closeReader;
  $("#memory-groups").addEventListener("click", memoryAction);
  $("#remember").addEventListener("submit", rememberIt);
  $("#recheck").onclick = () => { $("#health").innerHTML = '<li class="muted">Checking…</li>'; loadHealth(); };
  $("#reader").addEventListener("click", e => { if (e.target.id === "reader") closeReader(); });
  const page = $("#page-papers");      // drop PDFs anywhere on the Papers page
  page.addEventListener("dragover", e => e.preventDefault());
  page.addEventListener("drop", e => { e.preventDefault(); upload([...e.dataTransfer.files]); });
  $("#mode").onchange = e => api("/api/mode", { mode: e.target.value }).catch(() => {});
  api("/api/state").then(showState).catch(e => addApra(false).fail(e.message));
  $("#attach").onclick = () => $("#attach-file").click();
  $("#attach-file").onchange = e => { attach(e.target.files); e.target.value = ""; };
  $("#attached").addEventListener("click", e => {
    const b = e.target.closest("[data-drop]");
    if (b) { attached.splice(+b.dataset.drop, 1); showAttached(); }
  });
  const chat = $("#page-chat");
  chat.addEventListener("dragover", e => e.preventDefault());
  chat.addEventListener("drop", e => { e.preventDefault(); attach([...e.dataTransfer.files]); });
  $("#tools").onclick = () => toggleTools();
  $("#deep").onchange = $("#reasoning").onchange = $("#set-deep").onchange = $("#set-reasoning").onchange = changeSettings;
  $("#model-roles").addEventListener("change", pickModel);
  document.addEventListener("click", e => { if (!e.target.closest(".tools-wrap")) toggleTools(false); });
}
init();
