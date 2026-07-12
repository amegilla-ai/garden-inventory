#!/usr/bin/env python3
"""Resolver: per-mention candidate accumulation with slot-based scoring.

Promoted from experiments/E-12 on 2026-05-14. See specs/journal.md for the
decision trail from E-01 -> E-12. Architecture summary:

Schema (from parse step):
  Each mention has independent `forms` slots (binomial_phrase,
  single_token_phrase, common_name_phrase, cultivar_phrase), all of which may
  be populated simultaneously. `contains_identity_claim` flags whether the
  speaker named anything. `reference.{is_deictic, attach_to_previous}` carry
  discourse-continuation signals without suppressing identifier forms.

Per mention:
  1. Pre-fetch GBIF FUZZY suggestions for each populated identifier form.
  2. One LLM extract call with full evidence bundle (PlantNet >= 0.3 filter,
     plus prior_local_resolutions from the discourse memory).
  3. Peel-and-validate the LLM's claim against GBIF.
  4. Reconsider trigger - fires on low confidence OR PlantNet >= 0.6 coherent
     AND linguistic evidence weak. Family mismatch alone does NOT fire.
  5. If triggered: branched reconsider (reconsider.md for non-null prior,
     reconsider_null.md for null prior with three escalation paths).
  6. Accumulate candidates from every evidence source. Score by independent
     slot (text / image / garden_context). Classify auto_confirm /
     needs_review / needs_id from candidate scores and cross-slot disagreement.

Mention-shape skip rules:
  - contains_identity_claim=False -> image-primary path (PlantNet candidates
    feed the candidate list directly).
  - reference.is_deictic AND reference.attach_to_previous AND no identifier
    forms populated -> skip (pure back-reference, nothing to resolve).

Output: result has both legacy `confirmed_*` fields (projected from the top
candidate) and the full ranked `candidates` list with `slot_scores` per
candidate, plus `status` (auto_confirm / needs_review / needs_id).

Usage:
  python resolve.py --mentions <parse-run-dir> [--e03 <e03-run-dir>]
"""
from __future__ import annotations

import csv
import json
import os
import time
from datetime import datetime
from pathlib import Path

import click
import httpx

HERE = Path(__file__).parent
PROMPTS = HERE / "prompts"

# Sentinel genus for a mention the resolver could not identify (a pure deictic
# back-reference with no identifier). The resolver emits one rank-1 candidate
# with this genus rather than an empty candidate list, so the mention still
# becomes a `needs_id` observation downstream instead of being silently
# dropped. `candidates.genus` and `plants.genus` are both NOT NULL, so the
# placeholder identity needs a real string. See journal 2026-05-17.
UNIDENTIFIED_GENUS = "Unidentified"


def _discourse_helpers():
    """Return (metaphone_code, normalise_surface_form) from the discourse module.

    Imports as `pipeline.discourse` when the package is installed (the app
    case), falling back to a path-based `discourse` import for the loose-script
    case. Either way the discourse module is a sibling file.
    """
    try:
        from pipeline.discourse import metaphone_code, normalise_surface_form
    except ImportError:
        import sys as _sys
        if str(HERE) not in _sys.path:
            _sys.path.insert(0, str(HERE))
        from discourse import metaphone_code, normalise_surface_form
    return metaphone_code, normalise_surface_form
GBIF_MATCH_URL = "https://api.gbif.org/v1/species/match"
GBIF_USAGE_URL = "https://api.gbif.org/v1/species"
WIKI_SUMMARY_URL = "https://en.wikipedia.org/api/rest_v1/page/summary"
WIKI_SEARCH_URL = "https://en.wikipedia.org/w/api.php"
POWO_SEARCH_URL = "https://powo.science.kew.org/api/2/search"

INFRASPECIFIC_MARKERS = {"subsp.", "ssp.", "var.", "f."}

# PlantNet score floor raised from 0.1 (E-07) to 0.3 (E-08).
# Scores below 0.3 are noise on cluttered garden frames and historically taught
# the LLM to overinterpret weak image evidence.
PLANTNET_FLOOR = 0.3

# Reconsider gates (E-08, tighter than E-07).
# SKIP path: prior linguistic evidence is strong enough that image evidence
# would need to be overwhelming to overturn it.
RECONSIDER_SKIP_CONFIDENCE = 0.75
# FIRE path: only when extract is genuinely uncertain, OR when PlantNet is
# strong AND coherent. Family-mismatch-alone no longer fires.
RECONSIDER_LOW_CONFIDENCE = 0.5
RECONSIDER_PLANTNET_STRONG = 0.6


CALL_COUNTS = {"gbif": 0, "gbif_cache_hit": 0, "gbif_usage": 0, "llm": 0,
               "wikipedia": 0, "wikipedia_cache_hit": 0,
               "powo": 0, "powo_cache_hit": 0}

# Process-level caches. The app layer's resolve stage wrapper pre-loads these
# from the `lookup_cache` DB table before a run and writes new entries back
# after, so the GBIF/Wikipedia cache survives across runs (design 5.5). The
# standalone experiment harness just uses them as in-process caches.
WIKI_CACHE: dict[str, dict] = {}
GBIF_CACHE: dict[str, dict] = {}
POWO_CACHE: dict[str, dict] = {}
# Wikipedia API policy asks for a contact in the User-Agent. Read from the
# environment so no personal address is committed; the default is a generic
# project URL with no contact.
WIKI_UA = "garden-inventory/0.1 ({})".format(
    os.environ.get("WIKIPEDIA_CONTACT", "https://github.com/garden-inventory")
)


# ---------- GBIF helpers ----------

def gbif_match(client: httpx.Client, name: str) -> dict:
    cache_key = name.strip().lower()
    if cache_key in GBIF_CACHE:
        CALL_COUNTS["gbif_cache_hit"] += 1
        return GBIF_CACHE[cache_key]
    last_exc = None
    for attempt in range(3):
        try:
            r = client.get(GBIF_MATCH_URL, params={"name": name, "kingdom": "Plantae"}, timeout=15)
            r.raise_for_status()
            CALL_COUNTS["gbif"] += 1
            result = r.json()
            GBIF_CACHE[cache_key] = result
            return result
        except (
            httpx.RemoteProtocolError, httpx.ReadTimeout, httpx.ConnectError,
            httpx.HTTPStatusError,
        ) as e:
            last_exc = e
            time.sleep(1.0 * (attempt + 1))
    raise last_exc


def gbif_usage(client: httpx.Client, usage_key: int) -> dict:
    last_exc = None
    for attempt in range(3):
        try:
            r = client.get(f"{GBIF_USAGE_URL}/{usage_key}", timeout=15)
            r.raise_for_status()
            CALL_COUNTS["gbif_usage"] += 1
            return r.json()
        except (
            httpx.RemoteProtocolError, httpx.ReadTimeout, httpx.ConnectError,
            httpx.HTTPStatusError,
        ) as e:
            last_exc = e
            time.sleep(1.0 * (attempt + 1))
    raise last_exc


def follow_synonym(client: httpx.Client, match: dict) -> dict:
    if not match.get("synonym"):
        return match
    accepted_key = match.get("acceptedUsageKey") or match.get("usageKey")
    if not accepted_key:
        return match
    try:
        accepted = gbif_usage(client, accepted_key)
    except httpx.HTTPError:
        return match
    return {
        **match,
        "_followed_synonym_from": match.get("canonicalName"),
        "canonicalName": accepted.get("canonicalName"),
        "scientificName": accepted.get("scientificName"),
        "genus": accepted.get("genus"),
        "species": accepted.get("species"),
        "rank": accepted.get("rank"),
        "kingdom": accepted.get("kingdom"),
        "family": accepted.get("family"),
        "synonym": False,
    }


def gbif_confirms_at_rank(g: dict, want_rank: str) -> bool:
    if g.get("kingdom") != "Plantae":
        return False
    if g.get("matchType") != "EXACT":
        return False
    return g.get("rank") == want_rank


def gbif_confirms_genus(g: dict) -> bool:
    if g.get("kingdom") != "Plantae":
        return False
    if g.get("matchType") not in ("EXACT", "HIGHERRANK"):
        return False
    return g.get("rank") in ("GENUS", "SPECIES", "SUBSPECIES", "VARIETY", "FORM") and bool(
        g.get("canonicalName")
    )


# ---------- Wikipedia / Wikidata helpers ----------

