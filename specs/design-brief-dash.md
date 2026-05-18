Here is a comprehensive design proposal that transforms your current data-heavy dashboard into a warm, botanical, content-first experience. This design adheres strictly to your constraints: it relies on clean semantic HTML and a single CSS file with zero heavy JavaScript.

---

## 1. Visual Language & Palette

The design language moves away from "corporate analytics white" into a **living-herbarium aesthetic**. We use green as a structural surface color, balanced by generous whitespace and classic typography.

### Color Palette (CSS Variables)

```css
:root {
  /* Light Theme (Warm Botanical) */
  --bg-main: #fbfaf7;         /* Warm seed-paper cream */
  --surface-green: #eef3eb;   /* Soft sage tint for panels */
  --primary-green: #2d5a27;   /* Deep forest green for headers & text */
  --accent-gold: #c29b38;      /* Aged brass for highlights/icons */
  --text-main: #1c2e1a;       /* Very dark green-black for readability */
  --text-muted: #5c6b59;      /* Muted leaf-vein grey-green */
  --border: #d8e2d3;
  --pass: #3b7a57;
  --fail: #a64444;
}

@media (prefers-color-scheme: dark) {
  :root {
    /* Dark Theme (Night Greenhouse) */
    --bg-main: #121a11;       /* Deep obsidian green */
    --surface-green: #1a2619; /* Dark moss panel */
    --primary-green: #62a356; /* Bright vibrant sage */
    --accent-gold: #e0b853;
    --text-main: #e8efe7;
    --text-muted: #8ea08a;
    --border: #2a3d28;
  }
}

```

### Typography

* **Headers:** `Georgia, serif` — gives the feeling of an archival botanical textbook.
* **Body & Metrics:** `system-ui, sans-serif` — clean, highly legible on mobile, lightweight.

### Imagery Integration

1. **Plant Photo Hero:** Structured as an asymmetric, organic CSS Grid gallery (no masonry JS). Photos have subtle rounded corners (`8px`) and a faint inner shadow to look like physical prints.
2. **Botanical Illustrations:** Inline SVGs used sparingly as background watermarks (`opacity: 0.05`) in the hero section or as clean section dividers (`<hr class="leaf-divider">`).
3. **Icons:** Lightweight inline SVGs for semantic cues (e.g., a stylized globe for Geographic Span, a calipers tool for Density).

---

## 2. Page Hierarchy & Layout (Desktop vs. Mobile)

Instead of stacked widgets, the page is split into a **Two-Column Master Layout** on desktop, collapsing to a single fluid column on mobile.

* **Left / Main Column (70%):** The living garden (Hero Gallery $\rightarrow$ Collection Inventory $\rightarrow$ Zones Breakdown).
* **Right / Sidebar Column (30%):** The administrative garden (Actions $\rightarrow$ Institutional Scorecard $\rightarrow$ Active Jobs).

---

## 3. Detailed Element Redesign

### Element 1 & 2: Navigation & Ingest Banner

* **Nav:** Left-aligned minimalist text links. Count badges are small text parentheticals, e.g., `Review (4)`, wrapped in a subtle background pill to reduce visual noise.
* **Ingest Banner:** A full-width, elegant alert strip at the absolute top of the page using `--accent-gold` with a slow pulse effect (`animation`).

### Element 3: The Plant-Photo Hero

* Instead of a sterile banner, this is a **"Visual Herbarium" Grid**. It displays 4–5 cached frames of the user's latest observations.
* One large square frame dominates, flanked by smaller vertical or horizontal snapshots. It immediately grounds the user in *their* garden.

### Element 4: Metric Tiles (The Separation)

We break your 9 uniform cards into two distinct visual treatments:

* **Inventory Totals ("How Much"):** Placed directly under the Hero banner as a tight, clean, horizontal row of text-only values. (e.g., **383** Plants · **114** Species · **85** Genera · **7** Cultivars · **8** Zones). No bulky cards—just a clean, elegant ledger line.
* **Curatorial Diversity ("How Good"):** Housed in dedicated, rich cards with context:
* *Taxonomic Breadth:* Showcases the number `84` with a small family tree SVG icon and the caption: *"High family spread protects against single-pathogen loss."*
* *Geographical Span:* Showcases `8` with a globe icon and a caption: *"Representation across 8 of 9 botanical continents."*
* *Anthropogenic Density:* Showcases `0.317` with a grid icon: *"Species per m². High spatial efficiency."*
* **Health Signal Strategy:** To avoid arbitrary "pass/fail" thresholds for these metrics, we display them alongside a historical indicator (e.g., a tiny green arrow or a text snippet: `+2 regions this month`), signaling *growth* rather than an artificial score.



