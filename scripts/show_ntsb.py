"""Show NTSB CAROL records for writing accident eval questions.

uv run python scripts/show_ntsb.py                  list the eval candidate pool
uv run python scripts/show_ntsb.py --weather        weather-related records only
uv run python scripts/show_ntsb.py ERA11FA101       print one or more full records
uv run python scripts/show_ntsb.py ERA11FA101 --factual   include the factual narrative
uv run python scripts/show_ntsb.py A B C --out data/interim/ntsb_review.txt
"""

import argparse
import json
import sys
import textwrap
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXPORT = ROOT / "data/raw/ntsb/carol_haa_helicopter_2008-present_2026-12-03.json"
EXPORT_TEXT_CAP = 8000  # the export cuts factual narratives off here
WEATHER_OCCURRENCES = {
    "VFR encounter with IMC",
    "Controlled flight into terr/obj (CFIT)",
    "Loss of control in flight",
}
WIDTH = 88


def is_true(value) -> bool:
    """The export stores flags as JSON booleans; accept "True" strings too."""
    return value is True or (isinstance(value, str) and value.strip() == "True")


def text(value) -> str:
    return value.strip() if isinstance(value, str) else ""


def event_date(record: dict) -> str:
    raw = text(record.get("EventDateTimeUTC"))
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).date().isoformat()
    except ValueError:
        return raw[:16]


def vehicle_ids(vehicle: dict) -> dict:
    return vehicle["VehicleIds"][0] if vehicle.get("VehicleIds") else {}


def air_medical_vehicle(record: dict) -> dict:
    vehicles = record.get("Vehicles") or []
    for vehicle in vehicles:
        ids = vehicle_ids(vehicle)
        if ids.get("AircraftCategory") == "Helicopter" and is_true(
            ids.get("AirMedical")
        ):
            return vehicle
    return vehicles[0] if vehicles else {}


def defining_event(vehicle: dict) -> dict | None:
    for event in vehicle.get("Events") or []:
        if is_true(event.get("IsDefiningEvent")):
            return event
    return None


def cause_findings(vehicle: dict) -> list[dict]:
    findings = vehicle.get("Findings") or []
    return [f for f in findings if is_true(f.get("InProbableCause"))]


def has_weather_finding(vehicle: dict) -> bool:
    return any(
        "weather" in text(f.get("finding_Tier2Name")).lower()
        for f in cause_findings(vehicle)
    )


def in_pool(record: dict) -> bool:
    return (
        record.get("CompletionStatus") == "Completed"
        and record.get("Country") == "USA"
        and bool(text(record.get("ProbableCause")))
        and bool(text(record.get("AnalysisNarrative")))
    )


def is_weather_related(record: dict) -> bool:
    vehicle = air_medical_vehicle(record)
    event = defining_event(vehicle)
    occurrence = text(event.get("Tier2Name")) if event else ""
    return has_weather_finding(vehicle) or occurrence in WEATHER_OCCURRENCES


def summary_line(record: dict) -> str:
    vehicle = air_medical_vehicle(record)
    event = defining_event(vehicle)
    occurrence = text(event.get("Tier2Name")) if event else "(no defining event)"
    place = f"{text(record.get('City'))}, {text(record.get('StateOrRegion'))}"
    injury = text(record.get("HighestInjuryLevel")) or "?"
    flags = []
    if has_weather_finding(vehicle):
        flags.append("weather finding")
    factual = len(text(record.get("ConcatenatedFactualNarrative")))
    if factual >= EXPORT_TEXT_CAP:
        flags.append("factual cut off")
    elif factual == 0:
        flags.append("no factual")
    return (
        f"{record['NTSBNumber']:<12}{event_date(record)}  "
        f"{text(record.get('EventType')):<9}{injury:<9}"
        f"{occurrence[:36]:<37}{place[:26]:<27}{', '.join(flags)}"
    )


