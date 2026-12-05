# %% [markdown]
# # Profile: NTSB CAROL export, helicopter air-medical investigations
#
# The 170-record export described in `data/queries/carol_haa_helicopter.md`.
# Goal: know what is in the data before any of it becomes eval questions or
# retrieval chunks. Counts here are events, not rates: CAROL has no flight-hour
# exposure data, so a change in counts is not by itself a change in risk.
# Findings are summarized in `reports/ntsb_profile.md`.
#
# Run the cells in VS Code, or all at once from the repo root:
#   uv run python notebooks/profile_ntsb.py

# %%
import json
from collections import Counter
from pathlib import Path

import pandas as pd

pd.set_option("display.width", 120)
pd.set_option("display.max_columns", 20)
pd.set_option("display.max_colwidth", 100)


def find_root(start: Path) -> Path:
    for folder in [start, *start.parents]:
        if (folder / "pyproject.toml").is_file():
            return folder
    raise FileNotFoundError("Run this from inside the repo.")


def has_text(value) -> bool:
    return isinstance(value, str) and value.strip() != ""


def is_true(value) -> bool:
    """The export stores flags as JSON booleans; accept "True" strings too."""
    return value is True or (isinstance(value, str) and value.strip() == "True")


def is_blank(value) -> bool:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return True
    if isinstance(value, str):
        return value.strip() == ""
    if isinstance(value, list | dict):
        return len(value) == 0
    return False


ROOT = find_root(Path.cwd())
EXPORT = ROOT / "data/raw/ntsb/carol_haa_helicopter_2008-present_2026-12-03.json"
QUERY_START = pd.Timestamp("2008-01-01", tz="UTC")
EXPORT_DATE = pd.Timestamp("2026-12-03", tz="UTC")
# 2014 HAA final rule (FR 2014-03689, 79 FR 9932): effective April 22, 2014.
# Weather minimums (135.609) and IIMC/flat-light testing took effect then.
# Phase-in: OCCs after 2016-04-22; radio altimeter, HTAWS, life preservers +
# 406 MHz ELT, and PIC instrument rating after 2017-04-24; flight data
# monitoring after 2018-04-23. Paperwork sections (135.615-.621) waited on OMB.
RULE_EFFECTIVE = pd.Timestamp("2014-04-22", tz="UTC")
EQUIPMENT_DATE = pd.Timestamp("2017-04-24", tz="UTC")
WINDOWS = {
    "before rule": (QUERY_START, RULE_EFFECTIVE),
    "rule, equipment phasing in": (RULE_EFFECTIVE, EQUIPMENT_DATE),
    "equipment required": (EQUIPMENT_DATE, EXPORT_DATE),
}
TEXT_FIELDS = ["ProbableCause", "AnalysisNarrative", "ConcatenatedFactualNarrative"]
EXPORT_TEXT_CAP = 8000  # characters; the export truncates factual narratives here

records = json.loads(EXPORT.read_text(encoding="utf-8"))
df = pd.DataFrame(records)
ORIGINAL_COLUMNS = list(df.columns)
print(f"{len(df)} records, {df.shape[1]} columns")
print(f"duplicate NTSB numbers: {df['NTSBNumber'].duplicated().sum()}")
print("Mode:", df["Mode"].value_counts(dropna=False).to_dict())
print("EventType:", df["EventType"].value_counts(dropna=False).to_dict())
print("Country:", df["Country"].value_counts(dropna=False).to_dict())


# %% [markdown]
# ## What is inside `Vehicles`?
# Values print with repr(): 'True' (quoted) is a string, True is a boolean.


# %%
def describe(value, indent=0):
    """Print nested keys, showing the first item of each list."""
    pad = "  " * indent
    if isinstance(value, list):
        if value:
            describe(value[0], indent)
        return
    if not isinstance(value, dict):
        print(f"{pad}{repr(value)[:70]}")
        return
    for key, item in value.items():
        if isinstance(item, list) and item:
            print(f"{pad}{key}: list of {len(item)}")
            describe(item, indent + 1)
        elif isinstance(item, dict) and item:
            print(f"{pad}{key}: dict")
            describe(item, indent + 1)
        else:
            print(f"{pad}{key}: {repr(item)[:70]}")


vehicle_counts = df["Vehicles"].map(lambda v: len(v) if isinstance(v, list) else 0)
print("vehicles per record:", vehicle_counts.value_counts().sort_index().to_dict())

key_counts = Counter(
    key
    for vehicles in df["Vehicles"]
    if isinstance(vehicles, list)
    for vehicle in vehicles
    for key in vehicle
)
print(f"\nkeys across all vehicles ({len(key_counts)}):")
for key, count in sorted(key_counts.items()):
    print(f"  {key}: {count}")

sample = df[df["ProbableCause"].map(has_text)].iloc[0]
print(f"\nfirst vehicle of {sample['NTSBNumber']} (a record with a probable cause):")
describe(sample["Vehicles"])

