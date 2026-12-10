
(function () {
  "use strict";


  const E = (s) => (window.BR && BR.esc ? BR.esc(s == null ? "" : String(s)) :
    String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])));
  const L = (n) => (n == null || n === "" ? "—" : (BR.lakh ? BR.lakh(n) : "₹" + Math.round(n * 10) / 10 + " L"));
  const icons = () => { try { BR.icons(); } catch (e) { if (window.lucide) lucide.createIcons(); } };
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  const reduced = () => window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches;
  const D = (s) => { const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(s || ""); if (!m) return s || "—";
    return new Date(+m[1], +m[2] - 1, +m[3]).toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" }); };
  const I = (name, cls) => `<i data-lucide="${name}"${cls ? ` class="${cls}"` : ""}></i>`;

  const TONE = { met: "pass", relaxed: "relax", not_met: "fail", unresolved: "unres", na: "na",
    eligible: "pass", eligible_relaxation: "relax", not_eligible: "fail", manual_review: "unres" };
  const LABEL = { met: "Met", relaxed: "Met via relaxation", not_met: "Not met", unresolved: "Unresolved", na: "Not required",
    eligible: "Eligible", eligible_relaxation: "Eligible with relaxation", not_eligible: "Not eligible", manual_review: "Needs manual review" };
  const TICON = { pass: "circle-check", relax: "badge-check", fail: "circle-x", unres: "circle-help", na: "circle-minus" };
  function meta(s) {
    const tone = TONE[s] || "unres";
    let label = LABEL[s] || String(s || "unknown");
    try { const r = BR.status && BR.status(s); if (r && r.label) label = r.label; } catch (e) {  }
    return { tone, label, icon: TICON[tone] };
  }

  const CICON = { turnover: "indian-rupee", experience: "briefcase", oem: "award", emd: "landmark" };
  const SICON = { search: "search", watch: "radar", fetch: "download", extract: "scan-text", validate: "shield-check", evaluate: "scale", report: "file-check-2" };
  const SIGKIND = { corrigendum: "Corrigendum", extension: "Extension", cancelled: "Cancelled", date_mismatch: "Date differs", retender: "Re-tender" };


  function webCard(w, t) {
    if (!w) return "";
    if (w.error) return `<section class="card as-web"><div class="card-h"><h3>${I("radar")}Update check</h3></div>
      <div class="card-b"><p class="as-webnote">${I("cloud-off")}Tender search was not reachable for this check: ${E(w.error)}</p></div></section>`;
    const sig = w.signals || [], on = w.listed_on || [];
    return `<section class="card as-web${sig.length ? " has" : ""}">
      <div class="card-h"><h3>${I("radar")}Update check</h3><span class="as-tf">${I("zap")}${E(on.length)} listing${on.length === 1 ? "" : "s"} · ${E(sig.length)} signal${sig.length === 1 ? "" : "s"}${w.cached ? " · cached" : ""}</span></div>
      <div class="card-b">
        <p class="as-webnote">${E(w.summary || "We searched our tender index for this bid number.")}</p>
        ${sig.length ? `<ul class="as-sigs">${sig.map((s) => `<li><span class="pill unresolved">${I("triangle-alert")}${E(SIGKIND[s.kind] || s.kind)}</span>
          <div><b>${E(s.site || "")}</b>${s.detail ? ` · ${E(s.detail)}` : ""}<q>${E(s.quote || "")}</q>${s.url ? `<a href="${E(s.url)}" target="_blank" rel="noopener">${I("external-link")}Open</a>` : ""}</div></li>`).join("")}</ul>` : ""}
        ${on.length ? `<div class="as-sites">${on.map((x) => `<a class="as-site" href="${E(x.url)}" target="_blank" rel="noopener" title="${E(x.title || "")}">${I("globe")}${E(x.site)}</a>`).join("")}</div>` : ""}
        <div class="as-webact"><button class="btn btn-ghost" data-act="watch">${I("bell-ring")}Watch this bid for corrigenda</button>
          <small>Bid watch re-checks our tender index and GeM daily and flags changes.</small></div>
      </div></section>`;
  }
  const OWNER = { "Web API": "tf", "TinyFish": "tf", "GeM BidPlus": "tf", "GeM + Web API": "tf", "GeM + TinyFish": "tf", "Parser + AI": "tf", "Upload": "ui", "Our code": "oc", "UI": "ui" };
  const KIND = { requirement: "Requirement", relaxation_granted: "Relaxation granted", relaxation_denied: "Relaxation denied",
    relaxation_condition: "Relaxation condition", document_required: "Document required" };
  const daysLeft = (iso) => { const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso || ""); if (!m) return null;
    const d = new Date(+m[1], +m[2] - 1, +m[3]), now = new Date(); now.setHours(0, 0, 0, 0); return Math.round((d - now) / 864e5); };
  const statusChip = (t) => { const n = daysLeft(t.closes); if (n == null) return "";
    return n >= 0 ? `<span class="as-open">${I("radio")}Open · ${n === 0 ? "closes today" : n + " day" + (n > 1 ? "s" : "") + " left"}</span>`
      : `<span class="as-closed">${I("lock")}Closed</span>`; };
  const emdTxt = (t) => (t.emd_lakh === 0 ? "None" : L(t.emd_lakh));
  const VERD = {
    eligible: { h: "All four criteria are met and evidenced.", d: "Proceed to detailed bid preparation. Technical compliance still needs a manual read." },
    eligible_relaxation: { h: "Eligible through a tender-specific relaxation.", d: "Keep the relaxation proof ready. Buyers check the certificate at bid opening." },
    not_eligible: { h: "A decisive requirement fails with no evidenced relaxation.", d: "Bidding now is unlikely to clear technical evaluation. What is short is listed below." },
    manual_review: { h: "Some evidence is missing, ambiguous or unverifiable.", d: "Nothing fails outright, but the open items below need a person to read the clause." },
  };
  const CHECKS = [["quote_found", "Quote found"], ["number_match", "Numbers match"], ["heading_match", "Heading match"]];

  function fmtDate(s) {
    if (!s) return "";
    const d = new Date(s);
    return isNaN(d) ? E(s) : d.toLocaleString("en-IN", { day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });
  }
  function errBox(msg, retryLabel) {
    return `<div class="empty as-err">${I("triangle-alert")}<div><b>Something went wrong</b><span>${E(msg)}</span></div>${retryLabel ? `<button class="btn btn-ghost" data-act="retry">${I("rotate-cw")}${E(retryLabel)}</button>` : ""}</div>`;
  }


  function quoteHTML(q, hl) {
    q = String(q || "");
    if (!hl) return E(q);
    const i = q.toLowerCase().indexOf(String(hl).toLowerCase());
    if (i < 0) return E(q);
    return E(q.slice(0, i)) + "<mark>" + E(q.slice(i, i + hl.length)) + "</mark>" + E(q.slice(i + hl.length));
  }



  const hasAI = () => typeof (window.BR && BR.askAI) === "function";
  const aiCtx = (a) => ({ assessment_id: a.id, tender_id: a.tender && a.tender.id, profile_id: a.profile && a.profile.id, page: "report" });
  function askAssistant(text, ctx) {
    if (BR.assistant && typeof BR.assistant.ask === "function") BR.assistant.ask(text, ctx);
    else if (hasAI()) BR.askAI(ctx);
  }

  function critCard(c, i) {
    const m = meta(c.status);
    const cl = c.clause;
    const v = c.validation || {};
    const hasQuote = cl && cl.quote;
    const allOk = hasQuote && v.quote_found === true && CHECKS.every(([k]) => v[k] !== false);
    const src = hasQuote ? (cl.source === "ai"
      ? `<span class="as-srcchip ai">${I("sparkles")}AI-extracted · quote verified</span>`
      : `<span class="as-srcchip">${I("table-properties")}GeM bid details</span>`) : "";
    const link = cl && cl.url && /^https?:/.test(cl.url)
      ? `<a class="as-src" href="${E(cl.url)}${cl.page ? "#page=" + E(cl.page) : ""}" target="_blank" rel="noopener">Open bid${cl.page ? " p. " + E(cl.page) : ""} ${I("external-link")}</a>` : "";
    const evid = hasQuote ? `
      <div class="as-evid${allOk ? "" : " bad"}">
        <div class="as-eh"><span>${I("file-text")}${E(cl.heading || "Clause")}</span><span>${E(cl.doc || "")}${cl.page != null ? ` · p. ${E(cl.page)}` : ""}</span></div>
        <q>${quoteHTML(cl.quote, cl.highlight)}</q>
        <div class="as-ef">
          <div class="as-checks">${src}${CHECKS.map(([k, n]) => {
            const val = v[k]; if (val == null) return "";
            const cls = val === true ? "ok" : "no";
            return `<span class="as-vchk ${cls}">${I(val === true ? "check" : "x")}${n}</span>`;
          }).join("")}</div>
          ${link}
        </div>
      </div>` : c.status === "na" ? `
      <div class="as-evid as-noclause as-na">
        <div class="as-eh"><span>${I("circle-minus")}Not set by this bid</span></div>
        <p>The bid details and the full text were checked; this bid sets no such requirement.</p>
      </div>` : `
      <div class="as-evid bad as-noclause">
        <div class="as-eh"><span>${I("file-x")}No clause extracted</span></div>
        <p>The document did not yield a clause the validator could confirm, so no rule result is issued for this criterion.</p>
      </div>`;
    const more = (c.more_clauses || []).length ? `
      <details class="as-more"><summary>${I("sparkles")}${c.more_clauses.length} more clause${c.more_clauses.length > 1 ? "s" : ""} from this bid · AI-extracted, quotes verified</summary>
        <ul>${c.more_clauses.map((m) => `<li><span class="as-mk">${E(KIND[m.kind] || m.kind)} · p. ${E(m.page)}</span>
          <q>${E(m.quote)}</q>${m.summary ? `<small>${E(m.summary)}</small>` : ""}</li>`).join("")}</ul></details>` : "";
    const docs = (c.docs || []).length ? `<div class="as-docs">${c.docs.map((d) =>
      `<span class="as-dchip ${d.ok ? "ok" : ""}">${I(d.ok ? "file-check" : "file-clock")}${E(d.name)}</span>`).join("")}</div>` : "";
    const next = (c.next_steps || []).length && c.status !== "met" && c.status !== "na" ? `
      <div class="as-next"><h4>${I("route")}What would change this result</h4><ul>${c.next_steps.map((s) => `<li>${E(s)}</li>`).join("")}</ul></div>` : "";
    return `<article class="as-crit t-${m.tone}" id="as-c-${E(c.key)}" style="animation-delay:${i * 90}ms">
      <header><span class="as-cicon">${I(CICON[c.key] || "list-checks")}</span><h3>${E(c.name)}</h3>${BR.pill(c.status)}</header>
      ${hasAI() && (c.status === "not_met" || c.status === "unresolved") ? `<button type="button" class="as-explain" data-explain="${E(c.key)}" data-name="${E(c.name)}">${I("message-circle-question")}Explain this</button>` : ""}
      <dl class="as-kv">
        <dt>Required</dt><dd>${E(c.requirement || "—")}</dd>
        <dt>Supplier</dt><dd>${E(c.supplier_fact || "—")} ${BR.evBadge(c.evidence || "declared")}</dd>
        <dt>Rule</dt><dd class="as-rule">${E(c.rule_result || "—")}</dd>
      </dl>
      ${evid}${more}${docs}${next}
    </article>`;
  }

  function reportHTML(a, opts) {
    opts = opts || {};
    const vm = meta(a.verdict);
    const V = VERD[a.verdict] || VERD.manual_review;
    const t = a.tender || {};
    const crits = a.criteria || [];
    const cov = Math.max(0, Math.min(4, +a.coverage || 0));
    const C = 2 * Math.PI * 40;
    const missing = a.missing_docs || [], unres = a.unresolved || [];
    return `<div class="as-report as-print t-${vm.tone}" data-cov="${cov}">
      <div class="as-rtools">
        <div class="as-rmeta">${I("hash")}<span>${E(a.id)}</span><span>${fmtDate(a.created_at)}</span><span>rules ${E(a.rule_version || "")}</span>${a.seconds != null ? `<span>${E(a.seconds)} s</span>` : ""}</div>
        <div class="as-rbtns">
          ${hasAI() ? `<button class="btn as-ai" data-act="ask-ai">${I("sparkles")}Ask AI</button>` : ""}
          ${opts.inline ? `<button class="btn btn-ghost" data-act="open">${I("maximize-2")}Open as page</button>` : ""}
          <button class="btn btn-ghost" data-act="matrix">${I("grid-3x3")}All clients</button>
          <button class="btn btn-ghost" data-act="print">${I("printer")}Print / save PDF</button>
          <button class="btn btn-primary" data-act="rerun">${I("user-pen")}Re-run with edited profile</button>
        </div>
      </div>

      <section class="as-verdict">
        <div class="as-stamp">${E(vm.label)}<small>${E(t.bid || "")}</small></div>
        <div class="as-vtext">
          <div class="eyebrow">Eligibility verdict · ${E((a.profile && a.profile.name) || "")}</div>
          <h2>${E(V.h)}</h2><p>${E(V.d)}</p>
          <div class="as-vmeta"><span>${I("file-text")}${E(t.title || "")}</span><span>${I("building-2")}${E(t.buyer || "")}</span>${t.closes ? `<span>${I("calendar-clock")}Closes ${E(D(t.closes))}</span>` : ""}${statusChip(t)}
            ${t.url && /^https?:/.test(t.url) ? `<a class="as-onGem" href="${E(t.url)}" target="_blank" rel="noopener">${I("external-link")}Bid document on GeM</a>` : ""}</div>
        </div>
        <div class="as-ring" role="img" aria-label="${cov} of 4 criteria evidence-checked">
          <svg viewBox="0 0 96 96"><circle cx="48" cy="48" r="40" class="trk"/><circle cx="48" cy="48" r="40" class="val" stroke-dasharray="${C}" stroke-dashoffset="${opts.animate ? C : C * (1 - cov / 4)}"/></svg>
          <div class="rl"><b>${cov}/4</b><small>EVIDENCE-<br>CHECKED</small></div>
        </div>
      </section>

      <div class="as-strip">${crits.map((c) => { const m = meta(c.status);
        return `<button class="as-sc t-${m.tone}" data-jump="${E(c.key)}">${I(CICON[c.key] || "list-checks")}<span><b>${E(c.name)}</b><small>${I(m.icon)}${E(m.label)}</small></span></button>`; }).join("")}</div>

      <div class="as-scope">${I("info")}<p><b>Scope.</b> ${E(a.scope_notice || "Pre-screen only. The tender document remains the source of truth.")}</p></div>

      ${webCard(a.web, t)}

      <div class="as-crits">${crits.map(critCard).join("")}</div>

      <div class="as-bottom">
        <section class="card as-list ${missing.length ? "has" : "none"}"><div class="card-h"><h3>${I("folder-open")}Missing documents</h3><span class="as-count">${missing.length}</span></div>
          <div class="card-b">${missing.length ? `<ul>${missing.map((d) => `<li>${I("file-clock")}${E(d)}</li>`).join("")}</ul>` :
            `<p class="as-allgood">${I("circle-check")}Everything needed for these four criteria is on file.</p>`}</div></section>
        <section class="card as-list ${unres.length ? "has" : "none"}"><div class="card-h"><h3>${I("circle-help")}Unresolved conditions</h3><span class="as-count">${unres.length}</span></div>
          <div class="card-b">${unres.length ? `<ul>${unres.map((d) => `<li>${I("message-circle-question")}${E(d)}</li>`).join("")}</ul>` :
            `<p class="as-allgood">${I("circle-check")}No open conditions. Every criterion resolved from evidence.</p>`}</div></section>
        <section class="card as-list as-out"><div class="card-h"><h3>${I("eye-off")}Outside automated checks</h3></div>
          <div class="card-b"><ul><li>${I("cpu")}Technical specifications and model compliance</li><li>${I("truck")}Delivery schedule, warranty and service terms</li><li>${I("scroll-text")}Other certifications named in the bid document</li></ul></div></section>
      </div>
    </div>`;
  }


  function mountReport(host, a, opts) {
    host.innerHTML = reportHTML(a, opts);
    icons();
    const root = host.querySelector(".as-report");
    if (opts && opts.animate) {
      const val = root.querySelector(".as-ring .val");
      const C = 2 * Math.PI * 40, cov = +root.dataset.cov;
      requestAnimationFrame(() => requestAnimationFrame(() => { val.style.strokeDashoffset = C * (1 - cov / 4); }));
    }
    root.addEventListener("click", (e) => {
      const j = e.target.closest("[data-jump]");
      if (j) { const c = root.querySelector("#as-c-" + j.dataset.jump); if (c) { c.scrollIntoView({ behavior: "smooth", block: "start" }); c.classList.remove("as-flash"); void c.offsetWidth; c.classList.add("as-flash"); } return; }
      const x = e.target.closest("[data-explain]");
      if (x) { askAssistant(`Explain the ${x.dataset.name} result in simple words and tell me exactly how to meet it.`, Object.assign(aiCtx(a), { criterion: x.dataset.explain })); return; }
      const b = e.target.closest("[data-act]"); if (!b) return;
      const act = b.dataset.act;
      if (act === "ask-ai") { if (hasAI()) BR.askAI(aiCtx(a)); }
      else if (act === "print") window.print();
      else if (act === "rerun") BR.go("profile");
      else if (act === "open") BR.go("report", { id: a.id });
      else if (act === "matrix") BR.go("matrix", { tender: (a.tender && a.tender.id) || "" });
      else if (act === "watch") {
        if (BR.watchBid) { b.disabled = true; Promise.resolve(BR.watchBid(a.tender && a.tender.id)).finally(() => { b.disabled = false; }); }
        else BR.toast && BR.toast("Bid watch is not available in this build", "bell-off");
      }
    });
    return root;
  }

  function reportSkeleton() {
    return `<div class="as-report as-skel">
      <div class="skeleton" style="height:150px;border-radius:14px"></div>
      <div class="as-strip">${"<div class=\"skeleton\" style=\"height:58px;border-radius:12px\"></div>".repeat(4)}</div>
      <div class="as-crits">${"<div class=\"skeleton\" style=\"height:300px;border-radius:14px\"></div>".repeat(4)}</div>
    </div>`;
  }


  BR.register("report", {
    title: "Assessment report",
    icon: "file-check-2",
    render(el, params) {
      const id = params && params.id;
      el.innerHTML = `<div class="pg-assess pg-report"><div class="as-rhost">${reportSkeleton()}</div></div>`;
      icons();
      const page = el.firstElementChild, host = page.querySelector(".as-rhost");
      if (!id) { recentList(host); return; }
      const load = () => {
        host.innerHTML = reportSkeleton();
        BR.api.get("/api/assessments/" + encodeURIComponent(id))
          .then((a) => { if (page.isConnected) mountReport(host, a, { animate: true }); })
          .catch((err) => {
            host.innerHTML = errBox("Could not load assessment " + id + ". " + (err && err.message || ""), "Try again"); icons();
            host.querySelector('[data-act="retry"]').addEventListener("click", load);
          });
      };
      load();
    },
  });

  function recentList(host) {
    host.innerHTML = `<div class="skeleton" style="height:220px;border-radius:14px"></div>`;
    BR.api.get("/api/assessments").then((rows) => {
      if (!rows || !rows.length) {
        host.innerHTML = `<div class="empty">${I("file-search")}<p>No assessments yet. Run one to see a report here.</p></div>`; icons(); return;
      }
      host.innerHTML = `<section class="card"><div class="card-h"><h3>${I("history")}Recent assessments</h3><span class="as-count">${rows.length}</span></div>
        <div class="as-recent">${rows.map((r) => { const m = meta(r.verdict);
          return `<button class="as-rrow t-${m.tone}" data-id="${E(r.id)}">${BR.pill(r.verdict)}
            <span class="as-rt"><b>${E(r.tender_title)}</b><small>${E(r.tender_bid)} · ${E(r.profile_name)}</small></span>
            <span class="as-rc">${E(r.coverage)}/4</span><span class="as-rd">${fmtDate(r.created_at)}</span>${I("chevron-right")}</button>`; }).join("")}</div></section>`;
      icons();
      host.querySelectorAll(".as-rrow").forEach((b) => b.addEventListener("click", () => BR.go("report", { id: b.dataset.id })));
    }).catch((err) => { host.innerHTML = errBox("Could not load assessments. " + (err && err.message || "")); icons(); });
  }


  const STEPS = [["Profile", "user-round"], ["Find tender", "search"], ["Pipeline", "workflow"], ["Report", "file-check-2"]];
  let S = null; // per-render state

  function setStep(n) {
    if (!S) return;
    S.page.querySelectorAll(".as-step").forEach((s, i) => {
      s.classList.toggle("on", i + 1 === n); s.classList.toggle("done", i + 1 < n);
    });
  }

  function profileCard(p) {
    const tv = (p.turnover || []).map((t) => +t.value_lakh || 0);
    const avg = tv.length ? tv.reduce((x, y) => x + y, 0) / tv.length : 0;
    const docs = p.documents || [];
    const bad = docs.filter((d) => d.status !== "valid").length;
    const ini = String(p.name || "?").split(/\s+/).map((w) => w[0]).join("").slice(0, 2).toUpperCase();
    const role = { reseller: "Reseller", manufacturer: "Manufacturer", service_provider: "Service provider" }[p.role] || p.role || "";
    return `<div class="as-pname"><span class="as-avatar">${E(ini)}</span><div><b>${E(p.name)}</b><small>${[p.city, p.entity_type, role].filter(Boolean).map(E).join(" · ")}</small></div></div>
      <div class="as-pstats">
        <div>${I("indian-rupee")}<b>${L(Math.round(avg * 10) / 10)}</b><small>avg turnover</small></div>
        <div>${I("briefcase")}<b>${(p.orders || []).length}</b><small>past orders</small></div>
        <div>${I("award")}<b>${(p.oem_letters || []).length}</b><small>OEM letters</small></div>
        <div>${I("landmark")}<b>${L(p.emd_funds_lakh)}</b><small>EMD funds</small></div>
      </div>
      <div class="as-ptags">
        <span class="as-tag ${p.udyam_mse ? "on" : ""}">${I(p.udyam_mse ? "check" : "minus")}Udyam MSE</span>
        <span class="as-tag ${p.dpiit ? "on" : ""}">${I(p.dpiit ? "check" : "minus")}DPIIT startup</span>
        ${bad ? `<span class="as-tag warn">${I("file-clock")}${bad} doc${bad > 1 ? "s" : ""} expiring or missing</span>` : `<span class="as-tag on">${I("file-check")}Documents valid</span>`}
      </div>`;
  }


  const CATS = [["Laptops", ["laptop", "notebook"]],
    ["Printers", ["printer", "mfp", "photocopier", "scanner", "multifunction"]],
    ["CCTV", ["cctv", "camera", "nvr", "surveillance"]],
    ["UPS", ["ups", "battery", "inverter"]],
    ["Networking", ["switch", "router", "access point", "wifi", "wi-fi", "network", "rack", "firewall"]],
    ["Desktops", ["desktop", "all in one", "all-in-one", "aio", "workstation", "computer", "pc"]]];
  function sells(p) {
    const text = (p.orders || []).map((o) => o.item).concat((p.oem_letters || []).map((l) => l.scope)).join(" | ").toLowerCase();
    return CATS.filter(([, kw]) => kw.some((k) => new RegExp("\\b" + k).test(text))).map(([c]) => c);
  }
  const avg3 = (p) => { const tv = (p.turnover || []).slice().sort((a, b) => String(a.fy).localeCompare(String(b.fy))).slice(-3).map((t) => +t.value_lakh || 0);
    return tv.length ? Math.round(tv.reduce((x, y) => x + y, 0) / tv.length * 10) / 10 : null; };
  const initials = (n) => String(n || "?").split(/\s+/).map((w) => w[0]).join("").slice(0, 2).toUpperCase();
  const ROLE = { reseller: "Reseller", manufacturer: "Manufacturer", service_provider: "Service provider" };

  function otherCard(p, i) {
    const cats = sells(p);
    return `<li class="as-oc" style="animation-delay:${i * 50}ms">
      <button type="button" class="as-opick" data-id="${E(p.id)}" aria-label="Switch to ${E(p.name)}">
        <span class="as-oav">${E(initials(p.name))}</span>
        <span class="as-otxt"><b>${E(p.name)}</b><small>${[ROLE[p.role] || p.role, p.city].filter(Boolean).map(E).join(" · ")}</small></span>
        <span class="as-oturn"><b>${L(avg3(p))}</b><small>avg 3 FY</small></span>
      </button>
      <div class="as-ofoot">
        <span class="as-ocats" title="Sells: ${E(cats.join(", ") || "IT hardware")}">${cats.length ? cats.slice(0, 2).map((c) => `<span class="as-ocat">${E(c)}</span>`).join("") + (cats.length > 2 ? `<span class="as-ocat dim">+${cats.length - 2}</span>` : "") : `<span class="as-ocat dim">IT hardware</span>`}
          ${p.udyam_mse ? `<span class="as-tag on">${I("check")}MSE</span>` : ""}${p.dpiit ? `<span class="as-tag on">${I("check")}DPIIT</span>` : ""}</span>
      </div>
    </li>`;
  }

  function renderOthers() {
    if (!S || !S.profiles) return;
    const host = S.page.querySelector(".as-others");
    const rest = S.profiles.filter((p) => p.id !== BR.state.profileId);
    host.querySelector(".as-count").textContent = rest.length;
    host.querySelector(".as-olist").innerHTML = rest.length ? rest.map(otherCard).join("")
      : `<li class="as-onone">${I("users")}No other suppliers on file.</li>`;
    icons();
  }

  function loadOthers() {
    const my = S;
    BR.api.get("/api/profiles").then((rows) => {
      if (S !== my) return;
      S.profiles = rows || []; renderOthers();
    }).catch((err) => {
      if (S !== my) return;
      S.page.querySelector(".as-olist").innerHTML = `<li class="as-onone">${I("plug-zap")}Suppliers not loaded. ${E(err && err.message || "")}</li>`; icons();
    });
  }

  function switchTo(id, then) {
    if (!S || S.running || batchRunning()) { BR.toast && BR.toast("Wait for the running check to finish", "loader-circle"); return; }
    if (id !== BR.state.profileId) BR.setProfile(id);
    if (then) then();
  }

  function loadProfile() {
    if (!S) return;
    const host = S.page.querySelector(".as-prof .card-b");
    host.innerHTML = `<div class="skeleton" style="height:44px;border-radius:10px"></div><div class="skeleton" style="height:96px;border-radius:10px;margin-top:12px"></div>`;
    const my = S;
    BR.api.get("/api/profiles/" + encodeURIComponent(BR.state.profileId)).then((p) => {
      if (S !== my) return;
      S.profile = p; host.innerHTML = profileCard(p); icons(); updateSel();
    }).catch((err) => { if (S !== my) return; host.innerHTML = errBox("Profile not loaded. " + (err && err.message || "")); icons(); });
  }

  function tenderCard(t, i) {
    const docs = t.docs || [];
    return `<button type="button" class="as-tcard${S.tender && S.tender.id === t.id ? " sel" : ""}" data-id="${E(t.id)}" style="animation-delay:${i * 60}ms" aria-pressed="${S.tender && S.tender.id === t.id}">
      <span class="as-ttop"><span class="as-portal">${I("landmark")}${E(t.portal || "Portal")}</span><span class="as-bid">${E(t.bid || t.id)}</span><span class="as-tick">${I("circle-check")}</span></span>
      <span class="as-tt">${E(t.title)}</span>
      <span class="as-buyer">${I("building-2")}${E(t.buyer || "")}</span>
      ${statusChip(t)}
      ${t.snippet ? `<span class="as-tsnip">${I("list-checks")}${E(t.snippet)}</span>` : ""}
      <span class="as-tmeta">
        <span><small>Value</small><b>${L(t.value_lakh)}</b></span>
        <span><small>EMD</small><b>${emdTxt(t)}</b></span>
        <span><small>Closes</small><b>${E(D(t.closes))}</b></span>
        <span><small>Pages</small><b>${E(t.pages != null ? t.pages : "—")}</b></span>
      </span>
      ${docs.length ? `<span class="as-tdocs">${docs.map((d) => d.text === "image_only" || d.text === "partial"
        ? `<span class="as-dc warn" title="Pages without extractable text cannot be validated">${I("scan-line")}${E(d.name)} · ${d.text === "partial" ? `p. ${E((d.image_only_pages || []).join(", "))} image-only` : "image-only"}</span>`
        : `<span class="as-dc">${I("file-text")}${E(d.name)}${d.pages ? ` · ${E(d.pages)} pp` : ""}</span>`).join("")}</span>` : ""}
    </button>`;
  }


  const TOP = 20, NEW_SECONDS = 20, WORKERS = 4;
  const batchRunning = () => !!(S && S.batch && S.batch.status === "running");

  function matchCard(m, i) {
    const on = S.tender && S.tender.id === m.tender_id;
    const tf = (m.sources || []).some((x) => x === "Web" || x === "TinyFish");
    return `<button type="button" class="as-tcard${on ? " sel" : ""}" data-id="${E(m.tender_id)}" style="animation-delay:${Math.min(i, 10) * 40}ms" aria-pressed="${!!on}">
      <span class="as-ttop"><span class="as-portal">${I("landmark")}GeM</span>${tf ? `<span class="as-tfb" title="Also found on other sites in our tender index">${I("globe")}Web</span>` : ""}<span class="as-bid">${E(m.bid || m.doc_id)}</span>
        <span class="as-score">${E(m.score)}<small>match</small></span><span class="as-tick">${I("circle-check")}</span></span>
      <span class="as-tt">${E(m.title)}</span>
      <span class="as-buyer">${I("building-2")}${E([m.buyer, m.ministry].filter(Boolean).join(" · ") || "Buyer shown in the bid document")}</span>
      ${statusChip(m)}
      ${(m.reasons || [])[0] ? `<span class="as-tsnip">${I("sparkles")}${E(m.reasons[0])}</span>` : ""}
      <span class="as-tmeta">
        <span><small>Category</small><b>${E(m.category || "—")}</b></span>
        <span><small>Library</small><b>${m.in_library ? "Read" : "New"}</b></span>
        <span><small>Closes</small><b>${E(D(m.closes))}</b></span>
        <span><small>Qty</small><b>${E(m.quantity != null ? m.quantity : "—")}</b></span>
      </span>
    </button>`;
  }

  function loadMatches() {
    if (!S) return;
    const my = S, seq = ++S.mseq;
    const host = S.page.querySelector(".as-mres"), head = S.page.querySelector(".as-mhead");
    S.matches = null; S.confirm = false;
    head.innerHTML = `${I("loader-circle", "as-spin")}<span>Searching GeM and our tender index for this supplier's open bids…</span>`;
    host.innerHTML = `<div class="skeleton as-tsk"></div>`.repeat(4);
    icons(); updateSel();
    BR.api.get("/api/matches?profile_id=" + encodeURIComponent(BR.state.profileId)).then((d) => {
      if (S !== my || seq !== S.mseq) return;
      S.matches = (d.matches || []).slice().sort((a, b) => (b.score || 0) - (a.score || 0)).slice(0, TOP);
      const tf = (d.sources || {}).web || (d.sources || {}).tinyfish || {}, n = tf.bids_found || 0;
      head.innerHTML = `${I("sparkles")}<span><b>Top ${S.matches.length} matching ${E((d.profile || {}).name || "")}</b>${((d.terms || {}).categories || []).map((c) => " · " + E(c)).join("")}
        <span class="as-mtf"> · ${tf.error ? "Tender search unavailable this time" : `Tender search found ${E(n)} open bid${n === 1 ? "" : "s"} on other sites`}</span>${d.snapshot
          ? `<span class="as-msnap"> · Saved snapshot from ${E(fmtDate(d.snapshot.fetched_at))} · GeM isn't reachable from this server</span>` : ""}</span>`;
      const gemDown = ((d.sources || {}).gem || {}).error && !d.snapshot;
      host.innerHTML = S.matches.length ? S.matches.map(matchCard).join("")
        : `<div class="empty as-emp">${I(gemDown ? "cloud-off" : "search-x")}<p>${gemDown
          ? "GeM isn't reachable from this server right now, so matching tenders can't be fetched. The Bid library still works."
          : "No open GeM bids match this supplier right now. Add categories or OEM letters to the profile, or use the Bid library."}</p></div>`;
      icons(); updateSel(); fit();
    }).catch((err) => {
      if (S !== my || seq !== S.mseq) return;
      head.innerHTML = "";
      host.innerHTML = errBox("Could not search for matching tenders. " + (err && err.message || ""), "Try again"); icons();
      host.querySelector('[data-act="retry"]').addEventListener("click", loadMatches);
    });
  }


  function fit() {
    if (!S || !S.page.isConnected) return;
    const find = S.page.querySelector(".as-find"), side = S.page.querySelector(".as-side");
    const pane = find.querySelector("[data-pane]:not([hidden])"), list = pane && pane.querySelector(".as-scroll");
    if (!list) return;
    const stacked = getComputedStyle(S.page.querySelector(".as-top")).gridTemplateColumns.trim().split(/\s+/).length < 2;
    const h = stacked ? 560 : Math.max(320, side.offsetHeight - (find.offsetHeight - list.offsetHeight));
    find.style.setProperty("--as-listh", h + "px");
  }


  function costNote() {
    const fresh = S.matches.filter((m) => !m.in_library).length, free = S.matches.length - fresh;
    if (!fresh) return `All ${S.matches.length} already read: free, a few seconds.`;
    const s = Math.ceil(fresh / WORKERS) * NEW_SECONDS + S.matches.length;
    return `${fresh} new bid${fresh > 1 ? "s" : ""} to read: about ${s < 90 ? Math.max(5, Math.round(s / 5) * 5) + " s" : Math.round(s / 60) + " min"}. Google AI usage depends on the selected model and your account billing; ${free ? `${free} already read ${free > 1 ? "are" : "is"} free` : "already-read bids are free"}.`;
  }

  async function startAll(btn) {
    if (!S || !S.matches || !S.matches.length || S.running || batchRunning()) return;
    const my = S;
    btn.disabled = true; btn.innerHTML = `${I("loader-circle", "as-spin")}Starting…`; icons();
    try {
      const j = await BR.api.post("/api/matches/check", { profile_id: BR.state.profileId, doc_ids: S.matches.map((m) => m.doc_id) });
      if (S !== my) return;
      S.confirm = false; S.last = null;
      S.batch = { job_id: j.job_id, status: "running", done: 0, total: j.total, results: [], groups: {} };
      S.page.querySelector(".as-pipecard").hidden = true; S.page.querySelector(".as-reportwrap").hidden = true;
      updateSel(); setStep(3); paintBatch();
      S.page.querySelector(".as-batch").scrollIntoView({ behavior: "smooth", block: "start" });
      pollAll(j.job_id);
    } catch (err) {
      if (S !== my) return;
      S.confirm = false; updateSel();
      BR.toast && BR.toast("Could not start the check: " + (err && err.message || "error"), "triangle-alert");
    }
  }

  async function pollAll(jobId) {
    const my = S;
    let j;
    try { j = await BR.api.get("/api/matches/check/" + encodeURIComponent(jobId)); }
    catch (err) { if (S === my && S.page.isConnected) S.btimer = setTimeout(() => pollAll(jobId), 4000); return; }
    if (S !== my || !S.page.isConnected || !S.batch) return;
    S.batch = j;
    (j.results || []).forEach((r) => { if (r.status === "ok") { const m = (S.matches || []).find((x) => x.doc_id === r.doc_id); if (m) m.in_library = true; } });
    paintBatch();
    if (j.status === "running") S.btimer = setTimeout(() => pollAll(jobId), 2000);
    else { updateSel(); setStep(4); }
  }

  function paintBatch() {
    const sec = S.page.querySelector(".as-batch"), j = S.batch;
    sec.hidden = false;
    const done = j.done || 0, total = j.total || 0, running = j.status === "running";
    const byId = new Map((j.results || []).map((r) => [r.doc_id, r])), g = j.groups || {};
    const ids = (k) => (g[k] || []).filter((id) => byId.has(id));
    const item = (r) => {
      const body = `<span class="as-bbid">${E(r.bid || r.doc_id)}</span><b>${E(r.title || "")}</b>
        ${r.coverage != null ? `<small>${E(r.coverage)} of 4 criteria evidenced</small>` : ""}${r.status === "error" ? `<small>${E(r.error || "Could not read this bid")}</small>` : ""}`;
      return r.assessment_id ? `<button type="button" class="as-bi" data-report="${E(r.assessment_id)}">${body}<span class="as-bgo">${I("arrow-right")}Open report</span></button>` : `<div class="as-bi">${body}</div>`;
    };
    const col = (k) => { const xs = ids(k);
      return `<div class="as-bcol"><div class="as-bcolh">${BR.pill(k)}<span>${xs.length}</span></div>
        ${xs.length ? xs.map((id) => item(byId.get(id))).join("") : `<div class="as-bempty">${running ? "Waiting for results" : "None"}</div>`}</div>`; };
    const errs = ids("errors");
    sec.innerHTML = `<div class="card-h"><h3>${I(running ? "loader-circle" : "clipboard-check", running ? "as-spin" : "")}${running ? "Checking all matches" : "Results for all matches"}</h3>
        <span class="as-bhr">${!running && hasAI() ? `<button class="btn as-ai btn-sm" data-act="ask-batch">${I("sparkles")}Ask AI about these results</button>` : ""}<span class="as-count">${done} of ${total}</span></span></div>
      <div class="card-b">
        <div class="as-bprog${running ? "" : " done"}" role="progressbar" aria-valuemin="0" aria-valuemax="${total}" aria-valuenow="${done}"><span style="width:${running ? Math.max(4, total ? Math.round(done / total * 100) : 0) : 100}%"></span></div>
        <div class="as-bcols">${["eligible", "eligible_relaxation", "manual_review", "not_eligible"].map(col).join("")}</div>
        ${errs.length ? `<div class="as-bcol as-berr"><div class="as-bcolh"><span class="pill neutral">${I("circle-alert")}Could not check</span><span>${errs.length}</span></div>${errs.map((id) => item(byId.get(id))).join("")}</div>` : ""}
      </div>`;
    icons();
  }

  function renderResults() {
    const host = S.page.querySelector(".as-results");
    if (!S.results.length) {
      host.innerHTML = `<div class="empty as-emp">${I("search-x")}<p>No tenders match <b>${E(S.q)}</b>. Try an item, buyer or bid number, or upload the bid PDF.</p></div>`;
    } else host.innerHTML = S.results.map(tenderCard).join("");
    icons();
  }

  function search(q) {
    S.q = q;
    const host = S.page.querySelector(".as-results");
    host.innerHTML = `<div class="skeleton as-tsk"></div>`.repeat(3);
    const my = S, seq = ++S.seq;
    return BR.api.get("/api/tenders?q=" + encodeURIComponent(q || "")).then((rows) => {
      if (S !== my || seq !== S.seq) return;
      S.results = rows || [];
      if (S.uploaded && !S.results.some((t) => t.id === S.uploaded.id)) S.results.unshift(S.uploaded);
      renderResults();
    }).catch((err) => {
      if (S !== my) return;
      host.innerHTML = errBox("Tender search failed. " + (err && err.message || ""), "Retry"); icons();
      host.querySelector('[data-act="retry"]').addEventListener("click", () => search(q));
    });
  }

  function selectTender(t) {
    S.tender = t;
    S.page.querySelectorAll(".as-tcard").forEach((c) => { const on = c.dataset.id === t.id; c.classList.toggle("sel", on); c.setAttribute("aria-pressed", on); });
    updateSel(); setStep(2);
  }

  function updateSel() {
    if (!S) return;
    const bar = S.page.querySelector(".as-selbar"), btn = S.page.querySelector(".as-run");
    const t = S.tender;
    bar.querySelector(".as-seltxt").innerHTML = t
      ? `${I("crosshair")}<span><small>Selected tender</small><b>${E(t.bid || t.id)}</b> · ${E(t.title)}</span>`
      : `${I("mouse-pointer-click")}<span><small>No tender selected</small>Pick a card above or upload a bid PDF.</span>`;
    btn.disabled = !t || !S.profile || S.running || batchRunning();
    bar.classList.toggle("ready", !!t);
    const all = bar.querySelector(".as-all"), conf = bar.querySelector(".as-confirm");
    const canAll = S.tab === "match" && S.matches && S.matches.length;
    all.hidden = !canAll || S.confirm;
    all.disabled = S.running || batchRunning();
    all.innerHTML = `${I("list-checks")}Check all ${canAll ? S.matches.length : TOP}`;
    conf.hidden = !(canAll && S.confirm);
    if (!conf.hidden) conf.innerHTML = `${I("wallet")}<span><b>Check all ${S.matches.length} for ${E(S.profile ? S.profile.name : "this supplier")}?</b> ${E(costNote())}</span>
      <span class="as-cacts"><button class="btn btn-ghost btn-sm" data-act="all-cancel">Cancel</button><button class="btn btn-primary btn-sm" data-act="all-start">${I("play")}Start check</button></span>`;
    bar.querySelector(".as-pnote").hidden = !(S.last && S.lastProfile && S.profile && S.profile.id !== S.lastProfile && !S.running);
    icons();
  }

  function stageTile(s, i) {
    return `<div class="as-pst${/Web API|TinyFish/.test(s.owner) ? " is-tf" : ""}" data-i="${i}">
      <span class="as-pn">0${i + 1}<span class="as-pstat">${I("circle-dashed")}</span></span>
      <span class="as-pic">${I(SICON[s.key] || "circle")}</span>
      <b>${E(s.name)}</b>
      <span class="as-who ${OWNER[s.owner] || "oc"}">${E(s.owner)}</span>
      <span class="as-ms">${s.ms != null ? E(s.ms) + " ms" : ""}</span>
    </div>`;
  }


  function colorize(line) {
    let h = E(line);
    h = h.replace(/^(\s*)(GET|POST|PUT)\b/, '$1<span class="b">$2</span>')
      .replace(/\b(200|ok|OK|passed)\b/g, '<span class="g">$1</span>')
      .replace(/(✓[^·]*)/g, '<span class="g">$1</span>')
      .replace(/(✗[^·]*)/g, '<span class="r">$1</span>')
      .replace(/\b(warn|WARN|image-only|image_only|unresolved|UNRESOLVED)\b/g, '<span class="y">$1</span>')
      .replace(/\b(MET|ELIGIBLE)\b/g, '<span class="g">$1</span>')
      .replace(/\b(NOT[ _]MET|NOT[ _]ELIGIBLE|FAIL)\b/g, '<span class="r">$1</span>')
      .replace(/\b(RELAXED)\b/g, '<span class="b">$1</span>');
    return h;
  }

  async function typeLine(con, line, budget, ctl) {
    const row = document.createElement("div");
    const ts = new Date().toTimeString().slice(0, 8);
    row.innerHTML = `<span class="t">${ts}</span> <span class="x"></span>`;
    con.appendChild(row);
    const x = row.querySelector(".x");
    const text = String(line);
    if (!ctl.skip && !reduced()) {
      const typeMs = budget * 0.65, frames = Math.max(1, Math.floor(typeMs / 16));
      const step = Math.max(1, Math.ceil(text.length / frames));
      for (let n = 0; n < text.length && !ctl.skip; n += step) {
        x.textContent = text.slice(0, n + step); con.scrollTop = con.scrollHeight;
        await wait(16);
      }
    }
    x.innerHTML = colorize(text); con.scrollTop = con.scrollHeight;
    if (!ctl.skip && !reduced()) await wait(budget * 0.35);
  }

  async function animatePipeline(a, ctl) {
    const card = S.page.querySelector(".as-pipecard");
    const pipe = card.querySelector(".as-pipe"), con = card.querySelector(".as-console"), stat = card.querySelector(".as-pipestat");
    const stages = a.stages || [];
    pipe.innerHTML = stages.map(stageTile).join(""); icons();
    const tiles = [...pipe.children];
    const per = 4600 / Math.max(1, stages.length);
    for (let i = 0; i < stages.length; i++) {
      if (!card.isConnected) return false;
      const s = stages[i], tile = tiles[i];
      tile.classList.add("run");
      stat.innerHTML = `${I("loader-circle", "as-spin")}${E(s.name)}…`; icons();
      const logs = s.logs && s.logs.length ? s.logs : [s.name + " · " + s.status];
      for (const ln of logs) { if (!card.isConnected) return false; await typeLine(con, ln, per / logs.length, ctl); }
      const st = s.status === "ok" ? "ok" : s.status === "fail" ? "fail" : "warn";
      tile.classList.remove("run"); tile.classList.add(st);
      tile.querySelector(".as-pstat").innerHTML = I(st === "ok" ? "circle-check" : st === "fail" ? "circle-x" : "triangle-alert");
      icons();
    }
    const warns = stages.filter((s) => s.status !== "ok").length;
    stat.innerHTML = `${I(warns ? "triangle-alert" : "circle-check")}Complete${warns ? ` · ${warns} warning${warns > 1 ? "s" : ""}` : ""} · ${E(a.seconds != null ? a.seconds + " s" : "")}`;
    stat.classList.toggle("warn", !!warns); stat.classList.add("done");
    card.querySelector(".as-skip").hidden = true;
    icons();
    return true;
  }

  async function run() {
    if (!S || !S.tender || !S.profile || S.running) return;
    const my = S;
    S.running = true; S.confirm = false; updateSel(); setStep(3);
    const card = S.page.querySelector(".as-pipecard"), rep = S.page.querySelector(".as-reportwrap");
    card.hidden = false; rep.hidden = true; rep.innerHTML = "";
    S.page.querySelector(".as-batch").hidden = true;
    const con = card.querySelector(".as-console"), stat = card.querySelector(".as-pipestat");
    con.innerHTML = ""; stat.className = "as-pipestat"; card.querySelector(".as-skip").hidden = false;
    const PLAN = [["search", "Search", "GeM + Web API"], ["watch", "Update check", "Web API"], ["fetch", "Fetch", "Our code"],
      ["extract", "Extract", "Parser + AI"], ["validate", "Validate", "Our code"], ["evaluate", "Evaluate", "Our code"], ["report", "Report", "UI"]];
    card.querySelector(".as-pipe").innerHTML = PLAN.map(([k, n, o], i) => stageTile({ key: k, name: n, owner: o }, i)).join("");
    card.querySelector(".as-pst").classList.add("run");
    stat.innerHTML = `${I("loader-circle", "as-spin")}Starting…`; icons();
    card.scrollIntoView({ behavior: "smooth", block: "start" });
    const ctl = { skip: false }; S.ctl = ctl;
    let a;
    try {
      const m = S.tender._match;
      if (m && !m.in_library) {
        stat.innerHTML = `${I("loader-circle", "as-spin")}Downloading and reading the bid (about 20 s)`; icons();
        await typeLine(con, `POST /api/tenders/ingest  doc_id=${m.doc_id}  · downloading and reading the bid (about 20 s)`, 300, ctl);
        const t = await BR.api.post("/api/tenders/ingest", { doc_id: m.doc_id, bid: m.bid, items: m.title, end: m.closes });
        if (S !== my) return;
        m.in_library = true; S.tender = Object.assign(t, { _match: m });
      }
      await typeLine(con, `POST /api/assess  tender=${S.tender.id}  profile=${S.profile.id}`, 300, ctl);
      a = await BR.api.post("/api/assess", { tender_id: S.tender.id, profile_id: S.profile.id });
    } catch (err) {
      if (S !== my) return;
      S.running = false; updateSel(); setStep(2);
      stat.innerHTML = `${I("circle-x")}Failed`; stat.classList.add("fail");
      con.insertAdjacentHTML("beforeend", `<div><span class="t">${new Date().toTimeString().slice(0, 8)}</span> <span class="r">✗ ${E(err && err.message || "request failed")}</span></div>`);
      card.querySelector(".as-skip").hidden = true; icons();
      return;
    }
    if (S !== my) return;
    const done = await animatePipeline(a, ctl);
    if (!done || S !== my) return;
    S.running = false; S.last = a; S.lastProfile = S.profile.id; updateSel(); setStep(4);
    rep.hidden = false;
    mountReport(rep, a, { inline: true, animate: true });
    setTimeout(() => { if (rep.isConnected) rep.scrollIntoView({ behavior: "smooth", block: "start" }); }, 180);
  }


  function gemSearch(q) {
    q = q || "laptop";
    S.gemDone = true;
    const host = S.page.querySelector(".as-gres"), my = S, seq = ++S.gseq;
    host.innerHTML = `<div class="as-lstat">${I("loader-circle", "as-spin")}Searching open bids on GeM for <b>${E(q)}</b>…</div>` + `<div class="skeleton as-lsk"></div>`.repeat(3);
    icons();
    BR.api.get("/api/gem-search?q=" + encodeURIComponent(q)).then((r) => {
      if (S !== my || seq !== S.gseq) return;
      if (!r || r.ok === false) {
        host.innerHTML = `<div class="empty as-emp">${I("cloud-off")}<p><b>GeM search is not responding right now.</b><br>The library of stored GeM bids and PDF upload still work.</p><small class="as-why">${E((r && r.error) || "")}</small></div>`;
        icons(); return;
      }
      const bids = r.bids || [];
      if (!bids.length) { host.innerHTML = `<div class="empty as-emp">${I("search-x")}<p>No open bids for <b>${E(q)}</b>.</p></div>`; icons(); return; }
      S.gem = { q, total: r.total, ms: r.ms, bids };
      host.innerHTML = `<div class="as-lstat">${I("radio")}<b>${Number(r.total).toLocaleString("en-IN")} open bids on GeM</b><span>· showing ${bids.length} · ${(r.ms / 1000).toFixed(1)} s</span></div>
        <div class="as-lgrid">${bids.map((b, i) => `<article class="as-lcard as-gcard" style="animation-delay:${i * 40}ms">
          <div class="as-ltop"><span class="as-lsite">${I("landmark")}${E(b.bid || "")}</span>${statusChip({ closes: (b.end || "").slice(0, 10) })}</div>
          <h4>${E(b.items || "Bid")}</h4>
          <p>${E([b.ministry, b.department].filter(Boolean).join(" · ") || "Buyer shown in the bid document")}${b.quantity ? ` · qty ${E(b.quantity)}` : ""}</p>
          <div class="as-lact"><a href="${E(b.url)}" target="_blank" rel="noopener">${I("external-link")}Bid document</a>
            <button class="btn ${b.in_library ? "btn-ghost" : "btn-primary"}" data-act="ingest" data-i="${i}">${I(b.in_library ? "check" : "scan-text")}${b.in_library ? "In library · select" : "Read & assess"}</button></div>
        </article>`).join("")}</div>`;
      icons();
    }).catch((err) => {
      if (S !== my || seq !== S.gseq) return;
      host.innerHTML = `<div class="empty as-emp">${I("cloud-off")}<p><b>GeM search failed.</b></p><small class="as-why">${E(err && err.message || "")}</small></div>`; icons();
    });
  }

  async function ingest(body, btn) {
    const my = S;
    const label = btn ? btn.innerHTML : "";
    if (btn) { btn.disabled = true; btn.innerHTML = `${I("loader-circle", "as-spin")}Downloading and reading…`; icons(); }
    BR.toast && BR.toast("Fetching the bid from GeM and reading it with Google AI (about 20 s)", "scan-text");
    try {
      const t = await BR.api.post("/api/tenders/ingest", body);
      if (S !== my) return;
      S.results = [t].concat(S.results.filter((x) => x.id !== t.id));
      renderResults(); selectTender(t);
      if (btn) { btn.innerHTML = `${I("check")}Read · selected`; icons(); }
      run();
    } catch (err) {
      if (S !== my) return;
      if (btn) { btn.disabled = false; btn.innerHTML = label; icons(); }
      BR.toast && BR.toast("Could not read this bid: " + (err && err.message || "error"), "triangle-alert");
    }
  }


  function liveSearch(q) {
    q = q || "GeM laptop tender 2026";
    S.liveDone = true;
    const host = S.page.querySelector(".as-lres"), my = S, seq = ++S.lseq;
    host.innerHTML = `<div class="as-lstat">${I("loader-circle", "as-spin")}Searching the live web for <b>${E(q)}</b>…</div>` + `<div class="skeleton as-lsk"></div>`.repeat(3);
    icons();
    const t0 = performance.now();
    const calm = (msg) => `<div class="empty as-emp">${I("cloud-off")}<p><b>Tender search is unavailable right now.</b><br>Live GeM search, the bid library and PDF upload still work.</p>${msg ? `<small class="as-why" title="${E(msg)}">${E(String(msg).slice(0, 140))}</small>` : ""}</div>`;
    BR.api.get("/api/live-search?q=" + encodeURIComponent(q)).then((r) => {
      if (S !== my || seq !== S.lseq) return;
      if (!r || r.ok === false) { host.innerHTML = calm(r && r.error); icons(); return; }
      const res = r.results || [];
      const secs = ((r.ms != null ? r.ms : performance.now() - t0) / 1000).toFixed(1);
      if (!res.length) { host.innerHTML = `<div class="empty as-emp">${I("search-x")}<p>No live results for <b>${E(q)}</b>.</p></div>`; icons(); return; }
      host.innerHTML = `<div class="as-lstat">${I("zap")}<b>${res.length} result${res.length > 1 ? "s" : ""} in ${secs} s</b><span>· ${E(r.cached ? "tender search · cached" : "tender search")}</span></div>
        <div class="as-lgrid">${res.map((x, i) => `<article class="as-lcard" style="animation-delay:${i * 50}ms">
          <div class="as-ltop"><span class="as-lsite">${I("globe")}${E(x.site_name || (x.url || "").replace(/^https?:\/\/([^/]+).*/, "$1"))}</span>${x.date ? `<span class="as-ldate">${I("calendar")}${E(x.date)}</span>` : ""}</div>
          <h4>${E(x.title || "Untitled result")}</h4>
          <p>${E(x.snippet || "")}</p>
          <div class="as-lact">${x.url ? `<a href="${E(x.url)}" target="_blank" rel="noopener">${I("external-link")}Open source</a>` : "<span></span>"}
            ${x.gem_doc_id ? `<button class="btn btn-primary" data-act="ingest-web" data-doc="${E(x.gem_doc_id)}">${I("scan-text")}Read & assess</button>`
              : `<button class="btn btn-ghost" data-act="assess-live">${I("file-up")}Upload its PDF</button>`}</div>
        </article>`).join("")}</div>`;
      icons();
    }).catch((err) => {
      if (S !== my || seq !== S.lseq) return;
      host.innerHTML = calm(err && err.message); icons();
    });
  }

  async function upload(file) {
    const box = S.page.querySelector(".as-upres");
    if (!file) return;
    if (!/\.pdf$/i.test(file.name) && file.type !== "application/pdf") {
      box.innerHTML = errBox("That file is not a PDF. Choose the bid document in PDF format."); icons(); return;
    }
    const my = S;
    box.innerHTML = `<div class="as-uping">${I("loader-circle", "as-spin")}<span>Reading <b>${E(file.name)}</b> and extracting clauses…</span></div>`; icons();
    try {
      const t = await BR.api.upload("/api/upload", file);
      if (S !== my) return;
      S.uploaded = t;
      S.results = [t].concat(S.results.filter((x) => x.id !== t.id));
      box.innerHTML = `<div class="as-upok">${I("circle-check")}<span>Extracted <b>${E(t.title || file.name)}</b>. Selected below; clauses not found will show as unresolved.</span></div>`;
      S.tender = t;
      box.insertAdjacentHTML("beforeend", `<div class="as-results as-upcard">${tenderCard(t, 0)}</div>`);
      renderResults(); selectTender(t); icons();
    } catch (err) {
      if (S !== my) return;
      box.innerHTML = errBox("Upload failed. " + (err && err.message || "")); icons();
    }
  }

  BR.register("assess", {
    title: "New assessment",
    icon: "scan-search",
    render(el, params) {
      if (S && S.ctl) S.ctl.skip = true;
      if (S) { clearTimeout(S.btimer); if (S.ro) S.ro.disconnect(); }
      el.innerHTML = `<div class="pg-assess">
        <ol class="as-steps">${STEPS.map(([n, ic], i) => `<li class="as-step${i === 0 ? " on" : ""}"><span class="as-sdot">${I(ic)}<span class="as-snum">${i + 1}</span></span><span>${n}</span></li>`).join("")}</ol>

        <div class="as-top">
          <div class="as-side">
            <section class="card as-prof"><div class="card-h"><h3>${I("user-round")}Supplier profile</h3><a class="as-link" href="#/profile">Edit ${I("arrow-up-right")}</a></div><div class="card-b"></div></section>
            <section class="card as-others"><div class="card-h"><h3>${I("users")}Other suppliers</h3><span class="as-count">…</span></div>
              <ul class="as-olist">${`<li class="skeleton as-osk"></li>`.repeat(3)}</ul></section>
          </div>

          <section class="card as-find">
            <div class="card-h"><h3>${I("search")}Find a tender</h3>
              <div class="as-tabs" role="tablist">
                <button role="tab" class="on" data-tab="match" aria-selected="true">${I("sparkles")}<span>Matching tenders</span></button>
                <button role="tab" data-tab="search" aria-selected="false">${I("library")}<span>Bid library</span></button>
                <button role="tab" data-tab="gem" aria-selected="false">${I("radio")}<span>Live GeM</span></button>
                <button role="tab" data-tab="live" aria-selected="false">${I("globe")}<span>Tender search</span></button>
                <button role="tab" data-tab="upload" aria-selected="false">${I("file-up")}<span>Upload bid PDF</span></button>
              </div></div>
            <div class="card-b">
              <div data-pane="match">
                <div class="as-mhead"></div>
                <div class="as-mres as-scroll"></div>
              </div>
              <div data-pane="search" hidden>
                <form class="as-search" autocomplete="off">
                  <label class="as-sinp">${I("search")}<input class="inp" name="q" placeholder="Search by item, buyer or bid number" aria-label="Search tenders"></label>
                  <button class="btn btn-primary" type="submit">${I("search")}<span>Search</span></button>
                </form>
                <div class="as-lbanner as-libnote">${I("library")}<p><b>Real GeM bids, open now.</b> Each was downloaded from bidplus.gem.gov.in and read once; the verdict is pinned to that stored text.</p></div>
                <div class="as-results as-scroll"></div>
              </div>
              <div data-pane="gem" hidden>
                <form class="as-search as-gform" autocomplete="off">
                  <label class="as-sinp">${I("radio")}<input class="inp" name="q" value="laptop" aria-label="Search open GeM bids"></label>
                  <button class="btn btn-primary" type="submit">${I("search")}<span>Search GeM</span></button>
                </form>
                <div class="as-lbanner">${I("info")}<p><b>Open bids on GeM right now.</b> "Read & assess" downloads the bid document, reads it with the GeM parser and Google AI, validates every quote, then runs the rules.</p></div>
                <div class="as-gres as-scroll"><div class="empty as-emp">${I("radio")}<p>Search open GeM bids.</p></div></div>
              </div>
              <div data-pane="live" hidden>
                <form class="as-search as-lform" autocomplete="off">
                  <label class="as-sinp">${I("globe")}<input class="inp" name="q" value="GeM laptop tender 2026" aria-label="Search the live web"></label>
                  <button class="btn btn-primary" type="submit">${I("search")}<span>Search web</span></button>
                </form>
                <div class="as-lbanner">${I("info")}<p><b>Tender search results:</b> discovery metadata only, never eligibility evidence. Results that link to a GeM bid can be read and assessed directly.</p></div>
                <div class="as-lres as-scroll"><div class="empty as-emp">${I("globe")}<p>Search the live web for tender listings.</p></div></div>
              </div>
              <div data-pane="upload" hidden>
                <div class="as-uphint" hidden>${I("download")}<p>Download the bid PDF from the source link, then drop it here.</p></div>
                <label class="as-drop"><input type="file" accept="application/pdf,.pdf" hidden>
                  <span class="as-dropic">${I("file-up")}</span><b>Drop a bid PDF here, or click to choose</b>
                  <small>GeM bid documents are read by the GeM parser and Google AI; other tender PDFs use Google AI. Every quote is checked against the PDF text. Anything not found stays unresolved, never guessed.</small></label>
                <div class="as-upres"></div>
              </div>
              <div class="as-selbar"><div class="as-seltxt"></div>
                <span class="as-pnote" hidden>${I("refresh-cw")}Profile changed: run the check again</span>
                <button class="btn btn-ghost as-all" data-act="all-ask" hidden></button>
                <button class="btn btn-primary as-run" disabled>${I("play")}Run eligibility check</button>
                <div class="as-confirm" hidden></div></div>
            </div>
          </section>
        </div>

        <section class="card as-pipecard" hidden>
          <div class="card-h"><h3>${I("workflow")}Pipeline</h3><div class="as-pipehead"><span class="as-pipestat"></span><button class="btn btn-ghost as-skip">${I("fast-forward")}Skip</button></div></div>
          <div class="card-b"><div class="as-pipe"></div><div class="as-console" aria-live="polite"></div></div>
        </section>

        <section class="card as-batch" hidden></section>
        <div class="as-reportwrap" hidden></div>
      </div>`;

      const page = el.firstElementChild;
      S = { page, tender: null, profile: null, results: [], q: "", seq: 0, lseq: 0, gseq: 0, liveDone: false, gemDone: false, gem: null, running: false, uploaded: null, ctl: null, profiles: null, last: null, lastProfile: null,
        tab: "match", matches: null, mseq: 0, confirm: false, batch: null, btimer: null, ro: null };
      icons(); updateSel(); loadProfile(); loadOthers(); loadMatches();
      if (window.ResizeObserver) {
        S.ro = new ResizeObserver(() => fit());
        [".as-side", ".as-find > .card-h", ".as-mhead", ".as-top"].forEach((q) => S.ro.observe(page.querySelector(q)));
      }

      page.querySelector(".as-mres").addEventListener("click", (e) => {
        const c = e.target.closest(".as-tcard"); if (!c || S.running || batchRunning()) return;
        const m = (S.matches || []).find((x) => x.tender_id === c.dataset.id);
        if (m) selectTender({ id: m.tender_id, bid: m.bid, title: m.title, _match: m });
      });
      page.querySelector(".as-selbar").addEventListener("click", (e) => {
        const b = e.target.closest("[data-act]"); if (!b) return;
        if (b.dataset.act === "all-ask") { S.confirm = true; updateSel(); }
        else if (b.dataset.act === "all-cancel") { S.confirm = false; updateSel(); }
        else if (b.dataset.act === "all-start") startAll(b);
      });
      page.querySelector(".as-batch").addEventListener("click", (e) => {
        const r = e.target.closest("[data-report]"); if (r) { BR.go("report", { id: r.dataset.report }); return; }
        if (e.target.closest("[data-act='ask-batch']") && S.batch)
          askAssistant("Summarise these results: which bids can this supplier win, and what is the most common reason for the others failing?",
            { page: "assess", profile_id: BR.state.profileId, job_id: S.batch.job_id });
      });

      page.querySelector(".as-olist").addEventListener("click", (e) => {
        const m = e.target.closest("[data-match]");
        const b = e.target.closest(".as-opick");
        if (b) switchTo(b.dataset.id);
      });

      const form = page.querySelector(".as-search"), inp = form.querySelector("input");
      let deb;
      form.addEventListener("submit", (e) => { e.preventDefault(); clearTimeout(deb); search(inp.value.trim()); });
      inp.addEventListener("input", () => { clearTimeout(deb); deb = setTimeout(() => search(inp.value.trim()), 280); });

      page.querySelector(".as-results").addEventListener("click", (e) => {
        const c = e.target.closest(".as-tcard"); if (!c || S.running) return;
        const t = S.results.find((x) => x.id === c.dataset.id); if (t) selectTender(t);
      });
      page.querySelector(".as-upres").addEventListener("click", (e) => {
        if (e.target.closest(".as-tcard") && S.uploaded) selectTender(S.uploaded);
      });

      const showTab = (tab) => {
        page.querySelectorAll(".as-tabs button").forEach((x) => { const on = x.dataset.tab === tab; x.classList.toggle("on", on); x.setAttribute("aria-selected", on); });
        page.querySelectorAll("[data-pane]").forEach((p) => { p.hidden = p.dataset.pane !== tab; });
        S.tab = tab; S.confirm = false; updateSel(); fit();
        if (tab === "live" && !S.liveDone) liveSearch(page.querySelector(".as-lform input").value.trim());
        if (tab === "gem" && !S.gemDone) gemSearch(page.querySelector(".as-gform input").value.trim());
      };
      const gform = page.querySelector(".as-gform");
      gform.addEventListener("submit", (e) => { e.preventDefault(); gemSearch(gform.querySelector("input").value.trim()); });
      page.querySelector(".as-gres").addEventListener("click", (e) => {
        const b = e.target.closest("[data-act='ingest']"); if (!b || !S.gem || S.running) return;
        const bid = S.gem.bids[+b.dataset.i];
        if (bid.in_library) {
          const t = S.results.find((x) => x.id === "g-" + bid.doc_id);
          if (t) { showTab("search"); selectTender(t); const c = page.querySelector(`.as-tcard[data-id="g-${CSS.escape(bid.doc_id)}"]`); if (c) c.scrollIntoView({ block: "nearest" }); return; }
        }
        ingest({ doc_id: bid.doc_id, bid: bid.bid, items: bid.items, ministry: bid.ministry, end: bid.end,
                 keyword: S.gem.q, total: S.gem.total, search_ms: S.gem.ms }, b);
      });
      page.querySelectorAll(".as-tabs button").forEach((b) => b.addEventListener("click", () => {
        page.querySelector(".as-uphint").hidden = true; showTab(b.dataset.tab);
      }));
      const lform = page.querySelector(".as-lform");
      lform.addEventListener("submit", (e) => { e.preventDefault(); liveSearch(lform.querySelector("input").value.trim()); });
      page.querySelector(".as-lres").addEventListener("click", (e) => {
        const w = e.target.closest("[data-act='ingest-web']");
        if (w && !S.running) { ingest({ doc_id: w.dataset.doc }, w); return; }
        if (!e.target.closest("[data-act='assess-live']")) return;
        showTab("upload");
        const h = page.querySelector(".as-uphint"); h.hidden = false;
        h.classList.remove("as-flash"); void h.offsetWidth; h.classList.add("as-flash");
      });

      const drop = page.querySelector(".as-drop"), file = drop.querySelector("input");
      file.addEventListener("change", () => { upload(file.files[0]); file.value = ""; });
      ["dragenter", "dragover"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add("over"); }));
      ["dragleave", "drop"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
      drop.addEventListener("drop", (e) => upload(e.dataTransfer.files[0]));

      page.querySelector(".as-run").addEventListener("click", run);
      page.querySelector(".as-skip").addEventListener("click", () => { if (S.ctl) S.ctl.skip = true; });

      if (params && ["gem", "live", "upload"].includes(params.tab)) showTab(params.tab);
      const want = params && params.tender;
      if (want) showTab("search");
      search("").then(() => {
        fit();
        if (!want || !S || S.page !== page) return;
        const hit = S.results.find((t) => t.id === want);
        if (hit) { selectTender(hit); const c = page.querySelector(`.as-tcard[data-id="${CSS.escape(want)}"]`); if (c) c.scrollIntoView({ block: "nearest" }); }
        else BR.api.get("/api/tenders/" + encodeURIComponent(want)).then((t) => {
          if (S && S.page === page) { S.results.unshift(t); renderResults(); selectTender(t); }
        }).catch(() => BR.toast && BR.toast("Tender " + want + " not found"));
      });
    },
  });


  if (BR.on) BR.on("profile", () => {
    if (!S || !S.page.isConnected || S.running) return;
    clearTimeout(S.btimer);
    if (S.batch) { S.batch = null; S.page.querySelector(".as-batch").hidden = true; }
    S.tender = null;
    S.page.querySelectorAll(".as-tcard.sel").forEach((c) => { c.classList.remove("sel"); c.setAttribute("aria-pressed", "false"); });
    loadProfile(); renderOthers(); loadMatches();
  });
})();
