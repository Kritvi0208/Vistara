/* Vistara — Intelligence in Every Move.  Front-end (vanilla JS + Chart.js) */
"use strict";

const S = {
  snap: "2025-03-15", mode: "live", rev: 0, scenario: "base",
  page: "overview", stale: new Set(), charts: {},
  trendGran: "week", campFilter: "all", campSearch: "",
  team: [], campaigns: [], simPreset: null, simInputs: null, simDirty: false, simTimer: null,
  ai: { configured: false, model: null, busy: false }, conv: "default",
  execTab: "tasks",
};
const EVENT_START = "2025-04-12";
const COLORS = { primary: "#6C9ED2", strong: "#3F6FA3", fill: "#4C7FB8", accent: "#88B5E3", pale: "#EAF3FF", navy: "#22364D",
  muted: "#667B91", good: "#5FAE90", warn: "#D9A441", bad: "#D3786F", grid: "#EDF2F9" };
const SERIES = ["#4C7FB8", "#88B5E3", "#A9C9EA", "#6C9ED2", "#C6DBF1", "#3F6FA3", "#9FB7CF", "#DCE7F3"];

/* ------------------------------------------------------------------ helpers */
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const num = (v, d = 0) => (v === null || v === undefined || Number.isNaN(v) ? "—" : Number(v).toLocaleString("en-IN", { maximumFractionDigits: d, minimumFractionDigits: d }));
const inr = (v) => (v === null || v === undefined ? "—" : (v < 0 ? "−₹" : "₹") + Math.abs(Math.round(v)).toLocaleString("en-IN"));
const pct = (v, d = 1) => (v === null || v === undefined ? "—" : `${Number(v).toFixed(d)}%`);
const sign = (v) => (v > 0 ? `+${num(v)}` : v < 0 ? `−${num(Math.abs(v))}` : "0");
const dlabel = (iso) => { if (!iso) return "—"; const d = new Date(iso.slice(0, 10) + "T00:00:00"); return d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" }); };
const dshort = (iso) => { const d = new Date(iso.slice(0, 10) + "T00:00:00"); return d.toLocaleDateString("en-GB", { day: "numeric", month: "short" }); };
const isLive = () => S.mode === "live";
const preEvent = () => S.snap < EVENT_START;
function storage(key, val) { try { if (val === undefined) return localStorage.getItem(key); localStorage.setItem(key, val); } catch (e) { return null; } }

async function api(path, opts = {}) {
  const init = { method: opts.method || "GET", headers: {} };
  if (opts.body !== undefined) { init.headers["Content-Type"] = "application/json"; init.body = JSON.stringify(opts.body); }
  let res;
  try { res = await fetch(path, init); } catch (e) { throw new Error("Network error — is the Vistara server running?"); }
  let data = null;
  try { data = await res.json(); } catch (e) { /* non-JSON */ }
  if (!res.ok) {
    let msg = data && data.detail ? data.detail : `Request failed (${res.status})`;
    if (Array.isArray(msg)) msg = msg.map((d) => `${(d.loc || []).slice(-1)[0] || "field"}: ${d.msg}`).join("; ");
    const err = new Error(msg); err.status = res.status; throw err;
  }
  return data;
}
const q = (p) => `as_of=${S.snap}&mode=${S.mode}` + (p ? `&${p}` : "");

function toast(msg, type = "") {
  const el = document.createElement("div"); el.className = `toast ${type}`; el.textContent = msg;
  $("#toasts").appendChild(el); setTimeout(() => el.remove(), 3600);
}
function tag(src) {
  const m = { baseline_actual: ["actual", "Actual"], user_adjusted_actual: ["adjusted", "Adjusted"], projection: ["projection", "Projection"],
    assumption: ["projection", "Assumption"], insufficient_data: ["insufficient", "No data"] };
  const [c, l] = m[src] || ["actual", src || "Actual"];
  return `<span class="tag ${c}" title="Data provenance: ${esc(src)}">${l}</span>`;
}
const pill = (v, label) => `<span class="pill ${esc(v)}">${esc(label || String(v).replace(/_/g, " "))}</span>`;
function chart(id, cfg) {
  if (S.charts[id]) S.charts[id].destroy();
  const el = document.getElementById(id); if (!el || !window.Chart) return null;
  S.charts[id] = new Chart(el, cfg); return S.charts[id];
}
if (window.Chart) {
  Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
  Chart.defaults.font.size = 11.5; Chart.defaults.color = COLORS.muted;
  Chart.defaults.plugins.legend.labels.boxWidth = 10; Chart.defaults.plugins.legend.labels.boxHeight = 10;
  Chart.defaults.maintainAspectRatio = false;
}
const gridScale = (extra = {}) => ({ grid: { color: COLORS.grid }, border: { display: false }, ...extra });

/* ------------------------------------------------------------------ modal */
function openModal({ title, sub = "", body, submitLabel = "Save", wide = false, onSubmit, danger = false, hideSubmit = false }) {
  const root = $("#modalRoot");
  root.innerHTML = `<div class="overlay" role="dialog" aria-modal="true"><form class="modal ${wide ? "wide" : ""}" novalidate>
    <div class="modal-head"><div><h2>${esc(title)}</h2>${sub ? `<p>${sub}</p>` : ""}</div><button type="button" class="btn ghost icon" data-close aria-label="Close">✕</button></div>
    <div class="modal-body">${body}<div class="form-error hidden"></div></div>
    <div class="modal-foot"><button type="button" class="btn" data-close>${hideSubmit ? "Close" : "Cancel"}</button>${hideSubmit ? "" : `<button type="submit" class="btn ${danger ? "danger" : "primary"}">${esc(submitLabel)}</button>`}</div>
  </form></div>`;
  const form = $("form", root); const err = $(".form-error", root);
  const close = () => { root.innerHTML = ""; document.removeEventListener("keydown", onKey); };
  const onKey = (e) => { if (e.key === "Escape") close(); };
  document.addEventListener("keydown", onKey);
  $$("[data-close]", root).forEach((b) => b.addEventListener("click", close));
  $(".overlay", root).addEventListener("click", (e) => { if (e.target.classList.contains("overlay")) close(); });
  form.addEventListener("submit", async (e) => {
    e.preventDefault(); if (!onSubmit) return close();
    const btn = $("button[type=submit]", form); btn.disabled = true; err.classList.add("hidden");
    try { const ok = await onSubmit(new FormData(form), form); if (ok !== false) close(); }
    catch (ex) { err.textContent = ex.message; err.classList.remove("hidden"); }
    finally { btn.disabled = false; }
  });
  const first = $("input,select,textarea", form); if (first) setTimeout(() => first.focus(), 30);
  return { root, form, close };
}
const fieldHtml = (name, label, value = "", type = "text", extra = "") =>
  `<div class="field ${extra.includes("full") ? "full" : ""}"><label for="f_${name}">${label}</label><input class="input" id="f_${name}" name="${name}" type="${type}" value="${esc(value)}" ${extra.replace("full", "")}></div>`;
const selectHtml = (name, label, options, value, extra = "") =>
  `<div class="field ${extra}"><label for="f_${name}">${label}</label><select class="input" id="f_${name}" name="${name}">${options.map(([v, l]) => `<option value="${esc(v)}" ${String(v) === String(value) ? "selected" : ""}>${esc(l)}</option>`).join("")}</select></div>`;

/* ------------------------------------------------------------------ workspace & navigation */
async function loadWorkspace() {
  const w = await api("/api/snapshot");
  S.snap = w.snapshot_date; S.mode = w.mode; S.rev = w.workspace_revision; S.scenario = w.active_scenario;
  syncControls();
}
function syncControls() {
  $("#snapDate").value = S.snap;
  $$("#quickDates .chip").forEach((b) => b.classList.toggle("active", b.dataset.snap === S.snap));
  $$("[data-mode]").forEach((b) => b.classList.toggle("active", b.dataset.mode === S.mode));
  $("#revBadge").textContent = `Rev ${S.rev}`;
  $$("[data-write]").forEach((b) => { b.disabled = !isLive(); b.title = isLive() ? "" : "Baseline mode is read-only"; });
  ["#newCampaign", "#newTask", "#applyScenario", "#editConstraints"].forEach((s) => { const b = $(s); if (b) { b.disabled = !isLive(); b.title = isLive() ? "" : "Switch to Live mode to edit"; } });
  $("#aiCtx").textContent = `Snapshot ${dlabel(S.snap)} · ${S.mode === "live" ? "Live" : "Baseline"} · Rev ${S.rev} · reads live data on every question`;
}
async function setWorkspace(patch) {
  try {
    const w = await api("/api/snapshot", { method: "POST", body: { snapshot_date: patch.snap || S.snap, mode: patch.mode || S.mode } });
    S.snap = w.snapshot_date; S.mode = w.mode; S.rev = w.workspace_revision; syncControls(); refreshAll();
  } catch (e) { toast(e.message, "error"); }
}
async function bumpRev() { try { const w = await api("/api/snapshot"); S.rev = w.workspace_revision; S.scenario = w.active_scenario; syncControls(); } catch (e) { /* ignore */ } }
function go(page) {
  if (!document.getElementById(`page-${page}`)) page = "overview";
  S.page = page;
  $$(".page").forEach((p) => p.classList.toggle("active", p.id === `page-${page}`));
  $$(".nav button").forEach((b) => b.classList.toggle("active", b.dataset.nav === page));
  if (location.hash !== `#${page}`) history.replaceState(null, "", `#${page}`);
  if (S.stale.has(page) || !S.rendered?.[page]) renderPage(page);
  window.scrollTo({ top: 0 });
}
S.rendered = {};
S.inflight = {}; S.again = {};
function renderPage(page) {
  // Serialize renders per page so a slow, older render can never paint over newer state.
  S.stale.delete(page);
  if (S.inflight[page]) { S.again[page] = true; return S.inflight[page]; }
  const fn = { overview: renderOverview, campaigns: renderCampaigns, simulator: renderSimulator, execution: renderExecution, data: renderData }[page];
  S.inflight[page] = (async () => {
    try { await fn(); S.rendered[page] = true; }
    catch (e) { console.error(e); toast(`Could not load ${page}: ${e.message}`, "error"); }
    finally { S.inflight[page] = null; if (S.again[page]) { S.again[page] = false; renderPage(page); } }
  })();
  return S.inflight[page];
}
function refreshAll() {
  ["overview", "campaigns", "simulator", "execution", "data"].forEach((p) => S.stale.add(p));
  S.simInputs = null; S.simDirty = false;
  renderPage(S.page);
}

/* ------------------------------------------------------------------ COMMAND CENTER */
async function renderOverview() {
  const [ov, camps, tr, al, dg, sim] = await Promise.all([
    api(`/api/overview?${q()}`), api(`/api/campaigns?${q()}`), api(`/api/trends?${q(`granularity=${S.trendGran}`)}`),
    api(`/api/alerts?${q()}`), api(`/api/diagnosis?${q()}`), api("/api/simulate", { method: "POST", body: { as_of: S.snap } }),
  ]);
  S.campaigns = camps.campaigns;
  const k = ov.kpis, t = ov.targets, started = ov.event.has_started, r = sim.results;
  $("#ovSub").textContent = `CampusFest 2025 · New Delhi · ${t.target_version} · snapshot ${dlabel(ov.snapshot_date)} (end of day IST)`;
  const banners = [];
  if (!started) banners.push(`<div class="banner"><span>ℹ</span><div><b>Pre-festival snapshot.</b> Attendance is not observable before 12 Apr 2025, so attendee, show-up and CPA tiles show the <b>${esc(sim.scenario_label.toLowerCase())}</b> projection (labelled <i>Projection</i>). Everything else is actual data as of ${dlabel(S.snap)}.</div></div>`);
  if (S.mode === "baseline") banners.push(`<div class="banner warn"><span>🔒</span><div><b>Baseline mode</b> shows the original workbook only — workspace edits, logged adjustments and constraint overrides are ignored and editing is disabled.</div></div>`);
  $("#ovBanner").innerHTML = banners.join("");

  const fsrc = k.funnel_source_type, ssrc = k.spend_source_type;
  const tiles = [
    { l: "Identified external people", v: num(k.identified_external_people), s: `Goal ${num(t.identified_external_people_goal)} · ${pct(k.identified_external_people / t.identified_external_people_goal * 100, 0)}`, src: fsrc },
    { l: "Registrations", v: num(k.external_registrations), s: `Goal ${num(t.registration_goal)} · ${pct(k.identified_to_reg_pct)} of identified`, src: fsrc },
    { l: "Confirmed registrations", v: num(k.confirmed_registrations), s: `${pct(k.reg_to_confirmed_pct)} of registrations`, src: fsrc },
    started
      ? { l: "Verified unique attendees", v: num(k.unique_verified_external_attendees), s: `${num(k.verified_admissions_total)} admissions · ${num(k.walkin_attendees)} walk-ins`, src: fsrc }
      : { l: "Verified unique attendees", v: num(r.projected_unique_attendees), s: `Projected · no-new-bets ${num(r.no_new_bets_reference)}`, src: "projection", proj: true },
    started
      ? { l: "Show-up rate", v: pct(k.confirmed_to_attended_pct), s: "Attended ÷ confirmed (excl. walk-ins)", src: fsrc }
      : { l: "Show-up rate", v: pct(sim.inputs.show_up_rate * 100, 0), s: "Planning assumption · observable from 12 Apr", src: "projection", proj: true },
    { l: "Marketing spend", v: inr(k.net_spend_inr), s: `${pct(k.budget_utilization_pct)} of ${inr(t.marketing_budget_inr)}`, src: ssrc },
    { l: "Remaining budget", v: inr(k.budget_remaining_inr), s: `Reserve after plan ${inr(ov.budget_plan.unallocated_reserve_inr)}`, src: ssrc },
    started
      ? { l: "Cost per attendee", v: inr(k.cost_per_attendee_inr), s: `Cost per confirmed ${inr(k.cost_per_confirmed_inr)}`, src: ssrc }
      : { l: "Cost per attendee", v: inr(r.projected_blended_cpa_inr), s: `Projected blended · actual per confirmed ${inr(k.cost_per_confirmed_inr)}`, src: "projection", proj: true },
  ];
  const att = started ? k.unique_verified_external_attendees : r.projected_unique_attendees;
  const prog = att / t.unique_external_visitors_goal * 100;
  tiles.push({ l: "Progress vs attendance target", v: pct(prog), s: `${num(att)} of ${num(t.unique_external_visitors_goal)} ${started ? "" : "(projected)"}`, src: started ? fsrc : "projection", proj: !started, meter: prog });
  $("#kpis").innerHTML = tiles.map((x) => `<div class="kpi ${x.proj ? "proj" : ""}"><div class="k-label"><span>${esc(x.l)}</span>${tag(x.src)}</div>
    <div class="k-value">${x.v}</div><div class="k-sub" title="${esc(x.s)}">${esc(x.s)}</div>${x.meter !== undefined ? `<div class="meter"><i style="width:${Math.min(100, x.meter)}%"></i></div>` : ""}</div>`).join("");

  // Funnel
  const stages = [
    { l: "Identified people", sub: "external, deduplicated", v: k.identified_external_people },
    { l: "Registrations", sub: "external", v: k.external_registrations },
    { l: "Confirmed", sub: "latest status", v: k.confirmed_registrations },
    started ? { l: "Verified attendees", sub: "unique people", v: k.unique_verified_external_attendees, strong: true }
      : { l: "Attendees", sub: "projected", v: r.projected_unique_attendees, proj: true },
  ];
  const max = Math.max(...stages.map((s) => s.v), 1);
  $("#funnel").innerHTML = `<div class="xs muted" style="margin-bottom:2px">Awareness (platform-reported, not unique people): ${num(k.impressions)} impressions · ${num(k.clicks)} clicks (${pct(k.ctr_pct, 2)} CTR) · ${num(k.landing_page_sessions)} landing sessions · ${num(k.registration_starts)} registration starts</div>` +
    stages.map((s, i) => {
      const conv = i === 0 ? "" : s.proj ? "" : pct(s.v / stages[i - 1].v * 100);
      return `<div class="f-row"><div class="f-label">${esc(s.l)}<small>${esc(s.sub)}</small></div>
      <div class="f-track"><div class="f-bar ${s.strong ? "strong" : ""} ${s.proj ? "proj" : ""}" style="width:${Math.max(4, s.v / max * 100)}%">${num(s.v)}</div></div>
      <div class="f-conv">${s.proj ? `<span class="xs">from future<br>cohorts too</span>` : i ? `${conv}<br><span class="xs">step conv.</span>` : ""}</div></div>`;
    }).join("") +
    `<div class="xs muted">${started ? `${num(k.walkin_attendees)} unregistered walk-ins are included in attendees but excluded from the show-up rate.` : `Open pools on ${dshort(S.snap)}: <b>${num(k.unregistered_eligible_people)}</b> eligible unregistered (${num(k.opted_out_external_people)} opted out) · <b>${num(k.interested_registrations + k.waitlisted_registrations)}</b> interested/waitlisted.`}</div>`;
  $("#funnelTag").innerHTML = tag(fsrc);

  // Targets
  const prow = (label, val, goal, proj = false, money = false) => {
    const p = goal ? val / goal * 100 : 0;
    return `<div class="pg-row"><div class="pg-top"><span>${esc(label)} ${proj ? tag("projection") : ""}</span><span><b>${money ? inr(val) : num(val)}</b> / ${money ? inr(goal) : num(goal)} · ${pct(p, 0)}</span></div>
      <div class="pg-track"><div class="pg-fill ${proj ? "proj" : ""}" style="width:${Math.min(100, p)}%"></div></div></div>`;
  };
  $("#targets").innerHTML = prow("Identified people", k.identified_external_people, t.identified_external_people_goal) +
    prow("Registrations", k.external_registrations, t.registration_goal) +
    prow(started ? "Verified unique attendees" : "Attendees (projected)", att, t.unique_external_visitors_goal, !started) +
    prow("Marketing spend vs budget", k.net_spend_inr, t.marketing_budget_inr, false, true) +
    `<div class="xs muted">Targets: ${esc(t.target_version)}. Capacity planning caps: ${num(t.unique_capacity_cap)} unique · ${num(t.daily_capacity_cap)}/day ${tag("assumption")}</div>`;

  // Trend chart
  const ser = tr.series;
  const lbl = ser.map((x) => dshort(x.period));
  const hasAdm = ser.some((x) => x.verified_admissions > 0);
  chart("trendChart", {
    data: { labels: lbl, datasets: [
      { type: "line", label: "Cumulative identified", data: ser.map((x) => x.cum_identified_people), borderColor: COLORS.accent, backgroundColor: COLORS.accent, pointRadius: 0, tension: .25, yAxisID: "y" },
      { type: "line", label: "Cumulative registrations", data: ser.map((x) => x.cum_registrations), borderColor: COLORS.fill, backgroundColor: COLORS.fill, pointRadius: 0, tension: .25, yAxisID: "y" },
      { type: "bar", label: `New registrations / ${S.trendGran}`, data: ser.map((x) => x.registrations), backgroundColor: "#D5E5F6", yAxisID: "y2", borderRadius: 3 },
      ...(hasAdm ? [{ type: "bar", label: "Verified admissions", data: ser.map((x) => x.verified_admissions), backgroundColor: "#9FD0BC", yAxisID: "y2", borderRadius: 3 }] : []),
    ] },
    options: { interaction: { mode: "index", intersect: false }, plugins: { legend: { position: "bottom" } },
      scales: { x: gridScale({ grid: { display: false }, ticks: { maxTicksLimit: 10 } }), y: gridScale({ beginAtZero: true, title: { display: true, text: "Cumulative" } }),
        y2: gridScale({ position: "right", beginAtZero: true, grid: { display: false }, title: { display: true, text: "Per period" } }) } },
  });
  $("#trendSub").textContent = `Cumulative to ${dlabel(S.snap)} · 7-day pace ${tr.velocity.last_7d_avg_regs_per_day} registrations/day`;

  // Efficiency chart
  const hist = camps.campaigns.filter((c) => c.record_kind === "historical_channel" && c.efficiency && c.efficiency.value);
  hist.sort((a, b) => a.efficiency.value - b.efficiency.value);
  const effMetric = started ? "Cost per verified attendee" : "Cost per confirmed registration";
  $("#effSub").textContent = `${effMetric} by first-touch channel · blended ${inr(hist[0]?.efficiency.blended_benchmark)}`;
  chart("effChart", {
    type: "bar",
    data: { labels: hist.map((c) => c.campaign_name), datasets: [{ label: effMetric, data: hist.map((c) => c.efficiency.value),
      backgroundColor: hist.map((c) => c.efficiency.label === "underperforming" ? COLORS.bad : c.efficiency.label === "efficient" ? COLORS.good : COLORS.accent), borderRadius: 4 }] },
    options: { indexAxis: "y", plugins: { legend: { display: false }, tooltip: { callbacks: { label: (c) => `${inr(c.raw)} · ${hist[c.dataIndex].efficiency.ratio_to_blended}× blended` } } },
      scales: { x: gridScale({ beginAtZero: true, ticks: { callback: (v) => "₹" + v } }), y: gridScale({ grid: { display: false } }) } },
  });

  // Budget
  const bp = ov.budget_plan, B = t.marketing_budget_inr || 1;
  const segs = [["Spent", bp.already_spent_inr, COLORS.fill], ["BAU continuation", bp.bau_continuation_budget_inr, COLORS.accent], ["Growth bets", bp.growth_bets_budget_inr, "#B9D3EE"],
    [bp.unallocated_reserve_inr >= 0 ? "Reserve" : "Over budget", Math.abs(bp.unallocated_reserve_inr), bp.unallocated_reserve_inr >= 0 ? "#E3EEF9" : COLORS.bad]];
  const tot = Math.max(B, bp.total_planned_commitment_inr);
  $("#budgetBar").innerHTML = segs.map(([l, v, c]) => `<div title="${l}: ${inr(v)}" style="width:${v / tot * 100}%;background:${c}"></div>`).join("");
  $("#budgetLegend").innerHTML = segs.map(([l, v, c]) => `<span><i style="background:${c}"></i>${l} <b>${inr(v)}</b></span>`).join("");
  $("#budgetSub").innerHTML = `Budget ${inr(B)} · committed ${inr(bp.total_planned_commitment_inr)} ${tag(ssrc)}`;
  const spenders = hist.length ? camps.campaigns.filter((c) => c.actuals.spend_inr > 0) : camps.campaigns.filter((c) => c.actuals.spend_inr > 0);
  chart("spendChart", {
    type: "doughnut",
    data: { labels: spenders.map((c) => c.campaign_name), datasets: [{ data: spenders.map((c) => c.actuals.spend_inr), backgroundColor: SERIES, borderWidth: 2, borderColor: "#fff" }] },
    options: { cutout: "62%", plugins: { legend: { position: "right", labels: { font: { size: 11 } } }, tooltip: { callbacks: { label: (c) => `${c.label}: ${inr(c.raw)} (${pct(spenders[c.dataIndex].actuals.spend_share_pct)})` } } } },
  });

  // Alerts
  $("#alerts").innerHTML = al.alerts.length ? al.alerts.map((a) => `<div class="alert ${a.level}" ${a.link ? `data-link="${a.link}"` : ""}><span class="dot"></span><div>
    <div class="a-title">${esc(a.title)} ${tag(a.source_type)}</div><div class="a-detail">${esc(a.detail)}</div></div></div>`).join("") : `<div class="empty">No alerts for this snapshot.</div>`;
  $$("#alerts [data-link]").forEach((el) => el.addEventListener("click", () => go(el.dataset.link)));

  // Findings
  $("#findings").innerHTML = dg.findings.map((f) => `<div class="finding ${f.severity}"><h3><span>${esc(f.title)}</span><span>${pill(f.severity === "critical" || f.severity === "high" ? "bad" : f.severity === "medium" ? "warn" : "info", f.severity)} ${tag(f.source_type)}</span></h3>
    <p><span class="lbl">Evidence</span>${esc(f.evidence)}</p>
    <p class="hyp"><span class="lbl">Hypothesis</span>${esc(f.candidate_explanation)}</p>
    <p><span class="lbl">Action</span>${esc(f.recommended_action)} <button class="btn sm ghost" data-ask="${esc(`Investigate this finding and recommend what to do: ${f.title}`)}">Ask AI →</button></p></div>`).join("") || `<div class="empty">No findings.</div>`;
  wireAsk($("#page-overview"));
}

/* ------------------------------------------------------------------ CAMPAIGNS */
async function renderCampaigns() {
  const [camps, sim, team] = await Promise.all([api(`/api/campaigns?${q()}`), api("/api/simulate", { method: "POST", body: { preset: "base", as_of: S.snap } }), loadTeam()]);
  S.campaigns = camps.campaigns;
  const bets = Object.fromEntries(sim.bet_breakdown.map((b) => [b.campaign_id, b]));
  const started = !preEvent();
  const f = S.campFilter, s = S.campSearch.toLowerCase();
  const rows = S.campaigns.filter((c) => (f === "all" || c.record_kind === f) &&
    (!s || `${c.campaign_id} ${c.campaign_name} ${c.owner_name} ${c.channel}`.toLowerCase().includes(s)));
  const groups = [["historical_channel", "Historical channels (C01–C07) — supplied data"], ["growth_bet", "Growth bets (B01–B05) — plan"], ["custom_campaign", "New campaigns"]];
  const body = groups.map(([kind, label]) => {
    const g = rows.filter((c) => c.record_kind === kind);
    if (!g.length) return "";
    return `<tr class="group"><td colspan="13">${label}</td></tr>` + g.map((c) => {
      const a = c.actuals, b = bets[c.campaign_id];
      const hasActual = a.spend_inr !== 0 || a.identified_people > 0;
      const cpa = c.record_kind === "historical_channel"
        ? (started ? inr(a.cost_per_attendee_inr) : `<span title="Cost per confirmed (attendance not yet observable)">${inr(a.cost_per_confirmed_inr)}<span class="xs muted"> /conf.</span></span>`)
        : (b && b.marginal_cpa_inr ? `${inr(b.marginal_cpa_inr)} <span class="tag projection">proj.</span>` : "—");
      const eff = c.record_kind === "historical_channel" ? pill(c.efficiency.label, c.efficiency.label === "in_line" ? "in line" : c.efficiency.label)
        : (b ? `<span class="xs">${b.included ? `+${num(b.modelled_incremental_attendees)} att.` : "not modelled"}</span>` : "");
      return `<tr>
        <td><div class="name">${esc(c.campaign_name)}</div><div class="id">${esc(c.campaign_id)} · ${esc(c.channel)}</div></td>
        <td>${esc(c.owner_name)}</td><td>${pill(c.status)}</td>
        <td class="num">${inr(c.planned_budget_inr)}</td>
        <td class="num">${hasActual ? inr(a.spend_inr) : "—"}${a.source_type === "user_adjusted_actual" ? " " + tag("user_adjusted_actual") : ""}</td>
        <td class="num">${hasActual ? num(a.identified_people) : "—"}</td><td class="num">${hasActual ? num(a.registrations) : "—"}</td>
        <td class="num">${hasActual ? num(a.confirmed_registrations) : "—"}</td><td class="num">${started && hasActual ? num(a.verified_attendees) : "—"}</td>
        <td class="num">${cpa}</td><td>${eff}</td><td class="num"><b>${c.weighted_score.toFixed(2)}</b></td>
        <td class="actions"><button class="btn sm ghost" data-detail="${c.campaign_id}">View</button><button class="btn sm ghost" data-edit="${c.campaign_id}" data-write>Edit</button><button class="btn sm ghost" data-log="${c.campaign_id}" data-write>Log data</button></td></tr>`;
    }).join("");
  }).join("");
  $("#campTable tbody").innerHTML = body || `<tr><td colspan="13"><div class="empty">No campaigns match this filter.</div></td></tr>`;
  $$("#campTable [data-edit]").forEach((b) => b.addEventListener("click", () => campaignModal(S.campaigns.find((c) => c.campaign_id === b.dataset.edit))));
  $$("#campTable [data-log]").forEach((b) => b.addEventListener("click", () => logDataModal(b.dataset.log)));
  $$("#campTable [data-detail]").forEach((b) => b.addEventListener("click", () => campaignDetail(b.dataset.detail)));
  syncControls();

  const hist = S.campaigns.filter((c) => c.record_kind === "historical_channel" && c.efficiency.value).sort((a, b) => a.efficiency.value - b.efficiency.value);
  $("#campEffSub").textContent = `${started ? "Cost per verified attendee" : "Cost per confirmed registration"} · blended ${inr(hist[0]?.efficiency.blended_benchmark)}`;
  chart("campEffChart", {
    type: "bar",
    data: { labels: hist.map((c) => c.campaign_id), datasets: [{ data: hist.map((c) => c.efficiency.value), borderRadius: 4,
      backgroundColor: hist.map((c) => c.efficiency.label === "underperforming" ? COLORS.bad : c.efficiency.label === "efficient" ? COLORS.good : COLORS.accent) }] },
    options: { plugins: { legend: { display: false }, tooltip: { callbacks: { title: (i) => hist[i[0].dataIndex].campaign_name, label: (c) => `${inr(c.raw)} (${hist[c.dataIndex].efficiency.ratio_to_blended}× blended)` } } },
      scales: { y: gridScale({ beginAtZero: true, ticks: { callback: (v) => "₹" + v } }), x: gridScale({ grid: { display: false } }) } },
  });
  const br = sim.bet_breakdown;
  chart("betChart", {
    type: "bar",
    data: { labels: br.map((b) => b.campaign_name), datasets: [
      { label: "Modelled incremental attendees", data: br.map((b) => b.modelled_incremental_attendees), backgroundColor: br.map((b) => b.included ? COLORS.fill : "#D8E3EF"), borderRadius: 4, yAxisID: "y" },
      { type: "line", label: "Marginal CPA (₹)", data: br.map((b) => b.marginal_cpa_inr), borderColor: COLORS.warn, backgroundColor: COLORS.warn, pointRadius: 4, showLine: false, yAxisID: "y2" },
    ] },
    options: { plugins: { legend: { position: "bottom" } }, scales: { x: gridScale({ grid: { display: false }, ticks: { font: { size: 10.5 } } }),
      y: gridScale({ beginAtZero: true, title: { display: true, text: "Attendees" } }), y2: gridScale({ position: "right", beginAtZero: true, grid: { display: false }, ticks: { callback: (v) => "₹" + v } }) } },
  });
}
async function loadTeam() { if (!S.team.length) S.team = (await api("/api/team")).team; return S.team; }
function teamOptions() { return S.team.map((m) => [m.owner_name, m.owner_name]); }

function campaignModal(c) {
  const isNew = !c; c = c || { record_kind: "custom_campaign", status: "planned", planned_budget_inr: 0, planned_start_at: S.snap, planned_end_at: "2025-04-13",
    scores: { impact: 3, efficiency: 3, confidence: 3, speed: 3, feasibility: 3 }, levers: { show_up_pp: 0, recovered: 0, existing_unreg: 0, new_leads: 0 }, owner_name: "Riya Kapoor" };
  const hist = c.record_kind === "historical_channel";
  const st = [["planned", "Planned"], ["active", "Active"], ["scaled", "Scaled"], ["paused", "Paused"], ["stopped", "Stopped"]];
  const body = `<div class="form-grid">
    ${fieldHtml("campaign_name", "Name", c.campaign_name || "", "text", "required minlength=2")}
    ${isNew ? fieldHtml("channel", "Channel", "", "text", "required placeholder='e.g. college_partners'") : `<div class="field"><label>Channel</label><div class="input" style="background:var(--pale-2)">${esc(c.channel)}</div></div>`}
    ${selectHtml("owner_name", "Owner", teamOptions(), c.owner_name)}
    ${selectHtml("status", "Status", st, c.status)}
    ${fieldHtml("planned_budget_inr", hist ? "Planned budget incl. spend to date (₹)" : "Planned budget (₹)", c.planned_budget_inr, "number", "min=0 step=500")}
    <div class="field"></div>
    ${fieldHtml("planned_start_at", "Start", (c.planned_start_at || "").slice(0, 10), "date")}
    ${fieldHtml("planned_end_at", "End", (c.planned_end_at || "").slice(0, 10), "date")}
    <div class="field full"><label for="f_objective">Objective</label><textarea class="input" id="f_objective" name="objective" rows="2">${esc(c.objective || "")}</textarea></div>
    <div class="field full"><label>Prioritization scores (1–5) · Score = 0.35·I + 0.25·E + 0.20·C + 0.10·S + 0.10·F</label>
      <div style="display:grid;grid-template-columns:repeat(5,1fr);gap:8px">${["impact", "efficiency", "confidence", "speed", "feasibility"].map((s) =>
        `<input class="input" type="number" name="score_${s}" min="1" max="5" step="0.5" value="${c.scores[s]}" aria-label="${s}" title="${s}">`).join("")}</div>
      <div class="hint">Impact · Efficiency · Confidence · Speed · Feasibility</div></div>
    ${hist ? "" : `<div class="field full"><label>Modelled levers (planning assumptions used by the Growth Simulator)</label>
      <div style="display:grid;grid-template-columns:repeat(4,1fr);gap:8px">
        <input class="input" type="number" name="lever_show_up_pp" step="0.01" min="0" max="0.2" value="${c.levers.show_up_pp}" title="Show-up lift (0.05 = +5 pp)" aria-label="Show-up lift">
        <input class="input" type="number" name="lever_recovered" min="0" value="${c.levers.recovered}" title="Recovered interested/waitlisted" aria-label="Recovered">
        <input class="input" type="number" name="lever_existing_unreg" min="0" value="${c.levers.existing_unreg}" title="Existing unregistered converted" aria-label="Existing unregistered">
        <input class="input" type="number" name="lever_new_leads" min="0" value="${c.levers.new_leads}" title="New identified prospects" aria-label="New leads"></div>
      <div class="hint">Show-up lift (fraction) · recovered confirmations · existing unregistered → registrations · new leads. Paused/stopped campaigns are excluded from the base projection.</div></div>`}
    <div class="field full"><label for="f_notes">Notes</label><textarea class="input" id="f_notes" name="notes" rows="2">${esc(c.notes || "")}</textarea></div>
  </div>`;
  openModal({ title: isNew ? "New campaign" : `Edit ${c.campaign_id} · ${c.campaign_name}`, sub: isNew ? "Saved to the live workspace; analytics and simulator update immediately." : "Changes persist and are recorded in revision history.", body, wide: true,
    onSubmit: async (fd) => {
      const p = { campaign_name: fd.get("campaign_name"), owner_name: fd.get("owner_name"), status: fd.get("status"), planned_budget_inr: Number(fd.get("planned_budget_inr") || 0),
        planned_start_at: fd.get("planned_start_at"), planned_end_at: fd.get("planned_end_at"), objective: fd.get("objective"), notes: fd.get("notes") };
      ["impact", "efficiency", "confidence", "speed", "feasibility"].forEach((s) => { p[`score_${s}`] = Number(fd.get(`score_${s}`)); });
      if (!hist) ["lever_show_up_pp", "lever_recovered", "lever_existing_unreg", "lever_new_leads"].forEach((l) => { p[l] = Number(fd.get(l) || 0); });
      if (isNew) { p.channel = fd.get("channel"); await api("/api/campaigns", { method: "POST", body: p }); toast("Campaign created"); }
      else { await api(`/api/campaigns/${c.campaign_id}`, { method: "PATCH", body: p }); toast("Campaign updated"); }
      await bumpRev(); refreshAll();
    } });
}
function logDataModal(cid) {
  const c = S.campaigns.find((x) => x.campaign_id === cid) || { campaign_name: cid };
  const body = `<div class="banner">Logs an aggregate correction (e.g. a late invoice or offline registrations) on top of the source data. Visible in Live mode only; Baseline ignores it.</div><div class="form-grid">
    ${fieldHtml("effective_date", "Effective date", S.snap, "date", "required")}
    ${fieldHtml("delta_spend_inr", "Spend change (₹)", 0, "number", "step=100")}
    ${fieldHtml("delta_identified", "Identified people change", 0, "number")}
    ${fieldHtml("delta_registrations", "Registrations change", 0, "number")}
    ${fieldHtml("delta_confirmed", "Confirmed change", 0, "number")}
    ${fieldHtml("delta_attendees", "Verified attendees change (from 12 Apr)", 0, "number")}
    <div class="field full"><label for="f_reason">Reason</label><input class="input" id="f_reason" name="reason" required minlength="3" placeholder="e.g. Late creator invoice reconciled"></div></div>`;
  openModal({ title: `Log data · ${c.campaign_name}`, body, submitLabel: "Log adjustment",
    onSubmit: async (fd) => {
      const p = { campaign_id: cid, effective_date: fd.get("effective_date"), reason: fd.get("reason") };
      ["delta_spend_inr", "delta_identified", "delta_registrations", "delta_confirmed", "delta_attendees"].forEach((k) => { p[k] = Number(fd.get(k) || 0); });
      await api("/api/adjustments", { method: "POST", body: p }); toast("Adjustment logged — analytics updated"); await bumpRev(); refreshAll();
    } });
}
async function campaignDetail(cid) {
  const d = await api(`/api/campaigns/${cid}?${q()}`);
  const a = d.actuals;
  const body = `<div class="grid g2">
    <dl class="kv"><dt>Owner</dt><dd>${esc(d.owner_name)}</dd><dt>Status</dt><dd>${pill(d.status)}</dd><dt>Window</dt><dd>${dlabel(d.planned_start_at)} → ${dlabel(d.planned_end_at)}</dd>
      <dt>Audience</dt><dd>${esc(d.target_audience || "—")}</dd><dt>Objective</dt><dd>${esc(d.objective || "—")}</dd><dt>Score</dt><dd>${d.weighted_score.toFixed(2)} / 5</dd></dl>
    <dl class="kv"><dt>Spend</dt><dd>${inr(a.spend_inr)} ${tag(a.source_type)}</dd><dt>Impressions / clicks</dt><dd>${num(a.impressions)} / ${num(a.clicks)}</dd>
      <dt>Identified → regs</dt><dd>${num(a.identified_people)} → ${num(a.registrations)} (${pct(a.identified_to_reg_pct)})</dd><dt>Confirmed</dt><dd>${num(a.confirmed_registrations)} (${pct(a.reg_to_confirmed_pct)})</dd>
      <dt>Verified attendees</dt><dd>${preEvent() ? "not yet observable" : `${num(a.verified_attendees)} · show-up ${pct(a.confirmed_to_attended_pct)}`}</dd><dt>Cost per attendee</dt><dd>${inr(a.cost_per_attendee_inr)}</dd></dl></div>
    ${d.daily_series.length ? `<div class="chart-box sm mt"><canvas id="detailChart"></canvas></div>` : `<div class="empty">No source activity — this is a planned initiative without historical actuals.</div>`}
    <h3 class="small" style="margin:14px 0 6px;color:var(--navy)">Linked tasks</h3>
    ${d.tasks.length ? `<div class="table-wrap"><table class="tbl"><tbody>${d.tasks.map((t) => `<tr><td>${esc(t.title)}</td><td>${esc(t.owner_name)}</td><td>${dlabel(t.due_date)}</td><td>${pill(t.status)}</td></tr>`).join("")}</tbody></table></div>` : `<div class="xs muted">No tasks linked.</div>`}`;
  openModal({ title: `${d.campaign_id} · ${d.campaign_name}`, sub: `${esc(d.channel)} · ${esc(d.mechanism)}`, body, wide: true, hideSubmit: true });
  if (d.daily_series.length) {
    const ds = d.daily_series;
    chart("detailChart", { type: "bar", data: { labels: ds.map((x) => dshort(x.date)), datasets: [{ label: "Daily spend (₹)", data: ds.map((x) => x.spend_inr), backgroundColor: COLORS.accent, borderRadius: 2 }] },
      options: { plugins: { legend: { display: false } }, scales: { x: gridScale({ grid: { display: false }, ticks: { maxTicksLimit: 8 } }), y: gridScale({ ticks: { callback: (v) => "₹" + v } }) } } });
  }
}

/* ------------------------------------------------------------------ SIMULATOR */
const SIM_CTLS = [
  ["Existing demand (15 Mar pools)", [
    ["existing_retain_rate", "Retention of current confirmations", 0.5, 1, 0.01, "pct"],
    ["recovered_confirmations", "Interested/waitlisted recovered", 0, 300, 5, "int"],
    ["existing_unreg_converted", "Existing unregistered → registered", 0, 900, 10, "int"],
    ["existing_confirm_rate", "…of which confirm", 0.3, 1, 0.01, "pct"]]],
  ["New demand", [
    ["new_bau_people", "New BAU leads (identified)", 0, 3000, 50, "int"],
    ["new_bets_people", "New leads from bets", 0, 2000, 10, "int"],
    ["new_reg_rate", "Registration rate (new leads)", 0.2, 1, 0.01, "pct"],
    ["bau_confirm_rate", "Confirm rate — BAU", 0.3, 1, 0.01, "pct"],
    ["bets_confirm_rate", "Confirm rate — bets", 0.3, 1, 0.01, "pct"]]],
  ["Attendance", [
    ["show_up_rate", "Show-up rate (confirmed → attended)", 0.4, 1, 0.01, "pct"],
    ["walk_ins", "Walk-ins", 0, 400, 5, "int"]]],
  ["Constraints & budget", [
    ["capacity_cap", "Unique-attendee capacity", 1000, 4000, 50, "int"],
    ["daily_cap", "Daily distinct visitors cap", 800, 3000, 50, "int"],
    ["total_budget_inr", "Total marketing budget (₹)", 150000, 500000, 5000, "inr"],
    ["bau_budget_inr", "BAU continuation (₹)", 0, 150000, 1000, "inr"],
    ["bets_budget_inr", "Growth bets budget (₹)", 0, 150000, 1000, "inr"]]],
];
const simReqKey = (k) => (k === "total_budget_inr" ? "total_budget_override_inr" : k);
async function renderSimulator() {
  if (!S.simPreset) S.simPreset = S.scenario || "base";
  $$("#presetSeg button").forEach((b) => b.classList.toggle("active", b.dataset.p === S.simPreset));
  if (!S.simInputs) {
    const base = await api("/api/simulate", { method: "POST", body: { preset: S.simPreset, as_of: S.snap } });
    S.simInputs = { ...base.inputs }; S.simDirty = false;
    buildSimControls(); showSim(base);
  } else { await runSim(); }
}
function buildSimControls() {
  const v = S.simInputs;
  $("#simControls").innerHTML = `<div class="xs muted" style="margin-bottom:10px">Starting point: <b>${num(v.starting_confirmed)}</b> confirmed and <b>${inr(v.already_spent_inr)}</b> spent as of ${dlabel(S.snap)} ${tag("baseline_actual")}. All sliders are planning assumptions.</div>` +
    SIM_CTLS.map(([g, items]) => `<div class="ctl-group"><h3>${g}</h3>${items.map(([k, l, min, max, step, kind]) => {
      const val = v[k]; const disp = kind === "pct" ? Math.round(val * 100) : val;
      return `<div class="slider"><label for="s_${k}">${l}<span>${kind === "pct" ? "%" : kind === "inr" ? "₹" : ""}</span></label>
        <input type="range" id="s_${k}" data-k="${k}" min="${kind === "pct" ? min * 100 : min}" max="${kind === "pct" ? max * 100 : max}" step="${kind === "pct" ? step * 100 : step}" value="${disp}">
        <input type="number" class="input" data-k="${k}" data-num value="${disp}" aria-label="${l}"></div>`;
    }).join("")}</div>`).join("") +
    `<div class="toolbar mt"><button class="btn sm" id="simReset">Reset to preset</button><span class="xs muted" id="simState"></span></div>`;
  $$("#simControls [data-k]").forEach((el) => el.addEventListener("input", () => {
    const k = el.dataset.k; const kind = SIM_CTLS.flatMap((g) => g[1]).find((x) => x[0] === k)[5];
    let val = Number(el.value); if (Number.isNaN(val)) return;
    $$(`#simControls [data-k="${k}"]`).forEach((o) => { if (o !== el) o.value = el.value; });
    S.simInputs[k] = kind === "pct" ? val / 100 : val; S.simDirty = true; $("#simState").textContent = "Modified — not saved";
    clearTimeout(S.simTimer); S.simTimer = setTimeout(runSim, 220);
  }));
  $("#simReset").addEventListener("click", () => { S.simInputs = null; renderPage("simulator"); });
}
async function runSim() {
  const body = { preset: S.simPreset, as_of: S.snap };
  SIM_CTLS.flatMap((g) => g[1]).forEach(([k]) => { body[simReqKey(k)] = S.simInputs[k]; });
  try { showSim(await api("/api/simulate", { method: "POST", body })); }
  catch (e) { $("#simChecks").innerHTML = `<div class="warn-item critical">${esc(e.message)}</div>`; }
}
function showSim(r) {
  const x = r.results, i = r.inputs;
  $("#simHero").innerHTML = `
    <div class="rh main"><div class="k-label">Projected unique attendees ${tag("projection")}</div><div class="k-value">${num(x.projected_unique_attendees)}</div><div class="k-sub">${x.capacity_constrained ? `capped · ${num(x.uncapped_attendees)} uncapped` : `${pct(x.capacity_utilization_pct)} of capacity`}</div></div>
    <div class="rh"><div class="k-label">vs no new bets</div><div class="k-value">${sign(x.delta_vs_no_new_bets)}</div><div class="k-sub">reference ${num(x.no_new_bets_reference)} · goal ${sign(x.delta_vs_revised_target)}</div></div>
    <div class="rh"><div class="k-label">Budget headroom</div><div class="k-value" style="color:${x.budget_feasible ? "var(--navy)" : "var(--bad)"}">${inr(x.budget_headroom_inr)}</div><div class="k-sub">committed ${inr(x.total_committed_spend_inr)} of ${inr(i.total_budget_inr)}</div></div>
    <div class="rh"><div class="k-label">Blended CPA</div><div class="k-value">${inr(x.projected_blended_cpa_inr)}</div><div class="k-sub">bets incremental ${inr(x.incremental_cpa_of_bets_inr)}</div></div>`;
  const nb = x.no_new_bets_reference, unc = x.uncapped_attendees, fin = x.projected_unique_attendees;
  chart("bridgeChart", {
    type: "bar",
    data: { labels: ["No new bets", "Scenario uplift", "Uncapped", "Capacity", "Projection"],
      datasets: [{ data: [[0, nb], [Math.min(nb, unc), Math.max(nb, unc)], [0, unc], [Math.min(fin, unc), Math.max(fin, unc)], [0, fin]],
        backgroundColor: ["#B9D3EE", unc >= nb ? COLORS.accent : COLORS.bad, "#D5E5F6", unc > fin ? "#F2C9C4" : "#EEF3F9", COLORS.fill], borderRadius: 4 }] },
    options: { plugins: { legend: { display: false }, tooltip: { callbacks: { label: (c) => { const [a, b] = c.raw; const lbls = [nb, unc - nb, unc, fin - unc, fin]; return num(lbls[c.dataIndex]); } } } },
      scales: { y: gridScale({ min: Math.max(0, Math.floor(Math.min(nb, fin) * 0.7 / 100) * 100) }), x: gridScale({ grid: { display: false } }) } },
  });
  const w = r.warnings;
  $("#simChecks").innerHTML = `<div class="progress-list">
      <div class="pg-row"><div class="pg-top"><span>Budget committed</span><span><b>${inr(x.total_committed_spend_inr)}</b> / ${inr(i.total_budget_inr)}</span></div><div class="pg-track"><div class="pg-fill" style="width:${Math.min(100, x.total_committed_spend_inr / i.total_budget_inr * 100)}%;${x.budget_feasible ? "" : "background:var(--bad)"}"></div></div></div>
      <div class="pg-row"><div class="pg-top"><span>Unique capacity</span><span><b>${num(x.uncapped_attendees)}</b> demand / ${num(i.capacity_cap)}</span></div><div class="pg-track"><div class="pg-fill proj" style="width:${Math.min(100, x.uncapped_attendees / i.capacity_cap * 100)}%"></div></div></div>
      <div class="pg-row"><div class="pg-top"><span>Peak day (historical Day-1 share)</span><span><b>${num(x.estimated_peak_day_visitors)}</b> / ${num(i.daily_cap)}</span></div><div class="pg-track"><div class="pg-fill proj" style="width:${Math.min(100, x.estimated_peak_day_visitors / i.daily_cap * 100)}%"></div></div></div>
    </div><div class="warn-list mt">${w.length ? w.map((m) => `<div class="warn-item ${m.level}">${esc(m.message)}</div>`).join("") : `<div class="ok-item">All feasibility checks pass for this scenario.</div>`}</div>`;
  const cb = r.cohort_breakdown;
  $("#cohortSub").textContent = `${num(r.funnel.new_identified)} new identified → ${num(r.funnel.cumulative_registrations)} cumulative registrations`;
  $("#simCohorts").innerHTML = `<div class="table-wrap"><table class="tbl"><tbody>
    <tr><td>Retained (${num(i.starting_confirmed)} × ${pct(i.existing_retain_rate * 100, 0)})</td><td class="num">${num(cb.retained_confirmed)}</td></tr>
    <tr><td>Interested/waitlisted recovered</td><td class="num">${num(cb.recovered_confirmed)}</td></tr>
    <tr><td>Existing unregistered (${num(i.existing_unreg_converted)} × ${pct(i.existing_confirm_rate * 100, 0)})</td><td class="num">${num(cb.existing_unreg_confirmed)}</td></tr>
    <tr><td>New BAU (${num(i.new_bau_people)} × ${pct(i.new_reg_rate * 100, 0)} × ${pct(i.bau_confirm_rate * 100, 0)})</td><td class="num">${num(cb.new_bau_confirmed)}</td></tr>
    <tr><td>New from bets (${num(i.new_bets_people)} × ${pct(i.new_reg_rate * 100, 0)} × ${pct(i.bets_confirm_rate * 100, 0)})</td><td class="num">${num(cb.new_bets_confirmed)}</td></tr>
    <tr><td><b>Projected confirmations</b></td><td class="num"><b>${num(x.projected_confirmations)}</b></td></tr>
    <tr><td>× ${pct(i.show_up_rate * 100, 0)} show-up + ${num(i.walk_ins)} walk-ins${x.capacity_constrained ? `, capped at ${num(i.capacity_cap)}` : ""}</td><td class="num"><b>${num(x.projected_unique_attendees)}</b> attendees</td></tr></tbody></table></div>`;
  const bets = r.bet_breakdown;
  $("#simBets").innerHTML = bets.length && (r.preset_used === "base" || r.preset_used === "custom") ? `<div class="table-wrap"><table class="tbl compact"><thead><tr><th>Initiative</th><th class="num">Budget</th><th class="num">+Att.</th><th class="num">CPA</th></tr></thead><tbody>
    ${bets.map((b) => `<tr><td><span class="name">${esc(b.campaign_name)}</span> ${b.included ? "" : pill("paused", "excluded")}</td><td class="num">${inr(b.planned_budget_inr)}</td><td class="num">${num(b.modelled_incremental_attendees)}</td><td class="num">${inr(b.marginal_cpa_inr)}</td></tr>`).join("")}</tbody></table></div>`
    : `<div class="empty">Per-initiative attribution applies to the Base (live portfolio) scenario. ${r.preset_used === "stretch" ? "Stretch uses fixed higher-ambition assumptions." : ""}</div>`;
  $("#simLimits").textContent = r.limitations.join(" ");
}

/* ------------------------------------------------------------------ EXECUTION */
async function renderExecution() {
  $$("#execTabs button").forEach((b) => b.classList.toggle("active", b.dataset.t === S.execTab));
  $("#exec-tasks").classList.toggle("hidden", S.execTab !== "tasks");
  $("#exec-experiments").classList.toggle("hidden", S.execTab !== "experiments");
  await loadTeam();
  if (!S.campaigns.length) S.campaigns = (await api(`/api/campaigns?${q()}`)).campaigns;
  if (S.execTab === "tasks") await renderTasks(); else await renderExperiments();
  syncControls();
}
async function renderTasks() {
  const fo = $("#fOwner"), fc = $("#fCampaign");
  if (fo.options.length <= 1) fo.innerHTML = `<option value="">All owners</option>` + S.team.map((m) => `<option value="${m.owner_id}">${esc(m.owner_name)}</option>`).join("");
  const cur = fc.value;
  fc.innerHTML = `<option value="">All campaigns</option><option value="GENERAL">General</option>` + S.campaigns.map((c) => `<option value="${c.campaign_id}">${esc(c.campaign_id)} · ${esc(c.campaign_name)}</option>`).join("");
  fc.value = cur;
  const params = new URLSearchParams(); if (fo.value) params.set("owner_id", fo.value); if (fc.value) params.set("campaign_id", fc.value);
  const data = await api(`/api/tasks?${params}`);
  const when = $("#fWhen").value;
  const tasks = data.tasks.filter((t) => !when || (when === "overdue" ? t.is_overdue : t.is_upcoming));
  const sm = data.summary;
  $("#taskStats").innerHTML = `<div class="stat"><b>${sm.total - sm.done}</b><span>Open</span></div><div class="stat ${sm.overdue ? "bad" : ""}"><b>${sm.overdue}</b><span>Overdue at ${dshort(data.snapshot_date)}</span></div>
    <div class="stat"><b>${sm.upcoming_7d}</b><span>Due in 7 days</span></div><div class="stat"><b>${pct(sm.completion_pct, 0)}</b><span>Completed</span></div>`;
  const cols = [["todo", "To do"], ["in_progress", "In progress"], ["blocked", "Blocked"], ["done", "Done"]];
  const cname = (id) => (id === "GENERAL" ? "General" : (S.campaigns.find((c) => c.campaign_id === id) || {}).campaign_name || id);
  $("#board").innerHTML = cols.map(([st, label]) => {
    const list = tasks.filter((t) => t.status === st);
    return `<div class="col"><h3><span>${label}</span><span>${list.length}</span></h3>${list.map((t) => `<div class="task ${t.is_overdue ? "overdue" : t.is_upcoming ? "upcoming" : ""}" data-task="${t.id}">
      <div class="t-title">${esc(t.title)}</div>
      <div class="t-meta"><span>${esc(t.campaign_id)} · ${esc(cname(t.campaign_id))}</span>${t.source === "ai_confirmed" ? `<span class="src-ai">AI-confirmed</span>` : ""}</div>
      <div class="t-foot"><span class="xs"><b>${esc(t.owner_name)}</b> · ${t.is_overdue ? `<span style="color:var(--bad)">overdue ${dshort(t.due_date)}</span>` : `due ${dshort(t.due_date)}`} · <span class="prio ${t.priority}">${t.priority}</span></span>
      <select data-status="${t.id}" aria-label="Status" ${isLive() ? "" : "disabled"}>${cols.map(([v, l]) => `<option value="${v}" ${v === t.status ? "selected" : ""}>${l}</option>`).join("")}</select></div></div>`).join("") || `<div class="xs muted" style="padding:6px 4px">No tasks</div>`}</div>`;
  }).join("");
  $$("#board [data-status]").forEach((s) => { s.addEventListener("click", (e) => e.stopPropagation()); s.addEventListener("change", async () => {
    try { await api(`/api/tasks/${s.dataset.status}`, { method: "PATCH", body: { status: s.value } }); toast("Status updated"); await bumpRev(); S.stale.add("overview"); renderTasks(); }
    catch (e) { toast(e.message, "error"); renderTasks(); } }); });
  $$("#board [data-task]").forEach((el) => el.addEventListener("click", () => taskModal(data.tasks.find((t) => t.id === Number(el.dataset.task)))));
}
function taskModal(t) {
  const isNew = !t; t = t || { title: "", description: "", campaign_id: "GENERAL", owner_name: "Riya Kapoor", due_date: S.snap, priority: "medium", status: "todo" };
  const camps = [["GENERAL", "General"], ...S.campaigns.map((c) => [c.campaign_id, `${c.campaign_id} · ${c.campaign_name}`])];
  const body = `<div class="form-grid">${fieldHtml("title", "Title", t.title, "text", "required minlength=2 full")}
    ${selectHtml("campaign_id", "Campaign", camps, t.campaign_id)}${selectHtml("owner_name", "Owner", teamOptions(), t.owner_name)}
    ${fieldHtml("due_date", "Deadline", t.due_date, "date", "required")}${selectHtml("priority", "Priority", [["low", "Low"], ["medium", "Medium"], ["high", "High"], ["critical", "Critical"]], t.priority)}
    ${selectHtml("status", "Status", [["todo", "To do"], ["in_progress", "In progress"], ["blocked", "Blocked"], ["done", "Done"]], t.status)}<div class="field"></div>
    <div class="field full"><label for="f_description">Description</label><textarea class="input" id="f_description" name="description" rows="3">${esc(t.description)}</textarea></div></div>
    ${!isNew ? `<div class="xs muted mt">Created ${esc(t.created_at)} · source ${esc(t.source)}</div>` : ""}`;
  const m = openModal({ title: isNew ? "New task" : `Edit task #${t.id}`, body, wide: false, submitLabel: isNew ? "Create task" : "Save",
    onSubmit: async (fd) => {
      if (!isLive()) throw new Error("Switch to Live mode to edit tasks.");
      const p = Object.fromEntries(["title", "campaign_id", "owner_name", "due_date", "priority", "status", "description"].map((k) => [k, fd.get(k)]));
      if (isNew) await api("/api/tasks", { method: "POST", body: p }); else await api(`/api/tasks/${t.id}`, { method: "PATCH", body: p });
      toast(isNew ? "Task created" : "Task saved"); await bumpRev(); S.stale.add("overview"); S.stale.add("data"); renderTasks();
    } });
  if (!isNew && isLive()) {
    const del = document.createElement("button"); del.type = "button"; del.className = "btn danger"; del.textContent = "Delete"; del.style.marginRight = "auto";
    del.addEventListener("click", async () => { try { await api(`/api/tasks/${t.id}`, { method: "DELETE" }); toast("Task deleted"); m.close(); await bumpRev(); renderTasks(); } catch (e) { toast(e.message, "error"); } });
    $(".modal-foot", m.root).prepend(del);
  }
}
const SHORT_DECISION = { insufficient_evidence: "Insufficient evidence", scale: "Scale", change: "Change", stop: "Stop expansion", not_calculable: "Not calculable" };
async function renderExperiments() {
  const { experiments } = await api("/api/experiments");
  const fmtV = (e, v) => (e.metric_unit === "INR" ? inr(v) : e.metric_unit === "pp" ? `${v} pp` : `${v}%`);
  $("#expGrid").innerHTML = experiments.map((e) => {
    const lo = e.higher_is_better;
    const bands = lo ? [`≥ ${fmtV(e, e.scale_threshold)}`, `${fmtV(e, e.stop_threshold)} to < ${fmtV(e, e.scale_threshold)}`, `< ${fmtV(e, e.stop_threshold)}`]
      : [`≤ ${fmtV(e, e.scale_threshold)}`, `> ${fmtV(e, e.scale_threshold)} to ${fmtV(e, e.stop_threshold)}`, `> ${fmtV(e, e.stop_threshold)}`];
    const perArm = e.min_sample_unit === "people_per_arm";
    const prog = Math.min(100, Math.min(e.treatment_size, perArm ? e.control_size : e.treatment_size) / e.min_sample_size * 100);
    const camp = S.campaigns.find((c) => c.campaign_id === e.campaign_id);
    return `<div class="card exp" data-exp="${e.id}">
      <h3><span>${esc(e.name)}<div class="xs muted" style="font-weight:400">${esc(e.campaign_id)} · ${esc(camp ? camp.campaign_name : "")}</div></span><span title="${esc(e.decision_label)}">${pill(e.decision_code, SHORT_DECISION[e.decision_code] || e.decision_label)}</span></h3>
      <p class="hyp">${esc(e.hypothesis)}</p>
      <div class="xs"><b>Leading indicator:</b> ${esc(e.early_indicator)} <span class="muted">(proxy — not attendance)</span></div>
      <div class="bands"><div class="b-scale"><b>Scale</b>${bands[0]}</div><div class="b-change"><b>Change</b>${bands[1]}</div><div class="b-stop"><b>Stop</b>${bands[2]}</div></div>
      <div class="sample">${esc(e.sample_requirement)} · treatment ${num(e.treatment_size)}${perArm ? ` · control ${num(e.control_size)}` : ""}<div class="bar"><i style="width:${prog}%"></i></div></div>
      <div class="exp-inputs">
        ${perArm ? `<div class="field"><label>Control n</label><input class="input" type="number" min="0" name="control_size" value="${e.control_size}"></div>` : `<div class="field"><label>&nbsp;</label><div class="xs muted" style="padding-top:6px">single-arm gate</div></div>`}
        <div class="field"><label>${perArm ? "Treatment n" : e.min_sample_unit.replace(/_/g, " ")}</label><input class="input" type="number" min="0" name="treatment_size" value="${e.treatment_size}"></div>
        <div class="field"><label>Observed (${esc(e.metric_unit)})</label><input class="input" type="number" step="any" name="observed_value" value="${e.observed_value ?? ""}" placeholder="—"></div>
      </div>
      <div class="field"><label>Status</label><select class="input" name="status">${["planned", "running", "paused", "scaled", "stopped"].map((s) => `<option ${s === e.status ? "selected" : ""}>${s}</option>`).join("")}</select></div>
      <div class="xs"><b>Risk:</b> ${esc(e.biggest_risk)}<br><b>Corrective action:</b> ${esc(e.corrective_action)}</div>
      <input class="input" name="notes" placeholder="Notes" value="${esc(e.notes)}">
      <div class="toolbar"><button class="btn sm primary" data-save-exp="${e.id}" data-write>Save observation</button><button class="btn sm ghost" data-clear-exp="${e.id}" data-write>Clear observed value</button></div></div>`;
  }).join("");
  $$("[data-save-exp]").forEach((b) => b.addEventListener("click", async () => {
    const card = b.closest("[data-exp]"); const val = (n) => { const el = $(`[name=${n}]`, card); return el ? el.value : null; };
    const body = { treatment_size: Number(val("treatment_size") || 0), status: val("status"), notes: val("notes") };
    if (val("control_size") !== null) body.control_size = Number(val("control_size") || 0);
    if (val("observed_value") !== "") body.observed_value = Number(val("observed_value"));
    try { const r = await api(`/api/experiments/${b.dataset.saveExp}`, { method: "PATCH", body }); toast(`Decision: ${r.experiment.decision_label}`); await bumpRev(); S.stale.add("overview"); renderExperiments(); }
    catch (e) { toast(e.message, "error"); }
  }));
  $$("[data-clear-exp]").forEach((b) => b.addEventListener("click", async () => {
    try { await api(`/api/experiments/${b.dataset.clearExp}`, { method: "PATCH", body: { clear_observation: true } }); toast("Observation cleared"); await bumpRev(); renderExperiments(); }
    catch (e) { toast(e.message, "error"); }
  }));
  syncControls();
}

/* ------------------------------------------------------------------ DATA & AUDIT */
async function renderData() {
  const [dq, ws, adj, au, defs] = await Promise.all([api("/api/data-quality"), api("/api/workspace"), api("/api/adjustments"), api("/api/audit?limit=100"), api("/api/definitions")]);
  const d = dq.dataset;
  $("#immutableTag").innerHTML = d.immutable ? pill("pass", "Checksum verified") : pill("fail", "Checksum mismatch");
  $("#provenance").innerHTML = `<dt>File</dt><dd>${esc(d.file)}</dd><dt>Description</dt><dd>${esc(d.description)}</dd>
    <dt>History window</dt><dd>${dlabel(d.history_start)} → ${dlabel(d.history_end)} (${esc(d.timezone)}, ${esc(d.currency)})</dd>
    <dt>SHA-256 (ingested)</dt><dd><code>${esc(d.stored_checksum)}</code></dd><dt>SHA-256 (on disk now)</dt><dd><code>${esc(d.current_checksum || "file missing")}</code></dd>
    <dt>Ingestion</dt><dd>${Object.entries(dq.ingestion_audit).map(([k, v]) => `${k.replace(/_/g, " ")} ${num(v.raw)}→${num(v.deduplicated)}`).join(" · ")}</dd>`;
  $("#wsInfo").innerHTML = `<dt>Mode</dt><dd>${ws.mode === "live" ? pill("active", "Live") : pill("planned", "Baseline (read-only)")}</dd><dt>Revision</dt><dd>${ws.revision}</dd>
    <dt>Snapshot</dt><dd>${dlabel(ws.snapshot_date)}</dd><dt>Active scenario</dt><dd>${esc(ws.active_scenario)}</dd><dt>Recorded changes</dt><dd>${num(ws.change_count)}</dd>
    <dt>Last change</dt><dd>${ws.last_change ? `${esc(ws.last_change.entity_type)} ${esc(ws.last_change.entity_id)} · ${esc(ws.last_change.operation)} by ${esc(ws.last_change.actor)}` : "none — matches baseline"}</dd>`;
  $("#dqSub").textContent = `${dq.summary.passed} of ${dq.summary.total} checks pass · recomputed from immutable source tables`;
  $("#dqTable tbody").innerHTML = dq.checks.map((c) => `<tr><td class="xs muted">${esc(c.group)}</td><td>${esc(c.check)}</td><td class="num">${esc(typeof c.actual === "number" ? num(c.actual, c.actual % 1 ? 1 : 0) : String(c.actual).slice(0, 16))}</td>
    <td class="num">${esc(typeof c.expected === "number" ? num(c.expected, c.expected % 1 ? 1 : 0) : String(c.expected).slice(0, 16))}</td><td>${pill(c.status)}</td><td class="xs muted">${esc(c.rule)}</td></tr>`).join("");
  const deltas = (a) => [["delta_spend_inr", "spend", inr], ["delta_identified", "identified", num], ["delta_registrations", "regs", num], ["delta_confirmed", "confirmed", num], ["delta_attendees", "attendees", num]]
    .filter(([k]) => a[k]).map(([k, l, f]) => `${l} ${a[k] > 0 ? "+" : ""}${f(a[k])}`).join(", ");
  $("#adjTable tbody").innerHTML = adj.adjustments.length ? adj.adjustments.map((a) => `<tr><td>${dlabel(a.effective_date)}</td><td>${esc(a.campaign_id)}</td><td>${esc(deltas(a))}</td><td class="xs">${esc(a.reason)}</td>
    <td class="actions"><button class="btn sm ghost danger" data-del-adj="${a.id}" data-write>Remove</button></td></tr>`).join("") : `<tr><td colspan="5"><div class="empty">No adjustments — figures equal the source workbook.</div></td></tr>`;
  $$("[data-del-adj]").forEach((b) => b.addEventListener("click", async () => {
    try { await api(`/api/adjustments/${b.dataset.delAdj}`, { method: "DELETE" }); toast("Adjustment removed"); await bumpRev(); refreshAll(); } catch (e) { toast(e.message, "error"); } }));
  const desc = (e) => { const nv = e.new_value || {}; const keys = Object.keys(nv).filter((k) => !["description", "objective", "notes"].includes(k)).slice(0, 4);
    return `${esc(e.entity_type)} <span class="id">${esc(e.entity_id)}</span> ${esc(e.operation)}${keys.length ? ` <span class="xs muted">${esc(keys.map((k) => `${k}=${typeof nv[k] === "object" ? "…" : nv[k]}`).join(", "))}</span>` : ""}`; };
  $("#auditTable tbody").innerHTML = au.entries.length ? au.entries.map((e) => `<tr><td class="id">${e.id}</td><td class="xs">${esc(e.created_at.replace("T", " ").replace("Z", ""))}</td><td>${desc(e)}</td>
    <td>${e.actor === "ai_confirmed" ? `<span class="src-ai">AI · confirmed</span>` : esc(e.actor)}</td></tr>`).join("") : `<tr><td colspan="4"><div class="empty">No changes since the last reset.</div></td></tr>`;
  $("#defTable tbody").innerHTML = Object.entries(defs.definitions).map(([k, v]) => `<tr><td class="name">${esc(k.replace(/_/g, " "))}</td><td><div>${esc(v.formula || "")}</div><div class="xs muted">${esc(v.notes || "")}</div></td></tr>`).join("");
  syncControls();
}

/* ------------------------------------------------------------------ AI ANALYST */
const DEMO_PROMPTS = [
  "How is the attendee funnel looking right now?",
  "Where is the biggest bottleneck, and what is the evidence?",
  "Why does that matter for attendance — how much could it be worth?",
  "Compare the no-new-bets, base and stretch scenarios.",
  "We have 734 eligible unregistered people. What should we prioritize?",
  "Create a task for Arjun to investigate this, due 18 March, high priority.",
  "Which colleges do our attendees come from?",
];
function md(text) {
  const lines = esc(text).split(/\r?\n/);
  let html = "", list = null, table = null;
  const inline = (s) => s.replace(/`([^`]+)`/g, "<code>$1</code>").replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>").replace(/(^|[\s(])\*([^*\s][^*]*)\*/g, "$1<i>$2</i>");
  const flush = () => { if (list) { html += `</${list}>`; list = null; } if (table) { html += `<table>${table.join("")}</table>`; table = null; } };
  for (const raw of lines) {
    const l = raw.trim();
    if (/^\|.*\|$/.test(l)) {
      if (/^\|[\s:|-]+\|$/.test(l)) continue;
      if (list) { html += `</${list}>`; list = null; }
      table = table || [];
      const cells = l.slice(1, -1).split("|").map((c) => inline(c.trim()));
      table.push(`<tr>${cells.map((c) => (table.length === 0 ? `<th>${c}</th>` : `<td>${c}</td>`)).join("")}</tr>`);
      continue;
    }
    if (table) { html += `<table>${table.join("")}</table>`; table = null; }
    let m;
    if ((m = l.match(/^#{1,4}\s+(.*)/))) { flush(); html += `<h4>${inline(m[1])}</h4>`; }
    else if ((m = l.match(/^[-*•]\s+(.*)/))) { if (list !== "ul") { flush(); html += "<ul>"; list = "ul"; } html += `<li>${inline(m[1])}</li>`; }
    else if ((m = l.match(/^\d+[.)]\s+(.*)/))) { if (list !== "ol") { flush(); html += "<ol>"; list = "ol"; } html += `<li>${inline(m[1])}</li>`; }
    else if (!l) { flush(); }
    else { if (list) { html += `</${list}>`; list = null; } html += `<p>${inline(l)}</p>`; }
  }
  flush();
  return html;
}
function aiBody() { return $("#aiBody"); }
function scrollAi() { const b = aiBody(); b.scrollTop = b.scrollHeight; }
function addMsg(role, html, cls = "") { const el = document.createElement("div"); el.className = `msg ${role} ${cls}`; el.innerHTML = html; aiBody().appendChild(el); scrollAi(); return el; }
function traceHtml(trace) {
  if (!trace || !trace.length) return "";
  return `<details class="trace"><summary>Data used · ${trace.length} tool call${trace.length > 1 ? "s" : ""}</summary><ul>${trace.map((t) =>
    `<li>${esc(t.tool)}(${esc(Object.entries(t.args || {}).map(([k, v]) => `${k}=${JSON.stringify(v)}`).join(", ").slice(0, 80))}) · ${esc(t.source_type || t.status)} · ${esc(t.snapshot_date || "")}</li>`).join("")}</ul></details>`;
}
function actionCardHtml(a) {
  const p = a.payload || {};
  let rows = "";
  if (a.action_type === "create_task") rows = [["Title", p.title], ["Owner", p.owner_name], ["Campaign", `${p.campaign_id}${p.campaign_name ? " · " + p.campaign_name : ""}`], ["Deadline", dlabel(p.due_date)], ["Priority", p.priority]]
    .map(([k, v]) => `<dt>${k}</dt><dd>${esc(v)}</dd>`).join("");
  else if (a.action_type === "update_campaign") rows = `<dt>Campaign</dt><dd>${esc(p.campaign_id)}</dd>` + Object.entries(p.patch || {}).filter(([k]) => k !== "owner_id")
    .map(([k, v]) => `<dt>${esc(k.replace(/_/g, " "))}</dt><dd>${esc(p.before && p.before[k] !== undefined ? `${p.before[k]} → ${v}` : v)}</dd>`).join("") + (p.reason ? `<dt>Reason</dt><dd>${esc(p.reason)}</dd>` : "");
  else if (a.action_type === "update_task") rows = `<dt>Task</dt><dd>#${esc(p.task_id)}</dd>` + Object.entries(p.patch || {}).filter(([k]) => k !== "owner_id").map(([k, v]) => `<dt>${esc(k.replace(/_/g, " "))}</dt><dd>${esc(v)}</dd>`).join("");
  const st = a.status;
  const foot = st === "pending" ? `<div class="row"><button class="btn sm primary" data-confirm="${a.action_id}">Confirm &amp; save</button><button class="btn sm" data-reject="${a.action_id}">Cancel</button></div>`
    : `<div class="xs">${st === "confirmed" ? "✓ Saved to the workspace" + (a.result && a.result.task_id ? ` (task #${a.result.task_id})` : "") : st === "expired" ? "Expired — the workspace changed before confirmation. Ask again." : "Cancelled — nothing was changed."}</div>`;
  return `<div class="action-card ${st === "confirmed" ? "done" : st === "pending" ? "" : "cancelled"}" data-action="${a.action_id}"><h4>${st === "pending" ? "Staged action · awaiting your confirmation" : "Staged action"}</h4><dl>${rows}</dl>${foot}</div>`;
}
function wireActions(scope) {
  $$("[data-confirm]", scope).forEach((b) => b.addEventListener("click", () => resolveAction(b.dataset.confirm, "confirm")));
  $$("[data-reject]", scope).forEach((b) => b.addEventListener("click", () => resolveAction(b.dataset.reject, "reject")));
}
async function resolveAction(id, verb) {
  const card = $(`[data-action="${id}"]`); $$("button", card).forEach((b) => (b.disabled = true));
  try {
    const r = await api(`/api/actions/${id}/${verb}`, { method: "POST" });
    const { actions } = await api("/api/actions?status=all");
    const a = actions.find((x) => x.action_id === id) || { action_id: id, status: r.status, payload: {}, action_type: "" };
    card.outerHTML = actionCardHtml(a);
    if (verb === "confirm") { toast("Confirmed — saved to the workspace"); S.rev = r.workspace_revision; syncControls(); refreshAll(); }
    else toast("Cancelled — no changes made");
  } catch (e) {
    toast(e.message, "error");
    if (e.status === 409) { const { actions } = await api("/api/actions?status=all"); const a = actions.find((x) => x.action_id === id); if (a) card.outerHTML = actionCardHtml(a); addMsg("error", esc(e.message)); }
    else $$("button", card).forEach((b) => (b.disabled = false));
  }
}
function renderAssistant(m) {
  const el = addMsg("assistant", md(m.content) + traceHtml(m.tool_trace) + (m.pending_action ? actionCardHtml(m.pending_action) : ""));
  wireActions(el);
}
function showSuggestions() {
  if (!S.ai.configured) return;
  const el = addMsg("system", `<div style="margin-bottom:8px">Ask anything about the live workspace. Answers are computed by Python tools on the current snapshot; actions need your confirmation. A guided demo:</div>
    <div class="suggest">${DEMO_PROMPTS.map((p, i) => `<button data-prompt="${esc(p)}"><span class="step">${i + 1}</span>${esc(p)}</button>`).join("")}</div>`);
  $$("[data-prompt]", el).forEach((b) => b.addEventListener("click", () => sendChat(b.dataset.prompt)));
}
async function loadAi() {
  try { const st = await api("/api/ai/status"); S.ai.configured = st.configured; S.ai.model = st.model; } catch (e) { S.ai.configured = false; }
  $("#aiDot").className = `status-dot ${S.ai.configured ? "on" : "off"}`;
  $("#aiDot").title = S.ai.configured ? `Connected · ${S.ai.model}` : "Offline — no API key";
  $("#aiText").disabled = !S.ai.configured; $("#aiSend").disabled = !S.ai.configured;
  $("#aiText").placeholder = S.ai.configured ? "Ask about funnel, campaigns, budget, scenarios…" : "AI Analyst offline — see note above";
  aiBody().innerHTML = "";
  if (!S.ai.configured) {
    addMsg("system", `<b>The AI Analyst is offline</b> because no Gemini API key is configured on the server.<br><br>To enable it, set <code>GEMINI_API_KEY</code> in <code>.env</code> and restart. The dashboard, campaigns, simulator, execution and audit features all work without it — no AI answers are simulated.`);
    return;
  }
  S.conv = storage("vistara_conv") || "default";
  const h = await api(`/api/chat/history?conversation_id=${encodeURIComponent(S.conv)}`);
  if (!h.messages.length) showSuggestions();
  h.messages.forEach((m) => (m.role === "user" ? addMsg("user", esc(m.content)) : renderAssistant(m)));
}
async function sendChat(text) {
  text = (text || "").trim(); if (!text || S.ai.busy) return;
  openAi();
  if (!S.ai.configured) { toast("AI Analyst is offline — configure GEMINI_API_KEY", "error"); return; }
  S.ai.busy = true; $("#aiSend").disabled = true;
  addMsg("user", esc(text)); $("#aiText").value = ""; autoGrow();
  const typing = document.createElement("div"); typing.className = "typing"; typing.innerHTML = "<i></i><i></i><i></i>"; aiBody().appendChild(typing); scrollAi();
  try {
    const r = await api("/api/chat", { method: "POST", body: { message: text, conversation_id: S.conv, as_of: S.snap } });
    typing.remove();
    if (r.status === "ok") {
      renderAssistant({ content: r.reply, tool_trace: r.tool_trace, pending_action: r.pending_actions[0] || null });
      r.pending_actions.slice(1).forEach((a) => { const el = addMsg("assistant", actionCardHtml(a)); wireActions(el); });
    } else addMsg("error", `${r.status === "rate_limited" ? "<b>Rate limited.</b> " : r.status === "not_configured" ? "<b>Offline.</b> " : "<b>AI unavailable.</b> "}${esc(r.reply)}`);
  } catch (e) { typing.remove(); addMsg("error", `<b>Request failed.</b> ${esc(e.message)}`); }
  finally { S.ai.busy = false; $("#aiSend").disabled = !S.ai.configured; }
}
function openAi() { $("#aiPanel").classList.remove("closed"); storage("vistara_ai_open", "1"); }
function closeAi() { $("#aiPanel").classList.add("closed"); storage("vistara_ai_open", "0"); }
function autoGrow() { const t = $("#aiText"); t.style.height = "auto"; t.style.height = Math.min(120, t.scrollHeight) + "px"; }
function wireAsk(scope) { $$("[data-ask]", scope).forEach((b) => { if (b.dataset.wired) return; b.dataset.wired = "1"; b.addEventListener("click", () => sendChat(b.dataset.ask)); }); }

/* ------------------------------------------------------------------ constraints & reset */
async function constraintsModal() {
  const c = await api("/api/constraints"); const ov = await api(`/api/overview?${q()}`);
  const body = `<div class="form-grid">
    ${fieldHtml("total_budget_inr", "Total marketing budget (₹)", c.total_budget_inr ?? ov.targets.baseline_budget_inr, "number", "min=0 step=1000")}
    ${fieldHtml("bau_continuation_budget_inr", "BAU continuation budget (₹)", c.bau_continuation_budget_inr, "number", "min=0 step=1000")}
    ${fieldHtml("unique_capacity_cap", "Unique-attendee capacity", c.unique_capacity_cap, "number", "min=100 step=50")}
    ${fieldHtml("daily_capacity_cap", "Daily distinct visitors cap", c.daily_capacity_cap, "number", "min=100 step=50")}
    ${fieldHtml("unique_visitors_goal", "Attendance goal", c.unique_visitors_goal ?? ov.targets.unique_external_visitors_goal, "number", "min=0")}
    ${fieldHtml("registration_goal", "Registration goal", c.registration_goal ?? ov.targets.registration_goal, "number", "min=0")}</div>
    <div class="xs muted mt">Source plan: ${esc(ov.targets.target_version)} (budget ${inr(ov.targets.baseline_budget_inr)}). Overrides apply in Live mode only and are versioned.</div>`;
  openModal({ title: "Budget, goals & capacity", body, onSubmit: async (fd) => {
    const p = {}; for (const [k, v] of fd.entries()) if (v !== "") p[k] = Number(v);
    await api("/api/constraints", { method: "PATCH", body: p }); toast("Constraints updated"); await bumpRev(); refreshAll();
  } });
}
function resetModal() {
  openModal({ title: "Reset workspace to baseline?", body: `<p>This deletes every workspace edit — campaign changes, new campaigns, logged adjustments, tasks, experiment observations, scenarios, chat history and pending AI actions — and restores the seeded plan for 15 Mar 2025. The original workbook and its source tables are not touched.</p>`,
    submitLabel: "Reset everything", danger: true, onSubmit: async () => {
      await api("/api/reset", { method: "POST" }); storage("vistara_conv", "default"); toast("Workspace restored to baseline");
      await loadWorkspace(); S.simPreset = null; refreshAll(); loadAi();
    } });
}

/* ------------------------------------------------------------------ boot */
function wire() {
  $$("[data-nav]").forEach((b) => b.addEventListener("click", (e) => { e.preventDefault(); go(b.dataset.nav); }));
  window.addEventListener("hashchange", () => go(location.hash.slice(1)));
  $("#snapDate").addEventListener("change", (e) => { if (e.target.value) setWorkspace({ snap: e.target.value }); });
  $$("#quickDates .chip").forEach((b) => b.addEventListener("click", () => setWorkspace({ snap: b.dataset.snap })));
  $$("[data-mode]").forEach((b) => b.addEventListener("click", () => setWorkspace({ mode: b.dataset.mode })));
  $$("#trendGran button").forEach((b) => b.addEventListener("click", () => { S.trendGran = b.dataset.g; $$("#trendGran button").forEach((x) => x.classList.toggle("active", x === b)); renderPage("overview"); }));
  $$("#campFilter button").forEach((b) => b.addEventListener("click", () => { S.campFilter = b.dataset.f; $$("#campFilter button").forEach((x) => x.classList.toggle("active", x === b)); renderPage("campaigns"); }));
  let st; $("#campSearch").addEventListener("input", (e) => { S.campSearch = e.target.value; clearTimeout(st); st = setTimeout(() => renderPage("campaigns"), 200); });
  $("#newCampaign").addEventListener("click", async () => { await loadTeam(); campaignModal(null); });
  $("#editConstraints").addEventListener("click", constraintsModal);
  $$("#presetSeg button").forEach((b) => b.addEventListener("click", () => { S.simPreset = b.dataset.p; S.simInputs = null; renderPage("simulator"); }));
  $("#applyScenario").addEventListener("click", async () => {
    const body = { preset: S.simDirty ? "custom" : S.simPreset, as_of: S.snap };
    if (S.simDirty) SIM_CTLS.flatMap((g) => g[1]).forEach(([k]) => { body[simReqKey(k)] = S.simInputs[k]; });
    else { body.capacity_cap = S.simInputs.capacity_cap; body.daily_cap = S.simInputs.daily_cap; }
    try { const r = await api("/api/scenarios/apply", { method: "POST", body }); S.scenario = r.active_scenario; S.simPreset = r.active_scenario;
      toast(`Scenario “${r.simulation.scenario_label}” saved as the active plan`); await bumpRev(); refreshAll(); }
    catch (e) { toast(e.message, "error"); }
  });
  $$("#execTabs button").forEach((b) => b.addEventListener("click", () => { S.execTab = b.dataset.t; renderPage("execution"); }));
  ["#fOwner", "#fCampaign", "#fWhen"].forEach((s) => $(s).addEventListener("change", renderTasks));
  $("#newTask").addEventListener("click", () => taskModal(null));
  $("#resetBtn").addEventListener("click", resetModal);
  $("#aiToggle").addEventListener("click", () => ($("#aiPanel").classList.contains("closed") ? openAi() : closeAi()));
  $("#aiFab").addEventListener("click", openAi);
  $("#aiClose").addEventListener("click", closeAi);
  $("#aiClear").addEventListener("click", async () => {
    try { await api(`/api/chat/history?conversation_id=${encodeURIComponent(S.conv)}`, { method: "DELETE" }); } catch (e) { /* ignore */ }
    S.conv = `c${Date.now().toString(36)}`; storage("vistara_conv", S.conv); aiBody().innerHTML = ""; showSuggestions();
  });
  $("#aiForm").addEventListener("submit", (e) => { e.preventDefault(); sendChat($("#aiText").value); });
  $("#aiText").addEventListener("input", autoGrow);
  $("#aiText").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); sendChat($("#aiText").value); } });
  wireAsk(document);
}
async function boot() {
  wire();
  const pref = storage("vistara_ai_open");
  if (pref === "0" || (pref === null && window.innerWidth < 1361)) closeAi();
  try { await loadWorkspace(); } catch (e) { toast(e.message, "error"); }
  go(location.hash.slice(1) || "overview");
  loadAi();
}
document.addEventListener("DOMContentLoaded", boot);
