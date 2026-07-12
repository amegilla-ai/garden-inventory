#!/usr/bin/env python3
"""Populate research-sourced plant stories using the local Gemma server.

A standalone driver (not part of the app) that, for each species in the live
inventory, runs a tool-use loop against the local Gemma server (vLLM on :8000).
Gemma may call two tools - `web_search` and `fetch_page` - both implemented
here in Python (httpx + DuckDuckGo HTML + BeautifulSoup), hitting the internet
directly. Nothing routes through the Claude Code agent, so this does not
consume its tokens; Gemma does the reading and writing.

Sources are restricted to research-oriented domains (Kew, IUCN, BGCI, plant
societies, herbaria, .edu, peer-reviewed hosts). Output is appended to
`docs/plant-stories.md`; a JSON checkpoint lets a re-run resume.

Usage:
    python scripts/plant_stories.py [--limit N] [--start-at "Genus species"]
    python scripts/plant_stories.py --list        # print the worklist and exit
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup

REPO = Path(__file__).resolve().parent.parent
STORIES_MD = REPO / "docs" / "plant-stories.md"
CHECKPOINT = REPO / "docs" / ".plant-stories-progress.json"

LLM_URL = "http://127.0.0.1:8000/v1/chat/completions"
LLM_MODEL = "google/gemma-4-26B-A4B-it"

# Credible sources are allowed broadly; only retail/SEO/consumer junk is
# blocked. A host passes if it is NOT on the blocklist AND (it looks
# institutional - .edu/.gov/.ac./botanic-garden/society/herbarium/journal - OR
# it is on the explicit good-list below). This keeps things "interesting and
# credible" without requiring peer-reviewed-only.
GOOD_DOMAINS = (
    # botanic gardens / herbaria / floras
    "kew.org", "powo.science.kew.org", "rbgsyd.nsw.gov.au", "rbge.org.uk",
    "missouribotanicalgarden.org", "mobot.org", "botanicgardens.org",
    "arboretum.harvard.edu", "efloras.org", "worldfloraonline.org",
    "tropicos.org", "anpsa.org.au", "bsbi.org", "plantnet.org",
    "chicagobotanic.org", "nybg.org", "huntington.org",
    # conservation / taxonomy authorities
    "iucnredlist.org", "iucn.org", "bgci.org", "gbif.org", "plants.usda.gov",
    "cites.org", "worldagroforestry.org",
    # plant societies / specialist databases
    "conifersociety.org", "conifers.org", "rhs.org.uk", "cactus-mall.com",
    "theplantlist.org", "carnivorousplants.org", "pacificbulbsociety.org",
    "aos.org",
    # journals / literature hosts
    "nature.com", "springer.com", "link.springer.com", "cambridge.org",
    "cabidigitallibrary.org", "ncbi.nlm.nih.gov", "biorxiv.org",
    "sciencedirect.com", "wiley.com", "onlinelibrary.wiley.com", "jstor.org",
    "mdpi.com", "frontiersin.org", "oup.com", "doi.org", "ebi.ac.uk",
    "europepmc.org", "bhl.org", "biodiversitylibrary.org",
)

# Retail, SEO content farms, and consumer sources - never cite these.
BLOCKED_DOMAINS = (
    "wikipedia.org", "pinterest.com", "pfaf.org", "gardeningknowhow.com",
    "thespruce.com", "amazon.", "ebay.", "etsy.com", "reddit.com",
    "quora.com", "youtube.com", "facebook.com", "houzz.com", "monrovia.com",
    "gardenia.net", "plantsam.com", "wikimedia.org", "researchgate.net",
    "academia.edu", "google.com", "bing.com",
)

# A real browser UA - the DuckDuckGo HTML endpoint returns a 202 "anomaly"
# block page to obvious-bot user agents.
_UA = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept-Language": "en-US,en;q=0.9",
}


def _host_allowed(url: str) -> bool:
    """Credible if not blocked, and either institutional-looking or good-listed."""
    host = (urlparse(url).hostname or "").lower()
    if not host:
        return False
    if any(b in host for b in BLOCKED_DOMAINS):
        return False
    if any(host == d or host.endswith("." + d) for d in GOOD_DOMAINS):
        return True
    # Institutional signals: universities, governments, academic TLDs.
    return (host.endswith(".edu") or host.endswith(".gov")
            or ".ac." in host or host.endswith(".ac.uk")
            or "botanic" in host or "herbar" in host or "arboret" in host)


# A contact UA is polite and, for some APIs, required for good rate limits.
_API_UA = {"User-Agent": "garden-inventory-research/1.0 (+local; peer-reviewed "
           "botanical research)"}


def _europepmc(query: str, max_results: int) -> list[dict]:
    """Peer-reviewed literature via the Europe PMC REST API (no key, no
    blocking). Returns title + abstract excerpt + a stable URL (PMC full text
    when open access, else the DOI)."""
    try:
        r = httpx.get(
            "https://www.ebi.ac.uk/europepmc/webservices/rest/search",
            params={"query": query, "format": "json", "pageSize": max_results,
                    "resultType": "core"},
            headers=_API_UA, timeout=25.0,
        )
        r.raise_for_status()
        results = r.json().get("resultList", {}).get("result", [])
    except Exception as e:  # noqa: BLE001
        return [{"error": f"europepmc failed: {e}"}]
    out = []
    for res in results:
        pmcid = res.get("pmcid")
        doi = res.get("doi")
        if pmcid:
            url = f"https://www.ncbi.nlm.nih.gov/pmc/articles/{pmcid}/"
        elif doi:
            url = f"https://doi.org/{doi}"
        else:
            continue
        abstract = (res.get("abstractText") or "").strip()
        abstract = re.sub(r"<[^>]+>", "", abstract)  # strip any HTML tags
        out.append({
            "title": res.get("title", "").strip().rstrip("."),
            "url": url,
            "journal": res.get("journalTitle", ""),
            "year": res.get("pubYear", ""),
            "abstract": abstract[:1200],
        })
    return out


def _gbif_summary(genus: str, species: str | None) -> dict:
    """Taxonomy + native-distribution facts from the GBIF species API (no key)."""
    name = f"{genus} {species}".strip() if species else genus
    try:
        m = httpx.get("https://api.gbif.org/v1/species/match",
                      params={"name": name}, headers=_API_UA, timeout=20.0).json()
        key = m.get("usageKey")
        info = {"matched_name": m.get("scientificName"), "rank": m.get("rank"),
                "family": m.get("family"),
                "url": f"https://www.gbif.org/species/{key}" if key else None}
        if key:
            dists = httpx.get(f"https://api.gbif.org/v1/species/{key}/distributions",
                              params={"limit": 40}, headers=_API_UA, timeout=20.0).json()
            native = sorted({d.get("locality") or d.get("country")
                             for d in dists.get("results", [])
                             if (d.get("establishmentMeans") in (None, "NATIVE"))
                             and (d.get("locality") or d.get("country"))})
            info["native_localities"] = native[:20]
        return info
    except Exception as e:  # noqa: BLE001
        return {"error": f"gbif failed: {e}"}


def _mojeek(query: str, max_results: int) -> list[dict]:
    """Credible-web search via Mojeek (does not block batch use), filtered to
    non-retail credible hosts. Catches botanic gardens, plant societies, the
    Gymnosperm Database, university/extension pages - the interesting-but-not-
    peer-reviewed sources."""
    try:
        r = httpx.get("https://www.mojeek.com/search", params={"q": query},
                      headers=_UA, timeout=15.0, follow_redirects=True)
        r.raise_for_status()
    except Exception as e:  # noqa: BLE001
        return [{"error": f"mojeek failed: {e}"}]
    soup = BeautifulSoup(r.text, "html.parser")
    out, seen = [], set()
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if not href.startswith("http") or href in seen or not _host_allowed(href):
            continue
        title = a.get_text(" ", strip=True)
        if len(title) < 8:  # skip nav/icon links
            continue
        seen.add(href)
        out.append({"title": title, "url": href})
        if len(out) >= max_results:
            break
    return out


def web_search(query: str, max_results: int = 6) -> list[dict]:
    """Credible-source search: peer-reviewed literature (Europe PMC) plus the
    wider credible web (Mojeek, filtered to non-retail sources - botanic
    gardens, plant societies, the Gymnosperm Database, herbaria, etc.).
    Interesting and credible, not peer-reviewed-only.
    """
    papers = _europepmc(query, max_results)
    papers = [p for p in papers if p.get("url")]
    web = _mojeek(query, max_results)
    web = [w for w in web if w.get("url")]
    combined = papers + web
    return combined or [{"note": "no credible results for this query"}]


def fetch_page(url: str, max_chars: int = 6000) -> dict:
    """Fetch an allowed page and return its readable text (truncated)."""
    if not _host_allowed(url):
        return {"error": "url not on an allowed research domain"}
    try:
        r = httpx.get(url, headers=_UA, timeout=25.0, follow_redirects=True)
        r.raise_for_status()
    except Exception as e:  # noqa: BLE001
        return {"error": f"fetch failed: {e}"}
    soup = BeautifulSoup(r.text, "lxml")
    for tag in soup(["script", "style", "nav", "header", "footer", "aside"]):
        tag.decompose()
    text = re.sub(r"\n{3,}", "\n\n", soup.get_text("\n", strip=True))
    return {"url": url, "text": text[:max_chars]}


TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": "Search the peer-reviewed research literature (Europe "
            "PMC) for a plant. Returns paper titles, journals, years, abstract "
            "excerpts, and stable URLs (PubMed Central full text or DOI). Use "
            "the abstracts directly as your sourced facts.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string",
                              "description": "e.g. 'Abies koreana conservation ecology' "
                              "or 'Aloe vera phylogeny distribution'"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "gbif_species",
            "description": "Look up a plant in GBIF: its accepted name, family, "
            "and native localities/countries. Good for the distribution and "
            "taxonomy facts. Returns a gbif.org URL you may cite.",
            "parameters": {
                "type": "object",
                "properties": {
                    "genus": {"type": "string"},
                    "species": {"type": "string",
                                "description": "specific epithet, or empty for genus-only"},
                },
                "required": ["genus"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "fetch_page",
            "description": "Fetch the readable text of a research page by URL "
            "(only research-domain URLs are accepted). Use for a PMC article "
            "when the abstract is not enough. Some publisher pages block this - "
            "if so, rely on the abstract from web_search.",
            "parameters": {
                "type": "object",
                "properties": {"url": {"type": "string"}},
                "required": ["url"],
            },
        },
    },
]

SYSTEM = """You are a botanical researcher writing a short "story" for one plant \
species in a private plant collection. Write 2-3 short paragraphs for an \
interested collector: wild distribution and habitat; anything genuinely notable \
(discovery, taxonomy, ecology, ethnobotany, why it matters botanically); \
conservation status/threats if relevant; and cultivation or horticultural origin.