def wikipedia_lookup(client: httpx.Client, common_name: str) -> dict:
    import urllib.parse
    cache_key = common_name.strip().lower()
    if cache_key in WIKI_CACHE:
        CALL_COUNTS["wikipedia_cache_hit"] += 1
        return WIKI_CACHE[cache_key]
    CALL_COUNTS["wikipedia"] += 1

    result = {"query": common_name, "wiki_title": None, "wiki_url": None,
              "wikidata_id": None, "candidate": None, "common_name": None,
              "rank": None, "error": None}
    headers = {"User-Agent": WIKI_UA}

    def _get_summary(title: str) -> dict | None:
        encoded = urllib.parse.quote(title.strip().replace(" ", "_"))
        for attempt in range(3):
            r = client.get(f"{WIKI_SUMMARY_URL}/{encoded}", timeout=10,
                           follow_redirects=True, headers=headers)
            if r.status_code == 200:
                return r.json()
            if r.status_code == 404:
                return None
            if r.status_code in (429, 503):
                time.sleep(2.0 * (attempt + 1))
                continue
            return None
        return None

    try:
        summary = _get_summary(common_name)
        if not summary:
            r = client.get(WIKI_SEARCH_URL, params={
                "action": "query", "list": "search", "srsearch": common_name,
                "srlimit": 1, "format": "json",
            }, timeout=10, headers=headers)
            r.raise_for_status()
            search = r.json().get("query", {}).get("search", [])
            if not search:
                return result
            summary = _get_summary(search[0]["title"])
            if not summary:
                return result

        result["wiki_title"] = summary.get("title")
        result["wiki_url"] = summary.get("content_urls", {}).get("desktop", {}).get("page")
        qid = summary.get("wikibase_item")
        result["wikidata_id"] = qid
        if not qid:
            return result

        r = client.get(f"https://www.wikidata.org/wiki/Special:EntityData/{qid}.json",
                       timeout=10, headers=headers)
        r.raise_for_status()
        entity = r.json().get("entities", {}).get(qid, {})
        claims = entity.get("claims", {})

        p225 = claims.get("P225") or []
        for c in p225:
            try:
                value = c["mainsnak"]["datavalue"]["value"]
                if isinstance(value, str) and value.strip():
                    result["candidate"] = value.strip()
                    break
            except (KeyError, TypeError):
                continue

        p105 = claims.get("P105") or []
        if p105:
            try:
                result["rank"] = p105[0]["mainsnak"]["datavalue"]["value"]["id"]
            except (KeyError, TypeError):
                pass

        # P1843 (taxon common name) is the vernacular name. The entity's
        # English label is not usable - Wikidata labels plant species by
        # their binomial ("Olea europaea"), not "Olive". Take the first
        # English P1843 value that differs from the scientific name.
        try:
            sci = (result["candidate"] or "").strip().lower()
            for c in claims.get("P1843") or []:
                value = c["mainsnak"].get("datavalue", {}).get("value", {})
                if not isinstance(value, dict) or value.get("language") != "en":
                    continue
                name = (value.get("text") or "").strip()
                if name and name.lower() != sci:
                    result["common_name"] = name
                    break
        except (AttributeError, TypeError, KeyError):
            pass
    except httpx.HTTPError as e:
        result["error"] = str(e)

    WIKI_CACHE[cache_key] = result
    return result


# ---------- LLM helpers ----------

def call_llm_json(client: httpx.Client, base_url: str, model: str, prompt: str) -> dict:
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.0,
        "response_format": {"type": "json_object"},
        "chat_template_kwargs": {"enable_thinking": False},
    }
    r = client.post(f"{base_url}/chat/completions", json=payload, timeout=300)
    r.raise_for_status()
    CALL_COUNTS["llm"] += 1
    raw = r.json()
    msg = raw["choices"][0]["message"]
    content = msg.get("content") or msg.get("reasoning_content") or ""
    try:
        return {"raw": raw, "parsed": json.loads(content)}
    except json.JSONDecodeError:
        return {"raw": raw, "parsed": {"_parse_error": True, "raw_content": content}}


def render_prompt(template_path: Path, input_obj: dict) -> str:
    return template_path.read_text().replace("{input_json}", json.dumps(input_obj, indent=2))


# ---------- PlantNet helpers ----------

def plantnet_top_k(e03_dir: Path | None, frame_image: str, k: int = 3) -> list[dict]:
    if not e03_dir or not (e03_dir / "scores.csv").exists():
        return []
    out = []
    with open(e03_dir / "scores.csv") as f:
        for row in csv.DictReader(f):
            if row["image"] != frame_image:
                continue
            if int(row["rank"]) <= k:
                out.append({
                    "rank": int(row["rank"]),
                    "scientific_name": row["scientific_name"],
                    "common_name": row["common_name"],
                    "score": float(row["score"]),
                })
    out.sort(key=lambda r: r["rank"])
    return out


def find_frame_for_mention(e03_dir: Path | None, mention_idx: int) -> str | None:
    if not e03_dir:
        return None
    frames_dir = e03_dir / "frames"
    if not frames_dir.exists():
        return None
    for p in sorted(frames_dir.glob(f"frame_{mention_idx:02d}_*.jpg")):
        return p.name
    return None


# ---------- Peel and validate ----------

def build_full_name(extract: dict) -> list[tuple[str, str]]:
    genus = extract.get("genus")
    species = extract.get("species")
    infra_rank = extract.get("infraspecific_rank")
    infra_ep = extract.get("infraspecific_epithet")

    candidates: list[tuple[str, str]] = []
    if genus and species and infra_rank and infra_ep:
        rank_for_gbif = {"subsp.": "SUBSPECIES", "ssp.": "SUBSPECIES",
                         "var.": "VARIETY", "f.": "FORM"}.get(infra_rank, "SUBSPECIES")
        candidates.append((f"{genus} {species} {infra_rank} {infra_ep}", rank_for_gbif))
    if genus and species:
        candidates.append((f"{genus} {species}", "SPECIES"))
    if genus:
        candidates.append((genus, "GENUS"))
    return candidates


def peel_and_validate(client: httpx.Client, extract: dict) -> dict:
    attempts: list[dict] = []
    candidates = build_full_name(extract)
    confirmed: dict = {
        "confirmed_genus": None,
        "confirmed_species": None,
        "confirmed_infraspecific_rank": None,
        "confirmed_infraspecific_epithet": None,
        "confirmed_cultivar": None,
        "highest_confirmed_rank": None,
        "gbif_attempts": attempts,
        "peeled_off": [],
    }
    extract_cultivar = extract.get("cultivar")

    for name, want_rank in candidates:
        match = gbif_match(client, name)
        if match.get("synonym"):
            match = follow_synonym(client, match)
        attempts.append({"query": name, "want_rank": want_rank,
                         "matchType": match.get("matchType"),
                         "canonicalName": match.get("canonicalName"),
                         "rank": match.get("rank"),
                         "kingdom": match.get("kingdom"),
                         "family": match.get("family"),
                         "synonym_followed_from": match.get("_followed_synonym_from")})

        if want_rank == "GENUS":
            if gbif_confirms_genus(match):
                confirmed["confirmed_genus"] = match.get("genus") or match.get("canonicalName")
                confirmed["highest_confirmed_rank"] = "genus"
                if extract_cultivar:
                    confirmed["peeled_off"].append("cultivar")
                if extract.get("species"):
                    confirmed["peeled_off"].append("species")
                if extract.get("infraspecific_epithet"):
                    confirmed["peeled_off"].append("infraspecific")
                break
        elif gbif_confirms_at_rank(match, want_rank):
            confirmed["confirmed_genus"] = match.get("genus")
            if want_rank in ("SPECIES", "SUBSPECIES", "VARIETY", "FORM"):
                tokens = (match.get("canonicalName") or "").split()
                if len(tokens) >= 2:
                    confirmed["confirmed_species"] = tokens[1]
                if want_rank != "SPECIES":
                    for i, t in enumerate(tokens):
                        if t in INFRASPECIFIC_MARKERS and i + 1 < len(tokens):
                            confirmed["confirmed_infraspecific_rank"] = t
                            confirmed["confirmed_infraspecific_epithet"] = tokens[i + 1]
                            break
                if confirmed["confirmed_infraspecific_epithet"]:
                    confirmed["highest_confirmed_rank"] = "infraspecific"
                elif confirmed["confirmed_species"]:
                    confirmed["highest_confirmed_rank"] = "species"
                else:
                    confirmed["highest_confirmed_rank"] = "genus"
                if extract_cultivar:
                    confirmed["peeled_off"].append("cultivar")
                break

    if confirmed["confirmed_species"] and extract_cultivar:
        confirmed["confirmed_cultivar"] = extract_cultivar
        if confirmed["highest_confirmed_rank"] in ("species", "infraspecific"):
            confirmed["highest_confirmed_rank"] = "cultivar"
        confirmed["peeled_off"] = [p for p in confirmed["peeled_off"] if p != "cultivar"]

    return confirmed


# ---------- Reconsider trigger ----------

def _linguistic_evidence_is_strong(
    extract: dict,
    validated: dict,
    forms: dict,
    wiki_suggestion: dict | None,
) -> bool:
    """Tests whether the prior linguistic resolution has structured support.
    A speaker-named Latin token (binomial_phrase or single_token_phrase),
    a GBIF EXACT validation, or a Wikipedia 1:1 mapping all count as
    structured support.
    """
    if extract.get("genus") and validated.get("highest_confirmed_rank") in (
        "species", "infraspecific", "cultivar"
    ) and not validated.get("peeled_off"):
        return True
    if forms.get("binomial_phrase") or forms.get("single_token_phrase"):
        return True
    if wiki_suggestion and wiki_suggestion.get("canonical_taxon_name"):
        return True
    return False


def _plantnet_top3_coherent(plantnet: list[dict]) -> bool:
    """Top-3 share a family/genus signal. Returns True if at least 2 of the
    top-3 are from the same genus."""
    if len(plantnet) < 2:
        return False
    genera = []
    for c in plantnet[:3]:
        sci = c.get("scientific_name") or ""
        if sci:
            genera.append(sci.split()[0])
    if not genera:
        return False
    top_g = genera[0]
    return sum(1 for g in genera if g == top_g) >= 2


