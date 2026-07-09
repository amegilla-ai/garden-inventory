"""Build a 30-second collection highlight reel.

Output: output/collection_highlight.mp4
Resolution: 1920x1080, 25 fps
Audio: none

Structure
---------
- Intro card  3 s   - title + key stats
- Plant slides ~24 s - top 16 plants, ~1.5 s each, Ken Burns pan + text overlay
- Outro card  2.5 s - threatened + diversity teaser
"""

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path


FONT_BOLD = "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"
FONT_REG = "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"
DB_PATH = "data/garden.db"
FRAMES_DIR = "data/frames"
UPLOADS_DIR = "data/uploads"
OUTPUT_DIR = "output"
OUTPUT = f"{OUTPUT_DIR}/collection_highlight.mp4"
W, H = 1920, 1080
FPS = 25
SLIDE_DURATION = 1.5   # seconds per plant slide
N_PLANTS = 16
INTRO_DUR = 3.0
OUTRO_DUR = 2.5


def iucn_label(cat: str | None) -> str:
    labels = {
        "CR": "Critically Endangered",
        "EN": "Endangered",
        "VU": "Vulnerable",
        "NT": "Near Threatened",
        "LC": "Least Concern",
    }
    return labels.get(cat or "", "")


def iucn_color(cat: str | None) -> str:
    colors = {
        "CR": "FF0000",
        "EN": "E05000",
        "VU": "F5A623",
        "NT": "4A90D9",
        "LC": "7ED321",
    }
    return colors.get(cat or "", "AAAAAA")


def resolve_image(con: sqlite3.Connection, plant_row: sqlite3.Row) -> str | None:
    """Return local file path for the plant's best thumbnail, or None."""
    # 1. Pinned user photo
    pinned = con.execute(
        "SELECT op.file_path FROM observation_photos op "
        "JOIN plant_observations o ON o.id = op.observation_id "
        "WHERE o.plant_id = ? AND op.is_pinned_for_plant = 1 LIMIT 1",
        (plant_row["id"],),
    ).fetchone()
    if pinned:
        p = pinned[0]
        if not p.startswith("/"):
            p = f"{UPLOADS_DIR}/{p}"
        if os.path.exists(p):
            return p

    # 2. Thumbnail observation frame
    obs_id = plant_row["thumbnail_observation_id"]
    if obs_id:
        obs = con.execute(
            "SELECT o.run_id, COALESCE(pl.timestamp_s, o.timestamp_s) AS ts "
            "FROM plant_observations o "
            "LEFT JOIN placements pl ON pl.mention_id = o.mention_id "
            "WHERE o.id = ?",
            (obs_id,),
        ).fetchone()
        if obs and obs["ts"] is not None:
            ts_ms = int(round(obs["ts"] * 1000))
            run_id = obs["run_id"]
            glance = f"{FRAMES_DIR}/{run_id}/glance/frame_{ts_ms:07d}.jpg"
            if os.path.exists(glance):
                return glance

    # 3. Any framed observation
    fallback = con.execute(
        "SELECT o.run_id, COALESCE(pl.timestamp_s, o.timestamp_s) AS ts "
        "FROM plant_observations o "
        "LEFT JOIN placements pl ON pl.mention_id = o.mention_id "
        "WHERE o.plant_id = ? AND o.status != 'superseded' "
        "AND COALESCE(pl.timestamp_s, o.timestamp_s) IS NOT NULL "
        "ORDER BY o.created_at DESC LIMIT 1",
        (plant_row["id"],),
    ).fetchone()
    if fallback and fallback["ts"] is not None:
        ts_ms = int(round(fallback["ts"] * 1000))
        glance = f"{FRAMES_DIR}/{fallback['run_id']}/glance/frame_{ts_ms:07d}.jpg"
        if os.path.exists(glance):
            return glance

    return None


def get_plants(con: sqlite3.Connection) -> list[dict]:
    rows = con.execute(
        "SELECT p.id, p.genus, p.species, p.common_name, p.family, "
        "p.iucn_category, p.native_regions, p.thumbnail_observation_id, "
        "SUM(po.count) AS total_count "
        "FROM plants p "
        "LEFT JOIN plant_observations po ON po.plant_id = p.id "
        "WHERE p.genus != 'Unknown' "
        "GROUP BY p.id "
        "HAVING total_count > 0 "
        "ORDER BY total_count DESC"
    ).fetchall()
    plants = []
    for r in rows:
        img = resolve_image(con, r)
        if img is None:
            continue
        sci = f"{r['genus']} {r['species'] or ''}".strip()
        plants.append(
            {
                "id": r["id"],
                "sci": sci,
                "common": r["common_name"] or sci,
                "family": r["family"] or "",
                "iucn": r["iucn_category"] or "",
                "count": r["total_count"],
                "img": img,
            }
        )
        if len(plants) == N_PLANTS:
            break
    return plants