def wrap(value: str, indent: str = "  ") -> str:
    paragraphs = [p for p in text(value).splitlines() if p.strip()]
    if not paragraphs:
        return f"{indent}(none)"
    return "\n\n".join(
        textwrap.fill(p, WIDTH, initial_indent=indent, subsequent_indent=indent)
        for p in paragraphs
    )


def full_record(record: dict, include_factual: bool) -> str:
    vehicle = air_medical_vehicle(record)
    ids = vehicle_ids(vehicle)
    event = defining_event(vehicle)
    defining = (
        f"{text(event.get('Tier1Name'))} / {text(event.get('Tier2Name'))}"
        if event
        else "(none)"
    )
    events = sorted(
        vehicle.get("Events") or [], key=lambda e: int(e.get("SequenceNumber") or 0)
    )
    factual = text(record.get("ConcatenatedFactualNarrative"))
    cut_off = " (cut off at the export cap)" if len(factual) >= EXPORT_TEXT_CAP else ""
    lines = [
        "=" * WIDTH,
        f"{record['NTSBNumber']}  ({text(record.get('EventType'))})",
        f"Date (UTC): {text(record.get('EventDateTimeUTC'))}",
        f"Place: {text(record.get('City'))}, {text(record.get('StateOrRegion'))}",
        f"Aircraft: {text(ids.get('Make'))} {text(ids.get('Model'))}",
        f"Operator: {text(ids.get('OperatorName')) or '(blank)'}",
        f"Operating rule: {text(ids.get('RegulationFlightConductedUnder')) or '?'}; "
        f"flight type: {text(ids.get('FlightOperationType')) or '(blank)'}",
        f"Highest injury: {text(record.get('HighestInjuryLevel')) or '?'}; "
        f"fatalities: {record.get('FatalInjuryCount')}",
        f"Defining event: {defining}",
        "",
        "Event sequence:",
    ]
    for e in events:
        mark = "  <- defining" if is_true(e.get("IsDefiningEvent")) else ""
        lines.append(
            f"  {e.get('SequenceNumber')}. {text(e.get('Tier1Name'))} / "
            f"{text(e.get('Tier2Name'))}{mark}"
        )
    lines += ["", "Probable cause:", wrap(record.get("ProbableCause")), ""]
    lines.append("Cause findings:")
    for finding in cause_findings(vehicle):
        lines.append(f"  - {text(finding.get('FindingText'))}")
    lines += ["", "Analysis:", wrap(record.get("AnalysisNarrative")), ""]
    lines.append(f"Factual narrative: {len(factual):,} characters{cut_off}")
    if include_factual:
        lines += ["", wrap(factual)]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("numbers", nargs="*", help="NTSB numbers to print in full")
    parser.add_argument("--weather", action="store_true", help="list weather records")
    parser.add_argument("--factual", action="store_true", help="print factual text")
    parser.add_argument("--out", type=Path, help="write to this file (UTF-8)")
    args = parser.parse_args(argv)

    records = json.loads(EXPORT.read_text(encoding="utf-8"))
    by_number = {record["NTSBNumber"]: record for record in records}

    if args.numbers:
        missing = [n for n in args.numbers if n not in by_number]
        if missing:
            print(f"Not in the export: {', '.join(missing)}", file=sys.stderr)
            return 1
        output = "\n\n".join(
            full_record(by_number[n], args.factual) for n in args.numbers
        )
    else:
        pool = [r for r in records if in_pool(r)]
        if args.weather:
            pool = [r for r in pool if is_weather_related(r)]
        pool.sort(key=event_date)
        label = "weather-related records" if args.weather else "records"
        output = "\n".join(
            [f"{len(pool)} {label} in the eval pool", ""]
            + [summary_line(r) for r in pool]
        )

    if args.out:
        args.out.write_text(output + "\n", encoding="utf-8")
        print(f"wrote {args.out}")
    else:
        print(output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
