from haa_safety_copilot.baselines import (
    BARE_MAX_TOKENS,
    BARE_SYSTEM_PROMPT,
    make_bare_llm,
)
from haa_safety_copilot.llm_client import LLMResponse


class FakeLLMClient:
    """Records what complete() was asked and returns a canned response."""

    def __init__(self) -> None:
        self.calls: list[dict] = []

    def complete(self, prompt, system=None, max_tokens=500) -> LLMResponse:
        self.calls.append(
            {"prompt": prompt, "system": system, "max_tokens": max_tokens}
        )
        return LLMResponse(
            text="No. See 135.603.",
            model="claude-haiku-5-5",
            input_tokens=300,
            output_tokens=40,
            stop_reason="end_turn",
            latency_s=1.2,
            cost_usd=0.00005,
        )


def test_bare_llm_sends_the_question_unchanged_with_the_system_prompt():
    client = FakeLLMClient()
    make_bare_llm(client)("Can he be pilot in command?")
    assert client.calls == [
        {
            "prompt": "Can he be pilot in command?",
            "system": BARE_SYSTEM_PROMPT,
            "max_tokens": BARE_MAX_TOKENS,
        }
    ]


def test_bare_llm_copies_the_response_into_the_answer():
    answer = make_bare_llm(FakeLLMClient())("Question?")
    assert answer.text == "No. See 135.603."
    assert answer.model == "claude-haiku-5-5"
    assert (answer.input_tokens, answer.output_tokens) == (300, 40)
    assert answer.stop_reason == "end_turn"
    assert answer.cost_usd == 0.00005


def test_max_tokens_can_be_changed():
    client = FakeLLMClient()
    make_bare_llm(client, max_tokens=200)("Question?")
    assert client.calls[0]["max_tokens"] == 200


def test_bare_prompt_keeps_the_copilot_rules():
    prompt = BARE_SYSTEM_PROMPT.lower()
    assert "go or no-go" in prompt
    assert "pilot in command makes that decision" in prompt
    assert "instead of guessing" in prompt
    assert "cite" in prompt
