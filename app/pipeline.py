"""
Dispute pipeline orchestrator.

This is the full lifecycle of one refund dispute:
  1. Claim received
  2. LLM agent evaluates the claim (advisory only)
  3. Policy engine makes the binding decision (auto_approve / escalate / deny)
  4a. If auto_approve  -> call Razorpay directly
  4b. If escalate      -> hold for human approval, log as pending
  4c. If deny          -> stop, no money moves
  5. Razorpay result (or failure) is logged
  6. Final outcome recorded

Every stage is written to the audit trail via app/audit.py.
"""

import json
import os

from app.config import ORDERS_PATH, RAZORPAY_KEY_ID
from app import agent, policy, razorpay_client, audit


def load_orders() -> dict:
    with open(ORDERS_PATH, "r") as f:
        return json.load(f)


# Backward-compatible alias (internal modules historically called this _load_orders)
_load_orders = load_orders


def _save_orders(orders: dict) -> None:
    with open(ORDERS_PATH, "w") as f:
        json.dump(orders, f, indent=2)


def file_dispute(
    order_id: str,
    claim_text: str,
    claimed_amount: float,
    fail_mode: str | None = None,
    mock_verdict: dict | None = None,
) -> dict:
    """
    Runs one dispute through the full pipeline and returns a summary dict.

    fail_mode: passed through to the Razorpay call for demo purposes only
        (see razorpay_client.create_refund).
    mock_verdict: DEMO/TEST-ONLY override that skips the live LLM call and
        injects a pre-written verdict instead. This exists purely so the
        auto-approve path can be demonstrated deterministically without a
        live ANTHROPIC_API_KEY. It is logged explicitly as "demo-mocked" in
        the audit trail so it's never mistaken for a real agent decision.
        In production this argument is never passed -- agent.evaluate_claim
        is always the real path, and its fail-safe behavior (see agent.py's
        _fallback_verdict) is what actually protects the system when the
        LLM is unavailable, not this override.
    """
    dispute_id = audit.new_dispute_id()
    orders = _load_orders()
    order = orders.get(order_id)

    if order is None:
        audit.log_event(dispute_id, "claim_received", "customer_agent", {
            "order_id": order_id, "claim_text": claim_text, "claimed_amount": claimed_amount,
        })
        audit.log_event(dispute_id, "failure", "policy_engine", {
            "reason": f"Unknown order_id '{order_id}'; no such order exists."
        })
        return {"dispute_id": dispute_id, "outcome": "denied", "reason": "unknown_order"}

    audit.log_event(dispute_id, "claim_received", "customer_agent", {
        "order_id": order_id, "claim_text": claim_text, "claimed_amount": claimed_amount,
    })

    # --- Step 1: LLM agent evaluates (advisory) ---
    if mock_verdict is not None:
        verdict = mock_verdict
        audit.log_event(dispute_id, "agent_reasoning", "llm_agent (demo-mocked, not a live call)", {
            "verdict": verdict,
            "note": "This verdict was injected for demo purposes and did not come from a live LLM call.",
        })
    else:
        verdict = agent.evaluate_claim(order, claim_text, claimed_amount)
        audit.log_event(dispute_id, "agent_reasoning", "llm_agent", {"verdict": verdict})

    # --- Step 2: policy engine makes the binding call ---
    decision = policy.evaluate(order, claimed_amount, verdict)
    audit.log_event(dispute_id, "policy_decision", "policy_engine", {
        "action": decision.action,
        "reasons": decision.reasons,
        "refund_amount": decision.refund_amount,
    })

    if decision.action == "deny":
        audit.log_event(dispute_id, "final_outcome", "policy_engine", {
            "outcome": "denied", "reasons": decision.reasons,
        })
        return {"dispute_id": dispute_id, "outcome": "denied", "reasons": decision.reasons}

    if decision.action == "escalate":
        audit.log_event(dispute_id, "final_outcome", "policy_engine", {
            "outcome": "pending_human_review", "reasons": decision.reasons,
        })
        return {
            "dispute_id": dispute_id,
            "outcome": "pending_human_review",
            "reasons": decision.reasons,
            "refund_amount": decision.refund_amount,
        }

    # --- action == "auto_approve": call Razorpay ---
    return _execute_refund(dispute_id, order, decision.refund_amount, orders, fail_mode)