def should_reconsider(
    extract: dict,
    validated: dict,
    plantnet: list[dict],
    forms: dict,
    wiki_suggestion: dict | None,
) -> tuple[bool, str]:
    """E-08 cascade. Order: cheapest checks first.

      1. SKIP if extract confidence >= 0.75 AND linguistic evidence is strong
         (speaker named a Latin token, GBIF validated at species+, OR Wikipedia
         mapping exists). The prior resolution has structured support.
      2. FIRE on low_confidence (extract confidence < 0.5).
      3. FIRE on PlantNet >= 0.6 AND top-3 coherent AND linguistic evidence
         is NOT strong. Image evidence is high-confidence AND internally
         consistent AND it isn't competing with structured linguistic support.
      4. Otherwise SKIP.

    Family mismatch alone is NO LONGER a trigger - it was firing too aggressively
    in E-07 (bottle tree -> Acer was the canonical regression).
    """
    conf = float(extract.get("confidence") or 0.0)

    if conf >= RECONSIDER_SKIP_CONFIDENCE:
        if _linguistic_evidence_is_strong(extract, validated, forms, wiki_suggestion):
            return False, "skipped: high confidence with structured linguistic support"

    if conf < RECONSIDER_LOW_CONFIDENCE:
        return True, "low_confidence"

    if plantnet:
        top = plantnet[0]
        pn_score = float(top.get("score") or 0.0)
        if pn_score >= RECONSIDER_PLANTNET_STRONG and _plantnet_top3_coherent(plantnet):
            if not _linguistic_evidence_is_strong(extract, validated, forms, wiki_suggestion):
                return True, "plantnet_strong_and_coherent"

    return False, "no signal"


# ---------- Per-mention resolver ----------

# ---------- Candidate aggregation and threshold logic (E-12) ----------
#
# The resolver outputs a ranked candidate list per mention. Evidence is grouped
# into three INDEPENDENT slots:
#
#   text     - LLM extract / LLM reconsider / GBIF validation / Wikipedia P225
#              These are correlated: the LLM sees Wikipedia in its input, and
#              GBIF "validates" the LLM's pick. They are different views of the
#              SAME decision, not independent corroborations. Combine via max.
#   image    - PlantNet. Independent: looks at pixels, not text. Strong
#              disagreement is informative.
#   garden_context - what the user has already told the system. Three
#              channels: within-run discourse anchors (prior_local_resolutions),
#              and cross-run known_genera membership / known_corrections
#              lookups. Tiebreakers, never promoters (REQ-039/040).
#
# A candidate's score is the max across its populated slots, plus a small
# multi-slot bonus only when slots agree on the same taxon. This stops a
# 3-text-channel "agreement" from beating a strong independent PlantNet hit.

# Channel -> slot mapping. Channels in the same slot don't reinforce each other.
# The garden-context slot has three channels: within-run discourse anchors, and
# the cross-run known_genera / known_corrections (REQ-039, REQ-040).
SLOT_OF_CHANNEL = {
    "llm_extract": "text",
    "llm_reconsider": "text",
    "gbif_exact": "text",
    "gbif_fuzzy": "text",
    "wikipedia_p225": "text",
    "plantnet": "image",
    "discourse_canonical": "garden_context",
    "discourse_stable": "garden_context",
    "discourse_supported": "garden_context",
    "known_genera": "garden_context",
    "known_corrections": "garden_context",
    "nearby_thematic": "text",  # nearby is inside the LLM input, so it's text-correlated
}

# How much a channel within its slot contributes (multiplied by its `value`
# field where one is supplied; otherwise the weight is the contribution).
CHANNEL_WEIGHTS = {
    "llm_extract": 1.0,          # value = LLM confidence 0..1
    "llm_reconsider": 1.0,       # value = reconsider confidence 0..1
    "gbif_exact": 0.90,          # GBIF EXACT validation of LLM's pick
    "gbif_fuzzy": 0.60,
    "wikipedia_p225": 0.75,
    "plantnet": 1.0,             # value = PlantNet top-k score
    "discourse_canonical": 0.90,
    "discourse_stable": 0.80,
    "discourse_supported": 0.60,
    # Garden-context tiebreakers (REQ-039/040). Deliberately low: they break
    # ties between comparable candidates, they do not promote on their own.
    "known_genera": 0.40,        # binary membership; weight IS the contribution
    "known_corrections": 1.0,    # value = correction-strength 0..1 (count-scaled)
    "nearby_thematic": 0.50,
}

# Thresholds. See classify_top_candidate below.
AUTO_CONFIRM_SCORE_MULTI = 0.80     # >= this AND two or more independent slots
AUTO_CONFIRM_SCORE_SOLO = 0.90      # >= this is auto-confirm on its own slot
REVIEW_FLOOR = 0.30                 # below this in best slot -> needs_id


def _taxon_key(genus, species=None, infra_rank=None, infra_ep=None, cultivar=None):
    """Canonical key for merging candidates that name the same taxon."""
    return (genus or None, species or None, infra_rank or None,
            infra_ep or None, cultivar or None)


def _add_candidate(candidates: list[dict], taxon_key: tuple, channel: str,
                   channel_value: float, evidence: dict,
                   common_name: str | None = None) -> None:
    """Insert or merge a candidate into the list. Same taxon -> merge channels.

    `common_name` is the candidate's common name (PlantNet supplies one); it is
    set on a new candidate and back-filled onto an existing one that has none.
    """
    cn = (common_name or "").strip() or None
    # Find existing
    for c in candidates:
        if (c["genus"], c["species"], c["infraspecific_rank"],
            c["infraspecific_epithet"], c["cultivar"]) == taxon_key:
            c["evidence"].append({"channel": channel, "value": channel_value, **evidence})
            if cn and not c.get("common_name"):
                c["common_name"] = cn
            return
    g, s, ir, ie, cv = taxon_key
    candidates.append({
        "genus": g, "species": s,
        "infraspecific_rank": ir, "infraspecific_epithet": ie,
        "cultivar": cv,
        "common_name": cn,
        "evidence": [{"channel": channel, "value": channel_value, **evidence}],
        # score filled by score_candidates() below
        "score": 0.0,
    })


def _channel_contribution(ev: dict) -> float:
    """Score contribution of a single evidence entry within its slot."""
    ch = ev["channel"]
    weight = CHANNEL_WEIGHTS.get(ch, 0.5)
    val = float(ev.get("value") or 0.0)
    # Channels that supply their own confidence (LLM, PlantNet) multiply
    # their weight by that confidence. Structured channels (GBIF, Wikipedia,
    # discourse anchors) have a normalised value of 1.0 - the weight is the
    # contribution.
    if ch in ("llm_extract", "llm_reconsider", "plantnet"):
        return weight * val
    if val and val > 0:
        return weight * val
    return weight


def score_candidates(candidates: list[dict]) -> None:
    """Slot-based scoring. Each candidate's score is the max across its
    populated slots, plus a multi-slot bonus when two or more independent
    slots support the same taxon.

    Stores `slot_scores` on each candidate for transparency in the JSON output.
    """
    for c in candidates:
        slot_scores: dict[str, float] = {"text": 0.0, "image": 0.0, "garden_context": 0.0}
        for ev in c["evidence"]:
            slot = SLOT_OF_CHANNEL.get(ev["channel"], "text")
            contrib = _channel_contribution(ev)
            if contrib > slot_scores[slot]:
                slot_scores[slot] = contrib
        c["slot_scores"] = slot_scores

        active_slots = [s for s, v in slot_scores.items() if v > 0.0]
        if not active_slots:
            c["score"] = 0.0
            c["n_slots"] = 0
            continue
        base = max(slot_scores.values())
        # Multi-slot bonus: independent slots agreeing on the same taxon.
        # +0.10 for the second slot, +0.05 for a third. Cap at +0.15.
        n_extra = max(0, len(active_slots) - 1)
        bonus = 0.10 * min(n_extra, 1) + 0.05 * max(0, n_extra - 1)
        c["score"] = min(1.0, base + bonus)
        c["n_slots"] = len(active_slots)
    candidates.sort(key=lambda c: -c["score"])


def classify_top_candidate(candidates: list[dict]) -> tuple[str, dict | None]:
    """Decide auto_confirm / needs_review / needs_id from the ranked candidates.

    Key rules:
      - auto_confirm:  top has multi-slot agreement at >= AUTO_CONFIRM_SCORE_MULTI,
                       OR top is at >= AUTO_CONFIRM_SCORE_SOLO in any single slot,
                       AND there is no high-confidence DISAGREEING image-slot
                       candidate (image evidence pointing to a different genus).
      - needs_review:  the top is plausible but either too weak to auto-confirm,
                       or another candidate has independent image-slot evidence
                       at a meaningful level.
      - needs_id:      no candidate has any slot above REVIEW_FLOOR.

    The disagreement check is the critical fix: when text-slot says X and
    image-slot independently says Y at meaningful score, surface for user
    review even if the text-slot looks confident on its own.
    """
    if not candidates:
        return "needs_id", None
    top = candidates[0]
    score = top["score"]
    slot_scores = top.get("slot_scores", {})
    top_genus = top.get("genus")

    # Image-slot disagreement: any other candidate whose image-slot is >= 0.5
    # and has a different genus than the top candidate's? If so, the user
    # should see this conflict, never auto-confirm.
    image_disagreement = False
    for c in candidates[1:]:
        if c.get("genus") == top_genus:
            continue
        img = c.get("slot_scores", {}).get("image", 0.0)
        if img >= 0.5:
            image_disagreement = True
            break

    # If the TOP itself has overwhelming image-slot evidence (>=0.9), trust
    # it - PlantNet at that score is independent confirmation of the text.
    top_image = slot_scores.get("image", 0.0)

    if image_disagreement and top_image < 0.9:
        # Text-led top while image disagrees. Surface to user.
        if score >= REVIEW_FLOOR:
            return "needs_review", top
        return "needs_id", top

    if score >= AUTO_CONFIRM_SCORE_SOLO:
        return "auto_confirm", top
    if score >= AUTO_CONFIRM_SCORE_MULTI and top.get("n_slots", 0) >= 2:
        return "auto_confirm", top
    if score >= REVIEW_FLOOR:
        return "needs_review", top
    return "needs_id", top


