"""
Central config for PolicyGate.

Every numeric limit here is a HARD bound enforced by app/policy.py.
The LLM agent never sees or edits these values — it only recommends;
the policy engine is what actually gates money movement.
"""

import os

# --- Razorpay (test mode) ---
RAZORPAY_KEY_ID = os.environ.get("RAZORPAY_KEY_ID", "rzp_test_placeholder")
RAZORPAY_KEY_SECRET = os.environ.get("RAZORPAY_KEY_SECRET", "test_secret_placeholder")

# --- Anthropic API (for the reasoning agent) ---
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
AGENT_MODEL = "claude-sonnet-4-6"

# --- Policy bounds (hard-coded, not AI-editable) ---
# Refunds at or below this amount, with a "clear" LLM verdict and no red flags,
# are auto-approved without human review.
AUTO_APPROVE_MAX_AMOUNT = 1500  # INR

# Any refund at or above this amount ALWAYS requires human sign-off,
# regardless of what the agent recommends.
HUMAN_REVIEW_THRESHOLD = 3000  # INR

# Number of days after delivery within which a dispute can be filed at all.
MAX_DISPUTE_WINDOW_DAYS = 14

# Max number of refund attempts allowed per order (prevents duplicate/replay abuse).
MAX_REFUND_ATTEMPTS_PER_ORDER = 1

# Simulated "today" for the demo, so return windows are deterministic and
# reproducible without depending on wall-clock date drift.
DEMO_TODAY = "2026-08-27"

LOG_PATH = os.path.join(os.path.dirname(__file__), "logs", "audit_log.jsonl")
ORDERS_PATH = os.path.join(os.path.dirname(__file__), "data", "orders.json")
