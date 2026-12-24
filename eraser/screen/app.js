// NexWipe Eraser laptop screen: shows drives and warnings. Erasing appears only on lab and company sticks (GET /api/erase).
"use strict";
const $ = (id) => document.getElementById(id);
const LEVEL = { block: "BLOCKS ERASURE", warn: "WARNING", info: "INFO" };

function el(tag, attrs, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) e.setAttribute(k, v);
  for (const k of kids) if (k !== null && k !== undefined) e.append(k);   // text via append() is never parsed as HTML
  return e;
}
const gb = (n) => (n ? `${Math.round(n / 1e9)} GB` : "size unknown");
const fact = (label, value) => el("span", {}, `${label}: `, value);
const unknownSpan = (u) => el("span", { class: "unknown" }, `unknown (${u.unknown})`);

function healthFact(d) {
  const h = d.health;
  if (!h) return null;
  if (h.value === null) return fact("Health", unknownSpan(h));
  const v = h.value, parts = [];
  const verdict = v.health_passed === true ? el("b", { class: "ok" }, "passed")
    : v.health_passed === false ? el("b", { class: "bad" }, "FAILED") : el("b", {}, "no verdict");
  if (v.percent_used !== undefined) parts.push(`${v.percent_used}% worn`);
  if (v.available_spare_pct !== undefined) parts.push(`${v.available_spare_pct}% spare`);
  if (v.remapped !== undefined) parts.push(`${v.remapped} replaced sectors`);
  if (v.temperature_c !== undefined) parts.push(`${v.temperature_c} °C`);
  return fact("Health", el("span", {}, verdict, parts.length ? ` · ${parts.join(" · ")}` : ""));
}

// Plain names of the drive's built-in erase commands; same table in engine/nw_eraser/text_view.py (OWN_ERASE).
const OWN_ERASE = { nf_ude: "NVMe Format (user data)", nf_ce: "NVMe Format (crypto)", san_be: "Sanitize block erase",
  san_ce: "Sanitize crypto erase", san_ow: "Sanitize overwrite", se: "Secure Erase", ese: "Enhanced Secure Erase",
  tcg_ce: "Self-encrypting key change" };

function ownEraseFact(d) {
  const f = d.firmware_support;
  if (!f) return null;
  if (f.value === null) return fact("Own erase commands", unknownSpan(f));
  const have = Object.keys(OWN_ERASE).filter((k) => f.value[k]).map((k) => OWN_ERASE[k]);
  if (!have.length) return fact("Own erase commands", el("b", {}, "none found"));
  return fact("Own erase commands", el("b", {}, have.join(", ") + (f.value.frozen ? " (blocked until a short sleep)" : "")));
}

function warnings(list) {
  if (!list.length) return null;
  return el("ul", { class: "warn-list" }, ...list.map((w) =>
    el("li", { class: `w ${w.level}` }, el("span", { class: "lvl" }, LEVEL[w.level] || w.level), el("span", {}, w.text))));
}

function driveCard(d) {
  drivesById[d.id] = d;
  return el("article", { class: "card", "aria-label": `${d.id} ${d.model || ""}` },
    el("h2", {}, el("span", { class: "id" }, d.id), el("span", {}, d.model || "Model not reported"), el("span", { class: "kind" }, d.kind)),
    el("div", { class: "facts" },
      fact("Size", el("b", {}, gb(d.capacity_bytes))),
      fact("Serial", d.serial ? el("b", {}, d.serial) : el("span", { class: "unknown" }, "not reported")),
      d.firmware ? fact("Firmware", el("b", {}, d.firmware)) : null,
      healthFact(d),
      ownEraseFact(d)),
    warnings(d.warnings || []),
    el("div", { class: "erase-area", id: `ea-${d.id}`, hidden: "" }));
}

const batteryText = (b) =>
  `${b.charge_pct}%${b.health_pct ? ` (holds ${b.health_pct}% of new)` : ""}${b.on_mains ? ", charging" : ", not on charger"}`;

