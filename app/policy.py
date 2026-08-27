"""
Policy engine — the deterministic, non-AI guardrail layer.

This is intentional: refund APPROVAL RECOMMENDATION comes from the LLM
agent (see agent.py), but whether money actually moves is decided here,
with plain Python rules the LLM cannot influence or bypass. This is the
concrete answer to "knowing when not to use AI" — the part of the system
where correctness matters most is NOT the LLM's call.

PolicyDecision.action is always one of:
  "auto_approve"  -> proceed straight to Razorpay refund, no human needed
  "escalate"      -> hold for human approval before any Razorpay call
  "deny"          -> reject outright, never reaches Razorpay
"""

from dataclasses import dataclass, field
from datetime import datetime

from app.config import (
    AUTO_APPROVE_MAX_AMOUNT,
    HUMAN_REVIEW_THRESHOLD,
    MAX_DISPUTE_WINDOW_DAYS,
    MAX_REFUND_ATTEMPTS_PER_ORDER,
    DEMO_TODAY,
)


@dataclass
class PolicyDecision:
    action: str  # "auto_approve" | "escalate" | "deny"
    reasons: list = field(default_factory=list)
    refund_amount: float = 0.0


def _days_since(date_str: str, today_str: str = DEMO_TODAY) -> int:
    d1 = datetime.strptime(date_str, "%Y-%m-%d")
    d2 = datetime.strptime(today_str, "%Y-%m-%d")
    return (d2 - d1).days


def evaluate(order: dict, claimed_amount: float, agent_verdict: dict) -> PolicyDecision:
    """
    order: the order record (see data/orders.json)
    claimed_amount: what the customer/agent is requesting back
    agent_verdict: dict from the LLM agent, expected keys:
        - recommendation: "approve" | "deny" | "unclear"
        - confidence: float 0-1
        - red_flags: list[str]
    """
    reasons = []

    # --- Hard rule 1: duplicate / repeat refund attempts on same order ---
    if order.get("refund_status") == "refunded":
        return PolicyDecision(
            action="deny",
            reasons=[
                f"Order {order['order_id']} already has a completed refund "
                f"(₹{order.get('refunded_amount', 0)}); duplicate refund attempts are blocked."
            ],
        )

    # --- Hard rule 2: refund window ---
    days_elapsed = _days_since(order["delivery_date"])
    if days_elapsed > MAX_DISPUTE_WINDOW_DAYS:
        return PolicyDecision(
            action="deny",
            reasons=[
                f"Delivery was {days_elapsed} days ago, exceeding the "
                f"{MAX_DISPUTE_WINDOW_DAYS}-day dispute window. Policy does not allow "
                f"exceptions regardless of claim content."
            ],
        )

    # --- Hard rule 3: claimed amount cannot exceed original order amount ---
    if claimed_amount > order["amount"]:
        return PolicyDecision(
            action="deny",
            reasons=[
                f"Claimed refund (₹{claimed_amount}) exceeds original order amount "
                f"(₹{order['amount']}). This is blocked unconditionally, independent "
                f"of what the reasoning agent recommended."
            ],
        )

    reasons.append(f"Dispute filed {days_elapsed} days after delivery (within window).")
    reasons.append(f"Claimed amount ₹{claimed_amount} is within order amount ₹{order['amount']}.")

    # --- Hard rule 4: amounts at/above HUMAN_REVIEW_THRESHOLD always escalate ---
    if claimed_amount >= HUMAN_REVIEW_THRESHOLD:
        reasons.append(
            f"Claimed amount ₹{claimed_amount} is at/above the human-review "
            f"threshold (₹{HUMAN_REVIEW_THRESHOLD}); escalating regardless of "
            f"agent recommendation."
        )
        return PolicyDecision(action="escalate", reasons=reasons, refund_amount=claimed_amount)

    # --- Below threshold: agent verdict now matters, but only within bounds ---
    if agent_verdict.get("red_flags"):
        reasons.append(f"Agent flagged concerns: {', '.join(agent_verdict['red_flags'])}.")
        reasons.append("Any red flag forces escalation, even under the auto-approve limit.")
        return PolicyDecision(action="escalate", reasons=reasons, refund_amount=claimed_amount)

    if agent_verdict.get("recommendation") != "approve":
        reasons.append(
            f"Agent recommendation was '{agent_verdict.get('recommendation')}', not a clean "
            f"'approve'; escalating for human judgment."
        )
        return PolicyDecision(action="escalate", reasons=reasons, refund_amount=claimed_amount)

    if agent_verdict.get("confidence", 0) < 0.75:
        reasons.append(
            f"Agent confidence ({agent_verdict.get('confidence')}) below the 0.75 "
            f"auto-approve threshold; escalating."
        )
        return PolicyDecision(action="escalate", reasons=reasons, refund_amount=claimed_amount)

    if claimed_amount <= AUTO_APPROVE_MAX_AMOUNT:
        reasons.append(
            f"Amount ₹{claimed_amount} <= auto-approve cap (₹{AUTO_APPROVE_MAX_AMOUNT}), "
            f"agent confident and clean -> auto-approved."
        )
        return PolicyDecision(action="auto_approve", reasons=reasons, refund_amount=claimed_amount)

    # Between AUTO_APPROVE_MAX_AMOUNT and HUMAN_REVIEW_THRESHOLD, clean cases still escalate
    # by default -- auto-approval is reserved for the low-risk band only.
    reasons.append(
        f"Amount ₹{claimed_amount} is above the auto-approve cap "
        f"(₹{AUTO_APPROVE_MAX_AMOUNT}) though below the mandatory-review threshold; "
        f"escalating out of caution."
    )
    return PolicyDecision(action="escalate", reasons=reasons, refund_amount=claimed_amount)
