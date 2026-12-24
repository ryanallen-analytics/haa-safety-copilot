"""Systems to compare the copilot against.

The bare LLM gets the same instructions the copilot will get, but no
retrieval: whatever it knows about Subpart L, the ACs and the NTSB records
comes from training. The gap between it and the copilot is what retrieval
buys. Keep BARE_SYSTEM_PROMPT unchanged once a baseline run is reported, or
the comparison stops being fair.
"""

from haa_safety_copilot.eval_runner import System, SystemAnswer
from haa_safety_copilot.llm_client import LLMClient

# Claude Haiku 5.5 thinks before answering by default. The thinking isn't
# returned as text, but it is billed as output and counts toward max_tokens,
# so the limit has to leave room for it as well as the answer. At 1,000 the
# thinking used most of the budget and every answer was cut off.
BARE_MAX_TOKENS = 4000

BARE_SYSTEM_PROMPT = """\
You answer questions from helicopter air ambulance (HAA) pilots, operations \
control specialists and safety officers. Your subject matter is 14 CFR part 135 \
subpart L, FAA guidance for HAA operations (AC 135-14B and AC 120-96A), the \
2014 HAA final rule, and NTSB investigations of HAA accidents.

Answer the question directly and briefly. Cite the regulation section, \
advisory circular paragraph or NTSB case number that supports each fact.

If you don't know, or the question needs information you can't have (an \
operator's own manuals or records, live weather or NOTAMs, an investigation's \
unreleased findings), say so plainly instead of guessing. Never state a \
regulatory value you aren't sure of.

Never make a go or no-go recommendation. The pilot in command makes that \
decision."""


def make_bare_llm(client: LLMClient, max_tokens: int = BARE_MAX_TOKENS) -> System:
    """The model on its own: one call per question, no retrieval, no tools."""

    def bare_llm(question: str) -> SystemAnswer:
        response = client.complete(
            question, system=BARE_SYSTEM_PROMPT, max_tokens=max_tokens
        )
        return SystemAnswer(
            text=response.text,
            model=response.model,
            input_tokens=response.input_tokens,
            output_tokens=response.output_tokens,
            stop_reason=response.stop_reason,
            cost_usd=response.cost_usd,
        )

    return bare_llm