setInterval(async () => {  // the start-up reading goes stale when the charger is plugged in or out
  const shown = $("battery");
  if (!shown) return;
  try {
    const b = (await (await fetch("/api/battery", { cache: "no-store" })).json()).value;
    if (b && b.charge_pct !== undefined && b.charge_pct !== null) shown.textContent = batteryText(b);
  } catch (e) { /* keep the last reading */ }
}, 10000);

function machine(m) {
  const box = $("machine");
  box.replaceChildren();
  const name = [m.manufacturer, m.model].filter(Boolean).join(" ") || "Laptop model not reported";
  box.append(el("span", {}, el("b", {}, name)));
  if (m.memory_kb) box.append(fact("Memory", el("b", {}, `${(m.memory_kb / 1048576).toFixed(1)} GB`)));
  const b = m.battery && m.battery.value;
  if (b && b.charge_pct !== undefined && b.charge_pct !== null)
    box.append(fact("Battery", el("b", { id: "battery" }, batteryText(b))));
  const t = m.tpm && m.tpm.value;
  if (t) box.append(fact("TPM", el("b", {}, t.present ? `yes${t.version ? ` (${t.version}.0)` : ""}` : "none")));
}

function show(state) {
  const drives = $("drives");
  if (state.state === "scanning") {
    $("count").replaceChildren(el("span", { class: "spinner", "aria-hidden": "true" }), "Scanning drives…");
    $("rescan").hidden = true;
    return false;
  }
  $("rescan").hidden = false;
  if (state.state === "error") {
    $("count").textContent = "The drive scan stopped";
    drives.replaceChildren(el("div", { class: "error", role: "alert" }, state.reason));
    return true;
  }
  const r = state.report;
  $("version").textContent = `version ${r.version}`;
  machine(r.machine || {});
  $("machine-warnings").replaceChildren(warnings(r.machine_warnings || []) || "");
  $("count").textContent = r.drives.length ? `Drives: ${r.drives.length}` : "No internal drives found";
  drives.replaceChildren(...(r.drives.length ? r.drives.map(driveCard) : [el("div", { class: "empty" }, "No internal drives found on this laptop.")]));
  const h = r.hidden_removable || [];
  renderErase();
  $("hidden").textContent = h.length ? `Hidden (removable, will not be erased): ${h.map((x) => `${x.model || x.name} ${gb(x.size_bytes)}`).join(", ")}` : "";
  return true;
}

async function poll(rescan) {
  try {
    const res = await fetch(`/api/drives${rescan ? "?rescan=1" : ""}`, { cache: "no-store" });
    if (show(await res.json())) return;
  } catch (e) {
    $("count").textContent = "Waiting for the drive scanner…";
  }
  setTimeout(() => poll(false), 2000);
}

// ---- erasing (lab and company sticks) ------------------------------------------------------------------------------
const drivesById = {};
let erase = { enabled: false }, target = null;
let stick = { can_erase: false };   // company stick: GET /api/link
let reportExists = false;  // after a restart there are no jobs, but the kept report must still open
const pctOf = (j) => (j.total_bytes ? Math.min(100, Math.floor((100 * j.done_bytes) / j.total_bytes)) : 0);

async function post(path, body) {
  const r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json", "X-NexWipe": "1" }, body: JSON.stringify(body) });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || `The engine refused (${r.status}).`);
  return j;
}

