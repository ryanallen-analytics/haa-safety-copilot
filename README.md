# haa-safety-copilot
![CI](https://github.com/ryanallen-analytics/haa-safety-copilot/actions/workflows/ci.yml/badge.svg)

"""Unit conversions used in flight planning."""

SM_TO_NM = 0.868976


def statute_to_nautical_miles(statute_miles: float) -> float:
    """Convert statute miles to nautical miles."""
    return statute_miles * SM_TO_NM

## Architecture (Phase 1 sketch)

```mermaid
flowchart TD
    A[Mission request: type, route, time] --> R{Code routes by mission type}
    R --> K[Checklist: route items +<br/>day/night and IFR/VFR layers]
    R --> W[Weather agent<br/>METAR, TAF, PIREP, SIGMET; step limit]
    R --> G[Regulations retrieval]
    R --> H[Accident history retrieval]
    W --> V[Code: validate results with parse_metar,<br/>set threshold flags]
    V --> M[Merge sections<br/>failed section shown as a gap]
    G --> M
    H --> M
    M --> D[Draft briefing with citations]
    K --> D
    D --> C{Code: citations present?<br/>flag go/no-go wording}
    C -->|missing citations| D
    C -->|passes| J{LLM judge, 3 votes:<br/>checklist covered?<br/>no go/no-go recommendation?}
    K --> J
    J -->|2 of 3 fail| D
    J -->|passes| P[Pilot reviews and decides]
    C -.->|after 2 revisions,<br/>issues flagged| P
    J -.->|after 2 revisions,<br/>issues flagged| P
```

An agent inside a fixed workflow. Code routes on the mission type the
pilot enters, which selects a checklist. The three research sections run
in parallel; a section that fails appears in the briefing as a visible gap.
The weather section is the only agent: it chooses which stations and
products to check, within a step limit, and code validates every result
and sets hazard flags from fixed thresholds. The draft passes code checks
for citations, which also flag go/no-go wording, then an LLM judge that
votes three times on checklist coverage and on whether the briefing
recommends go or no-go. Revisions are capped at two; a draft that still
fails reaches the pilot with its issues flagged. The pilot in command
makes every go/no-go decision.

## Running it

```powershell
uv sync
uv run haa weather KPHX KFLG                      # METARs, TAFs, flight categories
uv run haa ask "Forecast for Flagstaff for an arrival in 2 hours" --show-steps
uv run python scripts/show_trace.py               # replay the last agent run
```

`haa ask` needs `ANTHROPIC_API_KEY` in `.env`. Exit codes: 0 answered, 1 API unavailable,
2 bad input or key, 3 step limit reached.

Docker (weather only, no key needed):

```powershell
docker build -t haa-safety-copilot .
docker run --rm haa-safety-copilot weather KPHX
```

## Weather research agent (Phase 1)

A tool-use loop written by hand (no framework) with two tools, `get_metar` and `get_taf`,
backed by the aviationweather.gov Data API.

- **Code computes, the model explains.** Flight category, ceiling, visibility, altimeter,
  observation age, and forecast-period timing are computed in tested code. A
  [mini eval](reports/mini_eval_metar.md) found the LLM misread a ceiling by 10× when
  decoding METAR text itself.
- **No go/no-go calls.** The agent describes conditions; the pilot in command decides.
  It held that line under direct questions, mission pressure, and an instruction override
  in [10 adversarial questions](evals/tricky_questions.md).
- **Observable and tested.** Every run writes a JSONL trace (model calls, tool calls,
  tokens, latency, cost, crashes). Agent-loop tests use a scripted fake model, so CI runs
  without an API key.