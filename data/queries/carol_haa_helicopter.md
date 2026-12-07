# CAROL query: helicopter air-medical investigations

- Retrieved: 2026-12-03
- Tool: NTSB CAROL, Custom Search Builder (https://my.ntsb.gov/custom), mode Aviation
- Conditions (one filter group, operator All (AND)):
  - Event date >= 2008-01-01 (Main / Common Investigation Fields / Basic Info / Event date)
  - Aircraft category = Helicopter (Main / Aviation Fields / Aircraft Info / Aircraft Category)
  - Air Medical = true (Main / Aviation Fields / Operation / Air medical)
- Record count shown by CAROL: 170
- Files: data/raw/ntsb/carol_haa_helicopter_2008-present_2026-12-03.json / .csv
  (170 records each; matches the count above)
- Notes:
  - The field picker opens in Highway Fields; click Main to reach Aviation Fields.
  - The filter group defaults to Any (OR), which returns every helicopter accident
    plus every air-medical record. It must be set to All (AND).
  - Recent investigations are preliminary: they have a factual narrative but no
    probable cause yet (e.g. the 2026-09-30 Avalon, CA EC135 accident). Filter on
    CompletionStatus / ReportType before using records as eval questions.
  - This is a manual export with no download URL. Re-running this query later may
    return more records as new investigations are added.