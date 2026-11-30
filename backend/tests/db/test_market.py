"""Jelyx Market: a teacher opens her shop, uploads a PDF the model fills in, publishes it (or the review holds it),
a buyer pays with only her email and downloads, and the teacher is paid her share once she can receive."""

import io
import json
import uuid

import httpx
import pytest
from PIL import Image
from sqlalchemy.ext.asyncio import create_async_engine

from app.auth import TokenVerifier
from app.main import create_app
from app.market import analyze, tasks
from app.market.money import estimate, seller_share
from app.market.payments import transfer_amount
from tests.auth_helpers import ISSUER, serve_jwks
from tests.db.conftest import LOCAL_SUPABASE_DB_URL
from tests.db.test_me import bearer
from tests.fakes import ScriptedLLM


def make_pdf(pages: int = 4, words: str = "Fichas de sílabas trabadas para primero de primaria") -> bytes:
    images = [Image.new("RGB", (600, 800), (255, 255, 255)) for _ in range(pages)]
    out = io.BytesIO()
    images[0].save(out, "PDF", save_all=True, append_images=images[1:])
    return out.getvalue()


class FakeStorage:
    def __init__(self):
        self.files: dict[tuple[str, str], bytes] = {}

    async def upload(self, key, data, content_type="application/pdf", bucket="exports"):
        self.files[(bucket, key)] = data

    async def upload_url(self, key, bucket):
        return f"https://storage.test/upload/{bucket}/{key}"

    async def download_private(self, key, bucket):
        return self.files[(bucket, key)]

    def public_url(self, key, bucket="covers"):
        return f"https://storage.test/public/{bucket}/{key}"

    async def signed_url(self, key, expires_in=60, download_name=None, bucket="exports"):
        return f"https://storage.test/signed/{bucket}/{key}?download={download_name}"

    async def delete(self, key, bucket="exports"):
        self.files.pop((bucket, key), None)


class FakeStripe:
    def __init__(self):
        self.sessions: dict[str, dict] = {}
        self.transfers: list[dict] = []
        self.accounts: dict[str, dict] = {}

    async def create_account(self, *, email, country, shop_id):
        acct = f"acct_{uuid.uuid4().hex[:8]}"
        self.accounts[acct] = {"id": acct, "payouts_enabled": False, "details_submitted": False}
        return acct

    async def onboarding_link(self, account_id):
        return f"https://connect.stripe.test/{account_id}"

    async def dashboard_link(self, account_id):
        return f"https://dashboard.stripe.test/{account_id}"

    async def account(self, account_id):
        return self.accounts[account_id]

    async def checkout(self, **kw):
        sid = f"cs_{uuid.uuid4().hex[:10]}"
        self.sessions[sid] = {"payment_status": "unpaid", "payment_intent": f"pi_{sid}", **kw}
        return sid, f"https://checkout.stripe.test/{sid}"

    async def session(self, session_id):
        return self.sessions[session_id]

    async def settlement(self, payment_intent_id):
        return {"charge_id": f"ch_{payment_intent_id}", "amount": 8900, "fee": 720, "currency": "mxn",
                "exchange_rate": None}

    async def transfer(self, **kw):
        self.transfers.append(kw)
        return f"tr_{len(self.transfers)}"

    def event(self, payload, signature):
        return json.loads(payload)


class FakeMailer:
    def __init__(self):
        self.sent: list[tuple[str, str, str]] = []

    async def send(self, to, subject, body):
        self.sent.append((to, subject, body))
        return True


@pytest.fixture
async def market(key):
    engine = create_async_engine(LOCAL_SUPABASE_DB_URL.replace("postgresql://", "postgresql+asyncpg://"))
    storage, stripe, mailer = FakeStorage(), FakeStripe(), FakeMailer()
    with serve_jwks(key) as jwks_url:
        app = create_app(engine=engine, verifier=TokenVerifier(jwks_url=jwks_url, issuer=ISSUER), storage=storage,
                         market_stripe=stripe, mailer=mailer)
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            c.storage, c.stripe, c.mailer, c.engine = storage, stripe, mailer, engine
            yield c
    await engine.dispose()


