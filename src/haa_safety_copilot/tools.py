"""Tools the weather research agent can call."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from haa_safety_copilot.altitude import (
    DENSITY_ALTITUDE_METHOD,
    HPA_PER_INHG,
    altitude_figures,
)
from haa_safety_copilot.aviation_weather import (
    CloudLayer,
    MetarReport,
    TafPeriod,
    TafReport,
    get_metar,
    get_taf,
)
from haa_safety_copilot.flight_conditions import assess

MAX_FORECAST_HOURS = 30


@dataclass(frozen=True)
class Tool:
    definition: dict  # what the model sees
    run: Callable[..., dict]  # what your code executes


STATIONS_SCHEMA = {
    "type": "array",
    "items": {"type": "string"},
    "minItems": 1,
    "maxItems": 10,
    "description": 'ICAO station codes, e.g. ["KPHX", "KFLG"].',
}

GET_METAR = {
    "name": "get_metar",
    "description": (
        "Get the latest METAR (current observed weather) for one or more airports. "
        "For each station it returns the raw METAR text and decoded fields "
        "computed by code: observation time (UTC) and age in minutes, flight "
        "category (VFR, MVFR, IFR, LIFR), ceiling, cloud layers, visibility, "
        "wind, temperature, dewpoint and their spread, altimeter in inches of "
        "mercury, reported weather, and the station's field elevation, pressure "
        "altitude, and density altitude in feet. density_altitude_method says how "
        "density altitude was computed; state it when you report density "
        "altitude, and never compute altitudes or use remembered elevations "
        "yourself. report_source states whether a human observer augmented the "
        "report; repeat it as written. maintenance_flag is true when the raw "
        "report ends with '$', meaning the station's sensors need maintenance. "
        "Use it for current conditions only; use get_taf for forecasts. Stations "
        "with no recent report are listed under 'no_data'. Use 4-character ICAO "
        "codes; most US airports are 'K' plus the 3-letter code (PHX -> KPHX)."
    ),
    "input_schema": {
        "type": "object",
        "properties": {"stations": STATIONS_SCHEMA},
        "required": ["stations"],
    },
}

GET_TAF = {
    "name": "get_taf",
    "description": (
        "Get the latest TAF (terminal aerodrome forecast) for one or more "
        "airports. Use it for forecast conditions, such as at an arrival time or "
        "later today; use get_metar for current conditions. Each forecast is "
        "split into periods. Period type is BASE (the initial forecast), FM "
        "(conditions change completely from this time), BECMG (conditions change "
        "gradually), TEMPO (temporary fluctuations during the window), or PROBnn "
        "(an nn percent chance during the window). TEMPO and PROB periods overlap "
        "the prevailing BASE, FM, or BECMG period: report both, and treat fields "
        "that are null in a TEMPO or PROB period as unchanged from the prevailing "
        "one. Each period has start and end times in UTC and in hours from now, a "
        "flight category computed by code, ceiling, cloud layers, visibility, "
        "wind, and forecast weather. wind_shear, when not null, is the forecast "
        "of non-convective low-level wind shear for that period; always report "
        "it, using its summary as written. not_decoded holds any part of a "
        "period the API could not decode; quote it without interpreting it. "
        "issued_utc is when the TAF was issued. TAF visibility above 6 statute "
        "miles is always written P6SM (6 or more), so a TAF's '6 or more' is not "
        "a drop from a METAR's 10 SM; never present it as a change in "
        "visibility. To ask about a specific time, pass hours_from_now (for "
        "example 1.5 for an arrival in 90 minutes); each period then gets "
        "covers_requested_time, computed by code. Many smaller airports do not "
        "issue TAFs; those stations are listed under 'no_data'. Use 4-character "
        "ICAO codes."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "stations": STATIONS_SCHEMA,
            "hours_from_now": {
                "type": "number",
                "minimum": 0,
                "maximum": MAX_FORECAST_HOURS,
                "description": "Optional. Hours from now of the time you care "
                "about, such as the arrival time.",
            },
        },
        "required": ["stations"],
    },
}


def _cloud_layers(clouds: list[CloudLayer]) -> list[dict]:
    return [{"cover": c.cover, "base_ft_agl": c.base} for c in clouds]


def _no_data(stations: list[str], found: set[str]) -> list[str]:
    requested = [s.strip().upper() for s in stations]
    return [s for s in requested if s not in found]


def _hours(start: datetime, end: datetime) -> float:
    return round((end - start).total_seconds() / 3600, 1)


def _period_label(period: TafPeriod) -> str:
    if period.change is None:
        return "BASE"
    if period.change == "PROB" and period.probability:
        return f"PROB{period.probability}"
    return period.change


def _wind_shear(period: TafPeriod) -> dict | None:
    """The TAF's low-level wind shear group for this period, decoded by the API."""
    height = period.wind_shear_height_ft
    if height is None:
        return None
    direction = period.wind_shear_dir
    speed = period.wind_shear_speed_kt
    wind = f"{direction:03d} at {speed} kt" if direction is not None else f"{speed} kt"
    return {
        "height_ft_agl": height,
        "wind_direction": direction,
        "wind_speed_kt": speed,
        "summary": f"low-level wind shear forecast at {height:,} ft AGL: wind {wind}",
    }


