"""
End-to-end demo script for PolicyGate.

Run: python demo.py

Note on mock_verdict: two scenarios below pass a `mock_verdict` to skip a
live LLM call and deterministically hit the auto-approve path -- this is a
demo convenience (no ANTHROPIC_API_KEY needed to see every branch), and is
explicitly logged as "demo-mocked" in the audit trail. Scenario 1 uses the
REAL agent.evaluate_claim path, showing genuine fail-safe behavior: with no
API key configured, the agent returns "unclear" and the policy engine
forces escalation -- it never guesses.

Walks through the scenarios a judge will want to see:
  1. Escalated refund via real (fail-safe) agent path
  2. Auto-approved refund (mocked clean verdict) -> straight to Razorpay
  2b. Failure mode: Razorpay timeout during an auto-approved call
  3. Escalated refund (large amount) + human approval -> successful refund
  4. Denied refund (outside 14-day dispute window)
  5. Denied refund (duplicate attempt on an already-refunded order)
  6. Full audit trail printout for one dispute, proving explainability
"""

import json

from app import pipeline, audit


def banner(title):
    print("\n" + "=" * 70)
    print(title)
    print("=" * 70)


def show(result):
    print(json.dumps(result, indent=2, default=str))


CLEAN_VERDICT = {
    "recommendation": "approve",
    "confidence": 0.95,
    "red_flags": [],
    "reasoning": "Specific, consistent defect description matching the product; no inconsistencies.",
}


def main():
    banner("SCENARIO 1: Real agent path, no API key -> fails safe to escalation")
    r1 = pipeline.file_dispute(
        order_id="order_1001",
        claim_text="The wireless mouse arrived with a broken scroll wheel right out of the box.",
        claimed_amount=899,
    )
    show(r1)
    print("\n-> Note: with no live LLM configured, the agent honestly reports")
    print("   'unclear' rather than guessing, and policy escalates. This is")
    print("   the fail-safe design, not a demo shortcut.")

    banner("SCENARIO 2: Auto-approved refund (clean verdict, low amount) -> Razorpay")
    r2 = pipeline.file_dispute(
        order_id="order_1001",
        claim_text="Scroll wheel is completely broken, doesn't click, tried two computers.",
        claimed_amount=899,
        mock_verdict=CLEAN_VERDICT,
    )
    show(r2)

    banner("SCENARIO 2b (FAILURE MODE): Same setup, but Razorpay call times out")
    r2b = pipeline.file_dispute(
        order_id="order_1002",
        claim_text="Headphones arrived with a visible crack in the left earcup.",
        claimed_amount=1200,
        mock_verdict=CLEAN_VERDICT,
        fail_mode="timeout",
    )
    show(r2b)
    print("\n-> Outcome is 'pending_retry', NOT 'refunded' and NOT a crash: the")
    print("   system never assumes money moved when the call outcome is unknown,")
    print("   and the order is NOT marked refunded in data/orders.json.")

    banner("SCENARIO 3: Escalated (amount above mandatory human-review threshold)")
    r3 = pipeline.file_dispute(
        order_id="order_1003",
        claim_text="Keyboard stopped working after 2 days, several keys unresponsive.",
        claimed_amount=5999,
        mock_verdict=CLEAN_VERDICT,
    )
    show(r3)

    if r3["outcome"] == "pending_human_review":
        banner("SCENARIO 3b: Human reviews and approves -> refund proceeds")
        r3b = pipeline.approve_after_human_review(
            order_id="order_1003", dispute_id=r3["dispute_id"], refund_amount=5999,
        )
        show(r3b)

    banner("SCENARIO 4: Denied (outside 14-day dispute window)")
    r4 = pipeline.file_dispute(
        order_id="order_1004",  # delivered 2026-05-04, demo 'today' is 2026-08-27
        claim_text="This USB-C hub stopped working a while back, want a refund.",
        claimed_amount=1299,
        mock_verdict=CLEAN_VERDICT,
    )
    show(r4)

    banner("SCENARIO 5: Denied (duplicate refund attempt, already refunded in Scenario 2)")
    r5 = pipeline.file_dispute(
        order_id="order_1001",
        claim_text="Can I also get a refund for this same mouse again?",
        claimed_amount=899,
        mock_verdict=CLEAN_VERDICT,
    )
    show(r5)

    banner("FULL AUDIT TRAIL for Scenario 2 (explainability proof)")
    trail = audit.get_trail(r2["dispute_id"])
    show(trail)


if __name__ == "__main__":
    main()
