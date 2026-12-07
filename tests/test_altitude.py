from datetime import UTC, datetime

import pytest

from haa_safety_copilot import tools
from haa_safety_copilot.altitude import (
    AltitudeFigures,
    altitude_figures,
    density_altitude_ft,
    pressure_altitude_ft,
)
from haa_safety_copilot.aviation_weather import MetarReport

KFLG_ALTIMETER_HPA = 30.21 * 33.8639  # A3021, as the API reports it (hPa)


def test_pressure_altitude_rule_of_thumb():
    assert pressure_altitude_ft(7000, 30.21) == pytest.approx(6710)


def test_standard_day_density_altitude_equals_pressure_altitude():
    # At 5,000 ft, standard temperature is 15 - 1.98 x 5 = 5.1 C
    assert density_altitude_ft(5000, 5.1) == pytest.approx(5000)


def test_each_degree_above_standard_adds_120_ft():
    assert density_altitude_ft(5000, 25.1) == pytest.approx(7400)


def test_kflg_case_from_the_tricky_question_eval():
    figures = altitude_figures(2134, KFLG_ALTIMETER_HPA, 12.8)

    # The model's answer from a remembered elevation was about 7,700 ft
    assert figures == AltitudeFigures(7001, 6710, 8040)


def test_missing_inputs_give_none_not_guesses():
    assert altitude_figures(None, KFLG_ALTIMETER_HPA, 12.8) is None
    assert altitude_figures(2134, None, 12.8) == AltitudeFigures(7001, None, None)
    no_temp = altitude_figures(2134, KFLG_ALTIMETER_HPA, None)
    assert no_temp == AltitudeFigures(7001, 6710, None)


def test_metar_tool_returns_altitude_figures():
    report = MetarReport.model_validate(
        {
            "icaoId": "KFLG",
            "rawOb": (
                "METAR KFLG 291857Z 22011G19KT 10SM CLR 13/M04 A3021 "
                "RMK AO2 SLP184 T01281044 $"
            ),
            "obsTime": "2026-11-29T18:57:00Z",
            "wdir": 220,
            "wspd": 11,
            "wgst": 19,
            "visib": "10+",
            "clouds": [],
            "temp": 12.8,
            "dewp": -4.4,
            "altim": KFLG_ALTIMETER_HPA,
            "elev": 2134,
        }
    )

    summary = tools.summarize_metar(report, datetime(2026, 11, 29, 19, 27, tzinfo=UTC))

    assert summary["field_elevation_ft"] == 7001
    assert summary["pressure_altitude_ft"] == 6710
    assert summary["density_altitude_ft"] == 8040
    assert "120 ft per degree C" in summary["density_altitude_method"]