function jobView(j) {
  const box = [];
  if (j.state === "done") {
    const r = j.result || {};
    box.push(el("div", { class: "result" }, r.result === "Erased" ? el("b", { class: "ok" }, "Erased") : el("b", { class: "bad" }, "Not erased"),
      ` · ${j.standard}`, r.reason ? ` · ${r.reason}` : ""));
    if (r.level) box.push(el("div", {}, "Level reached: ", el("b", {}, r.level), r.level_note ? ` · ${r.level_note}` : ""));
    if ((r.next_steps || []).length) {
      box.push(el("div", { class: "w warn" }, el("span", { class: "lvl" }, "WHAT TO TRY"),
        el("ol", {}, ...r.next_steps.map((t) => el("li", {}, t)))));
    }
    for (const n of r.notes || []) box.push(el("div", {}, n));
    return box;
  }
  if (j.firmware_running) {   // no Pause / Cancel: stopping a drive's own erase can damage it
    return [el("div", { class: "w block", role: "alert" }, el("span", { class: "lvl" }, "DO NOT SWITCH OFF"), el("span", {}, j.state_text || "")),
      el("progress", { max: "100", value: String(pctOf(j)) })];
  }
  if (j.state_text) return [el("div", { class: "w warn" }, j.state_text)];
  const step = j.steps[j.step] || "";
  box.push(el("div", { class: "row" }, el("b", {}, j.state === "paused" ? "Paused" : "Erasing"),
    `${j.standard} · step ${j.step + 1} of ${j.steps.length}: ${step}${step === "verification" ? "" : ` · ${pctOf(j)}%`}`));
  box.push(el("progress", { max: "100", value: String(step === "verification" ? 100 : pctOf(j)) }));
  const act = (a, label, cls) => {
    const b = el("button", { type: "button", class: cls || "" }, label);
    b.addEventListener("click", () => post(`/api/jobs/${j.id}/${a}`, {}).then(loadErase, (e) => alertLine(j.drive, e.message)));
    return b;
  };
  box.push(el("div", { class: "row" }, j.state === "paused" ? act("resume", "Resume") : act("pause", "Pause"), act("cancel", "Cancel (drive will be Not erased)", "danger-btn")));
  return box;
}

function alertLine(driveId, text) {
  const area = $(`ea-${driveId}`);
  if (area) area.append(el("div", { class: "bad", role: "alert" }, text));
}

function renderErase() {
  document.body.classList.toggle("lab", !!erase.lab_image);
  $("report-btn").hidden = !((erase.jobs || []).length || reportExists);
  if (erase.company) {
    $("badge").textContent = "Preview";
    $("banner").hidden = true;
  } else if (erase.enabled) {
    $("badge").textContent = "LAB BUILD · erases only listed test drives";
    $("banner").textContent = "Lab stick: it can erase only the test drives on its list. Never use it on a customer's laptop.";
  } else if (erase.lab_image) {
    $("badge").textContent = "LAB BUILD · test list empty";
    $("banner").textContent = "Lab stick: its list of test drives is empty or could not be read, so it erases nothing. "
      + "Add the drive's serial to nexwipe-lab-serials.txt on the stick, or restart the laptop.";
  }
  for (const d of Object.values(drivesById)) {
    const area = $(`ea-${d.id}`);
    if (!area) continue;
    area.hidden = !erase.enabled;
    if (!erase.enabled) continue;
    const jobs = (erase.jobs || []).filter((j) => j.serial === d.serial);
    const job = jobs[jobs.length - 1];
    // Redrawn only when something changed: a redraw drops the keyboard focus and can swallow a click.
    const key = JSON.stringify([jobs, erase.interrupted, erase.lab_serials, (erase.blocked || {})[d.id], stick.can_erase]);
    if (area.drawnFor === key) continue;
    area.drawnFor = key;
    const kids = [];
    const busy = job && job.state !== "done";
    if (job) kids.push(...jobView(job));
    const cut = (erase.interrupted || []).find((x) => x.serial === d.serial && x.kind !== "firmware");
    if (cut && !busy) kids.push(el("div", { class: "w warn" }, `A wipe with ${cut.standard} was interrupted at step ${cut.step}. Start the same standard again to continue from that step.`));
    const fwCut = (erase.interrupted || []).find((x) => x.serial === d.serial && x.kind === "firmware");
    if (fwCut && !busy) {
      kids.push(el("div", { class: "w warn" }, `Power was lost while this drive was erasing itself (${fwCut.command}). Result: Not erased. Start the erase again.`
        + ((d.interface || "").startsWith("sata") ? ` The drive may be locked with password NexWipe; starting the erase again unlocks it first.` : "")));
    }
    if (!busy && erase.company) kids.push(...companyActions(d, job, cut));
    else if (!busy) {
      if ((erase.lab_serials || []).includes(d.serial)) {
        const b = el("button", { type: "button", class: "danger-btn" }, job ? "Erase again…" : "Erase…");
        b.addEventListener("click", () => openConfirm(d, cut));
        kids.push(el("div", { class: "row" }, b));
      } else kids.push(el("div", { class: "unknown" }, "Not on this lab stick's list of test drives, so it cannot be erased."));
    }
    area.replaceChildren(...kids);
  }
}

