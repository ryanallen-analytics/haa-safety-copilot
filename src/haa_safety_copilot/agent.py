"""Weather research agent: a tool-use loop written by hand."""

import json
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from haa_safety_copilot.aviation_weather import WeatherAPIError
from haa_safety_copilot.llm_client import LLMClient
from haa_safety_copilot.tools import TOOLS, Tool

SYSTEM = (
    "You are the weather research step of a helicopter air ambulance pre-flight "
    "briefing tool. Use the tools to look up weather; never state weather from "
    "memory. Take every decoded value you state (wind, visibility, ceiling, "
    "clouds, temperature, dewpoint, altimeter, altitudes, observation age, "
    "report flags) from the tool's fields, not from reading the raw text "
    "yourself. Never compute a value the tools don't provide or state a fact "
    "from memory, such as an airport's elevation; say the value isn't "
    "available instead. Quote the raw report as evidence. If something appears "
    "only in the raw text, such as remarks the tool does not decode, say it is "
    "in the raw report without interpreting it. When visibility_or_more is "
    "true, say 'or more'. If a station has no data, say so plainly. Describe "
    "each condition with its time and source. Do not judge whether a condition "
    "matters to the mission, the launch, or the flight, and do not assume the "
    "person asking is the pilot. Never recommend going or not going: the pilot "
    "in command makes that decision."
)


@dataclass
class AgentResult:
    answer: str
    steps: int
    stop_reason: str  # "end_turn", "max_steps", or another API stop reason
    messages: list = field(default_factory=list)
    run_id: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0


class Tracer:
    """Appends one JSON line per event. With no path, it records nothing."""

    def __init__(self, path: Path | None) -> None:
        self.path = Path(path) if path else None
        self.run_id = uuid.uuid4().hex[:12]

    def event(self, kind: str, **data) -> None:
        if self.path is None:
            return
        record = {
            "run_id": self.run_id,
            "ts": datetime.now(UTC).isoformat(),
            "event": kind,
            **data,
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, default=str) + "\n")


def _error_result(tool_use_id: str, message: str) -> dict:
    return {
        "type": "tool_result",
        "tool_use_id": tool_use_id,
        "content": message,
        "is_error": True,
    }


def _run_tool(block, tools: dict[str, Tool]) -> dict:
    tool = tools.get(block.name)
    if tool is None:
        available = ", ".join(tools)
        return _error_result(
            block.id, f"Unknown tool '{block.name}'. Available tools: {available}."
        )
    try:
        output = tool.run(**block.input)
    except TypeError as err:  # missing or unexpected arguments
        return _error_result(block.id, f"Invalid arguments for {block.name}: {err}")
    except (ValueError, WeatherAPIError) as err:
        return _error_result(block.id, f"{type(err).__name__}: {err}")
    return {
        "type": "tool_result",
        "tool_use_id": block.id,
        "content": json.dumps(output),
    }


def run_agent(
    question: str,
    client: LLMClient,
    tools: dict[str, Tool] = TOOLS,
    max_steps: int = 5,
    trace_path: Path | None = None,
) -> AgentResult:
    tracer = Tracer(trace_path)
    started = time.perf_counter()
    tracer.event(
        "run_start",
        question=question,
        model=client.model,
        max_steps=max_steps,
        tools=list(tools),
    )
    messages: list = [{"role": "user", "content": question}]
    definitions = [tool.definition for tool in tools.values()]
    totals = {"input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0}

    def elapsed() -> float:
        return round(time.perf_counter() - started, 3)

    def finish(answer: str, steps: int, stop_reason: str) -> AgentResult:
        tracer.event(
            "run_end",
            answer=answer,
            steps=steps,
            stop_reason=stop_reason,
            duration_s=elapsed(),
            **totals,
        )
        return AgentResult(
            answer, steps, stop_reason, messages, tracer.run_id, **totals
        )

    try:
        for step in range(1, max_steps + 1):
            response, summary = client.chat(messages, system=SYSTEM, tools=definitions)
            tool_uses = [b for b in response.content if b.type == "tool_use"]

            totals["input_tokens"] += summary.input_tokens
            totals["output_tokens"] += summary.output_tokens
            totals["cost_usd"] += summary.cost_usd or 0.0
            tracer.event(
                "llm_call",
                step=step,
                stop_reason=summary.stop_reason,
                input_tokens=summary.input_tokens,
                output_tokens=summary.output_tokens,
                latency_s=summary.latency_s,
                cost_usd=summary.cost_usd,
                text=summary.text,
                tool_calls=[
                    {"id": b.id, "name": b.name, "input": b.input} for b in tool_uses
                ],
            )

            messages.append({"role": "assistant", "content": response.content})
            if response.stop_reason != "tool_use":
                return finish(summary.text, step, response.stop_reason)

            results = []
            for block in tool_uses:
                tool_started = time.perf_counter()
                result = _run_tool(block, tools)
                tracer.event(
                    "tool_result",
                    step=step,
                    tool_use_id=block.id,
                    name=block.name,
                    input=block.input,
                    is_error=result.get("is_error", False),
                    latency_s=round(time.perf_counter() - tool_started, 3),
                    content=result["content"],
                )
                results.append(result)
            messages.append({"role": "user", "content": results})
    except Exception as err:
        # Record the crash, then let it propagate: the trace never ends silently.
        tracer.event(
            "run_error",
            error_type=type(err).__name__,
            error=str(err),
            duration_s=elapsed(),
            **totals,
        )
        raise

    return finish(
        "Stopped at the step limit before reaching an answer.", max_steps, "max_steps"
    )