# %% [markdown]
# ## Events by year

# %%
df["event_utc"] = pd.to_datetime(df["EventDateTimeUTC"], utc=True, errors="coerce")
df["fatalities"] = pd.to_numeric(df["FatalInjuryCount"], errors="coerce").fillna(0)
print(f"unparsed event dates: {df['event_utc'].isna().sum()}")
print(f"range: {df['event_utc'].min():%Y-%m-%d} to {df['event_utc'].max():%Y-%m-%d}")

by_year = df.groupby(df["event_utc"].dt.year).agg(
    events=("NTSBNumber", "size"),
    fatal_events=("fatalities", lambda s: int((s > 0).sum())),
    fatalities=("fatalities", "sum"),
)
print(by_year.astype(int).to_string())
print("(2026 is a partial year, through the export date)")

# %% [markdown]
# ## Before, during, and after the 2014 HAA rule's phase-in
# Events per year in each window. Not a rate: fleet size and flight hours
# changed. The middle window has the rule's operating requirements but not yet
# the equipment requirements (HTAWS, radio altimeter); flight data monitoring
# came a year into the last window.


# %%
def window_of(timestamp) -> str | None:
    for name, (start, end) in WINDOWS.items():
        if start <= timestamp < end:
            return name
    return None


df["window"] = df["event_utc"].map(window_of)
rows = []
for name, (start, end) in WINDOWS.items():
    in_window = df[df["window"] == name]
    years = (end - start).days / 365.25
    fatal_events = int((in_window["fatalities"] > 0).sum())
    rows.append(
        {
            "window": name,
            "from": f"{start:%Y-%m-%d}",
            "to": f"{end:%Y-%m-%d}",
            "years": round(years, 1),
            "events": len(in_window),
            "events_per_year": round(len(in_window) / years, 1),
            "fatal_events": fatal_events,
            "fatal_events_per_year": round(fatal_events / years, 1),
        }
    )
print(pd.DataFrame(rows).to_string(index=False))

# %% [markdown]
# ## Injury level and investigation status

# %%
print(df["HighestInjuryLevel"].value_counts(dropna=False).to_string())

status = df["CompletionStatus"].fillna("(blank)")
report_type = df["ReportType"].fillna("(blank)")
print()
print(pd.crosstab(status, report_type, margins=True).to_string())

has_cause = df["ProbableCause"].map(has_text).rename("has_probable_cause")
print(f"\nrecords with a probable cause: {has_cause.sum()} of {len(df)}")
print(pd.crosstab(status, has_cause).to_string())
print()
print(pd.crosstab(df["Country"], status).to_string())
print()
print(pd.crosstab(df["EventType"], status).to_string())

# %% [markdown]
# ## Narrative lengths
# Characters per record; tokens estimated at about 4 characters each. This sizes
# Phase 2 chunking and shows how close the whole set is to the 100K-token
# pricing cliff.

# %%
lengths = pd.DataFrame(
    {
        field: df[field].map(lambda v: len(v) if isinstance(v, str) else 0)
        for field in TEXT_FIELDS
    }
)
print(lengths.describe(percentiles=[0.5, 0.9]).round(0).astype(int).to_string())
total = int(lengths.to_numpy().sum())
print(f"\nall narrative text: {total:,} characters, roughly {total // 4:,} tokens")

print(f"\nrecords at the {EXPORT_TEXT_CAP:,}-character export cap:")
for field in TEXT_FIELDS:
    at_cap = int((lengths[field] >= EXPORT_TEXT_CAP).sum())
    print(f"  {field}: {at_cap} (max {lengths[field].max():,})")

no_factual = (lengths["ConcatenatedFactualNarrative"] == 0).rename("no_factual")
print("\nrecords with no factual narrative, by year:")
print(no_factual.groupby(df["event_utc"].dt.year).sum().astype(int).to_dict())
print("\nno factual narrative, by status (2021 onward):")
recent = df["event_utc"].dt.year >= 2021
print(pd.crosstab(status[recent], no_factual[recent]).to_string())

# %% [markdown]
# ## Missing or blank fields
# Percent of records where each field is missing, null, empty, or whitespace.

# %%
blank_pct = (df[ORIGINAL_COLUMNS].map(is_blank).mean() * 100).round(1)
blank_pct = blank_pct[blank_pct > 0].sort_values(ascending=False)
print(blank_pct.to_string() if len(blank_pct) else "no blank fields")

# %% [markdown]
# ## The air-medical helicopter in each record
# Five records have two vehicles; pick the air-medical helicopter, not the
# other aircraft (some records list the airplane first).


# %%
def vehicle_ids(vehicle: dict) -> dict:
    return vehicle["VehicleIds"][0] if vehicle.get("VehicleIds") else {}