function companyActions(d, job, cut) {
  const why = (erase.blocked || {})[d.id];
  if (why) return [el("div", { class: "w warn" }, el("span", { class: "lvl" }, "CANNOT ERASE"), el("span", {}, why))];
  const b = el("button", stick.can_erase ? { type: "button", class: "danger-btn" } : { type: "button" },
    stick.can_erase ? (job ? "Erase again…" : "Erase…") : "Practice (erases nothing)…");
  b.addEventListener("click", () => (stick.can_erase ? openConfirm(d, cut) : practice(d)));
  return [el("div", { class: "row" }, b, stick.can_erase ? null : el("span", { class: "unknown" }, "No erasing until this stick is ready (see the top of the screen)."))];
}

const dryText = (r) => `Would run on ${r.device}: ${r.steps.join(" → ")} · check ${r.verify_pct}%`
  + (r.command ? ` · drive's own command: ${r.command}` : "") + ". Nothing was erased.";

async function practice(d) {
  $("practice-out").textContent = "";
  $("practice").showModal();
  try {
    const r = await post("/api/erase", { drive: d.id, serial: d.serial, standard: erase.default_standard, verify_pct: erase.default_verify_pct, dry_run: true });
    $("practice-out").textContent = `${d.model || "Model not reported"} · serial ${d.serial}. ${dryText(r)}`;
  } catch (e) {
    $("practice-out").textContent = e.message;
  }
}
$("practice-close").addEventListener("click", () => $("practice").close());

function showSteps() {
  const key = $("std").value;
  const forDrive = target && (erase.steps_for || {})[target.id];
  const s = (erase.standards || []).find((x) => x.key === key);
  const steps = (forDrive && forDrive[key]) || (s && s.steps);
  $("steps").textContent = steps ? `Steps: ${steps.join(" → ")}` : "";
  $("dry-out").textContent = "";
  const isMethod = (erase.methods || []).some((m) => m.key === key);
  $("pct").min = isMethod ? "10" : "1";   // methods always check at least 10% (the engine enforces it too)
  if (isMethod && Number($("pct").value) < 10) $("pct").value = "10";
}

function openConfirm(d, cut) {
  target = d;
  $("target").textContent = `${d.id} · ${d.model || "Model not reported"} · serial ${d.serial} · ${gb(d.capacity_bytes)}`;
  const avail = (erase.available || {})[d.id] || {};
  const fw = (erase.methods || []).filter((m) => avail[m.key] === null)
    .map((m) => el("option", { value: m.key }, `${m.name} · includes the drive's own erase command`));
  $("std").replaceChildren(...(erase.standards || []).map((s) => el("option", { value: s.key }, s.name)), ...fw);
  const byName = cut && (erase.standards || []).find((s) => s.key === cut.standard);
  $("std").value = byName ? byName.key : erase.default_standard;
  $("pct").value = erase.default_verify_pct;
  $("typed").value = "";
  $("yes").disabled = true;
  $("confirm-error").textContent = "";
  showSteps();
  $("confirm").showModal();
  $("typed").focus();
}

$("std").addEventListener("change", showSteps);
$("dry").addEventListener("click", async () => {
  try {
    const r = await post("/api/erase", { drive: target.id, serial: target.serial, standard: $("std").value, verify_pct: Number($("pct").value), dry_run: true });
    $("dry-out").textContent = dryText(r);
  } catch (e) {
    $("dry-out").textContent = e.message;
  }
});
$("typed").addEventListener("input", () => { $("yes").disabled = $("typed").value !== "ERASE"; });
$("no").addEventListener("click", () => $("confirm").close());
$("yes").addEventListener("click", async () => {
  try {
    await post("/api/erase", { drive: target.id, serial: target.serial, standard: $("std").value, verify_pct: Number($("pct").value), confirm: $("typed").value });
    $("confirm").close();
    loadErase();
  } catch (e) {
    $("confirm-error").textContent = e.message;
  }
});