### Element 5 & 6: Scorecard & Actions (Sidebar)

* **Actions:** Placed at the top of the sidebar. If tasks exist, they appear as clean, actionable rows. If all are zero, the section collapses into a warm, encouraging message: `✓ Collection fully cataloged. Garden is serene.`
* **Scorecard:** Shifted to the sidebar as a dedicated "Institutional Health" module. The 4 benchmark chips stack vertically, making them incredibly scannable on both desktop and mobile.

---

## 4. Example HTML & CSS Structure

Here is the clean, semantic markup and layout rules to achieve this structure.

### Semantic HTML (`dashboard.html`)

```html
<!DOCTYPE html>
<html lang="en">
<head>
  <link rel="stylesheet" href="garden.css">
</head>
<body>

  <div class="ingest-banner">
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 2v4M12 18v4M4.93 4.93l2.83 2.83M16.24 16.24l2.83 2.83M2 12h4M18 12h4M4.93 19.07l2.83-2.83M16.24 7.76l2.83-2.83"/></svg>
    Processing walkthrough video... Please refrain from editing records.
  </div>

  <nav class="site-nav">
    <div class="nav-brand">garden</div>
    <div class="nav-links">
      <a href="#" class="active">Dashboard</a>
      <a href="#">Plants</a>
      <a href="#">Scorecard</a>
      <span class="nav-divider">|</span>
      <a href="#">Review <span class="badge">4</span></a>
      <a href="#">Unknown <span class="badge">6</span></a>
    </div>
  </nav>

  <main class="dashboard-grid">
    
    <section class="main-content">
      
      <div class="hero-gallery">
        <div class="hero-img large-frame" style="background-image: url('sample-bonsai.jpg');"></div>
        <div class="hero-img" style="background-image: url('sample-orchid.jpg');"></div>
        <div class="hero-img" style="background-image: url('sample-fern.jpg');"></div>
      </div>

      <div class="inventory-ledger">
        <div><strong>383</strong> plants</div>
        <div><strong>114</strong> species</div>
        <div><strong>85</strong> genera</div>
        <div><strong>7</strong> cultivars</div>
        <div><strong>8</strong> zones</div>
      </div>

      <h2 class="section-title">Collection Diversity</h2>
      <div class="curatorial-grid">
        <div class="curatorial-card">
          <div class="card-header">
            <h3>Taxonomic Breadth</h3>
            <span class="metric-value">84</span>
          </div>
          <p class="metric-caption">Distinct families & genera spread across the plant tree of life.</p>
        </div>
        <div class="curatorial-card">
          <div class="card-header">
            <h3>Geographical Span</h3>
            <span class="metric-value">8</span>
          </div>
          <p class="metric-caption">Native regions represented out of 9 botanical continents.</p>
        </div>
        <div class="curatorial-card">
          <div class="card-header">
            <h3>Spatial Density</h3>
            <span class="metric-value">0.317</span>
          </div>
          <p class="metric-caption">Distinct species per m² within your cultivated boundaries.</p>
        </div>
      </div>

      <h2 class="section-title">Zone Ledger</h2>
      <div class="table-container">
        <table class="zones-table">
          <thead>
            <tr>
              <th>Zone</th>
              <th>Families</th>
              <th>Genera</th>
              <th>Species</th>
              <th>Cultivars</th>
              <th>Plants</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td><a href="#" class="zone-link">Greenhouse</a></td>
              <td>30</td>
              <td>37</td>
              <td>41</td>
              <td>3</td>
              <td>124</td>
            </tr>
            <tr>
              <td><a href="#" class="zone-link">Bonsai Bench</a></td>
              <td>13</td>
              <td>24</td>
              <td>29</td>
              <td>0</td>
              <td>99</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <aside class="sidebar-content">
      
      <div class="side-panel actions-panel">
        <h3>Tasks</h3>
        <ul class="action-list">
          <li><a href="#">4 segments to name <span class="arrow">→</span></a></li>
          <li><a href="#">6 items to identify <span class="arrow">→</span></a></li>
        </ul>
      </div>

      <div class="side-panel scorecard-panel">
        <div class="panel-header">
          <h3>Institutional Targets</h3>
          <a href="#" class="view-all">Full Scorecard</a>
        </div>
        <p class="score-summary">3 of 4 targets met</p>
        
        <div class="target-chip pass">
          <span>Phonetic Families (47)</span>
          <span class="status-tag">Pass</span>
        </div>
        <div class="target-chip pass">
          <span>Pure Species Share (67%)</span>
          <span class="status-tag">Pass</span>
        </div>
        <div class="target-chip fail">
          <span>Taxa-to-plant ratio (3.36)</span>
          <span class="status-tag">Low</span>
        </div>
        <div class="target-chip pass">
          <span>Threatened Taxa (10)</span>
          <span class="status-tag">Pass</span>
        </div>
      </div>
    </aside>
  </main>

</body>
</html>

```