def resolve_mention(
    client: httpx.Client,
    base_url: str,
    model: str,
    mention: dict,
    mention_idx: int,
    nearby: list[dict],
    e03_dir: Path | None,
    out_root: Path,
    discourse=None,  # DiscourseMemory; deliberately untyped to keep import optional
    garden_context: dict | None = None,  # {"known_genera": set, "known_corrections": list}
) -> dict:
    mid = mention["id"]
    m_dir = out_root / mid
    m_dir.mkdir(parents=True, exist_ok=True)
    (m_dir / "input.json").write_text(json.dumps(mention, indent=2))

    forms = mention.get("forms") or {}
    reference = mention.get("reference") or {}
    contains_identity_claim = bool(mention.get("contains_identity_claim", False))
    any_form_populated = any(forms.get(k) for k in (
        "binomial_phrase", "single_token_phrase",
        "common_name_phrase", "cultivar_phrase"
    ))

    result = {
        "mention_id": mid,
        "spoken_text": mention["spoken_text"],
        "forms": forms,
        "reference": reference,
        "contains_identity_claim": contains_identity_claim,
        "side_context": mention["side_context"],
        # E-12: ranked candidate list, populated as evidence sources fire.
        # `confirmed_*` and `needs_review`/`needs_id` are derived from
        # `candidates` by `classify_top_candidate` at the end of this function.
        "candidates": [],
        "status": "needs_id",
        "top_candidate": None,
        # Kept for backwards-compatible eval and downstream consumers. These
        # are derived from the top candidate after threshold classification.
        "confirmed_genus": None,
        "confirmed_species": None,
        "confirmed_infraspecific_rank": None,
        "confirmed_infraspecific_epithet": None,
        "confirmed_cultivar": None,
        "confidence_at_genus": 0.0,
        "confidence_at_species": 0.0,
        "confidence_at_infraspecific": 0.0,
        "confidence_at_cultivar": 0.0,
        "highest_confirmed_rank": None,
        "alternatives": [],
        "plantnet_offered": [],
        "needs_review": False,
        "needs_id": False,
        "reason": "",
        "reconsidered": False,
        "wikipedia_suggested": None,
        "resolution_path": [],
    }

    # Pure back-reference with no fresh identifier: the resolver does no
    # identification work, but it still emits ONE rank-1 candidate with a null
    # identity and status needs_id. It must NOT return an empty candidate list:
    # write_inventory builds one observation per rank-1 candidate, so a mention
    # with no candidate row produces no observation and the sighting plus its
    # spoken count is lost silently (REQ-033; see journal 2026-05-17).
    if (reference.get("is_deictic") and reference.get("attach_to_previous")
            and not any_form_populated and not contains_identity_claim):
        result["reason"] = "pure deictic back-reference; not resolved"
        result["status"] = "needs_id"
        result["needs_id"] = True
        result["candidates"] = [{
            "genus": UNIDENTIFIED_GENUS,
            "species": None, "cultivar": None, "common_name": None,
            "score": 0.0, "slot_scores": {}, "evidence": [],
        }]
        result["resolution_path"].append({"step": "skip", "why": "deictic_no_identifier"})
        (m_dir / "resolution.json").write_text(json.dumps(result, indent=2))
        return result

    # PlantNet evidence travels on the mention dict as `plantnet_candidates`,
    # a (possibly empty) list of {rank, scientific_name, common_name, score}.
    # The app supplies it from the `plantnet_candidates` DB table. If a caller
    # omits the key, fall back to the e03_dir file lookup - this path exists
    # ONLY for the standalone experiment runner (pipeline/test.py --e03) and
    # is never reachable from the app, which always sets the key explicitly.
    if "plantnet_candidates" in mention:
        plantnet = mention["plantnet_candidates"]
    else:
        frame = find_frame_for_mention(e03_dir, mention_idx)
        plantnet = plantnet_top_k(e03_dir, frame, k=3) if frame else []
    result["plantnet_offered"] = plantnet

    # Image-primary path: the speaker did not attempt identification.
    # Build candidates from PlantNet alone (no LLM call) and let the
    # threshold classifier decide auto_confirm vs needs_review vs needs_id.
    if not contains_identity_claim:
        result["resolution_path"].append({"step": "plantnet_only", "results": plantnet})
        _build_candidates_and_classify(
            result,
            extract=None, reconsider=None, validated=None,
            plantnet=plantnet,
            wiki_suggestion=None, fuzzy_suggestions=None,
            prior_local_resolutions=None,
            garden_context=garden_context,
        )
        (m_dir / "resolution.json").write_text(json.dumps(result, indent=2))
        return result

    # 1. Pre-fetch GBIF + Wikipedia for every identifier-shaped string the
    # speaker uttered. Under the additive parse schema, the same word may
    # appear in single_token_phrase, common_name_phrase, or both - we do not
    # know which structured source will resolve it. So we union the candidates
    # and try both lookup pipelines on each. The resolver weighs the results.
    #
    # Per chatgpt-fb 13/5/26-3: "Stop routing lookups by parse field name. All
    # identifier-like strings get queried against all structured sources."
    lookup_candidates: list[str] = []
    seen: set[str] = set()

    def _add(s: str | None) -> None:
        if not s:
            return
        s2 = s.strip()
        if not s2:
            return
        key = s2.lower()
        if key in seen:
            return
        seen.add(key)
        lookup_candidates.append(s2)

    _add(forms.get("binomial_phrase"))
    _add(forms.get("single_token_phrase"))
    _add(forms.get("common_name_phrase"))
    _add(forms.get("cultivar_phrase"))

    # GBIF candidate queries. For multi-word phrases we also query each word
    # alone to allow a genus-level lookup to succeed when the speaker uttered
    # a binomial-shaped phrase that doesn't validate as a real binomial.
    gbif_queries: list[str] = []
    g_seen: set[str] = set()
    def _gadd(q: str) -> None:
        if q and q not in g_seen:
            g_seen.add(q)
            gbif_queries.append(q)
    for cand in lookup_candidates:
        parts = cand.split()
        if len(parts) == 1:
            _gadd(parts[0].capitalize())
        elif len(parts) >= 2:
            _gadd(f"{parts[0].capitalize()} {parts[1].lower()}")
            _gadd(parts[0].capitalize())
            _gadd(parts[1].lower())

    fuzzy_suggestions = []
    for q in gbif_queries:
        gm = gbif_match(client, q)
        sug = None
        if gm.get("kingdom") == "Plantae" and gm.get("canonicalName"):
            mt = gm.get("matchType")
            rank = gm.get("rank")
            if mt == "FUZZY":
                sug = {"input": q, "canonicalName": gm.get("canonicalName"),
                       "rank": rank, "confidence": gm.get("confidence"),
                       "source": "gbif_fuzzy"}
            elif mt == "HIGHERRANK" and rank in (
                "GENUS", "SPECIES", "SUBSPECIES", "VARIETY", "FORM"
            ):
                sug = {"input": q, "canonicalName": gm.get("canonicalName"),
                       "rank": rank, "confidence": gm.get("confidence"),
                       "source": "gbif_higherrank"}
        fuzzy_suggestions.append({"input": q, "match": gm, "suggestion": sug})
    (m_dir / "gbif_pre_fetch.json").write_text(json.dumps(fuzzy_suggestions, indent=2))

    # 1b. Wikipedia/Wikidata lookup on every candidate. The cache deduplicates
    # repeated calls. We surface suggestions whose P225 candidate doesn't
    # exactly match the queried string (so "Callitris -> Callitris" gets
    # filtered out as a no-op while "yuzu -> Citrus x junos" is kept).
    WIKI_RANK_QID_TO_LEVEL = {
        "Q7432": "species",
        "Q34740": "genus",
        "Q227936": "subspecies",
        "Q767728": "variety",
        "Q302862": "form",
        "Q35409": "family",
        "Q36732": "order",
    }
    # Strip leading articles ("a", "an", "the") before querying Wikipedia.
    # English article words confuse Wikipedia's title lookup ("an azalea" -> 404
    # while "azalea" returns the article). Plain stem matches the actual title.
    def _strip_article(s: str) -> str:
        toks = s.strip().split(maxsplit=1)
        if len(toks) == 2 and toks[0].lower() in ("a", "an", "the"):
            return toks[1]
        return s

    wiki_results: list[dict] = []
    primary_wiki_suggestion = None
    for cand in lookup_candidates:
        query = _strip_article(cand)
        wiki = wikipedia_lookup(client, query)
        wiki_results.append({"input": cand, "query": query, "result": wiki})
        if wiki.get("candidate"):
            qid = wiki.get("rank")
            rank_level = WIKI_RANK_QID_TO_LEVEL.get(qid)
            entry = {
                "queried": cand,
                "wikipedia_title": wiki.get("wiki_title"),
                "canonical_taxon_name": wiki.get("candidate"),
                "common_name": wiki.get("common_name"),
                "rank_qid": qid,
                "rank_level": rank_level,
            }
            # Prefer the first non-trivial mapping (one where the canonical
            # differs from the queried string, modulo case) for the LLM input.
            # If only same-as-input results, that's still useful as confirmation.
            if primary_wiki_suggestion is None:
                primary_wiki_suggestion = entry
            elif (primary_wiki_suggestion["canonical_taxon_name"].lower()
                  == primary_wiki_suggestion["queried"].lower()
                  and entry["canonical_taxon_name"].lower() != entry["queried"].lower()):
                primary_wiki_suggestion = entry
    if wiki_results:
        (m_dir / "wikipedia_pre_fetch.json").write_text(json.dumps(wiki_results, indent=2))
    wiki_suggestion = primary_wiki_suggestion
    result["wikipedia_suggested"] = (
        primary_wiki_suggestion["canonical_taxon_name"]
        if primary_wiki_suggestion else None
    )

    # Discourse anchors: earlier resolved mentions whose surface-form family
    # phonetically matches this one. Only stable/canonical anchors surface
    # (anchor-poisoning guard).
    prior_local_resolutions = (
        discourse.anchors_for_forms(forms) if discourse is not None else []
    )
    result["prior_local_resolutions"] = prior_local_resolutions

    # 2. LLM extract
    input_obj = {
        "forms": {
            "binomial_phrase": forms.get("binomial_phrase"),
            "single_token_phrase": forms.get("single_token_phrase"),
            "common_name_phrase": forms.get("common_name_phrase"),
            "cultivar_phrase": forms.get("cultivar_phrase"),
        },
        "reference": {
            "is_deictic": bool(reference.get("is_deictic")),
            "attach_to_previous": bool(reference.get("attach_to_previous")),
        },
        "side_context": mention["side_context"],
        "contains_identity_claim": contains_identity_claim,
        "nearby_mentions": [
            {"spoken_text": n["spoken_text"],
             "forms": (n.get("forms") or {}),
             "resolved_genus": n.get("_resolved_genus"),
             "resolved_species": n.get("_resolved_species")}
            for n in nearby
        ],
        "plantnet_candidates": [c for c in plantnet if c["score"] >= PLANTNET_FLOOR],
        "gbif_fuzzy_suggestions": [f["suggestion"] for f in fuzzy_suggestions if f["suggestion"]],
        "wikipedia_suggestion": wiki_suggestion,
        "prior_local_resolutions": prior_local_resolutions,
    }
    extract_prompt = render_prompt(PROMPTS / "extract.md", input_obj)
    llm = call_llm_json(client, base_url, model, extract_prompt)
    (m_dir / "llm_extract.json").write_text(json.dumps({
        "prompt": extract_prompt, "raw_response": llm["raw"], "parsed": llm["parsed"]
    }, indent=2))
    extract = llm["parsed"]
    if extract.get("_parse_error"):
        result["resolution_path"].append({"step": "llm_extract", "result": "parse_error"})
        # No LLM evidence; rely on PlantNet/Wikipedia/discourse for candidates
        _build_candidates_and_classify(
            result, extract=None, reconsider=None, validated=None,
            plantnet=plantnet, wiki_suggestion=wiki_suggestion,
            fuzzy_suggestions=[f["suggestion"] for f in fuzzy_suggestions],
            prior_local_resolutions=prior_local_resolutions,
            garden_context=garden_context,
        )
        (m_dir / "resolution.json").write_text(json.dumps(result, indent=2))
        return result

    result["alternatives"] = extract.get("alternatives") or []
    result["resolution_path"].append({"step": "llm_extract", "result": extract})

    # 3. Peel-and-validate
    validated = peel_and_validate(client, extract)
    (m_dir / "validation.json").write_text(json.dumps(validated, indent=2))
    result["resolution_path"].append({"step": "peel_and_validate", "result": validated})

    extract_conf = float(extract.get("confidence") or 0.0)

    # 4. Reconsider trigger
    fire, trigger_reason = should_reconsider(extract, validated, plantnet, forms, wiki_suggestion)
    (m_dir / "reconsider_trigger.json").write_text(json.dumps({
        "fire": fire, "reason": trigger_reason,
        "extract_confidence": extract_conf,
        "alternatives": extract.get("alternatives") or [],
        "plantnet_top_1": plantnet[0] if plantnet else None,
        "plantnet_top_3_coherent": _plantnet_top3_coherent(plantnet),
        "linguistic_evidence_strong": _linguistic_evidence_is_strong(
            extract, validated, forms, wiki_suggestion
        ),
    }, indent=2))

    if not fire:
        _build_candidates_and_classify(
            result, extract=extract, reconsider=None, validated=validated,
            plantnet=plantnet, wiki_suggestion=wiki_suggestion,
            fuzzy_suggestions=[f["suggestion"] for f in fuzzy_suggestions],
            prior_local_resolutions=prior_local_resolutions,
            garden_context=garden_context,
        )
        _maybe_record_discourse(discourse, mid, mention, result, validated,
                                extract, plantnet, wiki_suggestion)
        (m_dir / "resolution.json").write_text(json.dumps(result, indent=2))
        return result

    # 5. Reconsider call - branched on null vs non-null prior.
    # Null prior: use reconsider_null.md with three concrete escalation paths
    # (structured / visual / discourse). No free generation. Forbid invented
    # phonetic correspondences.
    # Non-null prior: use reconsider.md with burden-of-proof framing.
    prior_is_null = extract.get("genus") is None
    reconsider_input = {
        "forms": input_obj["forms"],
        "reference": input_obj["reference"],
        "contains_identity_claim": contains_identity_claim,
        "side_context": mention["side_context"],
        "nearby_mentions": input_obj["nearby_mentions"],
        "prior_answer": {
            "genus": extract.get("genus"), "species": extract.get("species"),
            "infraspecific_rank": extract.get("infraspecific_rank"),
            "infraspecific_epithet": extract.get("infraspecific_epithet"),
            "cultivar": extract.get("cultivar"),
            "confidence": extract.get("confidence"),
            "reason": extract.get("reason"),
            "alternatives": extract.get("alternatives") or [],
        },
        "plantnet_top_3": plantnet,
        "gbif_fuzzy_suggestions": input_obj["gbif_fuzzy_suggestions"],
        "wikipedia_suggestion": input_obj["wikipedia_suggestion"],
        "prior_local_resolutions": input_obj["prior_local_resolutions"],
        "trigger": trigger_reason,
    }
    reconsider_template = "reconsider_null.md" if prior_is_null else "reconsider.md"
    reconsider_prompt = render_prompt(PROMPTS / reconsider_template, reconsider_input)
    llm_r = call_llm_json(client, base_url, model, reconsider_prompt)
    (m_dir / "llm_reconsider.json").write_text(json.dumps({
        "template": reconsider_template,
        "prompt": reconsider_prompt, "raw_response": llm_r["raw"], "parsed": llm_r["parsed"]
    }, indent=2))
    reconsider = llm_r["parsed"]
    result["resolution_path"].append({"step": "llm_reconsider", "result": reconsider})

    if reconsider.get("_parse_error"):
        # Reconsider failed; build candidates from extract + validation only
        _build_candidates_and_classify(
            result, extract=extract, reconsider=None, validated=validated,
            plantnet=plantnet, wiki_suggestion=wiki_suggestion,
            fuzzy_suggestions=[f["suggestion"] for f in fuzzy_suggestions],
            prior_local_resolutions=prior_local_resolutions,
            garden_context=garden_context,
        )
        (m_dir / "resolution.json").write_text(json.dumps(result, indent=2))
        return result

    validated_r = peel_and_validate(client, reconsider)
    (m_dir / "validation_reconsider.json").write_text(json.dumps(validated_r, indent=2))
    result["resolution_path"].append(
        {"step": "peel_and_validate_reconsider", "result": validated_r}
    )

    # Pick whichever validated more deeply as the validation source for
    # candidate building. The candidate machinery sees BOTH extract and
    # reconsider outputs and weighs them via the channel scoring.
    rank_score = {"genus": 1, "species": 2, "infraspecific": 3, "cultivar": 4}
    prior_rank = rank_score.get(validated.get("highest_confirmed_rank") or "", 0)
    new_rank = rank_score.get(validated_r.get("highest_confirmed_rank") or "", 0)
    use_validated = (
        validated_r
        if (new_rank >= prior_rank and validated_r["confirmed_genus"])
        else validated
    )
    result["reconsidered"] = (use_validated is validated_r)

    _build_candidates_and_classify(
        result, extract=extract, reconsider=reconsider, validated=use_validated,
        plantnet=plantnet, wiki_suggestion=wiki_suggestion,
        fuzzy_suggestions=[f["suggestion"] for f in fuzzy_suggestions],
        prior_local_resolutions=prior_local_resolutions,
        garden_context=garden_context,
    )

    _maybe_record_discourse(discourse, mid, mention, result, use_validated,
                            llm["parsed"], plantnet, wiki_suggestion)
    (m_dir / "resolution.json").write_text(json.dumps(result, indent=2))
    return result


