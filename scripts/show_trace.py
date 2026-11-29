"""Print one agent run from the trace: python scripts/show_trace.py [RUN_ID]"""

import json
import sys
from pathlib import Path

TRACE = Path("logs/agent_traces.jsonl")


def main() -> None:
    lines = TRACE.read_text(encoding="utf-8").splitlines()
    events = [json.loads(line) for line in lines if line.strip()]
    wanted = sys.argv[1] if len(sys.argv) > 1 else events[-1]["run_id"]
    run = [e for e in events if e["run_id"].startswith(wanted)]
    if not run:
        sys.exit(f"No run matching {wanted!r} in {TRACE}")

    for e in run:
        kind = e["event"]
        if kind == "run_start":
            print(f"Run {e['run_id']} | {e['model']} | max_steps={e['max_steps']}")
            print(f"Q: {e['question']}\n")
        elif kind == "llm_call":
            calls = ", ".join(f"{c['name']}({c['input']})" for c in e["tool_calls"])
            tokens = f"in={e['input_tokens']:>5} out={e['output_tokens']:>4}"
            print(
                f"step {e['step']}  LLM   {e['stop_reason']:<9} {tokens} "
                f"{e['latency_s']:>6.2f}s  {calls}"
            )
        elif kind == "tool_result":
            status = "ERROR" if e["is_error"] else "ok"
            detail = (
                e["content"][:120] if e["is_error"] else f"{len(e['content']):,} chars"
            )
            print(
                f"step {e['step']}  TOOL  {e['name']:<9} {status:<5} "
                f"{e['latency_s']:>6.2f}s  {detail}"
            )
        elif kind == "run_end":
            print(
                f"\nEND {e['stop_reason']} | {e['steps']} step(s) | "
                f"in={e['input_tokens']:,} out={e['output_tokens']:,} | "
                f"${e['cost_usd']:.6f} | {e['duration_s']:.2f}s"
            )


if __name__ == "__main__":
    main()