RULES:
- Sources can be interesting AND credible - not only peer-reviewed. Good \
sources include botanic gardens (Kew, Missouri, RBG Sydney), plant societies, \
the Gymnosperm Database (conifers.org) for conifers, herbaria, university/ \
extension pages, IUCN/BGCI/GBIF, and journal articles. The tools already \
filter out retail and consumer-gardening junk.
- Use ONLY the web_search, gbif_species, and fetch_page tools for facts. Do \
not cite anything that did not appear in a tool result, and never invent a URL.
- Do NOT invent facts. Every claim must trace to a tool result. If the tools \
return little, write a shorter honest entry rather than padding.
- Be accurate, concrete, specific. No marketing tone, no filler, no growing \
instructions.
- Typical flow: gbif_species once for range/taxonomy, web_search once or twice \
(read the titles/abstracts and fetch a promising page if useful), then write. \
2-4 tool calls is plenty; do not loop forever.
- Prefer to write a real ✍️ entry. Only use ⚠️ if genuinely thin, ⛔ only if \
nothing credible turned up at all.

When you have enough, STOP calling tools and reply with ONLY the finished entry \
in EXACTLY this markdown (no preamble):

## <HEADING> <MARKER>

**Family:** <family> · **Native to:** <regions> · **IUCN:** <iucn>

