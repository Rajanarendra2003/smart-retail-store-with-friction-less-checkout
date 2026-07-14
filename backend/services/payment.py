"""Payment helpers for SmartRetail (Stripe/COD)."""

import os


CHECKOUT_MIN_AMOUNT_INR = float(os.getenv("CHECKOUT_MIN_AMOUNT_INR", "0.0"))
STRIPE_PROVIDER_MIN_AMOUNT_INR = float(os.getenv("STRIPE_MIN_AMOUNT_INR", "50.0"))


def normalize_payment_method(payment_method: str) -> str:
    method = (payment_method or "").strip().lower()
    method_map = {
        # Legacy aliases kept for older clients.
        "stripe_card": "card",
        "stripe_upi": "upi",
        "stripe_gpay": "gpay",
        "stripe_wallet": "wallet",
        "stripe_netbanking": "netbanking",
        # Standard method names.
        "card": "card",
        "upi": "upi",
        "gpay": "gpay",
        "wallet": "wallet",
        "netbanking": "netbanking",
        "cash": "cash",
        "cod": "cash",
        "cash_on_delivery": "cash",
    }
    return method_map.get(method, "card")


def gateway_checkout_minimum_inr(payment_method: str = "card") -> float:
    normalized = normalize_payment_method(payment_method)
    if normalized == "cash":
        return 0.0

    # Stripe checkout rejects very low INR totals in this integration.
    # Keep a provider floor and allow env-based overrides above that.
    return max(0.0, CHECKOUT_MIN_AMOUNT_INR, STRIPE_PROVIDER_MIN_AMOUNT_INR)