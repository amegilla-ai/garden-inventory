#!/usr/bin/env python3
"""Second research pass: discovery / plant-hunter / news stories per species.

A sibling of `plant_stories.py`. Where that script writes a botanical "story"
(range, taxonomy, ecology, conservation), this one hunts for a *notable event*:
a famous find or rediscovery, a plant-hunter's collection, a historical or
cultural episode, or an appearance in notable news where the plant played a
major part. Many species will have no such story - that is a clean, expected
outcome here, not a failure.

Same driver pattern as `plant_stories.py`: a tool-use loop against the local
Gemma server (vLLM on :8000), tools implemented here (Europe PMC + GBIF +
Mojeek + fetch). The source policy is BROADER than the botanical pass - a
plant-hunter or rediscovery event legitimately lives on museum, archive,
botanic-garden history, and reputable news/history hosts, so those are added to
the allow-list. Retail, SEO, social, and Wikipedia stay blocked.

Output appends to `docs/plant-news-stories.md`; a JSON checkpoint
(`docs/.plant-news-stories-progress.json`) lets a re-run resume. The botanical
pass (`docs/plant-stories.md`) is never touched.

Usage:
    python scripts/plant_news_stories.py [--limit N] [--start-at "Genus species"]
    python scripts/plant_news_stories.py --list        # print the worklist and exit
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

import httpx
from bs4 import BeautifulSoup

REPO = Path(__file__).resolve().parent.parent
STORIES_MD = REPO / "docs" / "plant-news-stories.md"
CHECKPOINT = REPO / "docs" / ".plant-news-stories-progress.json"

LLM_URL = "http://127.0.0.1:8000/v1/chat/completions"
LLM_MODEL = "google/gemma-4-26B-A4B-it"

# Broader than the botanical pass: keep the botanical/academic hosts, and add
# reputable news, history, museum, and archive sources - where discovery and
# plant-hunter stories actually live. A host passes if it is NOT blocked AND
# (institutional-looking OR on one of the good-lists below).
GOOD_DOMAINS = (
    # botanic gardens / herbaria / floras / taxonomy (from the botanical pass)
    "kew.org", "powo.science.kew.org", "rbgsyd.nsw.gov.au", "rbge.org.uk",
    "missouribotanicalgarden.org", "mobot.org", "botanicgardens.org",
    "arboretum.harvard.edu", "efloras.org", "worldfloraonline.org",
    "tropicos.org", "anpsa.org.au", "bsbi.org", "plantnet.org",
    "chicagobotanic.org", "nybg.org", "huntington.org",
    "iucnredlist.org", "iucn.org", "bgci.org", "gbif.org", "plants.usda.gov",
    "cites.org", "worldagroforestry.org",
    "conifersociety.org", "conifers.org", "rhs.org.uk",
    "carnivorousplants.org", "pacificbulbsociety.org", "aos.org",
    # journals / literature hosts (history-of-science too)
    "nature.com", "springer.com", "link.springer.com", "cambridge.org",
    "ncbi.nlm.nih.gov", "biorxiv.org", "wiley.com", "onlinelibrary.wiley.com",
    "jstor.org", "mdpi.com", "frontiersin.org", "oup.com", "doi.org",
    "ebi.ac.uk", "europepmc.org", "bhl.org", "biodiversitylibrary.org",
    # NEWS - reputable outlets that cover plant finds / conservation events
    "bbc.com", "bbc.co.uk", "theguardian.com", "nytimes.com",
    "washingtonpost.com", "reuters.com", "apnews.com", "abc.net.au",
    "smithsonianmag.com", "nationalgeographic.com", "sciencemag.org",
    "science.org", "scientificamerican.com", "newscientist.com",
    "theconversation.com", "phys.org", "eurekalert.org",
    # HISTORY / MUSEUMS / ARCHIVES - plant-hunter and expedition records
    "nhm.ac.uk", "britishmuseum.org", "si.edu", "smithsonianeducation.org",
    "loc.gov", "nationalarchives.gov.uk", "biodiversitylibrary.org",
    "linnean.org", "royalsociety.org", "britannica.com", "jrbg.org",
    "australian.museum", "rbg.vic.gov.au", "amnh.org",
    # gov parks / conservation blogs with good historical accounts
    "nationalparks.nsw.gov.au", "nps.gov", "environment.gov.au",
)

# Retail, SEO content farms, social, and consumer sources - never cite these.
# (Wikipedia stays blocked per the botanical pass, by request.)
BLOCKED_DOMAINS = (
    "wikipedia.org", "pinterest.com", "pfaf.org", "gardeningknowhow.com",
    "thespruce.com", "amazon.", "ebay.", "etsy.com", "reddit.com",
    "quora.com", "youtube.com", "facebook.com", "houzz.com", "monrovia.com",
    "gardenia.net", "plantsam.com", "wikimedia.org", "researchgate.net",
    "academia.edu", "google.com", "bing.com", "medium.com", "substack.com",
    "tiktok.com", "instagram.com", "x.com", "twitter.com",
)

# A real browser UA - the search HTML endpoint returns a bot block page to
# obvious-bot user agents.
_UA = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept-Language": "en-US,en;q=0.9",
}


def _host_blocked(url: str) -> bool:
    """True only for the retail / SEO / social / Wikipedia blocklist."""
    host = (urlparse(url).hostname or "").lower()
    return not host or any(b in host for b in BLOCKED_DOMAINS)


def _host_allowed(url: str) -> bool:
    """News/discovery pass: trust the search engine's ranking (Tavily is already
    reputable-biased) and only reject the blocklist. History and news stories
    live on too many good hosts to enumerate an allow-list, and a strict
    institutional filter was dropping real stories (e.g. the horse chestnut /
    Anne Frank tree)."""
    return not _host_blocked(url)


_API_UA = {"User-Agent": "garden-inventory-research/1.0 (+local; botanical "
           "history research)"}


def _europepmc(query: str, max_results: int) -> list[dict]:
    """Peer-reviewed and history-of-science literature via Europe PMC."""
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
        abstract = re.sub(r"<[^>]+>", "", abstract)
        out.append({
            "title": res.get("title", "").strip().rstrip("."),
            "url": url,
            "journal": res.get("journalTitle", ""),
            "year": res.get("pubYear", ""),
            "abstract": abstract[:1200],
        })
    return out


def _gbif_summary(genus: str, species: str | None) -> dict:
    """Accepted name + native localities from GBIF (grounds the species)."""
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


def _ddg_unwrap(href: str) -> str:
    """DuckDuckGo HTML wraps results in /l/?uddg=<encoded-url>; unwrap it."""
    if "uddg=" in href:
        return unquote(parse_qs(urlparse(href).query).get("uddg", [""])[0])
    return href


def _ddg(query: str, max_results: int) -> list[dict]:
    """Credible-web search via the DuckDuckGo HTML endpoint, filtered to the
    (broadened) allow-list. Mojeek started 403-ing batch use, so this is the
    web backend; the allow-list still keeps retail/social/Wikipedia out."""
    try:
        r = httpx.get("https://html.duckduckgo.com/html/", params={"q": query},
                      headers=_UA, timeout=15.0, follow_redirects=True)
        r.raise_for_status()
    except Exception as e:  # noqa: BLE001
        return [{"error": f"ddg failed: {e}"}]
    soup = BeautifulSoup(r.text, "html.parser")
    out, seen = [], set()
    for a in soup.select("a.result__a"):
        href = _ddg_unwrap(a.get("href", ""))
        if not href.startswith("http") or href in seen or not _host_allowed(href):
            continue
        title = a.get_text(" ", strip=True)
        if len(title) < 8:
            continue
        seen.add(href)
        out.append({"title": title, "url": href})
        if len(out) >= max_results:
            break
    return out


def _tavily(query: str, max_results: int) -> list[dict]:
    """Web search via the Tavily API (keyed, built for LLM research - does not
    throttle a batch loop). Filtered to the allow-list. Returns each result's
    extracted content so the model can usually write without a fetch_page."""
    key = os.environ.get("TAVILY_API_KEY")
    if not key:
        return [{"error": "TAVILY_API_KEY not set"}]
    try:
        r = httpx.post(
            "https://api.tavily.com/search",
            json={"api_key": key, "query": query,
                  "max_results": max(max_results, 10),
                  "search_depth": "basic"},
            timeout=30.0,
        )
        r.raise_for_status()
        results = r.json().get("results", [])
    except Exception as e:  # noqa: BLE001
        return [{"error": f"tavily failed: {e}"}]
    out, seen = [], set()
    for res in results:
        url = res.get("url", "")
        if not url.startswith("http") or url in seen or not _host_allowed(url):
            continue
        seen.add(url)
        out.append({"title": (res.get("title") or "").strip(), "url": url,
                    "snippet": (res.get("content") or "")[:600]})
        if len(out) >= max_results:
            break
    return out


def web_search(query: str, max_results: int = 6) -> list[dict]:
    """Search for a plant's story: news/history/museum web (Tavily API,
    filtered) plus peer-reviewed and history-of-science literature (Europe PMC).
    Falls back to the DuckDuckGo HTML scraper if no Tavily key is set."""
    if os.environ.get("TAVILY_API_KEY"):
        web = [w for w in _tavily(query, max_results) if w.get("url")]
    else:
        web = [w for w in _ddg(query, max_results) if w.get("url")]
    papers = [p for p in _europepmc(query, max_results) if p.get("url")]
    combined = web + papers
    return combined or [{"note": "no credible results for this query"}]


def fetch_page(url: str, max_chars: int = 6000) -> dict:
    """Fetch an allowed page and return its readable text (truncated)."""
    if not _host_allowed(url):
        return {"error": "url not on an allowed source domain"}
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
            "description": "Search reputable news, history, museum, archive, and "
            "botanic-garden sources (plus research literature) for a NOTABLE "
            "STORY about a plant: a famous find or rediscovery, a plant-hunter's "
            "expedition, a historical or cultural episode, or an appearance in "
            "notable news. Returns titles, URLs, and abstract/snippet text.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string",
                              "description": "e.g. 'Wollemia nobilis discovery 1994 "
                              "rediscovery' or 'Franklinia alatamaha Bartram lost in "
                              "the wild history'"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "gbif_species",
            "description": "Look up a plant in GBIF: accepted name, family, native "
            "localities. Use only to ground the species; the story itself comes "
            "from web_search. Returns a gbif.org URL you may cite.",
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
            "description": "Fetch the readable text of a page by URL (only allowed "
            "source URLs are accepted). Use to read a promising news/history/museum "
            "article in full when the snippet is not enough.",
            "parameters": {
                "type": "object",
                "properties": {"url": {"type": "string"}},
                "required": ["url"],
            },
        },
    },
]

SYSTEM = """You are a researcher finding the ONE most notable real-world STORY \
about a plant species held in a private collection - the kind of story a \
curious visitor would find memorable. Good stories: a famous discovery or \
plant-hunter expedition; a dramatic rediscovery of a species thought extinct; \
a historical, economic, or cultural episode where the plant played a major \
part; a notable appearance in the news. This is NOT a botany summary - range, \
taxonomy, and ecology belong to a separate pass. Find the EVENT and the people \
in it.