@pytest.fixture
async def cleanup(raw_db):
    yield
    await raw_db.execute("delete from public.market_transfers")
    await raw_db.execute("delete from public.market_orders")
    await raw_db.execute("delete from public.market_shops where handle like 'test-%'")


LISTING = {"title": "Fichas de sílabas trabadas bl, br, cl", "description": "Cuatro fichas para practicar.",
           "grades": ["1.º primaria"], "subjects": ["Lectoescritura"], "resource_type": "worksheet",
           "language": "es", "price": 89, "other_author": False, "other_author_name": ""}


async def open_shop(market, key, user, handle):
    r = await market.put("/api/market/me/shop", headers=bearer(key, user), json={
        "name": "Maestra Ana", "handle": handle, "bio": "Lectoescritura para 1.º", "country": "MX",
        "subjects": ["Lectoescritura"], "accent": "coral"})
    assert r.status_code == 200, r.text
    return r.json()


async def upload_and_read(market, key, user, pdf: bytes, llm):
    h = bearer(key, user)
    r = await market.post("/api/market/me/uploads", headers=h,
                          json={"files": [{"name": "silabas-trabadas.pdf", "size": len(pdf), "type": "application/pdf"}]})
    assert r.status_code == 200, r.text
    up = r.json()["uploads"][0]
    _, _, rest = up["upload_url"].partition("/upload/market-files/")
    market.storage.files[("market-files", rest)] = pdf
    assert (await market.post(f"/api/market/me/products/{up['product_id']}/uploaded", headers=h)).status_code == 200
    task = await tasks.claim(market.engine)
    await tasks.run(market.engine, llm, market.storage, task)
    return up["product_id"]


async def test_a_teacher_sells_and_gets_paid(raw_db, google_user, market, key, cleanup):
    teacher = await google_user(full_name="Ana López", plan=None)
    h = bearer(key, teacher)
    me = (await market.get("/api/market/me", headers=h)).json()
    assert me["shop"] is None and me["suggested_handle"] == "ana-lopez"
    shop = (await open_shop(market, key, teacher, "test-ana"))["shop"]
    assert shop["currency"] == "mxn" and not shop["payouts_enabled"]

    product_id = await upload_and_read(market, key, teacher, make_pdf(), ScriptedLLM(json.dumps(LISTING)))
    mine = (await market.get(f"/api/market/me/products/{product_id}", headers=h)).json()["product"]
    assert mine["status"] == "draft" and mine["title"] == LISTING["title"]
    assert mine["price_cents"] == 8900 and mine["page_count"] == 4 and len(mine["previews"]) == 3
    assert mine["estimate"]["seller_cents"] < 8900 - 1068  # 12% and Stripe's fee come off

    r = await market.post(f"/api/market/me/products/{product_id}/publish", headers=h)
    assert r.json()["held"] is False and r.json()["product"]["status"] == "published"
    slug = r.json()["product"]["slug"]
    assert slug == "fichas-de-silabas-trabadas-bl-br-cl"

    page = (await market.get(f"/api/market/shops/test-ana/{slug}")).json()["product"]
    assert page["shop"]["name"] == "Maestra Ana" and page["format"] == "PDF"
    found = (await market.get("/api/market/search", params={"q": "silabas trabadas"})).json()
    assert any(p["id"] == product_id for p in found["results"])

    # The buyer: only her email, then Stripe.
    r = await market.post("/api/market/checkout", json={"product_id": product_id, "email": "Mama@Gmail.com"})
    assert r.status_code == 200 and r.json()["url"].startswith("https://checkout.stripe.test/")
    sid = next(iter(market.stripe.sessions))
    assert (await market.get(f"/api/market/orders/session/{sid}")).json()["status"] == "pending"

    market.stripe.sessions[sid]["payment_status"] = "paid"
    thanks = (await market.get(f"/api/market/orders/session/{sid}")).json()
    assert thanks["status"] == "paid" and thanks["token"]
    order_id = await raw_db.fetchval("select id from public.market_orders where stripe_session_id = $1", sid)
    # The webhook arriving afterwards changes nothing.
    event = {"id": f"evt_{uuid.uuid4().hex}", "type": "checkout.session.completed",
             "data": {"object": {"metadata": {"market_order": str(order_id)}, "payment_status": "paid",
                                 "payment_intent": f"pi_{sid}"}}}
    assert (await market.post("/api/market/stripe/webhook", content=json.dumps(event))).status_code == 200
    assert await raw_db.fetchval("select sales_count from public.market_products where id = $1", product_id) == 1

    file = (await market.post(f"/api/market/downloads/{thanks['token']}/file")).json()
    assert "silabas-trabadas.pdf" in file["url"]
    buyer_mail = [m for m in market.mailer.sent if m[0] == "mama@gmail.com"]
    assert buyer_mail and thanks["token"] in buyer_mail[0][2]

    # Not paid yet: she hasn't set up payouts. The transfer waits.
    owed = await raw_db.fetchrow("select amount_cents, status from public.market_transfers where order_id = $1", order_id)
    assert owed["status"] == "owed" and owed["amount_cents"] == transfer_amount(8900, 720) == 8900 - 1068 - 720
    assert market.stripe.transfers == []

    link = (await market.post("/api/market/me/payouts", headers=h)).json()["url"]
    acct = link.rsplit("/", 1)[-1]
    market.stripe.accounts[acct].update(payouts_enabled=True, details_submitted=True)
    event = {"id": f"evt_{uuid.uuid4().hex}", "type": "account.updated", "data": {"object": market.stripe.accounts[acct]}}
    await market.post("/api/market/stripe/webhook", content=json.dumps(event))
    assert market.stripe.transfers[0]["amount"] == 7112 and market.stripe.transfers[0]["destination"] == acct
    assert await raw_db.fetchval("select status from public.market_transfers where order_id = $1", order_id) == "sent"

    sales = (await market.get("/api/market/me/sales", headers=h)).json()["sales"]
    assert sales[0]["transfer"] == "sent" and sales[0]["seller_cents"] == 8900 - 1068 - 720


