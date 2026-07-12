"""Offline phone viewer export (REQ-048, T-81).

Builds a self-contained, installable offline PWA copy of the inventory - a
`viewer/` folder the user opens on an Android phone and adds to the home
screen, browsable with the Spark powered off.

This is a pure read of `garden.db`, `data/frames/`, and `data/uploads/`. It
never writes the database and never runs the pipeline, so the NO RE-INGEST
rule does not gate it.

The numbers in `data.json` are computed from the same helpers the live routes
use (`biodiversity.metrics` / `scorecard` / `zone_counts`, the dashboard's
`_inventory_rows`, the `/plants` query) so the viewer matches the dashboard.
Each plant's snapshot is resolved via `frames.plant_frame_refs` and re-encoded
to two WebP sizes (320 px thumbnail, 800 px detail) for the phone.
"""

from __future__ import annotations

import datetime
import json
import re
import shutil
from pathlib import Path

from garden_inventory import biodiversity, reports
from garden_inventory.config import get_settings
from garden_inventory.db import connect
from garden_inventory.frames import plant_frame_refs, zone_frame_refs
from garden_inventory.models import Plant
from garden_inventory.routes.dashboard import _inventory_rows

_ASSETS_DIR = Path(__file__).parent / "viewer_assets"
_FONTS_DIR = Path(__file__).parent / "static" / "fonts"

# Self-hosted fonts copied into the bundle (same faces as the main app). The
# source filenames are swapped vs their real style - see static/style.css - so
# the map is (bundle name -> source file with the actual style we want).
_FONTS = {
    "fraunces-roman.woff2": "fraunces-variable-italic.woff2",   # Roman master
    "inter-roman.woff2": "inter-variable-italic.woff2",         # Roman master
    "inter-italic.woff2": "inter-variable.woff2",               # Italic master
    "dmmono-roman.woff2": "dmmono-400-italic.woff2",            # Roman master
}

# WebP sizes: long-edge px + quality. Thumbnails feed the lists, detail the
# plant card. WebP saves ~20-25% over JPEG at equal quality (Android renders it).
THUMB_PX, THUMB_Q = 320, 72
DETAIL_PX, DETAIL_Q = 640, 78

# Static assets copied verbatim (sw.js is templated separately).
_VERBATIM_ASSETS = ("index.html", "app.js", "app.css", "manifest.webmanifest")


def _frames_root() -> Path:
    return Path(get_settings().output_dir).parent / "data" / "frames"


def _uploads_root() -> Path:
    return Path(get_settings().output_dir).parent / "data" / "uploads"


def _source_image_for_url(conn, url: str) -> Path | None:
    """Map a snapshot URL from `plant_frame_refs` back to a file on disk.

    Two shapes, matching the live routes:
      /frames/{run}/{ts_ms}      -> data/frames/<run>/glance/frame_<ts>.jpg,
                                    extracted from the source video if absent
                                    (mirrors GET /frames in routes/review.py)
      /observation-photos/{id}   -> the pinned upload file
    Returns None when the source cannot be resolved.
    """
    m = re.match(r"^/frames/(\d+)/(\d+)$", url)
    if m:
        run_id, ts_ms = int(m.group(1)), int(m.group(2))
        cache = _frames_root() / str(run_id) / "glance"
        out = cache / f"frame_{ts_ms:07d}.jpg"
        if out.exists():
            return out
        # Not cached: extract from the source video, as the /frames route does.
        from garden_inventory.routes.review import _video_path_for_run
        from pipeline.plantnet.run import extract_frame_at

        video = _video_path_for_run(conn, run_id)
        if video is None or not video.exists():
            return None
        try:
            extract_frame_at(video, ts_ms / 1000.0, out)
        except Exception:  # noqa: BLE001 - a bad frame just means no image
            return None
        return out if out.exists() else None

    m = re.match(r"^/observation-photos/(\d+)$", url)
    if m:
        row = conn.execute(
            "SELECT file_path FROM observation_photos WHERE id = ?", (int(m.group(1)),)
        ).fetchone()
        if row is None:
            return None
        path = _uploads_root() / "observation_photos" / row["file_path"]
        return path if path.exists() else None

    return None


def _encode_webp(src: Path, dest: Path, long_edge: int, quality: int) -> bool:
    """Re-encode `src` to a WebP at `dest`, downscaled to `long_edge`. False on
    any decode/encode failure."""
    from PIL import Image, ImageOps

    try:
        with Image.open(src) as img:
            img = ImageOps.exif_transpose(img)
            if img.mode not in ("RGB", "L"):
                img = img.convert("RGB")
            w, h = img.size
            longest = max(w, h)
            if longest > long_edge:
                scale = long_edge / longest
                img = img.resize((round(w * scale), round(h * scale)), Image.LANCZOS)
            dest.parent.mkdir(parents=True, exist_ok=True)
            img.save(dest, format="WEBP", quality=quality, method=6)
        return True
    except Exception:  # noqa: BLE001 - a bad source image just yields no image
        return False