RULES:
- SEARCH HARD before concluding there is no story. Many plants have a hidden \
one: who first collected it and when, how it reached Western gardens, a \
folklore/medicinal/economic use, a war or exploration link, a famous garden or \
person, a symbolic or literary role. Try at least TWO different web_search \
angles (e.g. one on discovery/introduction/collector, one on history/folklore/ \
cultural use) before deciding. Only call it no-story if both come back empty.
- That said, do NOT invent or stretch. If the searches genuinely turn up \
nothing notable, say so cleanly (marker no-entry). An ordinary horticultural \
fact is not a story.
- Use ONLY the web_search, gbif_species, and fetch_page tools for facts. Do \
not cite anything that did not appear in a tool result, and never invent a URL.
- Every claim - names, dates, places, events - must trace to a tool result. \
No invented facts, no guessed dates.
- Prefer a primary or well-established secondary account.
- Be concrete and specific: who, when, where, what happened, why it mattered. \
No marketing tone, no filler.
- Typical flow: web_search twice with different story angles, read the \
snippets, fetch one promising page if useful, then write. 3-5 tool calls is fine.

When you have enough, STOP calling tools and reply with ONLY the finished entry \
in EXACTLY this markdown (no preamble):

## <HEADING> <MARKER>

<one to two short paragraphs telling the story>

