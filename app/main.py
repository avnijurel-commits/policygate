"""
PolicyGate -- FastAPI entrypoint.

Endpoints:
  POST /disputes              file a new dispute, runs the full pipeline
  POST /disputes/{id}/approve human-approves a pending_human_review dispute
  GET  /disputes/{id}/trail   full audit trail for one dispute
  GET  /audit                 full audit log (all disputes)
  GET  /orders                current order book (to see refund_status change)

Run with:
  uvicorn app.main:app --reload
"""

from typing import Optional

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from app import pipeline, audit
from app.pipeline import load_orders

app = FastAPI(title="PolicyGate", version="0.1.0")


class DisputeRequest(BaseModel):
    order_id: str
    claim_text: str
    claimed_amount: float
    fail_mode: Optional[str] = None  # demo-only: "timeout" | "invalid_payload" | "insufficient_funds"


class ApprovalRequest(BaseModel):
    order_id: str
    refund_amount: float
    fail_mode: Optional[str] = None


@app.post("/disputes")
def create_dispute(req: DisputeRequest):
    result = pipeline.file_dispute(
        order_id=req.order_id,
        claim_text=req.claim_text,
        claimed_amount=req.claimed_amount,
        fail_mode=req.fail_mode,
    )
    return result


@app.post("/disputes/{dispute_id}/approve")
def approve_dispute(dispute_id: str, req: ApprovalRequest):
    result = pipeline.approve_after_human_review(
        order_id=req.order_id,
        dispute_id=dispute_id,
        refund_amount=req.refund_amount,
        fail_mode=req.fail_mode,
    )
    return result


@app.get("/disputes/{dispute_id}/trail")
def get_trail(dispute_id: str):
    trail = audit.get_trail(dispute_id)
    if not trail:
        raise HTTPException(status_code=404, detail="No audit trail found for that dispute_id")
    return trail


@app.get("/audit")
def get_full_audit():
    return audit.get_all_events()


@app.get("/orders")
def get_orders():
    return load_orders()


@app.get("/")
def root():
    return {
        "service": "PolicyGate",
        "description": "AI-assisted, policy-bounded refund/dispute resolution agent for Razorpay merchants.",
        "endpoints": ["/disputes", "/disputes/{id}/approve", "/disputes/{id}/trail", "/audit", "/orders"],
    }