def _collection_tiles(rows: list[dict], metrics: dict, n_zones: int) -> dict:
    """The dashboard count tiles, computed the same way dashboard.py does."""
    genera = {r["genus"] for r in rows if r["genus"]}
    plants = sum((r["count"] or 1) for r in rows)
    cultivars = {r["display_name"] for r in rows if r["cultivar"]}
    return {
        "genera": len(genera),
        "species": metrics["species"],
        "cultivars": len(cultivars),
        "plants": plants,
        "zones": n_zones,
    }


def _plant_list(conn) -> list[dict]:
    """Every plant with a live observation - the `/plants` set (T-56), with the
    per-zone counts the detail card shows."""
    plants = []
    for r in conn.execute(
        """
        SELECT p.id, p.genus, p.species, p.cultivar, p.common_name, p.family,
               p.iucn_category, p.native_regions, p.genus_species_count, p.notes,
               (SELECT COUNT(*) FROM plant_observations o
                 WHERE o.plant_id = p.id AND o.status != 'superseded') AS obs_count
        FROM plants p
        """
    ).fetchall():
        if r["obs_count"] == 0:
            continue
        plant = Plant(genus=r["genus"], species=r["species"],
                      cultivar=r["cultivar"], common_name=r["common_name"])
        zones = [
            {"name": z["name"], "count": z["count"]}
            for z in conn.execute(
                "SELECT l.name, i.count FROM inventory_state i "
                "JOIN locations l ON l.id = i.location_id "
                "WHERE i.plant_id = ? ORDER BY l.name",
                (r["id"],),
            ).fetchall()
        ]
        native_regions = json.loads(r["native_regions"]) if r["native_regions"] else []
        # Per-sighting notes across this plant's live observations, with the
        # zone for context. Only observations that actually carry a note.
        obs_notes = [
            {"note": o["notes"], "zone": o["location_name"]}
            for o in conn.execute(
                "SELECT o.notes, l.name AS location_name "
                "FROM plant_observations o "
                "LEFT JOIN locations l ON l.id = o.location_id "
                "WHERE o.plant_id = ? AND o.status != 'superseded' "
                "AND o.notes IS NOT NULL AND o.notes != '' "
                "ORDER BY o.created_at, o.id",
                (r["id"],),
            ).fetchall()
        ]
        plants.append({
            "id": r["id"],
            "display_name": plant.display_name,
            "genus": r["genus"], "species": r["species"], "cultivar": r["cultivar"],
            "common_name": r["common_name"], "family": r["family"],
            # order (APG IV) is derived from the family, matching the web app -
            # there is no order column; the family->order map is the source.
            "order": reports.order_for_family(r["family"]),
            "native_regions": native_regions,
            "monotypic": r["genus_species_count"] == 1,
            "iucn_category": r["iucn_category"],
            "notes": r["notes"] or None,
            "obs_notes": obs_notes,
            "zones": zones,
        })
    plants.sort(key=lambda p: p["display_name"].lower())
    return plants


def _zone_list(rows: list[dict]) -> list[dict]:
    """One entry per zone: name, per-zone counts, and its plant list."""
    zones: dict[int, dict] = {}
    for r in rows:
        z = zones.setdefault(
            r["location_id"],
            {"id": r["location_id"], "name": r["location_name"],
             "rows": [], "plants": []},
        )
        z["rows"].append(r)
        z["plants"].append({"id": r["plant_id"], "count": r["count"]})
    out = []
    for z in zones.values():
        out.append({
            "id": z["id"],
            "name": z["name"],
            "counts": biodiversity.zone_counts(z["rows"]),
            "plants": z["plants"],
        })
    out.sort(key=lambda z: z["name"].lower())
    return out


