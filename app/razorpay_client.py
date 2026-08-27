"""
Razorpay test-mode client wrapper.

Wraps the official `razorpay` SDK's refund creation call. Exposes a
`fail_mode` param purely so the demo can deterministically show each
required failure scenario without needing to actually break the network
or Razorpay's sandbox -- this mirrors how you'd unit-test failure paths
in a real system.

fail_mode options:
  None              -> normal call
  "timeout"         -> simulates a network timeout / no response
  "invalid_payload" -> simulates Razorpay rejecting a malformed request
  "insufficient_funds" -> simulates the merchant account lacking balance
                          to fund the refund (a real Razorpay error case)
"""

import time
import uuid

import razorpay

from app.config import RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET


class RazorpayCallError(Exception):
    def __init__(self, kind: str, message: str):
        self.kind = kind
        self.message = message
        super().__init__(message)


def _client():
    return razorpay.Client(auth=(RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET))


def create_refund(payment_id: str, amount_paise: int, fail_mode: str | None = None) -> dict:
    """
    amount_paise: refund amount in the smallest currency unit (paise for INR),
                  matching Razorpay's API convention.
    Returns a dict on success. Raises RazorpayCallError on failure.
    """
    if fail_mode == "timeout":
        # Simulate the request hanging then failing, rather than actually
        # blocking for a real timeout duration during the demo.
        time.sleep(0.5)
        raise RazorpayCallError(
            "timeout",
            "Razorpay API did not respond within the expected window (simulated network timeout).",
        )

    if fail_mode == "invalid_payload":
        raise RazorpayCallError(
            "invalid_payload",
            "Razorpay rejected the request: payment_id does not correspond to a captured payment "
            "(simulated 400 Bad Request).",
        )

    if fail_mode == "insufficient_funds":
        raise RazorpayCallError(
            "insufficient_funds",
            "Razorpay rejected the refund: merchant test account balance insufficient to fund "
            "this refund (simulated 400 error, mirrors a real Razorpay failure mode).",
        )

    # --- Real call path (test mode) ---
    # In actual test-mode use with valid rzp_test_ credentials this hits
    # Razorpay's sandbox and returns a real (test) refund object.
    try:
        client = _client()
        refund = client.payment.refund(payment_id, {"amount": amount_paise})
        return refund
    except Exception as e:  # noqa: BLE001
        # Any unexpected SDK/network error is normalized into our own
        # exception type so callers only ever handle RazorpayCallError.
        raise RazorpayCallError("unexpected", str(e)) from e


def mock_successful_refund(payment_id: str, amount_paise: int) -> dict:
    """Used when no real Razorpay test credentials are configured, so the
    demo still runs end-to-end. Shape mirrors Razorpay's actual refund response."""
    return {
        "id": f"rfnd_test_{uuid.uuid4().hex[:12]}",
        "entity": "refund",
        "amount": amount_paise,
        "currency": "INR",
        "payment_id": payment_id,
        "status": "processed",
        "speed_processed": "normal",
    }