def approve_after_human_review(order_id: str, dispute_id: str, refund_amount: float, fail_mode: str | None = None) -> dict:
    """Called after a human has reviewed an escalated dispute and approved it.
    This is the explicit human-gate: nothing in this path is AI-initiated."""
    orders = _load_orders()
    order = orders.get(order_id)
    audit.log_event(dispute_id, "policy_decision", "human", {
        "action": "human_approved",
        "reasons": [f"Human reviewer approved refund of ₹{refund_amount} for order {order_id}."],
    })
    return _execute_refund(dispute_id, order, refund_amount, orders, fail_mode)


def _execute_refund(dispute_id: str, order: dict, refund_amount: float, orders: dict, fail_mode: str | None) -> dict:
    amount_paise = int(refund_amount * 100)
    audit.log_event(dispute_id, "razorpay_call", "policy_engine", {
        "payment_id": order["razorpay_payment_id"], "amount_paise": amount_paise, "fail_mode": fail_mode,
    })

    try:
        if RAZORPAY_KEY_ID == "rzp_test_placeholder" and fail_mode is None:
            # No real test credentials configured -> use a mock so the demo
            # still runs end-to-end; clearly labeled as such in the log.
            result = razorpay_client.mock_successful_refund(order["razorpay_payment_id"], amount_paise)
            audit.log_event(dispute_id, "razorpay_result", "razorpay", {
                "status": "success", "mocked": True, "result": result,
            })
        else:
            result = razorpay_client.create_refund(order["razorpay_payment_id"], amount_paise, fail_mode=fail_mode)
            audit.log_event(dispute_id, "razorpay_result", "razorpay", {
                "status": "success", "mocked": False, "result": result,
            })

        order["refund_status"] = "refunded"
        order["refunded_amount"] = refund_amount
        orders[order["order_id"]] = order
        _save_orders(orders)

        audit.log_event(dispute_id, "final_outcome", "policy_engine", {
            "outcome": "refunded", "amount": refund_amount, "razorpay_refund_id": result.get("id"),
        })
        return {"dispute_id": dispute_id, "outcome": "refunded", "amount": refund_amount, "result": result}

    except razorpay_client.RazorpayCallError as e:
        audit.log_event(dispute_id, "failure", "razorpay", {
            "kind": e.kind, "message": e.message,
        })
        recovery = _handle_failure(dispute_id, order, refund_amount, e)
        return recovery


def _handle_failure(dispute_id: str, order: dict, refund_amount: float, error: "razorpay_client.RazorpayCallError") -> dict:
    """
    Graceful failure handling, per failure kind:
      - timeout            -> mark as pending_retry, do NOT assume refund happened or didn't
      - invalid_payload     -> mark as failed, flag for manual merchant intervention (data issue)
      - insufficient_funds  -> mark as failed, flag for merchant to top up balance
      - unexpected          -> mark as failed, escalate to human with full error context
    In every case: no money movement is assumed, order state is NOT marked
    refunded, and the customer-facing outcome is honest about the failure.
    """
    if error.kind == "timeout":
        outcome = "pending_retry"
        note = (
            "Call timed out -- refund status is UNKNOWN, not assumed failed or succeeded. "
            "System will retry with the same idempotency-safe request rather than "
            "silently re-attempting a full new refund."
        )
    elif error.kind == "invalid_payload":
        outcome = "failed_needs_merchant_action"
        note = "Payload rejected by Razorpay -- likely a data integrity issue with this order record; flagged for merchant to investigate before any retry."
    elif error.kind == "insufficient_funds":
        outcome = "failed_needs_merchant_action"
        note = "Merchant account balance insufficient -- customer is notified of delay, merchant is alerted to top up, refund will be retried once resolved."
    else:
        outcome = "failed_escalated"
        note = f"Unexpected error ({error.message}); escalated to human with full context rather than silently retrying."

    audit.log_event(dispute_id, "final_outcome", "policy_engine", {
        "outcome": outcome, "error_kind": error.kind, "note": note,
    })

    return {
        "dispute_id": dispute_id,
        "outcome": outcome,
        "error": {"kind": error.kind, "message": error.message},
        "note": note,
        "refund_amount": refund_amount,
    }
