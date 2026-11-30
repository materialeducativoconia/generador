"""Jelyx Market's money rules: the shop's currency, our 12%, Stripe's fee and what the teacher keeps."""

PLATFORM_RATE = 0.12

CURRENCY_BY_COUNTRY = {"MX": "mxn", "ES": "eur"}  # everyone else sells in dollars
# Stripe's standard domestic card fee per currency (percent, fixed in cents), VAT included where Stripe adds it.
# Used only for the estimate a teacher sees before publishing; the real fee comes from the balance transaction.
STRIPE_FEE = {"mxn": (0.036 * 1.16, 348), "eur": (0.015, 25), "usd": (0.029, 30)}
# The smallest price Stripe Checkout charges, and the one-tap prices offered in the upload form.
MIN_CENTS = {"mxn": 1000, "eur": 50, "usd": 50}
PRICE_PRESETS = {"mxn": [4900, 8900, 14900, 24900], "eur": [300, 500, 800, 1200], "usd": [300, 500, 800, 1200]}


def currency_for(country: str) -> str:
    return CURRENCY_BY_COUNTRY.get(country.upper(), "usd")


def platform_fee(cents: int) -> int:
    return round(cents * PLATFORM_RATE)


def stripe_fee_estimate(cents: int, currency: str) -> int:
    if cents == 0:
        return 0
    rate, fixed = STRIPE_FEE[currency]
    return round(cents * rate + fixed)


def seller_share(cents: int, stripe_fee: int) -> int:
    """What the teacher gets from a sale: the price minus our 12% and Stripe's fee, never below zero."""
    return max(0, cents - platform_fee(cents) - stripe_fee)


def estimate(cents: int, currency: str) -> dict:
    fee = stripe_fee_estimate(cents, currency)
    return {"price_cents": cents, "platform_cents": platform_fee(cents), "stripe_cents": fee,
            "seller_cents": seller_share(cents, fee), "currency": currency}


def valid_price(cents: int, currency: str) -> bool:
    return cents == 0 or cents >= MIN_CENTS[currency]