def get_stats(con: sqlite3.Connection) -> dict:
    row = con.execute(
        "SELECT COUNT(DISTINCT id) AS plants, "
        "COUNT(DISTINCT family) AS families "
        "FROM plants WHERE genus != 'Unknown'"
    ).fetchone()
    zones = con.execute("SELECT COUNT(*) FROM locations").fetchone()[0]
    threatened = con.execute(
        "SELECT COUNT(*) FROM plants "
        "WHERE iucn_category IN ('CR','EN','VU') AND genus != 'Unknown'"
    ).fetchone()[0]
    cr_plants = con.execute(
        "SELECT genus || ' ' || COALESCE(species,'') AS name FROM plants "
        "WHERE iucn_category = 'CR' AND genus != 'Unknown' LIMIT 3"
    ).fetchall()
    return {
        "plants": row["plants"],
        "families": row["families"],
        "zones": zones,
        "threatened": threatened,
        "cr": [r[0].strip() for r in cr_plants],
    }


# ---------------------------------------------------------------------------
# ffmpeg filter builder
# ---------------------------------------------------------------------------

def escape(s: str) -> str:
    """Escape a string for ffmpeg drawtext (no surrounding quotes, via subprocess list).

    ffmpeg's filter parser special chars: \\ : ' , [ ]
    We do NOT wrap the value in single quotes, so all of these must be backslash-escaped.
    """
    return (
        s.replace("\\", "\\\\")
        .replace("'", "\\'")
        .replace(":", "\\:")
        .replace(",", "\\,")
        .replace("[", "\\[")
        .replace("]", "\\]")
    )


def color_card_filter(color: str, duration: float, text_lines: list[tuple]) -> str:
    """Return ffmpeg filtergraph for a solid-color card with text lines.

    text_lines: list of (text, font_path, size, color_hex, y_offset)
    """
    parts = [f"color=c={color}:s={W}x{H}:d={duration}:r={FPS}[base]"]
    chain = "[base]"
    for i, (text, font, size, col, y) in enumerate(text_lines):
        out = f"[t{i}]"
        parts.append(
            f"{chain}drawtext=fontfile={font}"
            f":text='{escape(text)}'"
            f":fontsize={size}:fontcolor=0x{col}"
            f":x=(w-text_w)/2:y={y}"
            f":shadowcolor=black@0.4:shadowx=2:shadowy=2"
            + (f"{out}" if i < len(text_lines) - 1 else "[vout]")
        )
        chain = out
    if len(text_lines) == 1:
        parts[1] = parts[1].replace(f"[t0]", "[vout]")
    return ",".join(p if j == 0 else p for j, p in enumerate(parts))


def plant_slide_filter(img_path: str, duration: float, plant: dict, index: int) -> tuple[str, str]:
    """Return (input_flag, filter_chain) for one plant slide."""
    n = index
    dur_frames = int(duration * FPS)
    # Ken Burns: slow pan from slightly zoomed-in crop, moving right or left
    # Scale image to fill slightly larger than target, then crop-pan
    direction = 1 if n % 2 == 0 else -1
    zoom = 1.08
    sw = int(W * zoom)
    sh = int(H * zoom)
    dx = int((sw - W) * direction)  # total x travel

    sci_text = plant["sci"]
    common_text = plant["common"]
    family_text = plant["family"]
    iucn = plant["iucn"]
    iucn_text = iucn_label(iucn)
    iucn_col = iucn_color(iucn)

    # Build the filter chain for this input
    # n => input index (0-based from the list ffmpeg receives)
    inp = f"[{n}:v]"

    # Scale to fill sw x sh
    chain = f"{inp}scale={sw}:{sh}:force_original_aspect_ratio=increase,crop={sw}:{sh}"

    # Ken Burns pan
    x_expr = f"'if(gte(n,{dur_frames}),{max(0, dx)},n*{dx}/{dur_frames})'"
    chain += f",crop={W}:{H}:{x_expr}:0"

    # Dark gradient overlay at the bottom (box for text)
    chain += f",drawbox=x=0:y={H - 200}:w={W}:h=200:color=black@0.55:t=fill"

    # Scientific name (italic-ish: use regular, bigger)
    chain += (
        f",drawtext=fontfile={FONT_BOLD}"
        f":text='{escape(sci_text)}'"
        f":fontsize=44:fontcolor=0xFFFFFF"
        f":x=60:y={H - 170}"
        f":shadowcolor=black@0.6:shadowx=2:shadowy=2"
    )
    # Common name
    chain += (
        f",drawtext=fontfile={FONT_REG}"
        f":text='{escape(common_text)}'"
        f":fontsize=34:fontcolor=0xDDDDDD"
        f":x=60:y={H - 115}"
    )
    # Family
    chain += (
        f",drawtext=fontfile={FONT_REG}"
        f":text='{escape(family_text)}'"
        f":fontsize=26:fontcolor=0xBBBBBB"
        f":x=60:y={H - 72}"
    )
    # IUCN badge (right side)
    if iucn_text:
        badge = f"{iucn}  {iucn_text}"
        chain += (
            f",drawtext=fontfile={FONT_BOLD}"
            f":text='{escape(badge)}'"
            f":fontsize=26:fontcolor=0x{iucn_col}"
            f":x=w-text_w-60:y={H - 72}"
            f":shadowcolor=black@0.7:shadowx=1:shadowy=1"
        )

    chain += f"[slide{n}]"
    return f"-loop 1 -t {duration} -i '{img_path}'", chain


