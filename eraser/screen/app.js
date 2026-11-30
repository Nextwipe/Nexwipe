// NexWipe Eraser laptop screen (part 1: shows drives and warnings; there is no erase function).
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

function warnings(list) {
  if (!list.length) return null;
  return el("ul", { class: "warn-list" }, ...list.map((w) =>
    el("li", { class: `w ${w.level}` }, el("span", { class: "lvl" }, LEVEL[w.level] || w.level), el("span", {}, w.text))));
}

function driveCard(d) {
  return el("article", { class: "card", "aria-label": `${d.id} ${d.model || ""}` },
    el("h2", {}, el("span", { class: "id" }, d.id), el("span", {}, d.model || "Model not reported"), el("span", { class: "kind" }, d.kind)),
    el("div", { class: "facts" },
      fact("Size", el("b", {}, gb(d.capacity_bytes))),
      fact("Serial", d.serial ? el("b", {}, d.serial) : el("span", { class: "unknown" }, "not reported")),
      d.firmware ? fact("Firmware", el("b", {}, d.firmware)) : null,
      healthFact(d)),
    warnings(d.warnings || []));
}

function machine(m) {
  const box = $("machine");
  box.replaceChildren();
  const name = [m.manufacturer, m.model].filter(Boolean).join(" ") || "Laptop model not reported";
  box.append(el("span", {}, el("b", {}, name)));
  if (m.memory_kb) box.append(fact("Memory", el("b", {}, `${(m.memory_kb / 1048576).toFixed(1)} GB`)));
  const b = m.battery && m.battery.value;
  if (b && b.charge_pct !== undefined && b.charge_pct !== null)
    box.append(fact("Battery", el("b", {}, `${b.charge_pct}%${b.health_pct ? ` (holds ${b.health_pct}% of new)` : ""}${b.on_mains ? ", charging" : ", not on charger"}`)));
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

$("rescan").addEventListener("click", () => poll(true));
poll(false);
