"""Command-line interface: `haa weather KPHX` and `haa ask "..."`."""

import os
from pathlib import Path
from typing import Annotated

import anthropic
import typer
from dotenv import load_dotenv

from haa_safety_copilot.agent import AgentResult, run_agent
from haa_safety_copilot.aviation_weather import (
    Conditions,
    MetarReport,
    TafPeriod,
    WeatherAPIError,
    get_metar,
    get_taf,
)
from haa_safety_copilot.flight_conditions import FlightConditions, assess
from haa_safety_copilot.llm_client import LLMClient

DISCLAIMER = (
    "Non-operational demo. Flight categories describe conditions; "
    "the pilot in command makes every go/no-go decision."
)
TRACE_PATH = Path("logs/agent_traces.jsonl")

app = typer.Typer(no_args_is_help=True)


@app.callback()
def main() -> None:
    """HAA Safety Copilot command-line tools."""


def describe_conditions(conditions: FlightConditions) -> str:
    ceiling = (
        f"{conditions.ceiling_ft:,} ft" if conditions.ceiling_ft is not None else "none"
    )
    vis = conditions.visibility
    if vis is None:
        visibility = "missing"
    else:
        visibility = f"{vis.statute_miles:g} SM" + (" or more" if vis.at_least else "")
    parts = [
        conditions.flight_category or "UNKNOWN",
        f"ceiling {ceiling}",
        f"visibility {visibility}",
    ]
    if conditions.reported_weather:
        parts.append("weather " + " ".join(conditions.reported_weather))
    return " | ".join(parts)


def describe_wind(c: Conditions) -> str:
    if c.wind_speed_kt is None:
        return "wind missing"
    if c.wind_speed_kt == 0:
        return "wind calm"
    direction = f"{c.wind_dir:03d}" if isinstance(c.wind_dir, int) else c.wind_dir
    gust = f" gusting {c.wind_gust_kt} kt" if c.wind_gust_kt else ""
    return f"wind {direction or 'direction missing'} at {c.wind_speed_kt} kt{gust}"


def period_label(period: TafPeriod) -> str:
    if period.change is None:
        return "BASE"
    if period.change == "PROB" and period.probability:
        return f"PROB{period.probability}"
    return period.change


def print_metar(report: MetarReport) -> None:
    typer.echo(f"  {report.raw}")
    typer.echo(f"  observed {report.obs_time:%Y-%m-%d %H:%MZ}")
    typer.echo(f"  {describe_conditions(assess(report))}")
    typer.echo(f"  {describe_wind(report)}")


def tool_call_lines(messages: list) -> list[str]:
    """One line per tool the model called, in order."""
    lines = []
    for message in messages:
        if message["role"] != "assistant":
            continue
        for block in message["content"]:
            if getattr(block, "type", None) == "tool_use":
                lines.append(f"  tool: {block.name}({block.input})")
    return lines


def run_summary(result: AgentResult) -> str:
    return (
        f"[{result.stop_reason} | {result.steps} step(s) | "
        f"in={result.input_tokens:,} out={result.output_tokens:,} | "
        f"${result.cost_usd:.6f} | run {result.run_id}]"
    )


@app.command()
def weather(
    stations: Annotated[list[str], typer.Argument(help="ICAO codes, e.g. KPHX KFLG")],
    taf: Annotated[bool, typer.Option("--taf/--no-taf", help="Include TAFs.")] = True,
) -> None:
    """Current METAR, flight conditions, and TAF for one or more stations."""
    try:
        metars = {r.icao_id: r for r in get_metar(stations)}
        tafs = {t.icao_id: t for t in get_taf(stations)} if taf else {}
    except ValueError as err:
        typer.echo(f"Error: {err}", err=True)
        raise typer.Exit(code=2) from err
    except WeatherAPIError as err:
        typer.echo(f"Weather data unavailable: {err}", err=True)
        raise typer.Exit(code=1) from err

    for station in (s.strip().upper() for s in stations):
        typer.echo(f"\n{station}")
        if station in metars:
            print_metar(metars[station])
        else:
            typer.echo("  no METAR available")
        if not taf:
            continue
        if station in tafs:
            typer.echo(f"  {tafs[station].raw}")
            for p in tafs[station].periods:
                window = f"{p.time_from:%d %H%MZ}-{p.time_to:%d %H%MZ}"
                typer.echo(
                    f"    {period_label(p):<6} {window}"
                    f"  {describe_conditions(assess(p))} | {describe_wind(p)}"
                )
        else:
            typer.echo("  no TAF available")

    typer.echo(f"\n{DISCLAIMER}")


@app.command()
def ask(
    question: Annotated[str, typer.Argument(help="A weather question, in quotes.")],
    max_steps: Annotated[
        int, typer.Option(min=1, max=10, help="Step limit for the agent.")
    ] = 5,
    show_steps: Annotated[
        bool, typer.Option("--show-steps", help="Print each tool call.")
    ] = False,
    trace: Annotated[
        bool, typer.Option("--trace/--no-trace", help="Write a JSONL trace.")
    ] = True,
) -> None:
    """Ask the weather research agent a question (calls the Claude API)."""
    load_dotenv()
    if not os.environ.get("ANTHROPIC_API_KEY"):
        typer.echo(
            "Error: ANTHROPIC_API_KEY is not set. Add it to .env or the environment.",
            err=True,
        )
        raise typer.Exit(code=2)

    try:
        result = run_agent(
            question,
            LLMClient(),
            max_steps=max_steps,
            trace_path=TRACE_PATH if trace else None,
        )
    except anthropic.AuthenticationError as err:
        typer.echo(
            "Error: the API key was rejected (expired or invalid). "
            "Create a new key and update .env.",
            err=True,
        )
        raise typer.Exit(code=2) from err
    except anthropic.APIError as err:
        typer.echo(f"LLM API unavailable: {err}", err=True)
        raise typer.Exit(code=1) from err

    if show_steps:
        for line in tool_call_lines(result.messages):
            typer.echo(line)
        typer.echo("")
    typer.echo(result.answer)
    typer.echo(f"\n{run_summary(result)}")
    typer.echo(DISCLAIMER)
    if result.stop_reason == "max_steps":
        raise typer.Exit(code=3)