def build_video(plants: list[dict], stats: dict, out_path: str) -> None:
    os.makedirs(os.path.dirname(out_path), exist_ok=True)

    # Build the concat list: intro, slides, outro
    total_dur = INTRO_DUR + N_PLANTS * SLIDE_DURATION + OUTRO_DUR
    print(f"Target duration: {total_dur:.1f}s")

    # Collect ffmpeg input args and filter chains
    inputs = []
    filters = []
    segments = []  # output label names in order

    # --- Intro card ---
    intro_lines = [
        ("My Garden Collection", FONT_BOLD, 72, "FFFFFF", 320),
        (f"{stats['plants']} plants  |  {stats['families']} families  |  {stats['zones']} zones",
         FONT_REG, 36, "CCCCCC", 430),
        (f"{stats['threatened']} threatened species", FONT_BOLD, 32, "F5A623", 500),
    ]
    # Intro as color card input (lavender-green dark)
    inputs.append(f"-f lavfi -i 'color=c=0x0d1f0f:s={W}x{H}:d={INTRO_DUR}:r={FPS}'")

    intro_chain = "[0:v]"
    for i, (text, font, size, col, y) in enumerate(intro_lines):
        out_label = f"[ti{i}]" if i < len(intro_lines) - 1 else "[intro_out]"
        intro_chain += (
            f"drawtext=fontfile={font}"
            f":text='{escape(text)}'"
            f":fontsize={size}:fontcolor=0x{col}"
            f":x=(w-text_w)/2:y={y}"
            f":shadowcolor=black@0.4:shadowx=2:shadowy=2"
            f"{out_label},"
        )
        if i < len(intro_lines) - 1:
            intro_chain = out_label
    filters.append(f"[0:v]" + "".join(
        f"drawtext=fontfile={font}:text={escape(text)}:fontsize={size}:fontcolor=0x{col}:x=(w-text_w)/2:y={y}:shadowcolor=black@0.4:shadowx=2:shadowy=2,"
        for text, font, size, col, y in intro_lines[:-1]
    ) + (
        f"drawtext=fontfile={intro_lines[-1][1]}:text={escape(intro_lines[-1][0])}:"
        f"fontsize={intro_lines[-1][2]}:fontcolor=0x{intro_lines[-1][3]}:"
        f"x=(w-text_w)/2:y={intro_lines[-1][4]}:"
        f"shadowcolor=black@0.4:shadowx=2:shadowy=2,setsar=1[intro_out]"
    ))
    segments.append("[intro_out]")

    # --- Plant slides ---
    for idx, plant in enumerate(plants):
        inp_idx = idx + 1  # 0 is intro
        inputs.append(f"-loop 1 -t {SLIDE_DURATION} -i '{plant['img']}'")

        n = inp_idx
        dur = SLIDE_DURATION
        dur_frames = int(dur * FPS)
        direction = 1 if idx % 2 == 0 else -1
        zoom = 1.08
        sw = int(W * zoom)
        sh = int(H * zoom)
        dx = int((sw - W) * direction)

        sci_text = plant["sci"]
        common_text = plant["common"]
        family_text = plant["family"]
        iucn = plant["iucn"]
        iucn_text = iucn_label(iucn)
        iucn_col = iucn_color(iucn)

        # Pan x expression - no shell escaping needed (written to file)
        # crop x counts from 0 (left) - pan left-to-right or right-to-left
        adx = abs(dx)
        if direction >= 0:
            x_expr = f"if(gte(n\\,{dur_frames})\\,{adx}\\,n*{adx}/{dur_frames})"
        else:
            x_expr = f"if(gte(n\\,{dur_frames})\\,0\\,{adx}-n*{adx}/{dur_frames})"

        chain = (
            f"[{n}:v]"
            f"scale={sw}:{sh}:force_original_aspect_ratio=increase,"
            f"crop={sw}:{sh},"
            f"fps={FPS},"
            f"crop={W}:{H}:{x_expr}:0,"
            f"drawbox=x=0:y={H-200}:w={W}:h=200:color=black@0.55:t=fill,"
            f"drawtext=fontfile={FONT_BOLD}:text={escape(sci_text)}:"
            f"fontsize=44:fontcolor=0xFFFFFF:x=60:y={H-170}:"
            f"shadowcolor=black@0.6:shadowx=2:shadowy=2,"
            f"drawtext=fontfile={FONT_REG}:text={escape(common_text)}:"
            f"fontsize=34:fontcolor=0xDDDDDD:x=60:y={H-115},"
            f"drawtext=fontfile={FONT_REG}:text={escape(family_text)}:"
            f"fontsize=26:fontcolor=0xBBBBBB:x=60:y={H-72}"
        )
        if iucn_text:
            badge = escape(iucn + "  " + iucn_text)
            chain += (
                f",drawtext=fontfile={FONT_BOLD}:text={badge}:"
                f"fontsize=26:fontcolor=0x{iucn_col}:x=w-text_w-60:y={H-72}:"
                f"shadowcolor=black@0.7:shadowx=1:shadowy=1"
            )
        chain += f",setsar=1[slide{idx}]"
        filters.append(chain)
        segments.append(f"[slide{idx}]")

    # --- Outro card ---
    outro_idx = len(plants) + 1
    inputs.append(f"-f lavfi -i 'color=c=0x0d1f0f:s={W}x{H}:d={OUTRO_DUR}:r={FPS}'")

    cr_line = ""
    if stats["cr"]:
        cr_line = "Critically Endangered: " + ", ".join(stats["cr"])

    threatened_line = escape(str(stats["threatened"]) + " threatened species in your collection")
    plants_line = escape(str(stats["plants"]) + " plants across " + str(stats["zones"]) + " zones")
    cr_escaped = escape(cr_line)
    outro_filter = (
        f"[{outro_idx}:v]"
        f"drawtext=fontfile={FONT_BOLD}:text={threatened_line}"
        f":fontsize=42:fontcolor=0xFF6B35:x=(w-text_w)/2:y=380:"
        f"shadowcolor=black@0.5:shadowx=2:shadowy=2,"
        f"drawtext=fontfile={FONT_REG}:text={cr_escaped}"
        f":fontsize=28:fontcolor=0xFF3333:x=(w-text_w)/2:y=460,"
        f"drawtext=fontfile={FONT_REG}:"
        f"text={plants_line}"
        f":fontsize=32:fontcolor=0xCCCCCC:x=(w-text_w)/2:y=560,setsar=1[outro_out]"
    )
    filters.append(outro_filter)
    segments.append("[outro_out]")

    # --- Concat ---
    n_segs = len(segments)
    concat_inputs = "".join(segments)
    filters.append(f"{concat_inputs}concat=n={n_segs}:v=1:a=0[vfinal]")

    filter_complex = ";".join(filters)

    # Build input args as a list (subprocess list avoids all shell quoting)
    args = ["ffmpeg", "-y"]
    for inp in inputs:
        # Each inp is like "-loop 1 -t 1.5 -i '/path/to/file.jpg'"
        # or "-f lavfi -i 'color=...'"
        parts = inp.replace("'", "").split(" -i ")
        flags = parts[0].split()
        path = parts[1]
        args.extend(flags)
        args.extend(["-i", path])

    args.extend([
        "-filter_complex", filter_complex,
        "-map", "[vfinal]",
        "-c:v", "libx264", "-preset", "fast", "-crf", "20",
        "-pix_fmt", "yuv420p",
        out_path,
    ])

    print("Running ffmpeg...")
    ret = subprocess.run(args, capture_output=False)
    if ret.returncode != 0:
        print("ffmpeg failed", file=sys.stderr)
        sys.exit(1)
    print(f"\nDone: {out_path}")


def main() -> None:
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row

    stats = get_stats(con)
    print(
        f"Collection: {stats['plants']} plants, {stats['families']} families, "
        f"{stats['zones']} zones, {stats['threatened']} threatened"
    )

    plants = get_plants(con)
    print(f"Selected {len(plants)} plants with images")
    for p in plants:
        print(f"  {p['sci']} ({p['iucn'] or '-'}) - {p['img']}")

    con.close()
    build_video(plants, stats, OUTPUT)


if __name__ == "__main__":
    main()
