"""
Unit tests for the policy engine — this is the safety-critical component,
so it gets the most direct test coverage. Run with: pytest tests/
"""

import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app import policy


BASE_ORDER = {
    "order_id": "order_test",
    "amount": 5000,  # high enough that test claim amounts below stay within order value
    "delivery_date": "2026-08-20",  # 7 days before DEMO_TODAY (2026-08-27)
    "refund_status": "none",
    "refunded_amount": 0,
}

CLEAN_VERDICT = {"recommendation": "approve", "confidence": 0.95, "red_flags": []}
UNCLEAR_VERDICT = {"recommendation": "unclear", "confidence": 0.3, "red_flags": []}
FLAGGED_VERDICT = {"recommendation": "approve", "confidence": 0.9, "red_flags": ["vague description"]}


def test_clean_low_amount_auto_approves():
    decision = policy.evaluate(BASE_ORDER, claimed_amount=500, agent_verdict=CLEAN_VERDICT)
    assert decision.action == "auto_approve"


def test_amount_above_human_threshold_always_escalates_even_if_clean():
    decision = policy.evaluate(BASE_ORDER, claimed_amount=3500, agent_verdict=CLEAN_VERDICT)
    assert decision.action == "escalate"


def test_claimed_amount_exceeding_order_amount_is_denied():
    small_order = {**BASE_ORDER, "amount": 1000}
    decision = policy.evaluate(small_order, claimed_amount=1500, agent_verdict=CLEAN_VERDICT)
    assert decision.action == "deny"


def test_already_refunded_order_is_denied_regardless_of_verdict():
    refunded_order = {**BASE_ORDER, "refund_status": "refunded", "refunded_amount": 1000}
    decision = policy.evaluate(refunded_order, claimed_amount=500, agent_verdict=CLEAN_VERDICT)
    assert decision.action == "deny"





def test_outside_dispute_window_is_denied():
    old_order = {**BASE_ORDER, "delivery_date": "2026-01-01"}
    decision = policy.evaluate(old_order, claimed_amount=500, agent_verdict=CLEAN_VERDICT)
    assert decision.action == "deny"


def test_red_flags_force_escalation_even_under_auto_approve_cap():
    decision = policy.evaluate(BASE_ORDER, claimed_amount=500, agent_verdict=FLAGGED_VERDICT)
    assert decision.action == "escalate"


def test_unclear_verdict_escalates_rather_than_approving():
    decision = policy.evaluate(BASE_ORDER, claimed_amount=500, agent_verdict=UNCLEAR_VERDICT)
    assert decision.action == "escalate"


def test_mid_range_amount_escalates_out_of_caution_even_if_clean():
    # Between AUTO_APPROVE_MAX_AMOUNT (1500) and HUMAN_REVIEW_THRESHOLD (3000)
    decision = policy.evaluate(BASE_ORDER, claimed_amount=2000, agent_verdict=CLEAN_VERDICT)
    assert decision.action == "escalate"


def test_low_confidence_escalates_even_with_approve_recommendation():
    low_conf = {"recommendation": "approve", "confidence": 0.4, "red_flags": []}
    decision = policy.evaluate(BASE_ORDER, claimed_amount=500, agent_verdict=low_conf)
    assert decision.action == "escalate"
