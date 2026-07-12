// Offline phone viewer (REQ-048). Vanilla JS, no framework, no network after load.
"use strict";

let DATA = null;
const view = document.getElementById("view");

const esc = (s) =>
  String(s == null ? "" : s).replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

// Render the small Markdown subset the plant stories use (paragraphs,
// ## headings, **bold**, *italic*, [text](url) links). Escapes first, then
// only re-introduces the whitelisted tags, so it is safe. Mirrors the web
// app's garden_inventory/story_md.py so both surfaces match.
const storyMd = (md) => {
  if (!md) return "";
  const inline = (t) =>
    t
      .replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g,
        '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>')
      .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
      .replace(/(^|[^*])\*([^*]+)\*(?!\*)/g, "$1<em>$2</em>");
  return md.trim().split(/\n\s*\n/).map((block) => {
    block = block.trim();
    const h = block.match(/^(#{1,6})\s+(.*)$/);
    if (h) {
      const lvl = Math.min(h[1].length + 2, 6);
      return `<h${lvl}>${inline(esc(h[2]))}</h${lvl}>`;
    }
    return "<p>" + block.split("\n").map((ln) => inline(esc(ln))).join("<br>") + "</p>";
  }).join("");
};

// A pressed-leaf glyph for the placeholder - suits a herbarium, unlike an emoji.
const LEAF = '<svg viewBox="0 0 24 24" fill="none" aria-hidden="true">' +
  '<path d="M20 4C9 4 4 9 4 20c11 0 16-5 16-16Z" stroke="currentColor" stroke-width="1.5"/>' +
  '<path d="M13 11 4 20M16 8l-3 3M11 13l-1.5 1.5" stroke="currentColor" stroke-width="1.5"/></svg>';

// Build the name from parts (binomial italic, cultivar upright in quotes).
function nameHTML(p) {
  const genus = p.genus ? `<i>${esc(p.genus)}</i>` : "";
  const species = p.species ? ` <i>${esc(p.species)}</i>` : "";
  const cultivar = p.cultivar ? ` '${esc(p.cultivar)}'` : "";
  const built = (genus + species + cultivar).trim();
  return built || esc(p.display_name) || "Unknown";
}

function plantThumb(p) {
  return p.has_image
    ? `<img class="thumb" loading="lazy" src="img/thumb/${p.id}.webp" alt="">`
    : `<div class="ph">${LEAF}</div>`;
}

function tile(n, label, wide) {
  return `<div class="tile${wide ? " wide" : ""}"><div class="n">${esc(n)}</div><div class="l">${esc(label)}</div></div>`;
}

const THREAT = ["NT", "VU", "EN", "CR", "EW", "EX"];

// Pick `n` photographed plants for the home strip. Threatened taxa lead (the
// collection's headline specimens); the remainder are sampled at even strides
// across the alphabetical list so the strip spans A-Z instead of clustering on
// one genus. Deterministic: same data in, same strip out.
function specimenStrip(plants, n) {
  const withImage = plants.filter((p) => p.has_image);
  const threatened = withImage.filter(
    (p) => p.iucn_category && THREAT.includes(p.iucn_category.toUpperCase()));
  const picked = [];
  const seen = new Set();
  const take = (p) => { if (p && !seen.has(p.id)) { seen.add(p.id); picked.push(p); } };

  threatened.slice(0, Math.min(4, Math.floor(n / 2))).forEach(take);

  const rest = withImage.filter((p) => !seen.has(p.id));
  const need = n - picked.length;
  if (need > 0 && rest.length) {
    const stride = rest.length / need;
    for (let i = 0; i < need; i++) take(rest[Math.floor(i * stride)]);
  }
  return picked.slice(0, n);
}

function renderGarden() {
  const c = DATA.collection, m = DATA.metrics, s = DATA.scorecard;

  // Specimen strip: a spread across the whole collection, not the first N
  // alphabetically (which was all A-genus plants). Lead with threatened taxa
  // (the collection's most notable specimens), then sample the rest evenly
  // from A to Z so the strip spans the alphabet. Deterministic per export.
  const shots = specimenStrip(DATA.plants || [], 12);
  const strip = shots.length
    ? `<div class="strip">` + shots.map((p) =>
        `<a href="#/plant/${p.id}"><img loading="lazy" src="img/detail/${p.id}.webp" alt="">` +
        `<span class="cap">${nameHTML(p)}</span></a>`).join("") + `</div>`
    : "";

  const tiles = [
    tile(c.plants, "Specimens", true),
    tile(c.species, "Species"),
    tile(c.genera, "Genera"),
    tile(m.families, "Families"),
    tile(c.cultivars, "Cultivars"),
    tile(c.zones, "Zones"),
  ].join("");

  const metricRows = [
    ["Botanical families", m.families],
    ["Genera", m.genera],
    ["Distinct species", m.species],
    ["Native regions", m.regions],
    ["Species per m²", m.density_per_sqm == null ? "–" : m.density_per_sqm.toFixed(2)],
  ].map(([k, v]) => `<div class="row"><span class="k">${esc(k)}</span><span class="v">${esc(v)}</span></div>`).join("");

  const bench = (s.benchmarks || []).map((b) => {
    const cls = b.met === true ? "met" : b.met === false ? "below" : "";
    return `<div class="row"><span class="k">${esc(b.label)}</span><span class="v ${cls}">${esc(b.value)}</span></div>`;
  }).join("");

  view.innerHTML = `
    ${strip}
    <div class="tiles">${tiles}</div>
    <h2 class="section">Diversity</h2>
    <div class="card">${metricRows}</div>
    ${bench ? `<h2 class="section">Collection scorecard</h2><div class="card">${bench}</div>` : ""}
  `;
}

function renderZones() {
  const zones = DATA.zones || [];
  if (!zones.length) { view.innerHTML = `<div class="empty">No zones.</div>`; return; }
  view.innerHTML = `<div class="list">` + zones.map((z, i) => {
    const cts = z.counts || {};
    const banner = z.has_image
      ? `<img loading="lazy" src="img/zone/${i}.webp" alt="">`
      : `<div class="ph">${LEAF}</div>`;
    return `<a class="zone-card" href="#/zone/${i}">
      <div class="zone-banner">${banner}<div class="label"><div class="zn">${esc(z.name)}</div></div></div>
      <div class="zone-meta">
        <span><b>${esc(cts.plants || 0)}</b> plants</span>
        <span><b>${esc(cts.species || 0)}</b> species</span>
        <span><b>${esc(cts.families || 0)}</b> families</span>
      </div></a>`;
  }).join("") + `</div>`;
}

function plantById(id) { return (DATA.plants || []).find((p) => p.id === id); }

function renderZone(idx) {
  const z = (DATA.zones || [])[idx];
  if (!z) { view.innerHTML = `<div class="empty">Zone not found.</div>`; return; }
  const cts = z.counts || {};
  const rows = (z.plants || []).map((zp) => {
    const p = plantById(zp.id) || zp;
    return `<a class="item" href="#/plant/${p.id}">
      ${plantThumb(p)}
      <div class="body">
        <div class="name">${nameHTML(p)}</div>
        <div class="sub">${esc(p.common_name || p.family || "")}${zp.count ? ` <span class="mono">×${esc(zp.count)}</span>` : ""}</div>
      </div></a>`;
  }).join("");
  view.innerHTML = `
    <a class="back" href="#/zones">← Zones</a>
    <h2 class="title-name">${esc(z.name)}</h2>
    <p class="count-note">${esc(cts.plants || 0)} plants · ${esc(cts.species || 0)} species · ${esc(cts.families || 0)} families</p>
    <div class="list">${rows || `<div class="empty">No plants.</div>`}</div>`;
}

function renderPlants(query) {
  const q = (query || "").trim().toLowerCase();
  let plants = DATA.plants || [];
  if (q) {
    plants = plants.filter((p) =>
      [p.display_name, p.common_name, p.family, p.genus].some(
        (f) => f && f.toLowerCase().includes(q)));
  }
  const rows = plants.map((p) => `<a class="item" href="#/plant/${p.id}">
      ${plantThumb(p)}
      <div class="body">
        <div class="name">${nameHTML(p)}</div>
        <div class="sub">${esc(p.common_name || p.family || "")}</div>
      </div></a>`).join("");
  const total = (DATA.plants || []).length;
  const note = q ? `${plants.length} of ${total} plants` : `${total} plants`;
  view.innerHTML = `
    <input class="search" id="q" type="search" placeholder="Search plants..." value="${esc(query || "")}">
    <div class="count-note">${esc(note)}</div>
    <div class="list">${rows || `<div class="empty">No matches.</div>`}</div>`;
  const input = document.getElementById("q");
  input.addEventListener("input", () => {
    const val = input.value;
    location.hash = val ? `#/plants?q=${encodeURIComponent(val)}` : "#/plants";
  });
  input.focus();
  const end = input.value.length;
  input.setSelectionRange(end, end);
}

// TDWG region codes ship as CONSTANT_CASE; show them Title Cased with spaces.
function regionLabel(code) {
  return String(code).toLowerCase().replace(/_/g, " ")
    .replace(/\b\w/g, (c) => c.toUpperCase());
}

function renderPlant(id) {
  const p = plantById(id);
  if (!p) { view.innerHTML = `<div class="empty">Plant not found.</div>`; return; }
  const img = p.has_image
    ? `<img class="detail-img" src="img/detail/${p.id}.webp" alt="">`
    : `<div class="detail-ph">${LEAF}</div>`;

  const chips = [];
  if (p.iucn_category) {
    const threat = ["NT", "VU", "EN", "CR", "EW", "EX"].includes(p.iucn_category.toUpperCase());
    chips.push(`<span class="chip ${threat ? "threat" : ""}">IUCN ${esc(p.iucn_category)}</span>`);
  }
  if (p.monotypic) chips.push(`<span class="chip mono">Monotypic genus</span>`);

  // Full lineage, herbarium-label style. Only rows we have.
  const lin = [
    ["Order", p.order], ["Family", p.family],
    ["Genus", p.genus ? `<i>${esc(p.genus)}</i>` : null],
    ["Species", p.species ? `<i>${esc(p.species)}</i>` : null],
    ["Cultivar", p.cultivar ? `'${esc(p.cultivar)}'` : null],
  ].filter(([, v]) => v)
    .map(([k, v]) => `<div class="row"><span class="k">${k}</span><span class="v taxon">${k === "Order" || k === "Family" ? esc(v) : v}</span></div>`)
    .join("");

  const regions = (p.native_regions || []).map((r) =>
    `<span class="chip region">${esc(regionLabel(r))}</span>`).join("");

  const zoneRows = (p.zones || []).map((z) =>
    `<div class="row"><span class="k">${esc(z.name)}</span><span class="v">${esc(z.count)}</span></div>`).join("");

  // Notes: the plant note, then any per-sighting notes (with their zone).
  // `esc` then turn newlines into <br> so typed line breaks survive.
  const asText = (s) => esc(s).replace(/\n/g, "<br>");
  let notes = "";
  if (p.notes) notes += `<div class="note story-body">${storyMd(p.notes)}</div>`;
  (p.obs_notes || []).forEach((o) => {
    const where = o.zone ? `<span class="note-where">${esc(o.zone)}</span>` : "";
    notes += `<p class="note obs">${where}${asText(o.note)}</p>`;
  });

  view.innerHTML = `
    <a class="back" href="#/plants">← Plants</a>
    ${img}
    <h2 class="title-name">${nameHTML(p)}</h2>
    ${p.common_name ? `<p class="title-common">${esc(p.common_name)}</p>` : ""}
    ${chips.length ? `<div class="chips">${chips.join("")}</div>` : ""}
    ${notes ? `<h2 class="section">Notes</h2><div class="card notes-card">${notes}</div>` : ""}
    ${lin ? `<h2 class="section">Classification</h2><div class="card">${lin}</div>` : ""}
    ${regions ? `<h2 class="section">Native range</h2><div class="chips">${regions}</div>` : ""}
    ${zoneRows ? `<h2 class="section">Where it grows</h2><div class="card">${zoneRows}</div>` : ""}`;
}

function renderReports() {
  const r = DATA.reports || {};
  const tx = r.taxonomy || {};
  const s = DATA.scorecard || {};

  // Full scorecard table (label, value, target, met status).
  const bench = (s.benchmarks || []).map((b) => {
    const cls = b.met === true ? "met" : b.met === false ? "below" : "";
    const target = b.target && b.target !== "-" ? `<span class="target">target ${esc(b.target)}</span>` : "";
    return `<div class="row"><span class="k">${esc(b.label)}${target}</span>` +
      `<span class="v ${cls}">${esc(b.value)}</span></div>`;
  }).join("");

  // Deepest genera: genera with 2+ species held.
  const deep = (tx.deep_genera || []).map((g) =>
    `<div class="row"><span class="k"><i>${esc(g.label)}</i></span>` +
    `<span class="v taxon">${g.species.map((sp) => `<i>${esc(sp)}</i>`).join(", ")}</span></div>`).join("");

  // Monotypic-genus plants.
  const mono = (tx.monotypic_plants || []).map((p) =>
    `<a class="item" href="#/plant/${p.id}">${plantThumb(p)}` +
    `<div class="body"><div class="name">${nameHTML(p)}</div>` +
    `<div class="sub">${esc(p.common_name || "")}</div></div></a>`).join("");

  // Family coverage by APG IV order.
  const orders = (tx.held_orders || []).map((o) => {
    const cells = o.families.filter((f) => f.count).map((f) =>
      `<span class="fam">${esc(f.label)} <b>${esc(f.count)}</b></span>`).join("");
    return `<div class="order"><div class="on">${esc(o.name)}${o.clade ? ` · ${esc(o.clade)}` : ""}</div>` +
      `<div class="fams">${cells}</div></div>`;
  }).join("");
  const gaps = (tx.gap_orders || []).map((o) => esc(o.name)).join(" · ");

  // Threatened taxa, most-threatened first.
  const threat = (r.threatened || []).map((t) =>
    `<a class="item" href="#/plant/${t.id}">${plantThumb(t)}` +
    `<div class="body"><div class="name">${nameHTML(t)}</div>` +
    `<div class="sub">${esc(t.common_name || "")} <span class="chip threat sm">${esc(t.category)}</span> ${esc(t.category_label)}</div>` +
    `</div></a>`).join("");

  // Native regions: continents reached and the ones absent.
  const regions = (r.regions || []).map((m) => {
    if (m.missing) return "";
    return `<div class="row"><span class="k">${esc(regionLabel(m.label))}</span>` +
      `<span class="v">${esc(m.plants.length)}</span></div>`;
  }).join("");
  const absent = (r.regions || []).filter((m) => m.missing)
    .map((m) => esc(regionLabel(m.label))).join(" · ");

  view.innerHTML = `
    ${bench ? `<h2 class="section">Collection scorecard</h2><div class="card">${bench}</div>` : ""}

    ${threat ? `<h2 class="section">Threatened taxa (${(r.threatened || []).length})</h2>
      <div class="list">${threat}</div>` : ""}

    ${deep ? `<h2 class="section">Deepest genera (${(tx.deep_genera || []).length})</h2>
      <div class="card">${deep}</div>` : ""}

    ${mono ? `<h2 class="section">Monotypic genera (${tx.n_monotypic_genera || 0})</h2>
      <div class="list">${mono}</div>` : ""}

    ${regions ? `<h2 class="section">Native regions</h2><div class="card">${regions}</div>
      ${absent ? `<p class="count-note">Not represented: ${absent}</p>` : ""}` : ""}

    ${orders ? `<h2 class="section">Families by order (${tx.n_families_held || 0})</h2>
      <div class="orders">${orders}</div>
      ${gaps ? `<p class="count-note">Orders not represented: ${gaps}</p>` : ""}` : ""}
  `;
}

function setActiveTab(tab) {
  document.querySelectorAll(".tab").forEach((a) =>
    a.classList.toggle("active", a.dataset.tab === tab));
}

function route() {
  const hash = location.hash || "#/garden";
  const [path, qs] = hash.slice(1).split("?");
  const parts = path.split("/").filter(Boolean);
  const top = parts[0] || "garden";

  if (top === "garden") { setActiveTab("garden"); renderGarden(); }
  else if (top === "zones") { setActiveTab("zones"); renderZones(); }
  else if (top === "zone") { setActiveTab("zones"); renderZone(parseInt(parts[1], 10)); }
  else if (top === "plants") {
    setActiveTab("plants");
    const params = new URLSearchParams(qs || "");
    renderPlants(params.get("q") || "");
  } else if (top === "plant") { setActiveTab("plants"); renderPlant(parseInt(parts[1], 10)); }
  else if (top === "reports") { setActiveTab("reports"); renderReports(); }
  else { setActiveTab("garden"); renderGarden(); }
  window.scrollTo(0, 0);
}

fetch("data.json")
  .then((r) => r.json())
  .then((d) => {
    DATA = d;
    if (d.garden_name) document.getElementById("garden-title").textContent = d.garden_name;
    if (d.generated_at) {
      document.getElementById("generated").textContent = "As of " + d.generated_at.slice(0, 10);
    }
    window.addEventListener("hashchange", route);
    route();
  })
  .catch(() => {
    view.innerHTML = `<div class="empty">Could not load data.json.</div>`;
  });
