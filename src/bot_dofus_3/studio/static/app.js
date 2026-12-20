/* Dofus GFX Mapping Studio — trimmed SPA: dashboard + review only. */
"use strict";

const $ = (sel) => document.querySelector(sel);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

async function api(path, opts = {}) {
  const res = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts });
  if (!res.ok) throw new Error(`${res.status}: ${(await res.text().catch(() => "")) || res.statusText}`);
  return res.json();
}

function toast(msg, err = false) {
  const el = $("#toast");
  el.textContent = msg;
  el.classList.toggle("err", err);
  el.hidden = false;
  setTimeout(() => { el.hidden = true; }, 3500);
}

const badge = (status) => `<span class="badge ${esc(status || "UNKNOWN")}">${esc(status || "?")}</span>`;

const store = {
  get(key, fallback) { try { return JSON.parse(localStorage.getItem(key)) ?? fallback; } catch { return fallback; } },
  set(key, value) { localStorage.setItem(key, JSON.stringify(value)); },
};

/* ------------------------------------------------------------------ routing */

const VIEWS = ["dashboard", "viewer", "review"];
const state = { review: { resource: null, region: null, map: null }, viewer: { world: null, resources: [] } };

function route() {
  const hash = location.hash.replace(/^#\/?/, "");
  const [name, query] = hash.split("?");
  const view = VIEWS.includes(name) ? name : "dashboard";
  // The map sits right below the (always-visible) header and fills the viewport.
  document.body.classList.toggle("viewer-mode", view === "viewer");
  document.querySelectorAll("nav a").forEach((a) => a.classList.toggle("active", a.dataset.view === view));
  RENDER[view](new URLSearchParams(query || ""));
}

const RENDER = {};

/* ------------------------------------------------------------------ dashboard */

RENDER.dashboard = async () => {
  const rows = await api("/api/dashboard");
  $("#view").innerHTML = `
    <h1>Resources &amp; confidence</h1>
    <p class="dim">${rows.length} harvest resources · pairs ranked by tier score (bot cells > bot global > human > Dofus Maps > Hungarian)</p>
    <table class="dash">
      <tr><th>Resource</th><th>GFX pairs</th><th>Best confidence</th></tr>
      ${rows.map((r) => `
        <tr>
          <td>${esc(r.name_fr)} <span class="dim">(${r.item_id})</span></td>
          <td>${r.pairs.length ? r.pairs.map((p) => `${badge(p.status)} gfx ${p.gfx_id} · ${p.confidence.toFixed(2)}`).join(" &nbsp; ") : '<span class="dim">no association</span>'}</td>
          <td>${r.pairs.length ? r.pairs[0].confidence.toFixed(2) : "—"}</td>
        </tr>`).join("")}
    </table>`;
};

/* ------------------------------------------------------------------ review */

const GRID_COLS = 14;
const GRID_ROWS = 40;
const GRID_W = 1270;
const GRID_H = 876;

function gridCellCenter(cell_id) {
  const row = Math.floor(cell_id / GRID_COLS);
  const col = cell_id % GRID_COLS;
  const stagger = row % 2;
  return [((col + 0.5 + 0.5 * stagger) / 14.5) * GRID_W, ((row + 1) / 41.0) * GRID_H];
}

function renderGrid(cells, selected_item) {
  const hw = GRID_W / 29;
  const hh = GRID_H / 41;
  const by_cell = Object.fromEntries(cells.map((c) => [c.cell_id, c]));
  const polys = [];
  for (let id = 0; id < GRID_COLS * GRID_ROWS; id++) {
    const [cx, cy] = gridCellCenter(id);
    const c = by_cell[id];
    let fill = "#20242b";
    if (c) {
      if (c.verified) fill = "#2e7d32";
      else if (c.item_id != null) fill = "#c9a227";
      else if (c.farm) fill = "#33506b";
    }
    const sel = c && selected_item != null && c.item_id === selected_item;
    polys.push(
      `<polygon data-cell="${id}" points="${cx},${cy - hh} ${cx + hw},${cy} ${cx},${cy + hh} ${cx - hw},${cy}" ` +
      `fill="${fill}" stroke="${sel ? "#7fd1ff" : "#3a4048"}" stroke-width="${sel ? 2 : 1}"/>`
    );
  }
  return `<svg viewBox="0 0 ${GRID_W} ${GRID_H}" class="review-grid">${polys.join("")}</svg>`;
}

RENDER.review = async (params) => {
  // Opened from a map marker (?resource=<id>&map=<map_id>): pre-select them, then
  // strip the query so later dropdown changes don't re-apply the same values.
  const resParam = params.get("resource");
  const mapParam = params.get("map");
  if (resParam != null || mapParam != null) {
    if (resParam != null) state.review.resource = Number(resParam);
    if (mapParam != null) state.review.map = Number(mapParam);
    history.replaceState(null, "", "#/review");
  }
  const resources = await api("/api/review/resources");
  const regions = await api("/api/review/regions");
  const r = state.review;

  const regionOpts = regions.map((g) => `<option value="${g.area_id}" ${String(r.region) === String(g.area_id) ? "selected" : ""}>${esc(g.name)}</option>`).join("");
  const resOpts = resources.map((x) => `<option value="${x.item_id}" ${r.resource === x.item_id ? "selected" : ""}>${esc(x.name_fr)} (${x.item_id})</option>`).join("");

  let mapsHtml = '<p class="dim">Choose a resource to list its maps.</p>';
  let gridHtml = '<p class="dim">Choose a map to draw the grid.</p>';
  if (r.resource != null) {
    const maps = await api(`/api/review/resources/${r.resource}/maps${r.region != null ? `?region=${r.region}` : ""}`);
    mapsHtml = maps.length
      ? `<select id="review-map">${maps.map((m) => `<option value="${m.map_id}" ${r.map === m.map_id ? "selected" : ""}>[${m.world_map}] (${m.pos_x},${m.pos_y}) · ${esc(m.sub_area || "")} · ${esc(m.region || "")}</option>`).join("")}</select>`
      : '<p class="dim">No maps for this resource' + (r.region != null ? " in this region" : "") + ".</p>";
    if (r.map != null) {
      const data = await api(`/api/review/maps/${r.map}/cells`);
      gridHtml = renderGrid(data.cells, r.resource);
    }
  }

  $("#view").innerHTML = `
    <h1>Harvest review</h1>
    <div class="review-layout">
      <div class="card">
        <h2>Resources <span class="dim">(${resources.length})</span></h2>
        <select id="review-resource" style="width:100%">${resOpts}</select>
      </div>
      <div class="card">
        <h2>Map</h2>
        <label class="dim">Region</label>
        <select id="review-region" style="width:100%"><option value="">All regions</option>${regionOpts}</select>
        <div style="margin-top:8px">${mapsHtml}</div>
        <div style="margin-top:10px">${gridHtml}</div>
        <p class="dim">Green = confirmed gfx · yellow = probable · blue = farm cell. Clicking a cell confirms its gfx = the selected resource, globally.</p>
      </div>
    </div>`;

  $("#review-resource").addEventListener("change", (e) => { r.resource = Number(e.target.value); r.map = null; route(); });
  $("#review-region").addEventListener("change", (e) => { r.region = e.target.value === "" ? null : Number(e.target.value); r.map = null; route(); });
  const mapSel = $("#review-map");
  if (mapSel) mapSel.addEventListener("change", (e) => { r.map = Number(e.target.value); route(); });
  const grid = $("#view .review-grid");
  if (grid) grid.addEventListener("click", async (e) => {
    const poly = e.target.closest("polygon");
    if (!poly || r.resource == null || r.map == null) return;
    const cell_id = Number(poly.dataset.cell);
    const res = resources.find((x) => x.item_id === r.resource);
    await api(`/api/review/maps/${r.map}/cells/${cell_id}/associate`, { method: "POST", body: JSON.stringify({ item_id: r.resource }) });
    toast(`cell ${cell_id} -> ${res ? res.name_fr : r.resource}`);
    route();
  });
};

/* ------------------------------------------------------------------ viewer (dofus-maps tile map) */

const TILE_BASE = "https://dofus-maps.com/tiles";
let tileMap = null;
let markerLayer = null;
const harvestCache = {};

// Replicates dofus-maps' projection: game cell (x,y) -> latlng via the world's
// origin + cell size, unprojected at the world's native zoom (CRS.Simple).
function cellLatLng(world, x, y) {
  return tileMap.unproject(
    [world.originX + (x + 0.5) * world.cellW, world.originY + (y + 0.5) * world.cellH],
    world.maxZoom
  );
}

function initTileMap(world) {
  if (tileMap) tileMap.remove();
  tileMap = L.map("tilemap", { crs: L.CRS.Simple, zoomControl: true, minZoom: 0, maxZoom: world.maxZoom + 1 });
  const bounds = L.latLngBounds(
    tileMap.unproject([0, world.height], world.maxZoom),
    tileMap.unproject([world.width, 0], world.maxZoom)
  );
  L.tileLayer(`${TILE_BASE}/${world.id}/{z}/{x}_{y}.webp`, {
    tileSize: world.tileSize, bounds, maxNativeZoom: world.maxZoom, noWrap: true,
  }).addTo(tileMap);
  tileMap.fitBounds(bounds);
  tileMap.invalidateSize();
  markerLayer = L.layerGroup().addTo(tileMap);
}

async function harvestFor(worldId) {
  if (!harvestCache[worldId]) harvestCache[worldId] = await api(`/api/viewer/harvest/${worldId}`);
  return harvestCache[worldId];
}

async function drawMarkers(world, selected) {
  markerLayer.clearLayers();
  if (!selected.length) return;
  const positions = await harvestFor(world.id);
  const byItem = Object.fromEntries(selected.map((s) => [s.item_id, s]));
  for (const p of positions) {
    const r = byItem[p.itemId];
    if (!r) continue;
    const m = L.marker(cellLatLng(world, p.x, p.y), {
      icon: L.icon({ iconUrl: `/maps/icons/items/${r.icon}.png`, iconSize: [26, 26], iconAnchor: [13, 13] }),
    });
    m.bindTooltip(`${esc(r.name)} ×${p.count} — click to review this map (new tab)`, { direction: "top" });
    m.on("click", async () => {
      try {
        const res = await api(`/api/viewer/map-at?world=${world.id}&x=${p.x}&y=${p.y}`);
        window.open(`/#/review?resource=${p.itemId}&map=${res.map_id}`, "_blank");
      } catch (e) {
        toast(`no map at this spot: ${e.message}`, true);
      }
    });
    markerLayer.addLayer(m);
  }
}

RENDER.viewer = async () => {
  const worlds = await api("/api/viewer/worlds");
  const resources = await api("/api/viewer/resources");
  const v = state.viewer;
  if (!worlds.length) { $("#view").innerHTML = "<p class='dim'>No world metadata (run the fetch script).</p>"; return; }
  if (!worlds.find((w) => w.id === v.world)) v.world = worlds[0].id;
  const world = worlds.find((w) => w.id === v.world);

  const worldOpts = worlds.map((w) => `<option value="${w.id}" ${w.id === v.world ? "selected" : ""}>${esc(w.name)}</option>`).join("");

  // Group resources by job, like dofus-maps' sidebar (collapsible sections with counts).
  const byJob = {};
  for (const r of resources) (byJob[r.job] ??= []).push(r);
  const jobSections = Object.keys(byJob).sort().map((job) => `
    <details class="job-group" ${v.resources.some((x) => x.job === job) ? "open" : ""}>
      <summary><strong>${esc(job)}</strong> <span class="dim">${byJob[job].length} resources</span></summary>
      <div class="job-res">
        ${byJob[job].map((r) => `
          <label class="res-check">
            <input type="checkbox" data-res="${r.item_id}" ${v.resources.some((x) => x.item_id === r.item_id) ? "checked" : ""}>
            <img src="/maps/icons/items/${r.icon}.png" alt="" width="22" height="22" onerror="this.style.display='none'">
            <span class="rname">${esc(r.name)}</span> <span class="dim">lv ${r.level}</span>
          </label>`).join("")}
      </div>
    </details>`).join("");

  $("#view").innerHTML = `
    <div class="viewer-shell">
      <aside class="viewer-side">
        <div class="side-head">Harvest resources <span class="dim">(${resources.length})</span></div>
        <div class="job-list">${jobSections}</div>
      </aside>
      <div id="tilemap" class="tilemap"></div>
      <div class="viewer-world">
        <select id="viewer-world">${worldOpts}</select>
      </div>
    </div>`;

  initTileMap(world);
  await drawMarkers(world, v.resources);

  $("#viewer-world").addEventListener("change", (e) => { v.world = Number(e.target.value); route(); });
  $("#view").querySelectorAll("input[data-res]").forEach((cb) => cb.addEventListener("change", () => {
    const id = Number(cb.dataset.res);
    const res = resources.find((r) => r.item_id === id);
    if (cb.checked) v.resources.push(res); else v.resources = v.resources.filter((x) => x.item_id !== id);
    drawMarkers(world, v.resources);
  }));
};

window.addEventListener("hashchange", route);
route();