def _reports_block(rows: list[dict], has_img: dict[int, bool]) -> dict:
    """The analytical reports for the viewer's Reports tab.

    Reuses the shared `reports` module (same functions the web /scorecard,
    /diversity/taxonomy, /diversity/regions, and /scorecard/threatened routes
    use), then slims each referenced plant to what the phone needs and marks
    whether it has a bundled thumbnail.
    """
    def slim(p: dict) -> dict:
        return {
            "id": p["plant_id"],
            "display_name": p["display_name"],
            "genus": p.get("genus"),
            "species": p.get("species"),
            "cultivar": p.get("cultivar"),
            "common_name": p.get("common_name"),
            "has_image": has_img.get(p["plant_id"], False),
        }

    breakdown = reports.taxonomy_breakdown(rows)
    taxonomy = {
        "held_orders": breakdown["held_orders"],
        "gap_orders": [{"name": o["name"], "clade": o["clade"]}
                       for o in breakdown["gap_orders"]],
        "n_families_held": breakdown["n_families_held"],
        "deep_genera": breakdown["deep_genera"],
        "monotypic_plants": [slim(p) for p in breakdown["monotypic_plants"]],
        "n_monotypic_genera": breakdown["n_monotypic_genera"],
    }

    region_members = [
        {"label": m["label"], "missing": m["missing"],
         "plants": [slim(p) for p in m["plants"]]}
        for m in reports.region_groups(rows)
    ]

    threatened = [
        {**t, "id": t["plant_id"], "has_image": has_img.get(t["plant_id"], False)}
        for t in reports.threatened_plants(rows)
    ]

    return {
        "taxonomy": taxonomy,
        "regions": region_members,
        "threatened": threatened,
    }


