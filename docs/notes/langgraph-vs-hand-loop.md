# Hand-built loop vs LangGraph (2026-11-29)

| What I built | Where | What LangGraph would give me | What I'd still own |
|---|---|---|---|
| Tool-use loop | `agent.run_agent` | A graph to draw the loop on (model node, tool node, an edge that decides "call a tool" or "answer"), with state passed between nodes. It doesn't hand me a finished agent. | Drawing the graph, the system prompt, and the rule for when to stop |
| `max_steps` | `run_agent(max_steps=5)`, CLI `--max-steps` | Recursion limit: an error after too many graph steps, aimed at infinite loops | Picking the number, translating it (one model call + one tool call may be two graph steps), turning the error into a clear "stopped at the step limit" answer, and a spend cap, since none is built in |
| Tool registry + `is_error` results | `tools.TOOLS`, `agent._run_tool` | A node that runs the tools the model asks for | Tool descriptions and schemas, the code-computed fields in `summarize_metar` / `summarize_taf`, and which errors go back to the model (`ValueError`, `WeatherAPIError`) vs crash |
| JSONL trace + `run_error` | `agent.Tracer` → `logs/agent_traces.jsonl` | A checkpointer that saves graph state at each super-step | My event format (`run_start`, `llm_call`, `tool_result`, `run_end`, `run_error`) with run ID, tokens, and cost, which my evals read. A checkpoint saves state and it isn't a trace |
| Pilot decides (no approval step yet) | System prompt rule + CLI disclaimer | `interrupt()` + checkpointer: pause, wait for input, resume. A durable checkpointer for production | Where to pause, what the pilot sees, and keeping nodes safe to re-run: after an interrupt or retry the node restarts from the top, so API calls and trace writes before the pause run twice |

## What building it by hand taught me
- The loop is about 40 lines. The hard problems were all in what the tools return, not in the loop.
- The message protocol: append `response.content` unchanged, then send one `tool_result` per `tool_use` in a single user message. Now I know what a framework is doing for me.
- Expected errors (bad station, API timeout) go back as `is_error` so the model can recover; everything else should crash and be recorded as `run_error`.
- A step limit is a real stopping condition. `--max-steps 1` showed it cuts the run off cleanly.
- Traces are how I found the AO2/AUTO confusion and the model doing its own arithmetic.

## What a framework won't fix
- **Tool design.** The AO2 vs AUTO mistake survived two rewrites of the description. It went away only when code wrote the `report_source` phrase. The P6SM vs 10 SM confusion was also fixed in the tool description.
- **Values computed in code.** Flight category, ceiling, observation age, and spread are only reliable because code computes them. The model's own arithmetic and compass words (190° called "south-southwesterly") are still on the watchlist.
- **The wind-shear gap.** `TafPeriod` dropped `WS020/22040KT`, 40 kt of shear at 2,000 ft over Flagstaff. That was a gap in the data model, and a graph would have passed the same missing field along. The fix was decoding it in `summarize_taf`.
- **Evals.** No framework tells me whether the answer matches the tool fields, whether it ever implies go or no-go, or whether an LLM judge can be trusted. The 10 tricky questions and the consistency check are mine either way.
- **Cost.** No built-in spend cap, so I keep tracking `cost_usd` per run.

## Phase 3 questions
- Does the recursion limit count the same thing as my `max_steps`? What setting equals 5 model turns?
- Where does `interrupt()` go: before the briefing reaches the pilot, or between revisions? Which checkpointer for the demo, and which for anything durable?
- Which of my steps have side effects (API calls, trace writes) that would repeat after a resume? Can they move after the pause, or be made safe to repeat (the 5-minute cache already helps with API calls)?
- Can the LangGraph version write my JSONL trace format, so the Phase 1 evals run unchanged?
- Does LangGraph pay off more for the workflow backbone (parallel sections, judge with two revisions) than for the weather agent?
- Port test: run the same 10 tricky questions on both versions and compare answers, steps, and cost.
- Pin to LangGraph 1.x, given the no-breaking-changes-until-2.0 promise.