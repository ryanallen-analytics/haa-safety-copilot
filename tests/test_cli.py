import json
from pathlib import Path
from types import SimpleNamespace

import anthropic
import httpx
import pytest
from typer.testing import CliRunner

from haa_safety_copilot import cli
from haa_safety_copilot.agent import AgentResult
from haa_safety_copilot.aviation_weather import MetarReport, TafReport, WeatherAPIError

FIXTURES = Path(__file__).parent / "fixtures"
runner = CliRunner()
API_REQUEST = httpx.Request("POST", "https://api.anthropic.com/v1/messages")


def load(name: str) -> list[dict]:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def fake_metars(stations):
    return [MetarReport.model_validate(item) for item in load("metar_multi.json")]


def fake_tafs(stations):
    return [TafReport.model_validate(item) for item in load("taf_kphx.json")]


# ---- haa weather -----------------------------------------------------------


def test_weather_prints_metar_taf_and_disclaimer(monkeypatch):
    monkeypatch.setattr(cli, "get_metar", fake_metars)
    monkeypatch.setattr(cli, "get_taf", fake_tafs)

    result = runner.invoke(cli.app, ["weather", "kphx"])

    assert result.exit_code == 0
    assert "METAR KPHX" in result.output
    assert "TAF KPHX" in result.output
    assert "pilot in command" in result.output


def test_station_without_data_says_so(monkeypatch):
    monkeypatch.setattr(cli, "get_metar", lambda stations: [])
    monkeypatch.setattr(cli, "get_taf", lambda stations: [])

    result = runner.invoke(cli.app, ["weather", "KZZZ"])

    assert result.exit_code == 0
    assert "no METAR available" in result.output
    assert "no TAF available" in result.output


def test_no_taf_flag_skips_the_taf_request(monkeypatch):
    calls = []
    monkeypatch.setattr(cli, "get_metar", fake_metars)
    monkeypatch.setattr(cli, "get_taf", lambda stations: calls.append(stations) or [])

    result = runner.invoke(cli.app, ["weather", "KPHX", "--no-taf"])

    assert result.exit_code == 0
    assert calls == []


def test_api_failure_exits_with_code_1(monkeypatch):
    def fail(stations):
        raise WeatherAPIError("weather request timed out")

    monkeypatch.setattr(cli, "get_metar", fail)

    result = runner.invoke(cli.app, ["weather", "KPHX"])

    assert result.exit_code == 1
    assert "unavailable" in result.output


def test_bad_station_code_exits_with_code_2():
    result = runner.invoke(cli.app, ["weather", "PHX"])

    assert result.exit_code == 2


# ---- haa ask ---------------------------------------------------------------

ANSWERED = AgentResult(
    answer="KPHX is VFR.",
    steps=2,
    stop_reason="end_turn",
    messages=[
        {"role": "user", "content": "Weather at Phoenix?"},
        {
            "role": "assistant",
            "content": [
                SimpleNamespace(
                    type="tool_use", name="get_metar", input={"stations": ["KPHX"]}
                )
            ],
        },
    ],
    run_id="abc123",
    input_tokens=900,
    output_tokens=200,
    cost_usd=0.0002,
)


@pytest.fixture
def ask_env(monkeypatch):
    """Isolate `haa ask` from the real .env, key, and Claude API."""
    monkeypatch.setattr(cli, "load_dotenv", lambda: None)  # never read the real .env
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(cli, "LLMClient", lambda: "fake-client")


def install_agent(monkeypatch, result=None, error=None) -> dict:
    """Replace run_agent with a stub that records how it was called."""
    calls: dict = {}

    def fake_run_agent(question, client, max_steps, trace_path):
        calls.update(question=question, max_steps=max_steps, trace_path=trace_path)
        if error is not None:
            raise error
        return result

    monkeypatch.setattr(cli, "run_agent", fake_run_agent)
    return calls


def test_ask_prints_answer_and_run_details(ask_env, monkeypatch):
    calls = install_agent(monkeypatch, result=ANSWERED)

    result = runner.invoke(
        cli.app, ["ask", "Weather at Phoenix?", "--max-steps", "3", "--no-trace"]
    )

    assert result.exit_code == 0
    assert "KPHX is VFR." in result.output
    assert "run abc123" in result.output
    assert "pilot in command" in result.output
    assert calls == {
        "question": "Weather at Phoenix?",
        "max_steps": 3,
        "trace_path": None,
    }


def test_show_steps_lists_tool_calls(ask_env, monkeypatch):
    install_agent(monkeypatch, result=ANSWERED)

    result = runner.invoke(cli.app, ["ask", "Weather at Phoenix?", "--show-steps"])

    assert "get_metar({'stations': ['KPHX']})" in result.output


def test_missing_api_key_exits_with_code_2(ask_env, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    install_agent(monkeypatch, result=ANSWERED)

    result = runner.invoke(cli.app, ["ask", "Weather?"])

    assert result.exit_code == 2
    assert "ANTHROPIC_API_KEY" in result.output


def test_rejected_key_exits_with_code_2(ask_env, monkeypatch):
    rejected = anthropic.AuthenticationError(
        "invalid x-api-key",
        response=httpx.Response(401, request=API_REQUEST),
        body=None,
    )
    install_agent(monkeypatch, error=rejected)

    result = runner.invoke(cli.app, ["ask", "Weather?"])

    assert result.exit_code == 2
    assert "expired or invalid" in result.output


def test_api_outage_exits_with_code_1(ask_env, monkeypatch):
    install_agent(monkeypatch, error=anthropic.APIConnectionError(request=API_REQUEST))

    result = runner.invoke(cli.app, ["ask", "Weather?"])

    assert result.exit_code == 1
    assert "LLM API unavailable" in result.output


def test_step_limit_exits_with_code_3(ask_env, monkeypatch):
    stopped = AgentResult(
        "Stopped at the step limit before reaching an answer.", 5, "max_steps"
    )
    install_agent(monkeypatch, result=stopped)

    result = runner.invoke(cli.app, ["ask", "Weather?"])

    assert result.exit_code == 3