def _write_icons(dest_dir: Path, icon_source: Path | None = None) -> None:
    """Write the two PWA home-screen icons (192 and 512 px).

    With `icon_source` (a PNG/JPG the user supplies via --icon), that image is
    centre-cropped to a square and used - so the home-screen icon can be a photo
    of the garden or any picture. Otherwise a botanical default is drawn: a
    leaf-and-veins glyph on the brand green, sized to sit safely inside a
    maskable (rounded/circular) mask, so it looks intentional on Android.
    """
    from PIL import Image, ImageDraw, ImageOps

    icons = dest_dir / "icons"
    icons.mkdir(parents=True, exist_ok=True)

    base = None
    if icon_source is not None and icon_source.is_file():
        try:
            with Image.open(icon_source) as im:
                base = ImageOps.exif_transpose(im).convert("RGB")
                base = ImageOps.fit(base, (512, 512), Image.LANCZOS)
        except Exception:  # noqa: BLE001 - a bad icon just falls back to default
            base = None

    for size in (192, 512):
        if base is not None:
            img = base.resize((size, size), Image.LANCZOS)
        else:
            img = Image.new("RGB", (size, size), "#1f3d2b")
            d = ImageDraw.Draw(img)
            cx = size / 2
            # Leaf body: a rounded almond centred, kept within the maskable
            # safe area (~80% of the canvas).
            lw, lh = size * 0.44, size * 0.66
            box = [cx - lw / 2, size * 0.17, cx + lw / 2, size * 0.17 + lh]
            d.ellipse(box, fill="#5a9d63")
            # Midrib + a few side veins.
            vein = max(2, size // 64)
            d.line([(cx, size * 0.22), (cx, size * 0.80)], fill="#1f3d2b", width=vein)
            for t in (0.34, 0.46, 0.58):
                y = size * (0.17 + lh / size * t)
                d.line([(cx, y), (cx - lw * 0.34, y + size * 0.06)],
                       fill="#1f3d2b", width=vein)
                d.line([(cx, y), (cx + lw * 0.34, y + size * 0.06)],
                       fill="#1f3d2b", width=vein)
        img.save(icons / f"icon-{size}.png", format="PNG")


def _copy_fonts(dest_dir: Path) -> list[str]:
    """Copy the self-hosted woff2 faces into the bundle. Returns the relative
    paths for the service-worker precache."""
    fonts = dest_dir / "fonts"
    fonts.mkdir(parents=True, exist_ok=True)
    paths = []
    for bundle_name, source_name in _FONTS.items():
        shutil.copy2(_FONTS_DIR / source_name, fonts / bundle_name)
        paths.append(f"fonts/{bundle_name}")
    return paths


def _write_service_worker(
    dest_dir: Path, core: list[str], images: list[str], stamp: str
) -> None:
    """Fill the sw.js template's cache name, core precache, and image list.

    `core` (shell + data + fonts + icons) is cached atomically - it must all
    succeed. `images` are cached best-effort and individually, so an
    interrupted first load or one bad request does not discard the whole set.
    """
    tmpl = (_ASSETS_DIR / "sw.js").read_text()
    cache_name = f"garden-viewer-{stamp}"
    body = (
        tmpl.replace("__CACHE_NAME__", cache_name)
        .replace("__CORE__", json.dumps(core))
        .replace("__IMAGES__", json.dumps(images))
    )
    (dest_dir / "sw.js").write_text(body)


def export_viewer(
    out_dir: Path, *, garden_name: str = "Garden", icon_source: Path | None = None
) -> dict:
    """Build the offline viewer folder at `out_dir`. Returns a small summary
    (plant count, images emitted, output path)."""
    settings = get_settings()
    db_path = Path(settings.db_path)
    if not db_path.is_file():
        raise FileNotFoundError(
            f"No database at {db_path} (resolved from {db_path.resolve()}). "
            f"db_path is relative, so run export-viewer from the project root "
            f"(~/Projects/garden-apps/inventory), or set DB_PATH to the "
            f"garden.db you want to export."
        )
    conn = connect(settings.db_path)
    try:
        rows = _inventory_rows(conn, visible_only=False, min_conf=0.0)
        from garden_inventory.settings_store import get_garden_area_sqm
        garden_area = get_garden_area_sqm(conn) or 0.0

        metrics = biodiversity.metrics(rows, 0.0, garden_area)
        scorecard = biodiversity.scorecard(rows, 0.0, garden_area)
        zones = _zone_list(rows)
        plants = _plant_list(conn)
        collection = _collection_tiles(rows, metrics, len(zones))

        refs = plant_frame_refs(conn)
        zrefs = zone_frame_refs(conn)

        # Fresh output dir.
        if out_dir.exists():
            shutil.rmtree(out_dir)
        out_dir.mkdir(parents=True)

        # Images: two WebP sizes per plant with a resolvable snapshot.
        image_files: list[str] = []
        plant_images = 0
        for p in plants:
            url = refs.get(p["id"])
            src = _source_image_for_url(conn, url) if url else None
            has_image = False
            if src is not None:
                thumb = out_dir / "img" / "thumb" / f"{p['id']}.webp"
                detail = out_dir / "img" / "detail" / f"{p['id']}.webp"
                ok_t = _encode_webp(src, thumb, THUMB_PX, THUMB_Q)
                ok_d = _encode_webp(src, detail, DETAIL_PX, DETAIL_Q)
                has_image = ok_t and ok_d
                if has_image:
                    image_files.append(f"img/thumb/{p['id']}.webp")
                    image_files.append(f"img/detail/{p['id']}.webp")
                    plant_images += 1
            p["has_image"] = has_image

        # Zone thumbnails: one detail-size WebP per zone (used for the zone
        # cards and the home-page specimen strip). Keyed by list index so the
        # client can reference img/zone/<i>.webp without a DB id.
        zone_images = 0
        for i, z in enumerate(zones):
            url = zrefs.get(z["id"])
            src = _source_image_for_url(conn, url) if url else None
            has_image = False
            if src is not None:
                dest = out_dir / "img" / "zone" / f"{i}.webp"
                has_image = _encode_webp(src, dest, DETAIL_PX, DETAIL_Q)
                if has_image:
                    image_files.append(f"img/zone/{i}.webp")
                    zone_images += 1
            z["has_image"] = has_image
            z.pop("id", None)  # internal only; not needed client-side

        # Reports block: the same analytical views as the web app
        # (/scorecard, /diversity/taxonomy, /diversity/regions,
        # /scorecard/threatened), computed once via the shared reports module
        # so the phone numbers match the web app. `has_image` lets the client
        # show a thumbnail; the plant list already carries id -> has_image.
        has_img = {p["id"]: p["has_image"] for p in plants}
        report_block = _reports_block(rows, has_img)
    finally:
        conn.close()

    generated_at = datetime.datetime.now().isoformat(timespec="seconds")
    data = {
        "garden_name": garden_name,
        "generated_at": generated_at,
        "collection": collection,
        "metrics": metrics,
        "scorecard": {"benchmarks": scorecard.get("benchmarks", [])},
        "zones": zones,
        "plants": plants,
        "reports": report_block,
    }
    (out_dir / "data.json").write_text(json.dumps(data, ensure_ascii=False))

    # Static assets.
    for name in _VERBATIM_ASSETS:
        shutil.copy2(_ASSETS_DIR / name, out_dir / name)
    _write_icons(out_dir, icon_source)
    font_files = _copy_fonts(out_dir)

    # Service worker precache, split so a flaky first load cannot wipe it: the
    # core (shell + data + fonts + icons) caches atomically; the images cache
    # individually and best-effort (and are also cached as they are viewed).
    stamp = re.sub(r"[^0-9]", "", generated_at)
    core = [
        "./", "index.html", "app.js", "app.css", "manifest.webmanifest",
        "data.json", "icons/icon-192.png", "icons/icon-512.png",
    ] + font_files
    _write_service_worker(out_dir, core, image_files, stamp)

    return {
        "out_dir": str(out_dir),
        "plants": len(plants),
        "images": plant_images,
        "zone_images": zone_images,
    }