def _maybe_record_discourse(discourse, mid, mention, result, validated,
                            extract, plantnet, wiki_suggestion):
    """Record this mention's resolution into discourse memory iff a genus was
    confirmed. Idempotent shape: safe to call before any successful return."""
    if discourse is None or not result.get("confirmed_genus"):
        return
    evidence_basis = _evidence_basis_tags(
        mention, result, validated, extract, plantnet, wiki_suggestion
    )
    discourse.record_resolution(
        mention_id=mid,
        forms=mention.get("forms") or {},
        resolved_genus=result.get("confirmed_genus"),
        resolved_species=result.get("confirmed_species"),
        confidence=max(
            result["confidence_at_genus"], result["confidence_at_species"],
            result["confidence_at_infraspecific"], result["confidence_at_cultivar"],
        ),
        evidence_basis=evidence_basis,
    )


def _evidence_basis_tags(
    mention: dict, result: dict, validated: dict, extract: dict,
    plantnet: list[dict], wiki_suggestion: dict | None,
) -> list[str]:
    """Categorise how this resolution was reached, so the discourse module
    can later award the right anchor strength. Pure read-side: no side
    effects on result."""
    tags: list[str] = []

    forms = mention.get("forms") or {}
    if forms.get("binomial_phrase") and result.get("confirmed_species"):
        tags.append("explicit_binomial")

    # GBIF EXACT match (vs FUZZY)
    for attempt in validated.get("gbif_attempts") or []:
        if attempt.get("matchType") == "EXACT" and attempt.get("kingdom") == "Plantae":
            tags.append("gbif_exact")
            tags.append("structured_match")
            break

    # Wikipedia P225 mapping used by extract (the wiki_suggestion was non-null
    # and the resolver's confirmed genus matches it)
    if wiki_suggestion and wiki_suggestion.get("canonical_taxon_name"):
        wiki_genus = wiki_suggestion["canonical_taxon_name"].split()[0]
        if result.get("confirmed_genus") == wiki_genus:
            tags.append("wikipedia_p225")
            tags.append("wikipedia_match")
            if "structured_match" not in tags:
                tags.append("structured_match")

    # Strong PlantNet corroboration (top-1 >= 0.5 AND same genus as result)
    if plantnet and result.get("confirmed_genus"):
        top = plantnet[0]
        if float(top.get("score") or 0.0) >= 0.5:
            pn_genus = (top.get("scientific_name") or "").split()[0]
            if pn_genus == result.get("confirmed_genus"):
                tags.append("plantnet_strong")

    return tags