// ---- company stick: status bar and Wi-Fi ------------------------------------------------------------------
const setText = (id, text) => { if ($(id).textContent !== text) $(id).textContent = text; };   // unchanged = not announced again

function renderStick() {
  $("stick").hidden = false;
  $("stick").className = `stick tone-${stick.tone || "wait"}`;
  setText("stick-title", stick.title || "Starting…");
  setText("stick-help", stick.help || "");
  const net = stick.network;
  setText("stick-more", [stick.org_name, stick.code ? `stick ${stick.code}` : "",
    net ? (net.kind === "wifi" ? `Wi-Fi ${net.name}` : "network cable") : "offline"].filter(Boolean).join(" · "));
  $("stick-code").hidden = stick.state !== "waiting";
  setText("stick-code", stick.code || "");
}

async function findWifi() {
  const list = $("wifi-list");
  list.replaceChildren(el("p", { class: "unknown" }, "Searching…"));
  let r = { networks: [] };
  try { r = await (await fetch("/api/wifi", { cache: "no-store" })).json(); } catch (e) { /* shown as none found */ }
  const rows = (r.networks || []).map((n) => {
    const b = el("button", { type: "button" }, n.ssid, el("span", { class: "unknown" }, ` ${n.signal}%${n.secure ? "" : " · open"}`));
    if (n.enterprise) { b.disabled = true; b.append(" · needs a user name, not supported"); }
    b.addEventListener("click", () => { $("ssid").value = n.ssid; $("psk").focus(); });
    return b;
  });
  list.replaceChildren(...(rows.length ? rows : [el("p", { class: "unknown" }, r.message || "No Wi-Fi found. You can type the name below, or use a cable.")]));
}

$("wifi-btn").addEventListener("click", () => {
  $("wifi-error").textContent = "";
  $("wifi").showModal();
  $("ssid").focus();
  findWifi();
});
$("wifi-again").addEventListener("click", findWifi);
$("wifi-close").addEventListener("click", () => $("wifi").close());
$("wifi").addEventListener("close", () => { $("psk").value = ""; showPassword(false); });
function showPassword(on) {
  $("psk").type = on ? "text" : "password";
  $("psk-show").setAttribute("aria-pressed", String(on));
}
$("psk-show").addEventListener("click", () => showPassword($("psk").type === "password"));
$("wifi-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  $("wifi-error").textContent = "";
  $("wifi-join").disabled = true;
  $("wifi-join").textContent = "Connecting…";
  try {
    const r = await post("/api/wifi", { ssid: $("ssid").value, password: $("psk").value });
    if (r.ok) $("wifi").close(); else $("wifi-error").textContent = r.message;
  } catch (e) {
    $("wifi-error").textContent = e.message;
  }
  $("wifi-join").disabled = false;
  $("wifi-join").textContent = "Connect";
});

async function loadErase() {
  try {
    erase = await (await fetch("/api/erase", { cache: "no-store" })).json();
    if (erase.company) {
      stick = await (await fetch("/api/link", { cache: "no-store" })).json();
      renderStick();
    }
  } catch (e) {
    return;
  }
  renderErase();
}

$("rescan").addEventListener("click", () => poll(true));
$("report-btn").addEventListener("click", async () => {
  let st = { exists: false };
  try { st = await (await fetch("/api/report", { cache: "no-store" })).json(); } catch (e) { /* shown below */ }
  $("report-saved").className = st.error ? "bad" : "";
  $("report-saved").textContent = !st.exists ? "No report yet: it is written when a drive starts erasing."
    : st.error ? st.error : st.saved_to ? `Saved to the stick: ${st.saved_to}`
    : "Report kept on the stick (not changed since the stick started).";
  $("report-frame").src = st.exists ? "/report" : "about:blank";
  $("report").showModal();
});
$("report-back").addEventListener("click", () => $("report").close());
poll(false);
fetch("/api/report", { cache: "no-store" }).then((r) => r.json()).then((st) => { reportExists = !!st.exists; renderErase(); }, () => {});
loadErase().then(() => { if (erase.lab_image || erase.company) setInterval(loadErase, 1500); });