def is_air_medical_helicopter(vehicle: dict) -> bool:
    ids = vehicle_ids(vehicle)
    is_helicopter = ids.get("AircraftCategory") == "Helicopter"
    return is_helicopter and is_true(ids.get("AirMedical"))


def air_medical_vehicle(vehicles: list[dict]) -> dict:
    for vehicle in vehicles:
        if is_air_medical_helicopter(vehicle):
            return vehicle
    return vehicles[0]


air_medical_values = Counter(
    repr(vehicle_ids(vehicle).get("AirMedical"))
    for vehicles in df["Vehicles"]
    for vehicle in vehicles
)
print("AirMedical values:", dict(air_medical_values))

df["vehicle"] = df["Vehicles"].map(air_medical_vehicle)
found = df["vehicle"].map(is_air_medical_helicopter)
print(f"records where an air-medical helicopter was found: {found.sum()}")

ids = pd.DataFrame([vehicle_ids(v) for v in df["vehicle"]], index=df.index)
print("\nAirMedicalType:", ids["AirMedicalType"].value_counts(dropna=False).to_dict())
print("\nFlightOperationType:")
print(ids["FlightOperationType"].value_counts(dropna=False).to_string())
print("\noperating rule by window:")
regulation = ids["RegulationFlightConductedUnder"].fillna("(blank)")
print(pd.crosstab(regulation, df["window"]).reindex(columns=list(WINDOWS)).to_string())
print("\nDamageLevel:", ids["DamageLevel"].value_counts(dropna=False).to_dict())
print("\nmost common aircraft (make/model strings are not normalized):")
aircraft = (ids["Make"].str.upper() + " " + ids["Model"].str.upper()).str.strip()
print(aircraft.value_counts().head(10).to_string())

# %% [markdown]
# ## Phase of flight and occurrence (defining event)
# In the event codes, Tier1 is the phase of flight and Tier2 the occurrence.


# %%
def defining_event(vehicle: dict) -> dict | None:
    for event in vehicle.get("Events") or []:
        if is_true(event.get("IsDefiningEvent")):
            return event
    return None


defining = df["vehicle"].map(defining_event)
print(f"records with a defining event: {defining.notna().sum()} of {len(df)}")
phase = defining.map(lambda e: str(e["Tier1Name"]).strip() if e else "(none)")
occurrence = defining.map(lambda e: str(e["Tier2Name"]).strip() if e else "(none)")
print("\nphase of flight:")
print(phase.value_counts().to_string())
print("\noccurrence (top 15):")
print(occurrence.value_counts().head(15).to_string())

# %% [markdown]
# ## Probable-cause findings
# Findings marked InProbableCause, counted by record (a record counts once per
# category even if it has several findings in it). Some FindingText values end
# in "- C", apparently marking a cause rather than a contributing factor (verify
# against a final report); the top-findings list merges the two.

# %%
cause_findings = pd.DataFrame(
    [
        {"NTSBNumber": number, **finding}
        for number, vehicle in zip(df["NTSBNumber"], df["vehicle"], strict=True)
        for finding in vehicle.get("Findings") or []
        if is_true(finding.get("InProbableCause"))
    ]
)
if cause_findings.empty:
    raise SystemExit("No probable-cause findings matched; check InProbableCause.")


def records_per(key: pd.Series) -> pd.Series:
    pairs = pd.DataFrame({"NTSBNumber": cause_findings["NTSBNumber"], "key": key})
    return pairs.drop_duplicates()["key"].value_counts()


tier1 = cause_findings["finding_Tier1Name"].str.strip()
tier2 = cause_findings["finding_Tier2Name"].str.strip()
finding_text = cause_findings["FindingText"].str.strip()
finding_name = finding_text.str.replace(r"\s*-\s*C$", "", regex=True)
print(
    f"{len(cause_findings)} cause findings across "
    f"{cause_findings['NTSBNumber'].nunique()} records"
)
print(f"findings ending in '- C': {int(finding_text.str.endswith('- C').sum())}")
print("\nrecords by top-level finding:")
print(records_per(tier1).to_string())
print("\nrecords by finding category (top 12):")
print(records_per(tier1 + " / " + tier2).head(12).to_string())
print("\nrecords by full finding, '- C' merged (top 15):")
print(records_per(finding_name).head(15).to_string())

# %% [markdown]
# ## Eval candidate pool
# Completed U.S. investigations with a probable cause and an analysis.

# %%
eligible = (
    (status == "Completed")
    & (df["Country"] == "USA")
    & df["ProbableCause"].map(has_text)
    & (lengths["AnalysisNarrative"] > 0)
)
print(f"eval candidate pool: {eligible.sum()} of {len(df)}")
print("by event type:", df.loc[eligible, "EventType"].value_counts().to_dict())
print("by window:", df.loc[eligible, "window"].value_counts().to_dict())
print("with a factual narrative:", int((eligible & ~no_factual).sum()))
