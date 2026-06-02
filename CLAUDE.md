# CLAUDE.md - garden-inventory

Project-specific instructions for Claude Code sessions working in this repo.

## DO NOT RE-INGEST OR RE-RUN THE PIPELINE

**Hard rule, set 2026-05-17.** Do not run `garden ingest`, `garden reresolve`,
or anything that re-runs the ingest/parse/resolve pipeline against the live
`data/garden.db`. The database holds the user's reviewed inventory; a re-ingest
or re-resolve overwrites it. Pipeline-stage code changes therefore only apply
to hypothetical future ingests - to apply a change to existing data, write a
one-off data fix and get explicit approval before running it.

Running the test suite (`pytest`) is fine - tests use throwaway temp databases
and never touch `data/garden.db` or call the pipeline.

## Read on session start

1. **`STATUS.md`** in this directory - what's done, what's next, where to pick up
2. The most recent entries in `specs/journal.md` (Decisions, Reversed decisions, Lessons learned)
3. The spec doc relevant to whatever the user asks about

## Spec-driven development

All non-trivial changes go through three docs before code:

- `specs/requirements.md` - what the system must do (REQ-### IDs)
- `specs/design.md` - how it works (architecture, data model, pipelines)
- `specs/tasks.md` - ordered, testable implementation steps (T-### IDs)

The spec docs and the journal are shared across both sibling apps
(garden-inventory and the planned bonsai-collection). Entries are grouped
by app under `### garden-inventory` / `### bonsai-collection` sub-headings
inside each file. Numbering is global to the repo - a high garden REQ
number can follow the bonsai section.

Every code change cites the REQ(s) it satisfies. If behaviour changes, update the spec first.

## Dev journal

`specs/journal.md` is the narrative record of decisions and learnings. Add an entry when:

- A design choice is made (section 1: Decisions)
- A problem was harder than expected (section 2: Challenges)
- An ugly-but-necessary workaround is in place (section 3: Workarounds)
- A previous decision was reversed (section 4: Reversed decisions)
- Something generalisable was learned (section 5: Lessons learned)

Keep entries short. Date format `YYYY-MM-DD`. Newest at the top of the section.

The journal is not for ephemeral conversation - only for things worth keeping.

## Glossary

`docs/glossary.md` pins down terms. If you find yourself reusing a word in a new way ("run" vs "job" vs "render"), check the glossary first and update it if a new meaning is justified.

## Other docs

- `docs/runbook.md` - operational fixes; add entries when you fix something non-obvious
- No `CHANGELOG.md`. Use `git log` / `git tag` for version history.

## Code conventions

- Python 3.12, type hints throughout
- Pydantic models for any data passed between pipeline stages
- ruff for lint + format
- pytest for tests; one acceptance test per task
- SQLite via raw SQL in `db.py`; no ORM
- Prompts live in `prompts/*.md` (single source of truth, no inline strings)

## Python environment

- Python is `python3` (not `python`). System python is `/usr/bin/python3`.
- Project deps (pydantic, httpx, click, Pillow) are in the venv at `~/Projects/.venv/`.
- Activate before running anything that imports project deps:
  ```bash
  source ~/Projects/.venv/bin/activate
  ```
- After activation, `python` and `python3` both point to the venv interpreter.
- Do not run `python` against the system interpreter for experiments; it lacks the deps.

## Pipelines

Three background pipelines, one synchronous editor path:

1. **Ingest & label** (`job_type='ingest'`) - produces data, no video
2. **Render** (`job_type='render'`) - user-triggered, produces mp4 from current DB state
3. **Compile** (`job_type='compile'`) - user-triggered, concatenates existing renders, lossless, no DB inventory writes
4. **User updates** - synchronous editor POSTs, run `recompute_inventory` inline

Never reintroduce automatic render at the end of ingest. The split was a deliberate reversal (see journal).

## Things explicitly out of scope

- GPS / location services (see journal, lessons learned)
- Suggested location lists / fuzzy name matching
- Blocking verification stages
- Multi-user / auth
- Non-English transcription

If a future task wants any of these, update the spec and journal first.

## Do not guess

Never guess about code, schema, file paths, function names, or what the user
means. Read the relevant file or ask. If the user describes a feature in terms
that map ambiguously onto the existing data model (e.g. "observation" vs
"individual" vs "plant"), stop and ask which one - do not pick the most likely
option and proceed. Saving the user a question is not worth building the
wrong thing.
