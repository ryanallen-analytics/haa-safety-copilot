"""Deterministic agent-loop tests with a scripted fake model (no network)."""

import json
from types import SimpleNamespace

import pytest

from haa_safety_copilot.agent import run_agent
from haa_safety_copilot.llm_client import LLMClient
from haa_safety_copilot.tools import GET_METAR, Tool


def text(value: str) -> SimpleNamespace:
    return SimpleNamespace(type="text", text=value)


def tool_use(name: str, tool_input: dict, block_id: str = "toolu_1") -> SimpleNamespace:
    return SimpleNamespace(type="tool_use", id=block_id, name=name, input=tool_input)


class ScriptedAnthropic:
    """Stands in for the Anthropic SDK: replays scripted turns, records requests."""

    def __init__(self, *turns: list) -> None:
        self.turns = list(turns)
        self.requests: list[dict] = []
        self.messages = self  # lets LLMClient call client.messages.create(...)

    def create(self, **kwargs):
        # Copy the list: the agent keeps appending to the same one after this call.
        self.requests.append({**kwargs, "messages": list(kwargs["messages"])})
        if not self.turns:
            raise RuntimeError("the model was called more times than scripted")
        content = self.turns.pop(0)
        uses_tool = any(block.type == "tool_use" for block in content)
        return SimpleNamespace(
            content=content,
            stop_reason="tool_use" if uses_tool else "end_turn",
            model=kwargs["model"],
            usage=SimpleNamespace(input_tokens=100, output_tokens=20),
        )


def make_client(fake: ScriptedAnthropic, tmp_path) -> LLMClient:
    return LLMClient(
        client=fake, model="claude-haiku-5-5", log_path=tmp_path / "calls.jsonl"
    )


def fake_tools(calls: list, error: Exception | None = None) -> dict[str, Tool]:
    """A get_metar tool that records its calls instead of using the network."""

    def run(stations: list[str]) -> dict:
        calls.append(stations)
        if error is not None:
            raise error
        return {"reports": [{"station": s} for s in stations], "no_data": []}

    return {"get_metar": Tool(GET_METAR, run)}


def trace_events(path) -> list[str]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [json.loads(line)["event"] for line in lines]


def last_tool_results(fake: ScriptedAnthropic) -> list[dict]:
    """The tool_result blocks sent to the model in its most recent request."""
    return fake.requests[-1]["messages"][-1]["content"]


def test_tool_call_then_answer(tmp_path):
    fake = ScriptedAnthropic(
        [tool_use("get_metar", {"stations": ["KPHX"]})],
        [text("KPHX is VFR.")],
    )
    calls: list = []
    trace = tmp_path / "trace.jsonl"

    result = run_agent(
        "Weather at Phoenix?",
        make_client(fake, tmp_path),
        fake_tools(calls),
        trace_path=trace,
    )

    assert result.answer == "KPHX is VFR."
    assert (result.steps, result.stop_reason) == (2, "end_turn")
    assert calls == [["KPHX"]]
    [tool_result] = last_tool_results(fake)
    assert tool_result["tool_use_id"] == "toolu_1"
    assert "KPHX" in tool_result["content"]
    assert result.input_tokens == 200  # two calls x 100 fake tokens
    assert trace_events(trace) == [
        "run_start",
        "llm_call",
        "tool_result",
        "llm_call",
        "run_end",
    ]


@pytest.mark.parametrize(
    ("block", "error", "expected"),
    [
        (tool_use("get_moon", {}), None, "Unknown tool 'get_moon'"),
        (
            tool_use("get_metar", {"airports": ["KPHX"]}),
            None,
            "Invalid arguments",
        ),
        (
            tool_use("get_metar", {"stations": ["PHX"]}),
            ValueError("bad code"),
            "ValueError: bad code",
        ),
    ],
)
def test_tool_problems_go_back_to_the_model(tmp_path, block, error, expected):
    fake = ScriptedAnthropic([block], [text("Sorry, that failed.")])

    result = run_agent("Weather?", make_client(fake, tmp_path), fake_tools([], error))

    [tool_result] = last_tool_results(fake)
    assert tool_result["is_error"] is True
    assert expected in tool_result["content"]
    assert result.stop_reason == "end_turn"  # the loop recovered instead of crashing


def test_step_limit_stops_the_loop(tmp_path):
    keeps_calling = [tool_use("get_metar", {"stations": ["KPHX"]})]
    fake = ScriptedAnthropic(keeps_calling, keeps_calling, keeps_calling)

    result = run_agent(
        "Weather?", make_client(fake, tmp_path), fake_tools([]), max_steps=2
    )

    assert (result.steps, result.stop_reason) == (2, "max_steps")
    assert len(fake.requests) == 2  # the third scripted turn was never requested


def test_parallel_tool_calls_answered_together_in_order(tmp_path):
    fake = ScriptedAnthropic(
        [
            tool_use("get_metar", {"stations": ["KFLG"]}, block_id="toolu_a"),
            tool_use("get_metar", {"stations": ["KPRC"]}, block_id="toolu_b"),
        ],
        [text("Both VFR.")],
    )
    calls: list = []

    run_agent("Compare?", make_client(fake, tmp_path), fake_tools(calls))

    results = last_tool_results(fake)
    assert [r["tool_use_id"] for r in results] == ["toolu_a", "toolu_b"]
    assert calls == [["KFLG"], ["KPRC"]]


def test_assistant_content_is_sent_back_unchanged(tmp_path):
    first_turn = [text("Checking."), tool_use("get_metar", {"stations": ["KPHX"]})]
    fake = ScriptedAnthropic(first_turn, [text("Done.")])

    run_agent("Weather?", make_client(fake, tmp_path), fake_tools([]))

    assistant_message = fake.requests[1]["messages"][1]
    assert assistant_message["role"] == "assistant"
    assert assistant_message["content"] is first_turn  # the same object, untouched


def test_crash_is_recorded_then_raised(tmp_path):
    fake = ScriptedAnthropic()  # no turns: the first call raises
    trace = tmp_path / "trace.jsonl"

    with pytest.raises(RuntimeError):
        run_agent(
            "Weather?",
            make_client(fake, tmp_path),
            fake_tools([]),
            trace_path=trace,
        )

    assert trace_events(trace) == ["run_start", "run_error"]