def _correction_strength(count: int) -> float:
    """Map a known-corrections `count` to a 0..1 channel value (REQ-040).

    1 -> weak hint, 2 -> stronger, 3+ -> strong. Capped at 1.0.
    """
    if count >= 3:
        return 1.0
    if count == 2:
        return 0.70
    if count == 1:
        return 0.40
    return 0.0


def _mention_correction_keys(forms: dict) -> set[tuple[str, str]]:
    """The (normalised_surface_form, phonetic_code) keys a mention can match a
    known-corrections row on. One per populated identifier form slot."""
    metaphone_code, normalise_surface_form = _discourse_helpers()

    keys: set[tuple[str, str]] = set()
    for slot in ("binomial_phrase", "single_token_phrase",
                 "common_name_phrase", "cultivar_phrase"):
        val = forms.get(slot)
        if not val:
            continue
        norm = normalise_surface_form(val)
        if norm:
            keys.add((norm, metaphone_code(norm)))
    return keys


def _add_garden_context_channels(
    candidates: list[dict], forms: dict, garden_context: dict | None
) -> None:
    """Apply the known_genera and known_corrections channels (REQ-039/040).

    known_genera: for every candidate whose genus is in the user's live
    inventory, add a `known_genera` evidence entry. Membership only - it never
    creates a candidate, so it cannot promote an identity the evidence did not
    already raise.

    known_corrections: if the mention's surface form matches a recorded
    correction, add a `known_corrections` entry (count-scaled) to the candidate
    for the corrected identity, creating that candidate if absent - the
    correction is the user stating the answer for this surface form.
    """
    if not garden_context:
        return

    known_genera = garden_context.get("known_genera") or set()
    for c in candidates:
        if c["genus"] in known_genera:
            c["evidence"].append({
                "channel": "known_genera", "value": 1.0,
                "source": "known_genera", "genus": c["genus"],
            })

    corrections = garden_context.get("known_corrections") or []
    if corrections:
        mention_keys = _mention_correction_keys(forms)
        for row in corrections:
            key = (row.get("spoken_normalised"), row.get("phonetic_code"))
            if key not in mention_keys:
                continue
            value = _correction_strength(int(row.get("count") or 0))
            if value <= 0.0:
                continue
            _add_candidate(
                candidates,
                _taxon_key(row.get("chosen_genus"), row.get("chosen_species"),
                           cultivar=row.get("chosen_cultivar")),
                channel="known_corrections",
                channel_value=value,
                evidence={"source": "known_corrections",
                          "count": row.get("count"),
                          "spoken_normalised": row.get("spoken_normalised")},
            )


def _build_candidates_and_classify(
    result: dict,
    extract: dict | None,
    reconsider: dict | None,
    validated: dict | None,
    plantnet: list[dict],
    wiki_suggestion: dict | None,
    fuzzy_suggestions: list[dict] | None,
    prior_local_resolutions: list[dict] | None,
    garden_context: dict | None = None,
) -> None:
    """Accumulate candidates from every evidence source available in scope,
    score, classify, and write the top candidate's taxon back to result's
    legacy `confirmed_*` / `needs_review` / `needs_id` fields.

    Modifies result in place. Idempotent shape.
    """
    candidates: list[dict] = []

    # LLM extract candidate (the model's pick from text + structured + image)
    if extract and not extract.get("_parse_error"):
        g = extract.get("genus")
        if g:
            _add_candidate(candidates,
                _taxon_key(g, extract.get("species"),
                          extract.get("infraspecific_rank"),
                          extract.get("infraspecific_epithet"),
                          extract.get("cultivar")),
                channel="llm_extract",
                channel_value=float(extract.get("confidence") or 0.0),
                evidence={"source": "extract", "reason": extract.get("reason", "")[:120]},
            )
        # LLM alternatives - mid-rank candidates the LLM surfaced
        for alt in (extract.get("alternatives") or [])[:3]:
            ag = alt.get("genus")
            if ag:
                _add_candidate(candidates,
                    _taxon_key(ag, alt.get("species")),
                    channel="llm_extract",
                    channel_value=0.4,  # alternatives are weaker by construction
                    evidence={"source": "extract_alternative",
                              "reason": (alt.get("reason") or "")[:120]},
                )

    # LLM reconsider candidate (if it ran and didn't error)
    if reconsider and not reconsider.get("_parse_error"):
        g = reconsider.get("genus")
        if g:
            _add_candidate(candidates,
                _taxon_key(g, reconsider.get("species"),
                          reconsider.get("infraspecific_rank"),
                          reconsider.get("infraspecific_epithet"),
                          reconsider.get("cultivar")),
                channel="llm_reconsider",
                channel_value=float(reconsider.get("confidence") or 0.0),
                evidence={"source": "reconsider",
                          "decision": reconsider.get("decision"),
                          "reason": reconsider.get("reason", "")[:120]},
            )

    # GBIF validation - if peel-and-validate confirmed something, that's a
    # strong structured signal independent of the LLM's pick.
    if validated:
        vg = validated.get("confirmed_genus")
        if vg:
            channel = "gbif_exact"  # validated implies an EXACT (or HIGHERRANK genus) hit
            _add_candidate(candidates,
                _taxon_key(vg, validated.get("confirmed_species"),
                          validated.get("confirmed_infraspecific_rank"),
                          validated.get("confirmed_infraspecific_epithet"),
                          validated.get("confirmed_cultivar")),
                channel=channel,
                channel_value=1.0,
                evidence={"source": "gbif_validation",
                          "rank": validated.get("highest_confirmed_rank")},
            )

    # Wikipedia P225 suggestion (genus-level pick from the canonical mapping)
    if wiki_suggestion and wiki_suggestion.get("canonical_taxon_name"):
        cname = wiki_suggestion["canonical_taxon_name"]
        toks = cname.split()
        wg = toks[0] if toks else None
        ws = toks[1] if len(toks) >= 2 else None
        if wg:
            _add_candidate(candidates,
                _taxon_key(wg, ws),
                channel="wikipedia_p225",
                channel_value=1.0,
                evidence={"source": "wikipedia",
                          "queried": wiki_suggestion.get("common_name_queried"),
                          "rank_level": wiki_suggestion.get("rank_level")},
                common_name=wiki_suggestion.get("common_name"),
            )

    # GBIF FUZZY suggestions
    for sug in (fuzzy_suggestions or []):
        if not sug:
            continue
        cname = sug.get("canonicalName") or ""
        toks = cname.split()
        fg = toks[0] if toks else None
        fs = toks[1] if len(toks) >= 2 else None
        src = sug.get("source") or "gbif_fuzzy"
        if fg and src == "gbif_fuzzy":
            _add_candidate(candidates,
                _taxon_key(fg, fs),
                channel="gbif_fuzzy",
                channel_value=float(sug.get("confidence") or 50) / 100.0,
                evidence={"source": src, "input": sug.get("input"),
                          "rank": sug.get("rank")},
            )

    # PlantNet top-3 (with the PlantNet floor already applied by the caller -
    # we accept anything PlantNet returned with score >= 0.03 to seed the
    # candidate list; the threshold logic decides what's actionable)
    for pn in plantnet[:3]:
        sci = (pn.get("scientific_name") or "").strip()
        if not sci:
            continue
        toks = sci.split()
        pg = toks[0]
        ps = toks[1] if len(toks) >= 2 else None
        _add_candidate(candidates,
            _taxon_key(pg, ps),
            channel="plantnet",
            channel_value=float(pn.get("score") or 0.0),
            evidence={"source": "plantnet", "rank": pn.get("rank"),
                      "score": pn.get("score")},
            common_name=pn.get("common_name"),
        )

    # Discourse anchors (already filtered to supported/stable/canonical by
    # discourse.anchors_for_forms)
    for anchor in (prior_local_resolutions or []):
        ag = anchor.get("resolved_genus")
        if not ag:
            continue
        strength = anchor.get("anchor_strength")
        chan = {
            "canonical": "discourse_canonical",
            "stable": "discourse_stable",
            "supported": "discourse_supported",
        }.get(strength, "discourse_supported")
        _add_candidate(candidates,
            _taxon_key(ag, anchor.get("resolved_species")),
            channel=chan,
            channel_value=1.0,
            evidence={"source": "discourse",
                      "anchor_strength": strength,
                      "family": anchor.get("surface_form_family"),
                      "basis": anchor.get("anchor_basis")},
        )

    # Garden-context cross-run channels (REQ-039/040). Both are tiebreakers:
    # known_genera adds to candidates that ALREADY exist (membership, never a
    # new candidate); known_corrections may introduce the corrected identity
    # because the correction IS the user telling the resolver the answer.
    _add_garden_context_channels(candidates, result.get("forms") or {}, garden_context)

    # Score and rank
    score_candidates(candidates)
    status, top = classify_top_candidate(candidates)

    result["candidates"] = candidates
    result["status"] = status
    result["top_candidate"] = top

    # Project back to legacy confirmed_* fields. auto_confirm and needs_review
    # both project; needs_id leaves them null.
    if status in ("auto_confirm", "needs_review") and top:
        result["confirmed_genus"] = top.get("genus")
        result["confirmed_species"] = top.get("species")
        result["confirmed_infraspecific_rank"] = top.get("infraspecific_rank")
        result["confirmed_infraspecific_epithet"] = top.get("infraspecific_epithet")
        result["confirmed_cultivar"] = top.get("cultivar")
        result["confidence_at_genus"] = top["score"] if top.get("genus") else 0.0
        result["confidence_at_species"] = top["score"] if top.get("species") else 0.0
        result["confidence_at_infraspecific"] = (
            top["score"] if top.get("infraspecific_epithet") else 0.0
        )
        result["confidence_at_cultivar"] = top["score"] if top.get("cultivar") else 0.0
        if top.get("cultivar"):
            result["highest_confirmed_rank"] = "cultivar"
        elif top.get("infraspecific_epithet"):
            result["highest_confirmed_rank"] = "infraspecific"
        elif top.get("species"):
            result["highest_confirmed_rank"] = "species"
        elif top.get("genus"):
            result["highest_confirmed_rank"] = "genus"
    else:
        # needs_id: blank the confirmed fields. Top candidate (if any) stays
        # visible via result["top_candidate"] for diagnostics.
        result["confirmed_genus"] = None
        result["confirmed_species"] = None
        result["confirmed_infraspecific_rank"] = None
        result["confirmed_infraspecific_epithet"] = None
        result["confirmed_cultivar"] = None
        result["confidence_at_genus"] = 0.0
        result["confidence_at_species"] = 0.0
        result["confidence_at_infraspecific"] = 0.0
        result["confidence_at_cultivar"] = 0.0
        result["highest_confirmed_rank"] = None

    result["needs_review"] = (status == "needs_review")
    result["needs_id"] = (status == "needs_id")
    result["reason"] = (
        f"status={status}; "
        f"top_score={(top['score'] if top else 0):.2f}; "
        f"channels={len(top['evidence']) if top else 0}"
    )


