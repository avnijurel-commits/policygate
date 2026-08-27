"""
Structured audit trail for PolicyGate.

Every meaningful event in a dispute's lifecycle is appended as one JSON
line to logs/audit_log.jsonl. This is the "explainable" half of the
"bounded, explainable, human-gated" requirement: nothing happens that
isn't recorded with a reason.
"""

import json
import os
import uuid
from datetime import datetime, timezone

from app.config import LOG_PATH


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_dispute_id() -> str:
    return f"dispute_{uuid.uuid4().hex[:8]}"


def log_event(dispute_id: str, stage: str, actor: str, detail: dict) -> dict:
    """
    stage: one of "claim_received", "agent_reasoning", "policy_decision",
           "razorpay_call", "razorpay_result", "failure", "final_outcome"
    actor: "customer_agent" | "llm_agent" | "policy_engine" | "razorpay" | "human"
    detail: freeform structured payload explaining what happened and why
    """
    event = {
        "event_id": uuid.uuid4().hex[:8],
        "dispute_id": dispute_id,
        "timestamp": _now(),
        "stage": stage,
        "actor": actor,
        "detail": detail,
    }
    os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
    with open(LOG_PATH, "a") as f:
        f.write(json.dumps(event) + "\n")
    return event


def get_trail(dispute_id: str) -> list:
    if not os.path.exists(LOG_PATH):
        return []
    trail = []
    with open(LOG_PATH, "r") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            event = json.loads(line)
            if event["dispute_id"] == dispute_id:
                trail.append(event)
    return trail


def get_all_events() -> list:
    if not os.path.exists(LOG_PATH):
        return []
    events = []
    with open(LOG_PATH, "r") as f:
        for line in f:
            line = line.strip()
            if line:
                events.append(json.loads(line))
    return events
