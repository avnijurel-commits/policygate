# PolicyGate

**An AI-assisted, policy-bounded refund/dispute resolution agent for Razorpay merchants.**

Built for Razorpay Internship 2026 — Track 1: AI Growth & Agentic Commerce.

The name describes the architecture directly: an LLM agent reasons about
each dispute, but every path to an actual Razorpay refund call passes
through a single deterministic **policy gate** — the LLM can request,
recommend, or flag, but only the policy engine can authorize money to move.

## The problem

Every online shopper has experienced a slow, frustrating refund process. Every
merchant has to choose between manually reviewing every dispute (expensive,
slow, doesn't scale) or auto-approving everything (invites fraud). Refund
handling is one of the most universal, recurring pain points in commerce —
unlike speculative "AI shops for you" demos, this is a problem that exists
today, at scale, for every merchant on the platform.

## What this does

A customer (or their AI agent) files a dispute in plain language. An LLM
agent reads the claim and the order record and produces an **advisory**
assessment — how credible and clear-cut does this claim look. A separate,
deterministic **policy engine** — plain Python, no AI — makes the actual
binding decision using hard business rules, and is the only thing that can
authorize a Razorpay refund call. The LLM recommends; it never decides.

## Why the AI/non-AI split matters

This is the direct answer to "knowing when not to use AI." The part of the
system that actually matters most (does money move, how much, under what
conditions) is boring, testable, deterministic code. The LLM is scoped to
exactly the part that's genuinely ambiguous: does this free-text claim sound
legitimate. If the LLM is unavailable or returns something malformed, the
system **fails safe** — it defaults to "unclear" and escalates to a human,
never to "approve."

## Architecture

```
Customer claim
      |
      v
[LLM Agent]  --advisory verdict-->  [Policy Engine] --binding decision--> auto_approve / escalate / deny
 (agent.py)                          (policy.py)              |
                                                                v
                                                        [Razorpay test-mode API]
                                                         (razorpay_client.py)
                                                                |
                                                                v
                                                         [Audit Trail]
                                                          (audit.py, JSONL)
```

### Hard-coded policy bounds (app/config.py)
- `AUTO_APPROVE_MAX_AMOUNT` — refunds at/below this, with a clean high-confidence
  agent verdict and no red flags, go straight through.
- `HUMAN_REVIEW_THRESHOLD` — refunds at/above this **always** require a human,
  regardless of what the agent says.
- `MAX_DISPUTE_WINDOW_DAYS` — disputes filed after this are denied outright.
- Duplicate refund attempts on an already-refunded order are always blocked.
- Claimed amount can never exceed the original order amount.

None of these bounds are visible to or editable by the LLM — they live in
plain Python in `policy.py`, so a prompt injection or a bad LLM output can at
worst cause an *escalation* (safe), never an unauthorized refund.

## Audit trail

Every stage of a dispute's lifecycle — claim received, agent reasoning,
policy decision (with its *reasons*), the Razorpay call, its result or
failure, and the final outcome — is written as one JSON line to
`app/logs/audit_log.jsonl`. Nothing happens that isn't explained. See
`GET /disputes/{id}/trail` or run `demo.py` to see a full trail printed.

## Failure handling

`razorpay_client.py` exposes an injectable `fail_mode` so failure paths are
demoable deterministically:

| Failure | Behavior |
|---|---|
| `timeout` | Outcome recorded as `pending_retry` — the system explicitly does **not** assume the refund succeeded or failed, and the order is **not** marked refunded. It's queued for a safe retry rather than blindly re-attempted. |
| `invalid_payload` | Outcome `failed_needs_merchant_action` — flagged as a data issue for merchant review, no silent retry. |
| `insufficient_funds` | Outcome `failed_needs_merchant_action` — merchant alerted to top up balance; customer told there's a delay, not that the refund failed. |
| duplicate refund attempt | Blocked by the policy engine before any Razorpay call is made at all. |

## Running it

```bash
pip install -r requirements.txt
cp .env.example .env   # fill in Razorpay test keys + Anthropic key (optional, see below)

# Option A: run the full scripted demo (all scenarios, printed to console)
python demo.py

# Option B: run the API and hit it yourself
uvicorn app.main:app --reload
# then: POST /disputes  {"order_id": "order_1001", "claim_text": "...", "claimed_amount": 899}
```

**No API keys required to try it.** If `ANTHROPIC_API_KEY` isn't set, the
agent fails safe to "unclear" (forcing human escalation) rather than
crashing or guessing. If Razorpay test credentials aren't set, refund calls
return a clearly-labeled mock response (`"mocked": true` in the audit log)
so the full pipeline still runs end-to-end.

## Project structure

```
app/
  config.py          hard policy bounds, env config
  agent.py           LLM dispute-reasoning agent (advisory only)
  policy.py           deterministic policy engine (binding decisions)
  razorpay_client.py  Razorpay test-mode wrapper + failure injection
  audit.py            structured JSONL audit trail
  pipeline.py          orchestrates the full dispute lifecycle
  main.py              FastAPI app
  data/orders.json     mock merchant order book
  logs/audit_log.jsonl generated audit trail
demo.py                scripted walkthrough of every required scenario
```

## What I'd build next with more time

- Idempotency keys on the Razorpay call so a retried "pending_retry" dispute
  can safely check whether the original call actually succeeded before
  retrying, instead of just queuing a fresh attempt.
- A minimal human-review dashboard (currently just the `/approve` endpoint).
- Rate-limiting / pattern detection across disputes from the same customer,
  to catch abuse that a single-dispute view can't see.
