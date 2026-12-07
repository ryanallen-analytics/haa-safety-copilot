"""Field elevation, pressure altitude, and density altitude, computed in code.

Rule-of-thumb method used by pilots:
  pressure altitude = field elevation + (29.92 - altimeter inHg) x 1,000 ft
  density altitude  = pressure altitude + 120 ft per degree C above standard
Standard temperature is 15 C at sea level, falling about 1.98 C per 1,000 ft.
Dry air: humidity is not included.
"""

from dataclasses import dataclass

FEET_PER_METER = 3.28084
HPA_PER_INHG = 33.8639
STANDARD_ALTIMETER_INHG = 29.92
STANDARD_SEA_LEVEL_TEMP_C = 15.0
LAPSE_RATE_C_PER_1000_FT = 1.98
DENSITY_ALT_FT_PER_C = 120

DENSITY_ALTITUDE_METHOD = (
    "rule of thumb from field elevation, altimeter setting, and temperature: "
    "pressure altitude plus 120 ft per degree C above standard temperature; "
    "humidity not included"
)


@dataclass(frozen=True)
class AltitudeFigures:
    field_elevation_ft: int
    pressure_altitude_ft: int | None
    density_altitude_ft: int | None


def pressure_altitude_ft(field_elevation_ft: float, altimeter_inhg: float) -> float:
    return field_elevation_ft + (STANDARD_ALTIMETER_INHG - altimeter_inhg) * 1000


def standard_temperature_c(pressure_altitude_ft: float) -> float:
    return (
        STANDARD_SEA_LEVEL_TEMP_C
        - LAPSE_RATE_C_PER_1000_FT * pressure_altitude_ft / 1000
    )


def density_altitude_ft(pressure_altitude_ft: float, temperature_c: float) -> float:
    deviation = temperature_c - standard_temperature_c(pressure_altitude_ft)
    return pressure_altitude_ft + DENSITY_ALT_FT_PER_C * deviation


def _nearest_10(value: float) -> int:
    return int(round(value / 10) * 10)


def altitude_figures(
    elevation_m: float | None,
    altimeter_hpa: float | None,
    temperature_c: float | None,
) -> AltitudeFigures | None:
    """Altitude figures for a station. Missing inputs give None, never a guess."""
    if elevation_m is None:
        return None
    elevation_ft = elevation_m * FEET_PER_METER
    if altimeter_hpa is None:
        return AltitudeFigures(round(elevation_ft), None, None)
    pressure_alt = pressure_altitude_ft(elevation_ft, altimeter_hpa / HPA_PER_INHG)
    density_alt = None
    if temperature_c is not None:
        density_alt = _nearest_10(density_altitude_ft(pressure_alt, temperature_c))
    return AltitudeFigures(round(elevation_ft), _nearest_10(pressure_alt), density_alt)
