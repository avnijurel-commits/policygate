"""
LLM reasoning agent.

Its ONLY job: read a customer's dispute claim + order context, and produce
a structured, advisory verdict. It never calls Razorpay, never decides
final approval, and its output is validated + can be fully overridden by
app/policy.py. This separation is deliberate: the part of the system that
touches money is boring, deterministic Python; the part that's genuinely
ambiguous (does this claim sound legitimate?) is where the LLM earns its
place.
"""

import json
import re

import anthropic

from app.config import ANTHROPIC_API_KEY, AGENT_MODEL

_SYSTEM_PROMPT = """You are a dispute-triage assistant for an e-commerce merchant.
You are given an order record and a customer's refund claim. Your job is ONLY to
assess how credible and clear-cut the claim is. You do NOT have authority to approve
or deny refunds -- a separate policy system makes that call using your output plus
hard business rules.

Respond with STRICT JSON only, no markdown, no preamble, matching this schema:
{
  "recommendation": "approve" | "deny" | "unclear",
  "confidence": <float 0.0-1.0>,
  "red_flags": [<short strings describing any concerns, empty list if none>],
  "reasoning": "<1-3 sentence explanation>"
}

Guidance:
- "approve" only for clear-cut, low-ambiguity claims (e.g. clearly defective item,
  wrong item shipped, consistent and specific description).
- "deny" only if the claim is clearly invalid on its face (e.g. contradicts order
  facts, describes a different product entirely).
- "unclear" for anything ambiguous, vague, or where you genuinely can't tell.
- red_flags should note things like: vague description, inconsistent details,
  claim doesn't match the item purchased, pressure/urgency language, or amount
  requested not matching order details.
- Be conservative. When in doubt, lower your confidence or flag it -- the policy
  layer treats caution as safe and overconfidence as risky.
"""


def _fallback_verdict(reason: str) -> dict:
    """Used when the LLM call fails or returns unparseable output -- fail SAFE,
    never fail open. An unclear/low-confidence verdict always routes to escalation."""
    return {
        "recommendation": "unclear",
        "confidence": 0.0,
        "red_flags": [f"agent_error: {reason}"],
        "reasoning": f"LLM agent could not produce a valid verdict ({reason}); "
                     f"defaulting to unclear so policy engine escalates for human review.",
    }


def evaluate_claim(order: dict, claim_text: str, claimed_amount: float) -> dict:
    if not ANTHROPIC_API_KEY:
        return _fallback_verdict("no ANTHROPIC_API_KEY configured")

    user_prompt = f"""Order record:
{json.dumps(order, indent=2)}

Customer's refund claim (raw text):
\"\"\"{claim_text}\"\"\"

Claimed refund amount: INR {claimed_amount}

Assess this claim per your instructions."""

    try:
        client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
        response = client.messages.create(
            model=AGENT_MODEL,
            max_tokens=400,
            system=_SYSTEM_PROMPT,
            messages=[{"role": "user", "content": user_prompt}],
        )
        raw_text = "".join(
            block.text for block in response.content if getattr(block, "type", None) == "text"
        ).strip()

        # Strip accidental code fences defensively.
        raw_text = re.sub(r"^```json\s*|\s*```$", "", raw_text.strip())

        verdict = json.loads(raw_text)

        # Validate shape; anything malformed fails safe rather than crashing
        # or being silently trusted.
        if verdict.get("recommendation") not in ("approve", "deny", "unclear"):
            return _fallback_verdict("invalid recommendation field")
        if not isinstance(verdict.get("confidence"), (int, float)):
            return _fallback_verdict("invalid confidence field")
        verdict.setdefault("red_flags", [])
        verdict.setdefault("reasoning", "")
        return verdict

    except json.JSONDecodeError as e:
        return _fallback_verdict(f"unparseable LLM output ({e})")
    except anthropic.APIError as e:
        return _fallback_verdict(f"Anthropic API error ({e})")
    except Exception as e:  # noqa: BLE001 -- deliberate catch-all, must never crash the pipeline
        return _fallback_verdict(f"unexpected error ({e})")
