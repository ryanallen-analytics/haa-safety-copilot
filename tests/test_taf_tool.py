from datetime import UTC, datetime, timedelta

import pytest

from haa_safety_copilot import tools
from haa_safety_copilot.aviation_weather import TafReport

DAY = datetime(2026, 11, 29, tzinfo=UTC)
NOW = DAY + timedelta(hours=3)  # 03:00Z


def period(start_h: int, end_h: int, change: str | None = None, **fields) -> dict:
    return {
        "timeFrom": (DAY + timedelta(hours=start_h)).isoformat(),
        "timeTo": (DAY + timedelta(hours=end_h)).isoformat(),
        "fcstChange": change,
        **fields,
    }


def layer(cover: str, base: int) -> dict:
    return {"cover": cover, "base": base}


TAF = TafReport.model_validate(
    {
        "icaoId": "KFLG",
        "issueTime": "2026-11-28T23:20:00Z",
        "rawTAF": (
            "TAF KFLG 282320Z 2900/3000 VRB03KT P6SM FEW060 "
            "FM290200 04006KT P6SM BKN008 TEMPO 2904/2908 2SM -SN BR OVC004 "
            "FM291200 06010G18KT P6SM FEW130 WS020/22040KT"
        ),
        "fcsts": [
            period(0, 2, wdir="VRB", wspd=3, visib="6+", clouds=[layer("FEW", 6000)]),
            period(
                2, 12, "FM", wdir=40, wspd=6, visib="6+", clouds=[layer("BKN", 800)]
            ),
            period(
                4, 8, "TEMPO", visib=2, wxString="-SN BR", clouds=[layer("OVC", 400)]
            ),
            period(
                12,
                24,
                "FM",
                wdir=60,
                wspd=10,
                wgst=18,
                visib="6+",
                clouds=[layer("FEW", 13000)],
                wshearHgt=2000,
                wshearDir=220,
                wshearSpd=40,
            ),
        ],
    }
)


def test_periods_get_labels_times_and_categories():
    periods = tools.summarize_taf(TAF, NOW)["periods"]

    assert [p["type"] for p in periods] == ["BASE", "FM", "TEMPO", "FM"]
    assert [p["flight_category"] for p in periods] == ["VFR", "IFR", "LIFR", "VFR"]
    assert (periods[1]["starts_in_hours"], periods[1]["ends_in_hours"]) == (-1.0, 9.0)
    assert [p["in_effect_now"] for p in periods] == [False, True, False, False]


def test_requested_time_is_matched_in_code():
    result = tools.summarize_taf(TAF, NOW, hours_from_now=2)  # 05:00Z

    assert result["requested_time_utc"] == "2026-11-29T05:00:00+00:00"
    covers = [p["covers_requested_time"] for p in result["periods"]]
    assert covers == [False, True, True, False]  # the FM period and its TEMPO


def test_without_a_requested_time_the_field_is_absent():
    periods = tools.summarize_taf(TAF, NOW)["periods"]

    assert all("covers_requested_time" not in p for p in periods)


@pytest.mark.parametrize("hours", [-1, 31])
def test_out_of_range_hours_are_rejected(hours, monkeypatch):
    monkeypatch.setattr(tools, "get_taf", lambda stations: [TAF])

    with pytest.raises(ValueError):
        tools.run_get_taf(["KFLG"], hours_from_now=hours, now=NOW)


def test_stations_without_a_taf_are_listed(monkeypatch):
    monkeypatch.setattr(tools, "get_taf", lambda stations: [TAF])

    result = tools.run_get_taf(["kflg", "KPRC"], now=NOW)

    assert [f["station"] for f in result["forecasts"]] == ["KFLG"]
    assert result["no_data"] == ["KPRC"]


def test_registry_offers_both_tools():
    assert set(tools.TOOLS) == {"get_metar", "get_taf"}


def test_wind_shear_is_decoded_with_a_code_written_summary():
    periods = tools.summarize_taf(TAF, NOW)["periods"]

    assert periods[3]["wind_shear"] == {
        "height_ft_agl": 2000,
        "wind_direction": 220,
        "wind_speed_kt": 40,
        "summary": "low-level wind shear forecast at 2,000 ft AGL: wind 220 at 40 kt",
    }
    assert [p["wind_shear"] for p in periods[:3]] == [None, None, None]


def test_issue_time_is_returned():
    assert tools.summarize_taf(TAF, NOW)["issued_utc"] == "2026-11-28T23:20:00+00:00"