def summarize_metar(report: MetarReport, now: datetime) -> dict:
    """Every value the answer may state, decoded and computed by code."""
    conditions = assess(report)
    vis = conditions.visibility
    tokens = report.raw.split()

    spread = None
    if report.temp_c is not None and report.dewpoint_c is not None:
        spread = round(report.temp_c - report.dewpoint_c, 1)
    altimeter = None
    if report.altimeter_hpa is not None:
        altimeter = round(report.altimeter_hpa / HPA_PER_INHG, 2)
    figures = altitude_figures(report.elevation_m, report.altimeter_hpa, report.temp_c)

    return {
        "station": report.icao_id,
        "raw": report.raw,
        "observed_utc": report.obs_time.isoformat(),
        "observed_minutes_ago": round((now - report.obs_time).total_seconds() / 60),
        "flight_category": conditions.flight_category,
        "ceiling_ft_agl": conditions.ceiling_ft,
        "cloud_layers": _cloud_layers(report.clouds),
        "visibility_sm": vis.statute_miles if vis else None,
        "visibility_or_more": vis.at_least if vis else False,
        "wind_direction": report.wind_dir,
        "wind_speed_kt": report.wind_speed_kt,
        "wind_gust_kt": report.wind_gust_kt,
        "temperature_c": report.temp_c,
        "dewpoint_c": report.dewpoint_c,
        "temp_dewpoint_spread_c": spread,
        "altimeter_inhg": altimeter,
        "field_elevation_ft": figures.field_elevation_ft if figures else None,
        "pressure_altitude_ft": figures.pressure_altitude_ft if figures else None,
        "density_altitude_ft": figures.density_altitude_ft if figures else None,
        "density_altitude_method": DENSITY_ALTITUDE_METHOD,
        "reported_weather": list(conditions.reported_weather),
        "report_source": (
            "fully automated (AUTO): no human observer checked this report"
            if "AUTO" in tokens
            else "augmented by a human observer"
        ),
        "maintenance_flag": report.raw.rstrip().endswith("$"),
    }


def summarize_taf(
    taf: TafReport, now: datetime, hours_from_now: float | None = None
) -> dict:
    """Each forecast period with times and conditions computed by code."""
    target = None
    if hours_from_now is not None:
        target = now + timedelta(hours=hours_from_now)

    periods = []
    for p in taf.periods:
        conditions = assess(p)
        vis = conditions.visibility
        entry = {
            "type": _period_label(p),
            "start_utc": p.time_from.isoformat(),
            "end_utc": p.time_to.isoformat(),
            "starts_in_hours": _hours(now, p.time_from),
            "ends_in_hours": _hours(now, p.time_to),
            "in_effect_now": p.time_from <= now < p.time_to,
            "flight_category": conditions.flight_category,
            "ceiling_ft_agl": conditions.ceiling_ft,
            "cloud_layers": _cloud_layers(p.clouds),
            "visibility_sm": vis.statute_miles if vis else None,
            "visibility_or_more": vis.at_least if vis else False,
            "wind_direction": p.wind_dir,
            "wind_speed_kt": p.wind_speed_kt,
            "wind_gust_kt": p.wind_gust_kt,
            "wind_shear": _wind_shear(p),
            "forecast_weather": list(conditions.reported_weather),
            "not_decoded": p.not_decoded,
        }
        if target is not None:
            entry["covers_requested_time"] = p.time_from <= target < p.time_to
        periods.append(entry)

    result = {
        "station": taf.icao_id,
        "raw": taf.raw,
        "issued_utc": taf.issued.isoformat() if taf.issued else None,
        "valid_from_utc": taf.valid_from.isoformat(),
        "valid_to_utc": taf.valid_to.isoformat(),
        "periods": periods,
    }
    if target is not None:
        result["requested_time_utc"] = target.isoformat()
    return result


def run_get_metar(stations: list[str], now: datetime | None = None) -> dict:
    now = now or datetime.now(UTC)
    reports = get_metar(stations)
    return {
        "reports": [summarize_metar(r, now) for r in reports],
        "no_data": _no_data(stations, {r.icao_id for r in reports}),
    }


def run_get_taf(
    stations: list[str],
    hours_from_now: float | None = None,
    now: datetime | None = None,
) -> dict:
    if hours_from_now is not None and not 0 <= hours_from_now <= MAX_FORECAST_HOURS:
        raise ValueError(
            f"hours_from_now must be between 0 and {MAX_FORECAST_HOURS}, "
            f"got {hours_from_now}"
        )
    now = now or datetime.now(UTC)
    tafs = get_taf(stations)
    return {
        "forecasts": [summarize_taf(t, now, hours_from_now) for t in tafs],
        "no_data": _no_data(stations, {t.icao_id for t in tafs}),
    }


TOOLS: dict[str, Tool] = {
    "get_metar": Tool(GET_METAR, run_get_metar),
    "get_taf": Tool(GET_TAF, run_get_taf),
}
