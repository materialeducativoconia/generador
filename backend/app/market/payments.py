"""Market's door to Stripe: Connect Express accounts for the teachers, Checkout for buyers, and the transfers that
pay each teacher her share (separate charges and transfers, so she can sell before she has set up payouts).

The SDK is synchronous; calls run in a thread. Tests swap this class for a fake (app.state.market_stripe).
"""

import asyncio
import json

import stripe

from app.market.money import PLATFORM_RATE


class MarketStripe:
    def __init__(self, secret_key: str, webhook_secrets: list[str], market_url: str, platform_country: str = "MX"):
        self.client = stripe.StripeClient(secret_key)
        self.webhook_secrets = [s for s in webhook_secrets if s]
        self.market_url = market_url.rstrip("/")
        self.platform_country = platform_country.upper()

    async def create_account(self, *, email: str, country: str, shop_id: str) -> str:
        params = {"type": "express", "country": country, "email": email,
                  "capabilities": {"transfers": {"requested": True}},
                  "business_type": "individual", "metadata": {"shop_id": shop_id},
                  "business_profile": {"product_description": "Material educativo digital vendido en Jelyx Market",
                                       "mcc": "5815"}}
        if country != self.platform_country:  # a teacher abroad only receives transfers
            params["tos_acceptance"] = {"service_agreement": "recipient"}
        account = await asyncio.to_thread(self.client.v1.accounts.create, params)
        return account.id

    async def onboarding_link(self, account_id: str) -> str:
        link = await asyncio.to_thread(self.client.v1.account_links.create, {
            "account": account_id, "type": "account_onboarding",
            "refresh_url": f"{self.market_url}/panel/cobros?reintentar=1",
            "return_url": f"{self.market_url}/panel/cobros?listo=1"})
        return link.url

    async def dashboard_link(self, account_id: str) -> str:
        link = await asyncio.to_thread(self.client.v1.accounts.login_links.create, account_id)
        return link.url

    async def account(self, account_id: str) -> dict:
        return json.loads(str(await asyncio.to_thread(self.client.v1.accounts.retrieve, account_id)))

    async def checkout(self, *, order_id: str, title: str, cover_url: str | None, amount_cents: int, currency: str,
                       email: str, product_url: str, shop_id: str) -> tuple[str, str]:
        session = await asyncio.to_thread(self.client.v1.checkout.sessions.create, {
            "mode": "payment", "customer_email": email, "locale": "es",
            "line_items": [{"quantity": 1, "price_data": {
                "currency": currency, "unit_amount": amount_cents,
                "product_data": {"name": title[:120], **({"images": [cover_url]} if cover_url else {})}}}],
            "metadata": {"market_order": order_id, "shop_id": shop_id},
            "payment_intent_data": {"transfer_group": order_id,
                                    "metadata": {"market_order": order_id, "shop_id": shop_id},
                                    "description": f"Jelyx Market · {title[:80]}"},
            "success_url": f"{self.market_url}/gracias?sesion={{CHECKOUT_SESSION_ID}}",
            "cancel_url": product_url,
        })
        return session.id, session.url

    async def session(self, session_id: str) -> dict:
        return json.loads(str(await asyncio.to_thread(self.client.v1.checkout.sessions.retrieve, session_id)))

    async def settlement(self, payment_intent_id: str) -> dict:
        """The charge, what it settled to and Stripe's fee, from the payment's balance transaction."""
        intent = await asyncio.to_thread(self.client.v1.payment_intents.retrieve, payment_intent_id,
                                         {"expand": ["latest_charge.balance_transaction"]})
        charge = intent.latest_charge
        bt = charge.balance_transaction
        return {"charge_id": charge.id, "amount": bt.amount, "fee": bt.fee, "currency": bt.currency,
                "exchange_rate": bt.exchange_rate}

    async def transfer(self, *, amount: int, currency: str, destination: str, charge_id: str, order_id: str) -> str:
        transfer = await asyncio.to_thread(self.client.v1.transfers.create, {
            "amount": amount, "currency": currency, "destination": destination,
            "source_transaction": charge_id, "transfer_group": order_id, "metadata": {"market_order": order_id}},
            {"idempotency_key": f"market-transfer-{order_id}"})
        return transfer.id

    def event(self, payload: bytes, signature: str) -> dict:
        """Raises unless Stripe signed this payload with one of our Market webhook secrets (platform or Connect)."""
        last: Exception | None = None
        for secret in self.webhook_secrets:
            try:
                stripe.WebhookSignature.verify_header(payload.decode(), signature, secret, 300)
                return json.loads(payload)
            except stripe.SignatureVerificationError as exc:
                last = exc
        raise last or ValueError("no webhook secret")


def transfer_amount(settled: int, fee: int) -> int:
    """The teacher's share of what the charge settled to: minus our 12% and minus Stripe's real fee."""
    return max(0, settled - round(settled * PLATFORM_RATE) - fee)
