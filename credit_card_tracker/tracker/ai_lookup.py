"""Optional: ask Claude (with web search) which MCC a merchant uses.

Needs ``pip install anthropic`` plus credentials: run ``ant auth login`` once
(browser sign-in to a Claude Console account), or set ``ANTHROPIC_API_KEY``.
Each lookup is a paid API call (a few cents). Results are suggestions: the
app asks you to confirm before saving them.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_MODEL = "claude-opus-5-5"

SYSTEM_PROMPT = """You find the Merchant Category Code (MCC) that a merchant's card \
transactions post with, for a cardholder in {country}. Use web search: good sources are \
MCC lookup sites (e.g. HeyMax MCC checker results), miles/points blogs (MileLion, \
MainlyMiles), forum data points, and the card networks' merchant data. The MCC depends \
on the merchant's acquirer and can differ between the online store and physical outlets, \
so answer for the purchase channel given. If evidence is thin or conflicting, say so \
through a lower confidence and list the alternatives rather than guessing.

Reply with one JSON object and nothing else, in this shape:
{{"mcc": "4-digit string", "alternatives": ["4-digit string"], \
"confidence": "high" | "medium" | "low", "merchant_descriptor": "how it usually appears \
on statements", "reasoning": "one or two sentences", "sources": ["url"]}}"""


@dataclass
class AiMccResult:
    mcc: str
    alternatives: list[str] = field(default_factory=list)
    confidence: str = "low"
    merchant_descriptor: str = ""
    reasoning: str = ""
    sources: list[str] = field(default_factory=list)


class AiLookupError(RuntimeError):
    pass


def ai_available() -> tuple[bool, str]:
    try:
        import anthropic  # noqa: F401
    except ImportError:
        return False, "Install the optional package: pip install anthropic"
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        return True, ""
    if (Path.home() / ".config" / "anthropic").exists():
        return True, ""
    return False, "Run `ant auth login` (or set ANTHROPIC_API_KEY) to enable AI lookups."


def _parse(text: str) -> AiMccResult:
    candidates = re.findall(r"\{.*\}", text, flags=re.S)
    if not candidates:
        raise AiLookupError("Claude did not return a JSON answer.")
    try:
        data = json.loads(candidates[-1])
    except json.JSONDecodeError as exc:
        raise AiLookupError(f"Could not read Claude's answer: {exc}") from exc
    mcc = str(data.get("mcc", "")).strip()
    if not re.fullmatch(r"\d{4}", mcc):
        raise AiLookupError(f"Claude's answer had no valid MCC: {data.get('mcc')!r}")
    alts = [str(a).strip() for a in data.get("alternatives", []) if re.fullmatch(r"\d{4}", str(a).strip())]
    conf = str(data.get("confidence", "low")).lower()
    return AiMccResult(
        mcc=mcc,
        alternatives=[a for a in alts if a != mcc],
        confidence=conf if conf in ("high", "medium", "low") else "low",
        merchant_descriptor=str(data.get("merchant_descriptor", "")),
        reasoning=str(data.get("reasoning", "")),
        sources=[str(s) for s in data.get("sources", [])][:5],
    )


def ai_mcc_lookup(merchant: str, channel: str, country: str = "Singapore",
                  model: str = DEFAULT_MODEL) -> AiMccResult:
    import anthropic

    client = anthropic.Anthropic()
    tools = [{"type": "web_search_20260318", "name": "web_search", "max_uses": 5}]
    messages = [{
        "role": "user",
        "content": f"Merchant: {merchant}\nPurchase channel: {channel}\nWhich MCC will this charge post with?",
    }]
    params = dict(
        model=model,
        max_tokens=16000,
        system=SYSTEM_PROMPT.format(country=country),
        tools=tools,
        output_config={"effort": "medium"},
        # Server-side fallback: if the model declines, the API retries on a fallback model.
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    )
    try:
        response = client.beta.messages.create(messages=messages, **params)
        container_id = None
        for _ in range(5):  # resume server-side tool loops that paused
            if response.stop_reason != "pause_turn":
                break
            if getattr(response, "container", None):
                container_id = response.container.id
            messages.append({"role": "assistant", "content": response.content})
            extra = {"container": container_id} if container_id else {}
            response = client.beta.messages.create(messages=messages, **params, **extra)
    except anthropic.AuthenticationError as exc:
        raise AiLookupError("Anthropic credentials were rejected - run `ant auth login` again.") from exc
    except anthropic.RateLimitError as exc:
        raise AiLookupError("Rate limited by the Anthropic API - try again in a minute.") from exc
    except anthropic.APIStatusError as exc:
        raise AiLookupError(f"Anthropic API error {exc.status_code}: {exc.message}") from exc
    except anthropic.APIConnectionError as exc:
        raise AiLookupError("Could not reach the Anthropic API (network).") from exc

    if response.stop_reason == "refusal":
        raise AiLookupError("The request was declined by the model.")
    if response.stop_reason == "pause_turn":
        raise AiLookupError("The web search took too long - try again.")
    text = "".join(b.text for b in response.content if getattr(b, "type", "") == "text")
    return _parse(text)
