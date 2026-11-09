



(function () {
  "use strict";
  const GUEST = !!(document.currentScript && document.currentScript.dataset.mode === "guest");
  const BR = window.BR = window.BR || {};
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const E = (s) => (BR.esc || esc)(s);
  const I = (n, c) => `<i data-lucide="${n}"${c ? ` class="${c}"` : ""}></i>`;
  const icons = () => BR.icons ? BR.icons() : window.lucide && lucide.createIcons({ attrs: { "stroke-width": 2 } });

  async function req(method, path, body) {
    const opt = { method, headers: {} };
    if (body !== undefined) { opt.headers["Content-Type"] = "application/json"; opt.body = JSON.stringify(body); }
    const res = await fetch((location.protocol === "file:" ? "http://localhost:8000" : "") + path, opt);
    const text = await res.text(); let data = null;
    try { data = text ? JSON.parse(text) : null; } catch (e) { data = text; }
    if (!res.ok) { const err = new Error((data && data.detail) || "HTTP " + res.status); err.status = res.status; err.detail = data && data.detail; throw err; }
    return data;
  }
  const api = GUEST || !BR.api ? { get: (p) => req("GET", p), post: (p, b) => req("POST", p, b || {}) } : BR.api;
  const KEEP = 20, MAX_LEN = 500;
  const KEY = GUEST
    ? { log: "br.ai.guest.log", open: "br.ai.guest.open", conv: "br.ai.guest.conv" }
    : { log: "br.ai.log", open: "br.ai.open", conv: "br.ai.conv" };
  const SUGGEST = GUEST ? [
    { icon: "sparkles", text: "What does BidReady do?" },
    { icon: "wallet", text: "What is an EMD?" },
    { icon: "bell-ring", text: "How does Bid watch work?" },
    { icon: "search", text: "Find laptop tenders on GeM" },
    { icon: "languages", text: "टेंडर क्या होता है?" },
  ] : [
    { icon: "search", text: "Find laptop tenders for this supplier" },
    { icon: "circle-help", text: "Why is this bid not eligible?" },
    { icon: "list-checks", text: "Check all matches" },
  ];
  const EXPLAIN = "Explain clearly in simple words what did not meet the requirements in this check, and how we can meet them.";
  const limited = (err) => !!err && (err.status === 429 || err.status === 422);
  const ss = {
    get(k, d) { try { const v = sessionStorage.getItem(k); return v == null ? d : JSON.parse(v); } catch (e) { return d; } },
    set(k, v) { try { sessionStorage.setItem(k, JSON.stringify(v)); } catch (e) {} },
  };


  const S = {
    log: ss.get(KEY.log, []), open: false, busy: false, lastReq: null, profileName: "", conv: ss.get(KEY.conv, null),
  };

  function route() {
    const h = location.hash.replace(/^#\/?/, ""), [name, qs] = h.split("?");
    return { page: name || "dashboard", params: Object.fromEntries(new URLSearchParams(qs || "")) };
  }
  function context(extra) {
    const r = route(), c = { page: r.page, params: r.params, profile_id: BR.state && BR.state.profileId };
    if (r.page === "report" && r.params.id) c.assessment_id = r.params.id;
    if (r.params.tender) c.tender_id = r.params.tender;
    return Object.assign(c, extra || {});
  }
  const apiMessages = () => S.log.filter((m) => !m.error && m.content).map((m) => ({ role: m.role, content: m.content }));
  const setConv = (id) => { S.conv = id || null; ss.set(KEY.conv, S.conv); };
  const save = () => ss.set(KEY.log, S.log.slice(-KEEP));


  function inline(t) {
    return E(t)
      .replace(/\*\*(.+?)\*\*/g, "<b>$1</b>")
      .replace(/`([^`]+)`/g, "<code>$1</code>")
      .replace(/\[([^\]]+)\]\(((?:https?:\/\/|#\/)[^)\s]+)\)/g, (m, txt, url) =>
        `<a href="${GUEST && url[0] === "#" ? "app.html" + url : url}"${url[0] === "#" ? "" : ' target="_blank" rel="noopener"'}>${txt}</a>`);
  }
  function md(src) {
    const out = []; let list = null;
    const close = () => { if (list) { out.push(`</${list}>`); list = null; } };
    String(src || "").split(/\r?\n/).forEach((line) => {
      const ul = /^\s*[-*•]\s+(.*)/.exec(line), ol = /^\s*\d+[.)]\s+(.*)/.exec(line);
      if (ul || ol) {
        const want = ul ? "ul" : "ol";
        if (list !== want) { close(); out.push(`<${want}>`); list = want; }
        out.push(`<li>${inline((ul || ol)[1])}</li>`);
      } else if (!line.trim()) close();
      else { close(); out.push(`<p>${inline(line.replace(/^#+\s*/, ""))}</p>`); }
    });
    close();
    return out.join("");
  }


  let el = {};
  function mount() {
    if (document.getElementById("aiPanel")) return;
    document.body.insertAdjacentHTML("beforeend", `
      <button class="ai-fab${GUEST ? " ai-guest" : ""}" id="aiFab" type="button" aria-label="Open BidReady AI" title="Ask BidReady AI">${I("sparkles")}</button>
      <section class="ai-panel${GUEST ? " ai-guest" : ""}" id="aiPanel" role="dialog" aria-label="BidReady AI" aria-hidden="true">
        <header class="ai-head">
          <span class="ai-logo">${I("sparkles")}</span>
          <div class="ai-ht"><b>BidReady AI</b><small class="ai-sup">${GUEST ? I("landmark") + "<span>Ask about BidReady or tenders</span>" : I("store") + "<span>Loading supplier…</span>"}</small></div>
          <button class="ai-ib" type="button" data-ai="new" title="New conversation">${I("message-square-plus")}</button>
          <button class="ai-ib" type="button" data-ai="close" title="Close" aria-label="Close">${I("x")}</button>
        </header>
        <div class="ai-log" aria-live="polite"></div>
        <form class="ai-input">
          <div class="ai-row">
            <textarea rows="1" placeholder="Ask anything" aria-label="Message"${GUEST ? ` maxlength="${MAX_LEN}"` : ""}></textarea>
            <button class="ai-send" type="submit" aria-label="Send">${I("arrow-up")}</button>
          </div>
          ${GUEST ? `<div class="ai-foot ai-gfoot"><span>Free answers. Real checks run in the app.</span>
            <a class="ai-applink" href="app.html#/assess">${I("scan-search")}Open the app</a></div>`
            : `<small class="ai-foot">Paid or data-changing steps always ask you first.</small>`}
        </form>
      </section>`);
    const p = document.getElementById("aiPanel");
    el = { fab: document.getElementById("aiFab"), panel: p, log: p.querySelector(".ai-log"), form: p.querySelector(".ai-input"),
      ta: p.querySelector("textarea"), send: p.querySelector(".ai-send"), sup: p.querySelector(".ai-sup span") };

    el.fab.addEventListener("click", open);
    el.form.addEventListener("submit", (e) => { e.preventDefault(); const t = el.ta.value.trim(); if (t) { el.ta.value = ""; grow(); ask(t); } });
    el.ta.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); el.form.requestSubmit(); } });
    el.ta.addEventListener("input", grow);
    p.addEventListener("click", onClick);
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && S.open) close(); });
    if (!GUEST && BR.on) BR.on("profile", supplier);

    paint(); if (!GUEST) supplier(); grow();
    if (ss.get(KEY.open, false)) open(true);
  }
  function grow() { el.ta.style.height = "auto"; el.ta.style.height = Math.min(el.ta.scrollHeight, 140) + "px"; }

  async function supplier() {
    try {
      const p = await BR.api.get("/api/profiles/" + encodeURIComponent(BR.state.profileId));
      S.profileName = p.name || BR.state.profileId;
    } catch (e) { S.profileName = BR.state.profileId || "No supplier"; }
    if (el.sup) el.sup.textContent = S.profileName;
  }
  function open(silent) {
    S.open = true; ss.set(KEY.open, true);
    el.panel.classList.add("open"); el.panel.setAttribute("aria-hidden", "false");
    document.body.classList.add("ai-open");
    el.fab.hidden = true;
    scroll();
    if (silent !== true && !matchMedia("(pointer:coarse)").matches) setTimeout(() => el.ta.focus(), 120);
  }
  function close() {
    S.open = false; ss.set(KEY.open, false);
    el.panel.classList.remove("open"); el.panel.setAttribute("aria-hidden", "true");
    document.body.classList.remove("ai-open");
    el.fab.hidden = false;
  }


  function bubble(m, i) {
    if (m.role === "user") return `<div class="ai-msg me"><div class="ai-b">${E(m.content).replace(/\n/g, "<br>")}</div></div>`;
    if (m.notice) return `<div class="ai-msg bot"><div class="ai-b ai-note">${I(m.icon || "info")}<span>${E(m.content)}</span></div></div>`;
    if (m.error) return `<div class="ai-msg bot"><div class="ai-b ai-err">${I("cloud-off")}<span>${E(m.content)}</span>
      ${i === S.log.length - 1 && S.lastReq ? `<button type="button" class="ai-chipbtn" data-ai="retry">${I("rotate-cw")}Try again</button>` : ""}</div></div>`;
    const tools = (m.tools || []).map((t) => `<li>${I("circle-check")}<span>Done: ${E(t.summary || t.name)}</span></li>`).join("");
    const pend = GUEST ? "" : (m.pending || []).map((p) => pendingCard(p, i)).join("");
    return `<div class="ai-msg bot">
      ${m.content ? `<div class="ai-b ai-md">${md(m.content)}</div>` : ""}
      ${tools ? `<ul class="ai-tools">${tools}</ul>` : ""}${pend}</div>`;
  }
  function pendingCard(p, i) {
    const st = p.state;
    return `<div class="ai-pend${st ? " " + st : ""}" data-pid="${E(p.id)}" data-i="${i}">
      <div class="ai-pt">${I(st === "approved" ? "circle-check" : st === "cancelled" ? "circle-slash" : "shield-alert")}<b>${E(p.label)}</b></div>
      ${p.detail ? `<p>${E(p.detail)}</p>` : ""}
      ${p.cost_note ? `<p class="ai-cost">${I("wallet")}${E(p.cost_note)}</p>` : ""}
      ${st ? `<small class="ai-pst">${st === "approved" ? "Confirmed" : "Cancelled"}</small>`
        : `<div class="ai-pacts"><button type="button" class="ai-chipbtn" data-ai="deny">${I("x")}Cancel</button><button type="button" class="ai-ok" data-ai="approve">${I("check")}Confirm</button></div>`}
    </div>`;
  }
  function paint() {
    if (!S.log.length) {
      el.log.innerHTML = `<div class="ai-hello">
        <span class="ai-big">${I("sparkles")}</span>
        <b>Ask BidReady AI</b>
        <p>${GUEST ? "Ask what BidReady does, how tenders and bids work, or find open GeM tenders."
          : "I can find tenders, explain a check, switch the supplier and run eligibility for you."}</p>
        <div class="ai-sugs">${SUGGEST.map((s) => `<button type="button" class="ai-sug" data-ai="sug">${I(s.icon)}<span>${E(s.text)}</span></button>`).join("")}</div>
      </div>`;
    } else {
      el.log.innerHTML = S.log.map(bubble).join("") + (S.busy ? `<div class="ai-msg bot"><div class="ai-b ai-typing" aria-label="BidReady AI is typing"><i></i><i></i><i></i></div></div>` : "");
    }
    el.send.disabled = S.busy;
    icons(); scroll();
  }
  const scroll = () => requestAnimationFrame(() => { el.log.scrollTop = el.log.scrollHeight; });


  async function ask(text, extra) {
    if (!el.panel) mount();
    if (!S.open) open(true);
    S.log.push({ role: "user", content: text });
    save();
    if (GUEST) return request("/api/assistant/chat", () => ({ conv_id: S.conv, message: text.slice(0, MAX_LEN), context: {}, mode: "guest" }));
    return request("/api/assistant/chat", () => ({ conv_id: S.conv, message: text, messages: apiMessages(), context: context(extra) }));
  }
  async function request(path, body) {
    S.lastReq = { path, body }; S.busy = true;
    if (S.log.length && S.log[S.log.length - 1].error) S.log.pop();
    paint();
    let r;
    try { r = await api.post(path, body()); }
    catch (err) {
      S.busy = false;
      const msg = (err && err.message) || "";
      if (limited(err)) {
        S.lastReq = null; S.log.push({ role: "assistant", notice: true, icon: err.status === 429 ? "timer" : "info", content: err.detail || msg }); save();
      } else if (/confirm/.test(path) && /expired|not found|HTTP 404/i.test(msg)) { // the server forgot this conversation: start a fresh one
        setConv(null); S.lastReq = null;
        S.log.push({ role: "assistant", error: true, content: "That request expired, please ask again." });
      } else S.log.push({ role: "assistant", error: true, content: "The assistant is unavailable right now." + (msg && !/^HTTP 5/.test(msg) ? " (" + msg + ")" : "") });
      paint(); return null;
    }
    S.busy = false; S.lastReq = null;
    handle(r || {});
    return r;
  }
  function handle(r) {
    if (r.conv_id) setConv(r.conv_id);
    const tools = (r.tools || []).slice();
    if (!GUEST) (r.actions || []).forEach((a) => { const s = act(a); if (s) tools.push({ summary: s }); });
    S.log.push({ role: "assistant", content: r.reply || "", tools, pending: GUEST ? [] : (r.pending || []).map((p) => Object.assign({}, p)) });
    save(); paint();
  }
  function act(a) {
    try {
      if (a.type === "navigate" && a.route) { BR.go(a.route, a.params && Object.keys(a.params).length ? a.params : undefined); return a.summary || "opened " + a.route; }
      if (a.type === "set_profile" && a.profile_id) { BR.setProfile(a.profile_id); return a.summary || "switched supplier"; }
      if (a.type === "refresh") { window.dispatchEvent(new HashChangeEvent("hashchange")); return a.summary || "refreshed this page"; }
    } catch (e) { console.error(e); }
    return null;
  }
  function decide(card, approve) {
    const m = S.log[+card.dataset.i], p = m && (m.pending || []).find((x) => String(x.id) === card.dataset.pid);
    if (GUEST || !p || p.state || S.busy) return;
    p.state = approve ? "approved" : "cancelled"; save();
    request("/api/assistant/confirm", () => ({ conv_id: S.conv, pending_id: p.id, approve, context: context() }));
  }

  function onClick(e) {
    const b = e.target.closest("[data-ai]"); if (!b) return;
    switch (b.dataset.ai) {
      case "close": return close();
      case "new": S.log = []; S.lastReq = null; setConv(null); save(); return paint();
      case "sug": return ask(b.textContent.trim());
      case "retry": return S.lastReq && request(S.lastReq.path, S.lastReq.body);
      case "approve": return decide(b.closest(".ai-pend"), true);
      case "deny": return decide(b.closest(".ai-pend"), false);
    }
  }

  BR.assistant = { open: () => { if (!el.panel) mount(); open(); }, close: () => el.panel && close(), ask: (text, ctx) => ask(text, ctx) };
  if (!GUEST) BR.askAI = (ctx) => {
    const c = Object.assign({ page: "report", profile_id: BR.state && BR.state.profileId }, ctx || {});
    return ask(EXPLAIN, { assessment_id: c.assessment_id, tender_id: c.tender_id, profile_id: c.profile_id, page: c.page });
  };

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", mount); else mount();
})();