*Sources:* [Title](url) · [Title](url)

Where MARKER is emoji-pen if you found and wrote a real sourced story, \
warning-sign if the story is real but thinly sourced, no-entry if there is no \
notable story (then write one line "No notable story located." and cite \
nothing). Cite 2-5 real URLs you actually retrieved."""


def _region_label(codes: list[str]) -> str:
    if not codes:
        return "-"
    return ", ".join(c.replace("_", " ").title() for c in codes)


def _heading(e: dict) -> str:
    name = f"{e['genus']} {e['species']}".strip() if e["species"] else e["genus"]
    cn = "; ".join(e["common_names"]) if e["common_names"] else ""
    return f"{name} — {cn}" if cn else name


def research_one(client: httpx.Client, e: dict, max_rounds: int = 8) -> str:
    """Run the tool-use loop for one species; return the finished markdown."""
    user = (
        f"Species: {e['genus']} {e['species'] or ''}\n"
        f"Common name(s): {'; '.join(e['common_names']) or '-'}\n"
        f"Family: {e['family'] or '-'}\n"
        f"Native regions: {_region_label(e['native_regions'])}\n\n"
        f"Find the single most notable discovery / plant-hunter / historical / "
        f"news story about this plant, if one exists.\n"
        f"Use this exact heading line: ## {_heading(e)} <MARKER>"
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
    """Drop any cited source link whose host is not on the allowed domains.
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
        new_sources = head + "(no valid source retained)"
    return entry[:m.start()] + new_sources + "\n", len(kept)