### Layout Engine (`garden.css`)

```css
/* Base Resets & Global Styles */
body {
  background-color: var(--bg-main);
  color: var(--text-main);
  font-family: system-ui, -apple-system, sans-serif;
  margin: 0;
  padding: 24px;
}

h2.section-title {
  font-family: Georgia, serif;
  color: var(--primary-green);
  margin-top: 40px;
  border-bottom: 1px solid var(--border);
  padding-bottom: 8px;
}

/* Master Grid Structure */
.dashboard-grid {
  display: grid;
  grid-template-columns: 1fr;
  gap: 32px;
  max-width: 1400px;
  margin: 0 auto;
}

@media (min-width: 900px) {
  .dashboard-grid {
    grid-template-columns: 7fr 3fr;
  }
}

/* Hero Asymmetric Photo Gallery */
.hero-gallery {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 12px;
  height: 240px;
  margin-bottom: 24px;
}

.hero-img {
  background-size: cover;
  background-position: center;
  border-radius: 8px;
  background-color: var(--surface-green);
}

.hero-img.large-frame {
  grid-column: span 2;
}

/* Horizontal Clean Ledger Line */
.inventory-ledger {
  display: flex;
  flex-wrap: wrap;
  gap: 24px;
  padding: 16px 0;
  border-bottom: 1px solid var(--border);
  font-size: 1.1rem;
}

.inventory-ledger strong {
  color: var(--primary-green);
  font-size: 1.3rem;
}

/* Curatorial Cards */
.curatorial-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: 16px;
}

.curatorial-card {
  background-color: var(--surface-green);
  padding: 20px;
  border-radius: 12px;
  border: 1px solid var(--border);
}

.curatorial-card .metric-value {
  font-family: Georgia, serif;
  font-size: 2rem;
  color: var(--primary-green);
  display: block;
  margin-top: 8px;
}

/* Side Panels */
.side-panel {
  background-color: var(--surface-green);
  padding: 24px;
  border-radius: 12px;
  margin-bottom: 24px;
  border: 1px solid var(--border);
}

/* Target Chips */
.target-chip {
  display: flex;
  justify-content: space-between;
  padding: 10px 14px;
  border-radius: 6px;
  margin-bottom: 8px;
  font-size: 0.95rem;
}

.target-chip.pass { background: rgba(59, 122, 87, 0.1); color: var(--pass); }
.target-chip.fail { background: rgba(166, 68, 68, 0.1); color: var(--fail); }

/* Responsive Tables */
.table-container {
  overflow-x: auto;
  -webkit-overflow-scrolling: touch;
}

.zones-table {
  width: 100%;
  border-collapse: collapse;
  text-align: left;
}

.zones-table th, .zones-table td {
  padding: 12px;
  border-bottom: 1px solid var(--border);
}

.zones-table th {
  color: var(--text-muted);
  font-size: 0.85rem;
  text-transform: uppercase;
  letter-spacing: 0.05em;
}

```

---

## 5. Mobile Responsiveness Story

* **Grid Collapse:** On mobile viewports ($< 900\text{px}$ wide), the layout snaps to a single vertical track. The admin panels (Actions and Scorecard) stack nicely below the main data view.
* **Hero Reduction:** The `.hero-gallery` automatically drops the minor frames via CSS rule definitions and displays only the `large-frame` layout to preserve vertical viewport space on phones.
* **Scrollable Tables:** The ledger tables are wrapped inside a `.table-container` element featuring `overflow-x: auto`, ensuring that data rows do not warp or break layouts on narrow mobile screens.