# ---------- Report ----------

def write_per_mention_csv(results: list[dict], resolver_dir: Path, out_path: Path) -> None:
    headers = [
        "mention_id", "spoken_text", "forms_summary",
        "is_deictic", "attach_to_previous", "contains_identity_claim",
        "wiki_suggested", "gbif_fuzzy_hint",
        "llm_extract_genus", "llm_extract_species", "llm_confidence",
        "reconsider_fired", "reconsider_decision",
        "final_genus", "final_species", "final_infraspecific", "final_cultivar",
        "highest_rank", "confidence", "needs_review",
        "plantnet_top1_name", "plantnet_top1_score",
        "reason",
    ]
    with open(out_path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(headers)
        for r in results:
            mid = r["mention_id"]
            m_dir = resolver_dir / mid

            llm_genus = llm_species = ""
            llm_conf = ""
            extract_path = m_dir / "llm_extract.json"
            if extract_path.exists():
                try:
                    parsed = json.loads(extract_path.read_text()).get("parsed") or {}
                    llm_genus = parsed.get("genus") or ""
                    llm_species = parsed.get("species") or ""
                    llm_conf = parsed.get("confidence", "")
                except (json.JSONDecodeError, OSError):
                    pass

            gbif_fuzzy = ""
            pf_path = m_dir / "gbif_pre_fetch.json"
            if pf_path.exists():
                try:
                    for entry in json.loads(pf_path.read_text()):
                        s = entry.get("suggestion")
                        if s and s.get("canonicalName"):
                            gbif_fuzzy = s["canonicalName"]
                            break
                except (json.JSONDecodeError, OSError):
                    pass

            recon_fired = ""
            recon_decision = ""
            trig_path = m_dir / "reconsider_trigger.json"
            if trig_path.exists():
                try:
                    tr = json.loads(trig_path.read_text())
                    if tr.get("fire"):
                        recon_fired = tr.get("reason", "")
                except (json.JSONDecodeError, OSError):
                    pass
            rec_path = m_dir / "llm_reconsider.json"
            if rec_path.exists():
                try:
                    rec = json.loads(rec_path.read_text()).get("parsed") or {}
                    recon_decision = rec.get("decision", "")
                except (json.JSONDecodeError, OSError):
                    pass

            pn_name = pn_score = ""
            if r.get("plantnet_offered"):
                top = r["plantnet_offered"][0]
                pn_name = top.get("scientific_name", "")
                pn_score = top.get("score", "")

            confidence = max(r["confidence_at_genus"], r["confidence_at_species"],
                             r["confidence_at_infraspecific"], r["confidence_at_cultivar"])

            infra = ""
            if r.get("confirmed_infraspecific_rank"):
                infra = (
                    f"{r['confirmed_infraspecific_rank']} "
                    f"{r.get('confirmed_infraspecific_epithet') or ''}"
                ).strip()

            forms = r.get("forms") or {}
            forms_parts = []
            if forms.get("binomial_phrase"):
                forms_parts.append(f"bn={forms['binomial_phrase']}")
            if forms.get("single_token_phrase"):
                forms_parts.append(f"st={forms['single_token_phrase']}")
            if forms.get("common_name_phrase"):
                forms_parts.append(f"cn={forms['common_name_phrase']}")
            if forms.get("cultivar_phrase"):
                forms_parts.append(f"cv={forms['cultivar_phrase']}")
            forms_summary = "; ".join(forms_parts)
            ref = r.get("reference") or {}

            w.writerow([
                mid,
                r.get("spoken_text", ""),
                forms_summary,
                "yes" if ref.get("is_deictic") else "no",
                "yes" if ref.get("attach_to_previous") else "no",
                "yes" if r.get("contains_identity_claim") else "no",
                r.get("wikipedia_suggested") or "",
                gbif_fuzzy,
                llm_genus, llm_species, llm_conf,
                recon_fired, recon_decision,
                r.get("confirmed_genus") or "",
                r.get("confirmed_species") or "",
                infra,
                r.get("confirmed_cultivar") or "",
                r.get("highest_confirmed_rank") or "",
                f"{confidence:.2f}",
                "yes" if r.get("needs_review") else "no",
                pn_name, pn_score,
                r.get("reason", ""),
            ])


def render_report(results: list[dict]) -> str:
    n = len(results)
    n_genus = sum(1 for r in results if r["confirmed_genus"])
    n_species = sum(1 for r in results if r["confirmed_species"])
    n_infra = sum(1 for r in results if r["confirmed_infraspecific_epithet"])
    n_cult = sum(1 for r in results if r["confirmed_cultivar"])
    n_review = sum(1 for r in results if r["needs_review"])
    n_genus_only = sum(1 for r in results if r["confirmed_genus"] and not r["confirmed_species"])
    n_unresolved = n - n_genus

    n_reconsidered = sum(1 for r in results if r["reconsidered"])
    n_fuzzy_rescue = 0
    n_synonym_redirect = 0
    n_plantnet_only = 0
    n_wiki_offered = 0
    n_wiki_kept = 0
    n_wiki_overridden = 0
    for r in results:
        for step in r.get("resolution_path") or []:
            sname = step.get("step")
            if sname == "plantnet_only":
                n_plantnet_only += 1
            if sname == "peel_and_validate":
                for att in (step.get("result") or {}).get("gbif_attempts") or []:
                    if att.get("synonym_followed_from"):
                        n_synonym_redirect += 1
                    if att.get("matchType") == "FUZZY":
                        n_fuzzy_rescue += 1
        if r.get("wikipedia_suggested"):
            n_wiki_offered += 1
            wiki_genus = r["wikipedia_suggested"].split()[0] if r["wikipedia_suggested"] else None
            llm_genus = r.get("confirmed_genus")
            if wiki_genus and llm_genus == wiki_genus:
                n_wiki_kept += 1
            elif llm_genus:
                n_wiki_overridden += 1

    confidences = [max(r["confidence_at_genus"], r["confidence_at_species"],
                       r["confidence_at_infraspecific"], r["confidence_at_cultivar"])
                   for r in results]
    bands = {">=0.9": 0, "0.7-0.9": 0, "0.5-0.7": 0, "<0.5 (resolved)": 0, "0.0 (unresolved)": 0}
    for c, r in zip(confidences, results, strict=True):
        if not r["confirmed_genus"]:
            bands["0.0 (unresolved)"] += 1
        elif c >= 0.9:
            bands[">=0.9"] += 1
        elif c >= 0.7:
            bands["0.7-0.9"] += 1
        elif c >= 0.5:
            bands["0.5-0.7"] += 1
        else:
            bands["<0.5 (resolved)"] += 1

    lines = ["# Resolution report", ""]
    lines += [
        "## Summary",
        "",
        "| Metric | Count | % |",
        "|---|---|---|",
        f"| Mentions | {n} | 100 |",
        f"| Resolved at species | {n_species} | {100*n_species/n:.0f} |",
        f"| Resolved at genus only | {n_genus_only} | {100*n_genus_only/n:.0f} |",
        f"| Resolved at infraspecific | {n_infra} | {100*n_infra/n:.0f} |",
        f"| Resolved at cultivar | {n_cult} | {100*n_cult/n:.0f} |",
        f"| Unresolved | {n_unresolved} | {100*n_unresolved/n:.0f} |",
        f"| Needs review | {n_review} | {100*n_review/n:.0f} |",
        "",
        "## Evidence channels",
        "",
        "| Channel | Times fired |",
        "|---|---|",
        f"| GBIF FUZZY match accepted | {n_fuzzy_rescue} |",
        f"| GBIF synonym redirected to accepted name | {n_synonym_redirect} |",
        f"| Reconsider triggered | "
        f"{sum(
            1
            for r in results
            if r.get('resolution_path')
            and any(
                s.get('step') == 'llm_reconsider'
                for s in r['resolution_path']
            )
        )} |",
        f"| Reconsider changed final answer | {n_reconsidered} |",
        f"| Wikipedia offered a suggestion | {n_wiki_offered} |",
        f"| Wikipedia kept (LLM agreed) | {n_wiki_kept} |",
        f"| Wikipedia overridden by LLM | {n_wiki_overridden} |",
        f"| PlantNet primary (unknown level) | {n_plantnet_only} |",
        "",
        "## Confidence distribution",
        "",
        "| Band | Count |",
        "|---|---|",
    ] + [f"| {band} | {count} |" for band, count in bands.items()] + [
        "",
        "## Service calls",
        "",
        "| Service | Calls |",
        "|---|---|",
        f"| Gemma (LLM) | {CALL_COUNTS['llm']} |",
        f"| GBIF /species/match | {CALL_COUNTS['gbif']} |",
        f"| GBIF /species/{{key}} (synonym) | {CALL_COUNTS['gbif_usage']} |",
        f"| Wikipedia (uncached) | {CALL_COUNTS['wikipedia']} |",
        f"| Wikipedia cache hits | {CALL_COUNTS['wikipedia_cache_hit']} |",
        "",
        "## Per mention",
        "",
    ]
    for r in results:
        review = " [review]" if r["needs_review"] else ""
        recon = " [reconsidered]" if r["reconsidered"] else ""
        canonical = []
        if r["confirmed_genus"]:
            canonical.append(r["confirmed_genus"])
        if r["confirmed_species"]:
            canonical.append(r["confirmed_species"])
        if r["confirmed_infraspecific_rank"]:
            canonical += [
                r["confirmed_infraspecific_rank"],
                r["confirmed_infraspecific_epithet"] or "",
            ]
        if r["confirmed_cultivar"]:
            canonical.append(f"'{r['confirmed_cultivar']}'")
        final = " ".join(canonical) or "-"
        lines.append(
            f"### {r['mention_id']}  "
            f"highest={r.get('highest_confirmed_rank') or 'none'}{review}{recon}"
        )
        lines.append(f"- spoken: '{r['spoken_text']}'")
        lines.append(
            f"- final:  **{final}**  conf g={r['confidence_at_genus']:.2f} "
            f"s={r['confidence_at_species']:.2f} c={r['confidence_at_cultivar']:.2f}"
        )
        lines.append(f"- reason: {r['reason']}")
        if r.get("alternatives"):
            lines.append(f"- alternatives: {r['alternatives']}")
        if r.get("plantnet_offered"):
            top = r["plantnet_offered"][0]
            lines.append(f"- plantnet top-1: {top['scientific_name']} ({top['score']:.2f})")
        lines.append("")
    return "\n".join(lines)