async def test_the_review_holds_what_is_not_hers(raw_db, google_user, market, key, cleanup):
    ana, eva = await google_user(plan=None), await google_user(plan=None)
    await open_shop(market, key, ana, "test-ana2")
    await open_shop(market, key, eva, "test-eva")
    pdf = make_pdf(2)
    first = await upload_and_read(market, key, ana, pdf, ScriptedLLM(json.dumps(LISTING)))
    await market.post(f"/api/market/me/products/{first}/publish", headers=bearer(key, ana))

    copied = await upload_and_read(market, key, eva, pdf, ScriptedLLM(json.dumps(LISTING)))
    r = (await market.post(f"/api/market/me/products/{copied}/publish", headers=bearer(key, eva))).json()
    assert r["held"] and r["product"]["status"] == "held"
    assert "test-ana2" in r["product"]["review"]["reasons"][0]
    # Held listings are not for sale.
    assert (await market.post("/api/market/checkout", json={"product_id": copied, "email": "a@b.co"})).status_code == 404


async def test_free_material_downloads_at_once_and_bad_inputs_are_refused(raw_db, google_user, market, key, cleanup):
    ana = await google_user(plan=None)
    h = bearer(key, ana)
    await open_shop(market, key, ana, "test-ana3")
    pid = await upload_and_read(market, key, ana, make_pdf(1), ScriptedLLM(json.dumps({**LISTING, "price": 0})))
    assert (await market.patch(f"/api/market/me/products/{pid}", headers=h, json={"price_cents": 500})).status_code == 422
    await market.post(f"/api/market/me/products/{pid}/publish", headers=h)
    r = (await market.post("/api/market/checkout", json={"product_id": pid, "email": "maestra@hotmail.com"})).json()
    assert r["free"] and r["token"]
    assert (await market.put("/api/market/me/shop", headers=h, json={"name": "X Y", "handle": "admin"})).status_code == 422


def test_money_and_flags():
    assert seller_share(10000, 400) == 10000 - 1200 - 400
    assert estimate(0, "mxn")["seller_cents"] == 0
    assert analyze.red_flags("© 2024 · For personal use only. Teachers Pay Teachers")
    assert analyze.red_flags("Ficha de sumas para 1.º") == []
    assert analyze.name_from_file("sumas_con-regletas.pdf") == "Sumas con regletas"
    image = analyze.watermark(Image.new("RGB", (600, 800), "white"))
    assert image.size == (600, 800) and image.convert("L").getextrema()[0] < 255