<story paragraphs>

*Sources:* [Title](url) · [Title](url)

Where MARKER is emoji-pen if you wrote a real sourced story, warning-sign if \
sources were thin, no-entry if you found nothing (then write one line \
"No research-grade source located." and cite nothing). Cite 2-5 real URLs you \
fetched."""


def _region_label(codes: list[str]) -> str:
    if not codes:
        return "-"
    return ", ".join(c.replace("_", " ").title() for c in codes)


def _heading(e: dict) -> str:
    # species may be None (genus-only plants) - don't stringify it into the name.
    name = f"{e['genus']} {e['species']}".strip() if e["species"] else e["genus"]
    cn = "; ".join(e["common_names"]) if e["common_names"] else ""
    return f"{name} — {cn}" if cn else name


def research_one(client: httpx.Client, e: dict, max_rounds: int = 8) -> str:
    """Run the tool-use loop for one species; return the finished markdown."""
    user = (
        f"Species: {e['genus']} {e['species'] or ''}\n"
        f"Common name(s): {'; '.join(e['common_names']) or '-'}\n"
        f"Family: {e['family'] or '-'}\n"
        f"Native regions: {_region_label(e['native_regions'])}\n"
        f"IUCN: {e['iucn'] or '-'}\n\n"
        f"Use this exact heading line: ## {_heading(e)} <MARKER>\n"
        f"Fill Family/Native to/IUCN from the values above."
    )
    messages = [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": user},
    ]
    for _ in range(max_rounds):
        resp = client.post(
            LLM_URL,
            json={"model": LLM_MODEL, "messages": messages, "tools": TOOLS,
                  "temperature": 0.3, "max_tokens": 1200},
            timeout=180.0,
        )
        resp.raise_for_status()
        msg = resp.json()["choices"][0]["message"]
        calls = msg.get("tool_calls")
        if not calls:
            return (msg.get("content") or "").strip()
        messages.append(msg)
        for call in calls:
            fn = call["function"]["name"]
            try:
                args = json.loads(call["function"]["arguments"] or "{}")
            except json.JSONDecodeError:
                args = {}
            if fn == "web_search":
                result = web_search(args.get("query", ""))
            elif fn == "gbif_species":
                result = _gbif_summary(args.get("genus", ""),
                                       args.get("species") or None)
            elif fn == "fetch_page":
                result = fetch_page(args.get("url", ""))
            else:
                result = {"error": f"unknown tool {fn}"}
            messages.append({
                "role": "tool", "tool_call_id": call.get("id", fn),
                "content": json.dumps(result)[:8000],
            })
    return "(research loop exceeded max rounds; no entry written)"


def _validate_citations(entry: str) -> tuple[str, int]:
    """Drop any cited source link whose host is not on the allowed research
    domains (Gemma occasionally hallucinates a Wikipedia/consumer citation).
    Returns (cleaned_entry, n_valid_sources_kept)."""
    m = re.search(r"(\*Sources:\*\s*)(.*)$", entry, flags=re.DOTALL)
    if not m:
        return entry, 0
    head, tail = m.group(1), m.group(2)
    links = re.findall(r"\[([^\]]+)\]\((https?://[^)]+)\)", tail)
    kept = [(t, u) for t, u in links if _host_allowed(u)]
    if len(kept) == len(links):
        return entry, len(kept)
    new_sources = head + " · ".join(f"[{t}]({u})" for t, u in kept)
    if not kept:
        new_sources = head + "(no valid research source retained)"
    return entry[:m.start()] + new_sources + "\n", len(kept)


def _normalise_marker(entry: str) -> str:
    """Normalise the heading status glyph.

    Gemma varies the "written" marker (✒️ 📝 🖊️ ✏️) - map them all to ✍️. And
    when the body says no source was found, force ⛔ on the heading even if
    Gemma marked it ✍️/⚠️ (it sometimes picks the wrong glyph).
    """
    for alt in ("✒️", "📝", "🖊️", "✏️", "🖋️"):
        entry = entry.replace(alt, "✍️")
    if "no research-grade source located" in entry.lower():
        # Rewrite the heading marker to ⛔.
        entry = re.sub(r"(## .+?)\s*[✍️⚠️⛔]+\s*$",
                       r"\1 ⛔", entry, count=1, flags=re.MULTILINE)
    return entry


def load_worklist() -> list[dict]:
    from garden_inventory.config import get_settings
    from garden_inventory.db import connect
    conn = connect(get_settings().db_path)
    rows = conn.execute(
        "SELECT p.id, p.genus, p.species, p.common_name, p.family, "
        "p.iucn_category, p.native_regions, "
        "(SELECT COUNT(*) FROM plant_observations o "
        " WHERE o.plant_id=p.id AND o.status!='superseded') AS obs "
        "FROM plants p"
    ).fetchall()
    conn.close()
    species: dict[tuple, dict] = {}
    for r in rows:
        if r["obs"] == 0 or not r["genus"] or r["genus"] == "Unidentified":
            continue
        key = (r["genus"], r["species"] or "")
        e = species.setdefault(key, {
            "genus": r["genus"], "species": r["species"],
            "common_names": set(), "family": r["family"],
            "iucn": r["iucn_category"],
            "native_regions": json.loads(r["native_regions"]) if r["native_regions"] else [],
        })
        if r["common_name"]:
            e["common_names"].add(r["common_name"])
    out = []
    for _key, e in sorted(species.items()):
        e["common_names"] = sorted(e["common_names"])
        out.append(e)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--start-at", default=None)
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args()

    sys.path.insert(0, str(REPO))
    worklist = load_worklist()

    if args.list:
        for e in worklist:
            print(f"{e['genus']} {e['species'] or ''}".strip())
        print(f"\n{len(worklist)} species")
        return

    done: set[str] = set()
    if CHECKPOINT.exists():
        done = set(json.loads(CHECKPOINT.read_text()).get("done", []))
    # The two hand-written format-lock entries already in the markdown - never
    # re-research them.
    done.update({"Abies koreana", "Wollemia nobilis"})

    todo = [e for e in worklist
            if f"{e['genus']} {e['species'] or ''}".strip() not in done]
    if args.start_at:
        idx = next((i for i, e in enumerate(todo)
                    if f"{e['genus']} {e['species'] or ''}".strip() == args.start_at), 0)
        todo = todo[idx:]
    if args.limit:
        todo = todo[:args.limit]

    print(f"{len(done)} done, {len(todo)} to research this run.", flush=True)
    client = httpx.Client()
    for i, e in enumerate(todo, 1):
        name = f"{e['genus']} {e['species'] or ''}".strip()
        t0 = time.time()
        try:
            entry = research_one(client, e)
        except Exception as exc:  # noqa: BLE001
            print(f"[{i}/{len(todo)}] {name}: ERROR {exc}", flush=True)
            continue
        entry, n_valid = _validate_citations(entry)
        # If citations were stripped down to nothing, the story is unsupported -
        # mark it thin so a human re-checks it.
        if n_valid == 0 and "no research-grade source located" not in entry.lower():
            entry = re.sub(r"(## .+?)\s*[✍️⚠️⛔]+\s*$",
                           r"\1 ⚠️", entry, count=1, flags=re.MULTILINE)
        entry = _normalise_marker(entry)
        with STORIES_MD.open("a") as f:
            f.write("\n" + entry.strip() + "\n\n---\n")
        done.add(name)
        CHECKPOINT.write_text(json.dumps({"done": sorted(done)}, indent=1))
        marker = "⛔" if "⛔" in entry else ("⚠️" if "⚠️" in entry else "✍️")
        print(f"[{i}/{len(todo)}] {name} {marker} ({time.time()-t0:.0f}s)", flush=True)
    print("Done.", flush=True)


if __name__ == "__main__":
    main()
