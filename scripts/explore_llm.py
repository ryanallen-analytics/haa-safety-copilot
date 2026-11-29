"""Scratch experiments with the Messages API. Not committed."""

import os

from anthropic import Anthropic
from dotenv import load_dotenv

load_dotenv()

MODEL = os.getenv("ANTHROPIC_MODEL", "claude-haiku-5-5")
PROMPT = (
    "In two sentences, what is a pre-flight risk analysis "
    "for a helicopter air ambulance flight?"
)
SYSTEM = (
    "You are a concise aviation safety assistant. "
    "Never make go/no-go decisions; the pilot in command makes that call."
)

client = Anthropic()


def ask(label: str, max_tokens: int = 300, system: str | None = None) -> None:
    kwargs = {"system": system} if system else {}
    response = client.messages.create(
        model=MODEL,
        max_tokens=max_tokens,
        messages=[{"role": "user", "content": PROMPT}],
        **kwargs,
    )
    print(f"\n=== {label} ===")
    print(response.content[0].text)
    print(
        f"[stop_reason={response.stop_reason} | "
        f"in={response.usage.input_tokens} out={response.usage.output_tokens}]"
    )


# Experiment 1: same prompt three times, default sampling
for i in range(1, 4):
    ask(f"No system prompt, run {i}")

# Experiment 2: add a system prompt
ask("With system prompt", system=SYSTEM)

# Experiment 3: tiny max_tokens
ask("max_tokens=20", max_tokens=20)