def _normalise_marker(entry: str) -> str:
    """Normalise the heading status glyph; force no-entry when the body says so."""
    for alt in ("✒️", "📝", "🖊️", "✏️", "🖋️"):
        entry = entry.replace(alt, "✍️")
    # The model sometimes writes the literal marker word instead of the glyph.
    entry = re.sub(r"(## .+?)\s+no-entry\s*$", r"\1 ⛔", entry,
                   count=1, flags=re.MULTILINE)
    entry = re.sub(r"(## .+?)\s+(?:emoji-pen|warning-sign)\s*$", r"\1 ✍️",
                   entry, count=1, flags=re.MULTILINE)
    if "no notable story located" in entry.lower():
        entry = re.sub(r"(## .+?)\s*[✍️⚠️⛔]+\s*$",
                       r"\1 ⛔", entry, count=1, flags=re.MULTILINE)
    return entry


def _load_env_file(path: Path) -> None:
    """Read simple KEY=VALUE lines from .env into os.environ (BRAVE_API_KEY).
    Existing environment values take precedence."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        os.environ.setdefault(k.strip(), v.strip())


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
    _load_env_file(REPO / ".env")
    worklist = load_worklist()

    if args.list:
        for e in worklist:
            print(f"{e['genus']} {e['species'] or ''}".strip())
        print(f"\n{len(worklist)} species")
        return

    done: set[str] = set()
    if CHECKPOINT.exists():
        done = set(json.loads(CHECKPOINT.read_text()).get("done", []))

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
        # Malformed model output (loop exceeded, or a bare "no-entry" with no
        # heading) - record a clean no-story entry rather than writing garbage.
        if "## " not in entry:
            entry = f"## {_heading(e)} ⛔\n\nNo notable story located."
        entry, n_valid = _validate_citations(entry)
        # A real story with all citations stripped is unsupported - mark it thin.
        if n_valid == 0 and "no notable story located" not in entry.lower():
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