# ---------- Entry ----------


def run(
    mentions: list[dict],
    out_root: Path,
    model: str,
    base_url: str,
    e03_dir: Path | None = None,
    known_genera: set[str] | None = None,
    known_corrections: list[dict] | None = None,
) -> tuple[list[dict], list[dict]]:
    """Resolve a mention stream. Pure of CLI / file-discovery concerns so the
    app layer can call it directly (REQ-033, REQ-034, REQ-036).

    Walks mentions in source order. A single `DiscourseMemory` is shared across
    the walk and mutated by each `resolve_mention()` call as it commits, so an
    earlier resolution becomes an anchor for later phonetically-similar
    mentions. The `nearby` window carries prior resolutions to each mention.

    `out_root` receives per-mention audit JSON (a `resolve_mention` requirement).
    `e03_dir` is the PlantNet output dir, or None.
    `known_genera` / `known_corrections` are the cross-run garden-context
    channels (REQ-039/040), pre-fetched by the app layer from the DB.

    Returns (per-mention result dicts, discourse dump).
    """
    out_root.mkdir(parents=True, exist_ok=True)
    garden_context = {
        "known_genera": known_genera or set(),
        "known_corrections": known_corrections or [],
    }

    import sys as _sys
    if str(HERE) not in _sys.path:
        _sys.path.insert(0, str(HERE))
    from discourse import DiscourseMemory
    discourse = DiscourseMemory()

    results: list[dict] = []
    with httpx.Client() as client:
        for idx, m in enumerate(mentions):
            nearby = mentions[max(0, idx - 3):idx] + mentions[idx + 1:idx + 4]
            for n in nearby:
                if "_resolved_genus" not in n:
                    n["_resolved_genus"] = None
                    n["_resolved_species"] = None
            for n in nearby:
                for prior in results:
                    if prior["mention_id"] == n["id"]:
                        n["_resolved_genus"] = prior.get("confirmed_genus")
                        n["_resolved_species"] = prior.get("confirmed_species")
                        break
            rec = resolve_mention(client, base_url, model, m, idx, nearby,
                                  e03_dir, out_root, discourse=discourse,
                                  garden_context=garden_context)
            results.append(rec)

    return results, discourse.dump()


@click.command()
@click.option(
    "--mentions", "mentions_dir", required=True,
    type=click.Path(exists=True, file_okay=False, path_type=Path),
)
@click.option(
    "--e03", "e03_path", default=None,
    type=click.Path(exists=True, file_okay=False, path_type=Path),
)
@click.option("--out", "out_dir", default=None, type=click.Path(file_okay=False, path_type=Path))
@click.option("--model", default="google/gemma-4-26B-A4B-it")
@click.option("--base-url", default="http://127.0.0.1:8000/v1")
def main(mentions_dir: Path, e03_path: Path | None, out_dir: Path | None,
         model: str, base_url: str) -> None:
    mentions_dir = mentions_dir.resolve()
    mentions = json.loads((mentions_dir / "02_mentions.json").read_text())["mentions"]

    if out_dir is None:
        out_dir = HERE / "outputs" / datetime.now().strftime("%Y%m%d-%H%M%S")
    out_dir = out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "source.json").write_text(json.dumps({
        "mentions_source": str(mentions_dir),
        "e03_source": str(e03_path) if e03_path else None,
        "generated_at": datetime.now().isoformat(),
    }, indent=2))

    resolver_dir = out_dir / "03_resolver"
    resolver_dir.mkdir(exist_ok=True)

    click.echo(f"Resolving {len(mentions)} mention(s)...", err=True)
    results, discourse_dump = run(mentions, resolver_dir, model, base_url, e03_path)

    (out_dir / "05_final_ids.json").write_text(json.dumps({
        "mentions_source": str(mentions_dir),
        "e03_source": str(e03_path) if e03_path else None,
        "results": results,
    }, indent=2))
    (out_dir / "09_discourse.json").write_text(json.dumps(discourse_dump, indent=2))
    (out_dir / "06_report.md").write_text(render_report(results))
    write_per_mention_csv(results, resolver_dir, out_dir / "07_per_mention.csv")
    click.echo(f"\nWrote: {out_dir}", err=True)


if __name__ == "__main__":
    main()
