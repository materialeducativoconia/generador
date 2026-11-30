"""Jelyx Market (market.jelyx.app): public shops and products, the purchase without an account, downloads, the
teacher's panel (shop, uploads, listings, sales, payouts) and Market's Stripe webhook.

Design: docs/superpowers/specs/2026-11-29-jelyx-market-design.md. Money rules: app.market.money.
"""

import logging
import re
import secrets
import unicodedata
import uuid
from datetime import datetime, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import text

from app.api.deps import current_user_id
from app.errors import ApiError
from app.market import mail
from app.market.money import PRICE_PRESETS, currency_for, estimate, valid_price
from app.market.payments import transfer_amount
from app.market.tasks import FILES, PUBLIC

router = APIRouter(prefix="/api/market")
log = logging.getLogger("market")
UserId = Annotated[uuid.UUID, Depends(current_user_id)]
EmailStr = Annotated[str, Field(max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")]

FILE_TYPES = {"application/pdf": ".pdf", "application/zip": ".zip", "application/x-zip-compressed": ".zip",
              "application/vnd.openxmlformats-officedocument.presentationml.presentation": ".pptx",
              "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx"}
MAX_FILE = 200 * 1024 * 1024
MAX_UPLOADS = 30
REPORTS_TO_HOLD = 3
RESERVED = {"admin", "api", "panel", "entrar", "vender", "buscar", "gracias", "descarga", "descargas", "tienda",
            "jelyx", "market", "soporte", "ayuda", "legal", "terminos", "privacidad"}
HANDLE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{1,28}[a-z0-9])$")
ACCENTS = ("violet", "coral", "mint", "sky", "sun", "rose")
PRODUCT_COLS = """p.id, p.slug, p.status, p.title, p.description, p.grades, p.subjects, p.resource_type, p.language,
p.price_cents, p.currency, p.page_count, p.file_type, p.file_name, p.file_size, p.cover_key, p.preview_keys,
p.sales_count, p.published_at, p.updated_at"""
SHOP_COLS = "s.handle, s.name, s.avatar_key, s.accent, s.country, pr.avatar_url as google_avatar"


# ---------------------------------------------------------------------------
# Shapes
# ---------------------------------------------------------------------------


def _public_url(request: Request, key: str | None) -> str | None:
    storage = request.app.state.storage
    return storage.public_url(key, PUBLIC) if key and storage else None


def _shop_card(request: Request, row) -> dict:
    return {"handle": row["handle"], "name": row["name"], "accent": row["accent"], "country": row["country"],
            "avatar_url": _public_url(request, row["avatar_key"]) or row.get("google_avatar")}


def _product(request: Request, row, *, full: bool = False) -> dict:
    out = {"id": str(row["id"]), "slug": row["slug"], "title": row["title"], "price_cents": row["price_cents"],
           "currency": row["currency"], "grades": list(row["grades"]), "subjects": list(row["subjects"]),
           "resource_type": row["resource_type"], "page_count": row["page_count"],
           "format": _format(row["file_type"], row["file_name"]), "sales_count": row["sales_count"],
           "cover_url": _public_url(request, row["cover_key"])}
    if "handle" in row.keys():
        out["shop"] = _shop_card(request, row)
    if full:
        out.update(description=row["description"], language=row["language"],
                   previews=[_public_url(request, k) for k in row["preview_keys"]],
                   published_at=row["published_at"].isoformat() if row["published_at"] else None,
                   updated_at=row["updated_at"].isoformat())
    return out


def _format(file_type: str, file_name: str) -> str:
    ext = (file_name.rsplit(".", 1)[-1] if "." in file_name else "").lower()
    return {"pdf": "PDF", "pptx": "PowerPoint", "docx": "Word", "zip": "ZIP"}.get(ext) or (
        "PDF" if file_type == "application/pdf" else "Archivo")


def slugify(value: str, limit: int = 60) -> str:
    value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode().lower()
    value = re.sub(r"[^a-z0-9]+", "-", value).strip("-")
    return value[:limit].strip("-") or "material"


# ---------------------------------------------------------------------------
# Public: home, search, shops, products
# ---------------------------------------------------------------------------

PUBLISHED = f"""select {PRODUCT_COLS}, {SHOP_COLS}
  from public.market_products p join public.market_shops s on s.id = p.shop_id
  join public.profiles pr on pr.id = s.owner_id
 where p.status = 'published'"""


@router.get("/home")
async def home(request: Request):
    async with request.app.state.engine.connect() as conn:
        latest = (await conn.execute(text(f"{PUBLISHED} order by p.published_at desc limit 12"))).mappings().all()
        popular = (await conn.execute(text(
            f"{PUBLISHED} and p.sales_count > 0 order by p.sales_count desc, p.published_at desc limit 8"))).mappings().all()
        subjects = (await conn.execute(text(
            """select subject, count(*) as n from public.market_products, unnest(subjects) as subject
                where status = 'published' group by subject order by n desc limit 12"""))).mappings().all()
        counts = (await conn.execute(text(
            """select (select count(*) from public.market_products where status = 'published') as products,
                      (select count(distinct shop_id) from public.market_products where status = 'published') as shops"""
        ))).mappings().one()
    return {"latest": [_product(request, r) for r in latest], "popular": [_product(request, r) for r in popular],
            "subjects": [dict(s) for s in subjects], "counts": dict(counts)}


@router.get("/search")
async def search(request: Request, q: str = "", subject: str = "", grade: str = "", type: str = "",
                 free: bool = False, page: int = Query(1, ge=1, le=50)):
    where, params = [], {"limit": 24, "offset": (page - 1) * 24}
    if q.strip():
        where.append("p.search @@ websearch_to_tsquery('spanish', :q)")
        params["q"] = q.strip()[:120]
    if subject:
        where.append(":subject = any(p.subjects)")
        params["subject"] = subject
    if grade:
        where.append(":grade = any(p.grades)")
        params["grade"] = grade
    if type:
        where.append("p.resource_type = :type")
        params["type"] = type
    if free:
        where.append("p.price_cents = 0")
    order = ("ts_rank(p.search, websearch_to_tsquery('spanish', :q)) desc, p.sales_count desc" if "q" in params
             else "p.sales_count desc, p.published_at desc")
    clause = "".join(f" and {w}" for w in where)
    async with request.app.state.engine.connect() as conn:
        rows = (await conn.execute(text(f"{PUBLISHED}{clause} order by {order} limit :limit offset :offset"),
                                   params)).mappings().all()
        total = (await conn.execute(text(
            f"select count(*) from public.market_products p where p.status = 'published'{clause}"),
            {k: v for k, v in params.items() if k not in ("limit", "offset")})).scalar_one()
    return {"results": [_product(request, r) for r in rows], "total": total, "page": page}


@router.get("/shops/{handle}")
async def shop_page(handle: str, request: Request):
    async with request.app.state.engine.connect() as conn:
        shop = (await conn.execute(text(
            f"""select s.id, s.bio, s.subjects, s.links, s.created_at, {SHOP_COLS}
                  from public.market_shops s join public.profiles pr on pr.id = s.owner_id
                 where s.handle = :h"""), {"h": handle.lower()})).mappings().one_or_none()
        if shop is None:
            raise ApiError(404, "not_found", "Esta tienda no existe.")
        rows = (await conn.execute(text(f"{PUBLISHED} and p.shop_id = :s order by p.sales_count desc, p.published_at desc"),
                                   {"s": shop["id"]})).mappings().all()
        sales = (await conn.execute(text("select count(*) from public.market_orders where shop_id = :s and status = 'paid'"),
                                    {"s": shop["id"]})).scalar_one()
    return {"shop": {**_shop_card(request, shop), "bio": shop["bio"], "subjects": list(shop["subjects"]),
                     "links": shop["links"], "since": shop["created_at"].isoformat(), "sales": sales,
                     "products": len(rows)},
            "products": [_product(request, r) for r in rows]}


@router.get("/shops/{handle}/{slug}")
async def product_page(handle: str, slug: str, request: Request):
    async with request.app.state.engine.connect() as conn:
        row = (await conn.execute(text(f"{PUBLISHED} and s.handle = :h and p.slug = :g"),
                                  {"h": handle.lower(), "g": slug})).mappings().one_or_none()
        if row is None:
            raise ApiError(404, "not_found", "Este material no existe o ya no está a la venta.")
        more = (await conn.execute(text(
            f"{PUBLISHED} and s.handle = :h and p.id <> :i order by p.sales_count desc limit 6"),
            {"h": handle.lower(), "i": row["id"]})).mappings().all()
        bio = (await conn.execute(text("select bio from public.market_shops where handle = :h"),
                                  {"h": handle.lower()})).scalar_one()
    product = _product(request, row, full=True)
    product["shop"]["bio"] = bio
    return {"product": product, "more": [_product(request, r) for r in more]}


@router.get("/sitemap")
async def sitemap(request: Request):
    async with request.app.state.engine.connect() as conn:
        rows = (await conn.execute(text(
            """select s.handle, p.slug, p.updated_at from public.market_products p
                 join public.market_shops s on s.id = p.shop_id where p.status = 'published'
                order by p.updated_at desc limit 45000"""))).mappings().all()
    shops = sorted({r["handle"] for r in rows})
    return {"shops": shops, "products": [{"handle": r["handle"], "slug": r["slug"],
                                          "updated_at": r["updated_at"].isoformat()} for r in rows]}


# ---------------------------------------------------------------------------
# Buying (no account) and downloads
# ---------------------------------------------------------------------------


class CheckoutBody(BaseModel):
    product_id: uuid.UUID
    email: EmailStr


@router.post("/checkout")
async def checkout(body: CheckoutBody, request: Request):
    async with request.app.state.engine.connect() as conn:
        row = (await conn.execute(text(
            f"""select {PRODUCT_COLS}, p.shop_id, s.handle, s.name from public.market_products p
                  join public.market_shops s on s.id = p.shop_id
                 where p.id = :i and p.status = 'published'"""), {"i": body.product_id})).mappings().one_or_none()
    if row is None:
        raise ApiError(404, "not_found", "Este material ya no está a la venta.")
    email = body.email.lower()
    token = secrets.token_urlsafe(24)
    order_id = uuid.uuid4()
    async with request.app.state.engine.begin() as conn:
        await conn.execute(text(
            """insert into public.market_orders (id, product_id, shop_id, buyer_email, amount_cents, currency,
                                                 download_token, status, paid_at, platform_fee_cents, seller_cents, stripe_fee_cents)
               values (:id, :p, :s, :e, :a, :c, :t, :st, :paid, 0, 0, 0)"""),
            {"id": order_id, "p": row["id"], "s": row["shop_id"], "e": email, "a": row["price_cents"],
             "c": row["currency"], "t": token, "st": "paid" if row["price_cents"] == 0 else "pending",
             "paid": datetime.now(timezone.utc) if row["price_cents"] == 0 else None})
        if row["price_cents"] == 0:
            await conn.execute(text("update public.market_products set sales_count = sales_count + 1 where id = :i"),
                               {"i": row["id"]})
    if row["price_cents"] == 0:
        await _send_purchase(request, email, [order_id])
        return {"free": True, "token": token}
    gateway = _gateway(request)
    market = request.app.state.market_url
    session_id, url = await gateway.checkout(
        order_id=str(order_id), title=row["title"], cover_url=_public_url(request, row["cover_key"]),
        amount_cents=row["price_cents"], currency=row["currency"], email=email,
        product_url=f"{market}/@{row['handle']}/{row['slug']}", shop_id=str(row["shop_id"]))
    async with request.app.state.engine.begin() as conn:
        await conn.execute(text("update public.market_orders set stripe_session_id = :s where id = :i"),
                           {"s": session_id, "i": order_id})
    return {"url": url}


@router.get("/orders/session/{session_id}")
async def order_by_session(session_id: str, request: Request):
    """The thank-you page: the download as soon as Stripe says it's paid (the webhook may still be on its way)."""
    async with request.app.state.engine.connect() as conn:
        order = (await conn.execute(text(
            """select o.id, o.status, o.download_token, p.title, s.name as shop, s.handle
                 from public.market_orders o join public.market_products p on p.id = o.product_id
                 join public.market_shops s on s.id = o.shop_id where o.stripe_session_id = :s"""),
            {"s": session_id})).mappings().one_or_none()
    if order is None:
        raise ApiError(404, "not_found", "No encontramos esta compra.")
    status = order["status"]
    if status == "pending" and request.app.state.market_stripe is not None:
        session = await request.app.state.market_stripe.session(session_id)
        if session.get("payment_status") == "paid":
            await order_paid(request, order["id"], session.get("payment_intent"))
            status = "paid"
    return {"status": status, "token": order["download_token"] if status == "paid" else None,
            "title": order["title"], "shop": order["shop"], "handle": order["handle"]}


@router.get("/downloads/{token}")
async def download_info(token: str, request: Request):
    async with request.app.state.engine.connect() as conn:
        row = (await conn.execute(text(
            f"""select o.status, o.buyer_email, o.created_at, {PRODUCT_COLS}, {SHOP_COLS}
                  from public.market_orders o join public.market_products p on p.id = o.product_id
                  join public.market_shops s on s.id = o.shop_id join public.profiles pr on pr.id = s.owner_id
                 where o.download_token = :t"""), {"t": token})).mappings().one_or_none()
    if row is None or row["status"] != "paid":
        raise ApiError(404, "not_found", "Este enlace de descarga no es válido.")
    product = _product(request, row)
    email = row["buyer_email"]
    masked = email[0] + "•••" + email[email.index("@"):]
    return {"product": product, "email": masked, "bought_at": row["created_at"].isoformat()}


@router.post("/downloads/{token}/file")
async def download_file(token: str, request: Request):
    async with request.app.state.engine.begin() as conn:
        row = (await conn.execute(text(
            """update public.market_orders o set downloads = downloads + 1 from public.market_products p
                where o.download_token = :t and o.status = 'paid' and p.id = o.product_id
            returning p.file_key, p.file_name"""), {"t": token})).mappings().one_or_none()
    if row is None or not row["file_key"]:
        raise ApiError(404, "not_found", "Este enlace de descarga no es válido.")
    url = await request.app.state.storage.signed_url(row["file_key"], expires_in=120, download_name=row["file_name"],
                                                     bucket=FILES)
    return {"url": url}


class Resend(BaseModel):
    email: EmailStr


@router.post("/downloads/resend")
async def resend(body: Resend, request: Request):
    """Sends every purchase of this email to it again. Always answers the same, so it tells no one who bought."""
    async with request.app.state.engine.connect() as conn:
        ids = (await conn.execute(text(
            """select id from public.market_orders where lower(buyer_email) = :e and status = 'paid'
                order by created_at desc limit 40"""), {"e": body.email.lower()})).scalars().all()
    if ids:
        await _send_purchase(request, body.email.lower(), ids)
    return {"sent": True}


class ReportBody(BaseModel):
    product_id: uuid.UUID
    reason: Literal["copyright", "copied", "inappropriate", "broken", "other"]
    details: str = Field("", max_length=2000)
    email: EmailStr | None = None


@router.post("/reports")
async def report(body: ReportBody, request: Request):
    async with request.app.state.engine.begin() as conn:
        await conn.execute(text(
            "insert into public.market_reports (product_id, reason, details, email) values (:p, :r, :d, :e)"),
            {"p": body.product_id, "r": body.reason, "d": body.details, "e": body.email})
        open_ = (await conn.execute(text(
            "select count(*) from public.market_reports where product_id = :p and status = 'open'"),
            {"p": body.product_id})).scalar_one()
        if open_ >= REPORTS_TO_HOLD or body.reason == "copyright":
            # A copyright claim or several reports: off the shelf until a person looks.
            await conn.execute(text(
                """update public.market_products set status = 'held',
                          review = jsonb_build_object('verdict', 'hold', 'reasons',
                                   jsonb_build_array('Reportado por compradoras; lo estamos revisando'))
                    where id = :p and status = 'published'"""), {"p": body.product_id})
    return {"received": True}


# ---------------------------------------------------------------------------
# Paying: orders, transfers, the webhook
# ---------------------------------------------------------------------------


async def order_paid(request: Request, order_id, payment_intent: str | None) -> None:
    """Marks an order paid once (webhook or thank-you page, whichever comes first), records what the teacher is
    owed, pays her if she can receive, and mails both of them."""
    gateway = request.app.state.market_stripe
    settled = await gateway.settlement(payment_intent) if gateway and payment_intent else None
    async with request.app.state.engine.begin() as conn:
        order = (await conn.execute(text(
            """update public.market_orders set status = 'paid', paid_at = now(), stripe_payment_intent = :pi
                where id = :i and status = 'pending'
            returning id, product_id, shop_id, amount_cents, currency, buyer_email"""),
            {"i": order_id, "pi": payment_intent})).mappings().one_or_none()
        if order is None:
            return  # already paid
        if settled:
            share = transfer_amount(settled["amount"], settled["fee"])
            rate = settled.get("exchange_rate") or 1
            fee = round(settled["fee"] / rate)
            await conn.execute(text(
                """update public.market_orders set stripe_charge_id = :c, stripe_fee_cents = :f,
                          platform_fee_cents = :pf, seller_cents = :sc where id = :i"""),
                {"c": settled["charge_id"], "f": fee, "pf": round(order["amount_cents"] * 0.12),
                 "sc": max(0, order["amount_cents"] - round(order["amount_cents"] * 0.12) - fee), "i": order_id})
            await conn.execute(text(
                """insert into public.market_transfers (order_id, shop_id, amount_cents, currency)
                   values (:o, :s, :a, :c) on conflict (order_id) do nothing"""),
                {"o": order_id, "s": order["shop_id"], "a": share, "c": settled["currency"]})
        await conn.execute(text("update public.market_products set sales_count = sales_count + 1 where id = :p"),
                           {"p": order["product_id"]})
        seller = (await conn.execute(text(
            """select pr.email, s.payouts_enabled, p.title, o.seller_cents, o.currency
                 from public.market_shops s join public.profiles pr on pr.id = s.owner_id
                 join public.market_orders o on o.id = :o join public.market_products p on p.id = o.product_id
                where s.id = :s"""), {"s": order["shop_id"], "o": order_id})).mappings().one()
    await pay_owed(request, order["shop_id"])
    await _send_purchase(request, order["buyer_email"], [order_id])
    subject, body = mail.sale_mail(seller["title"], _money(seller["seller_cents"] or 0, seller["currency"]),
                                   seller["payouts_enabled"], f"{request.app.state.market_url}/panel/ventas")
    await request.app.state.mailer.send(seller["email"], subject, body)


async def pay_owed(request: Request, shop_id) -> int:
    """Sends a teacher every transfer she is owed, if her Stripe account can receive them."""
    gateway = request.app.state.market_stripe
    if gateway is None:
        return 0
    async with request.app.state.engine.connect() as conn:
        shop = (await conn.execute(text(
            "select stripe_account_id, payouts_enabled from public.market_shops where id = :s"),
            {"s": shop_id})).mappings().one()
        if not shop["payouts_enabled"] or not shop["stripe_account_id"]:
            return 0
        owed = (await conn.execute(text(
            """select t.id, t.order_id, t.amount_cents, t.currency, o.stripe_charge_id
                 from public.market_transfers t join public.market_orders o on o.id = t.order_id
                where t.shop_id = :s and t.status = 'owed' and t.amount_cents > 0"""),
            {"s": shop_id})).mappings().all()
    sent = 0
    for t in owed:
        try:
            transfer_id = await gateway.transfer(amount=t["amount_cents"], currency=t["currency"],
                                                 destination=shop["stripe_account_id"], charge_id=t["stripe_charge_id"],
                                                 order_id=str(t["order_id"]))
        except Exception:
            log.exception("transfer for order %s failed; it stays owed", t["order_id"])
            continue
        async with request.app.state.engine.begin() as conn:
            await conn.execute(text(
                "update public.market_transfers set status = 'sent', stripe_transfer_id = :x, sent_at = now() where id = :i"),
                {"x": transfer_id, "i": t["id"]})
        sent += 1
    return sent


@router.post("/stripe/webhook")
async def webhook(request: Request):
    gateway = _gateway(request)
    try:
        event = gateway.event(await request.body(), request.headers.get("stripe-signature", ""))
    except Exception:
        raise ApiError(400, "bad_signature", "Firma de Stripe inválida.")
    async with request.app.state.engine.begin() as conn:
        fresh = (await conn.execute(text(
            "insert into public.stripe_events (id, type) values (:i, :t) on conflict do nothing returning id"),
            {"i": event["id"], "t": event["type"]})).scalar_one_or_none()
    if fresh is None:
        return {"received": True, "duplicate": True}
    obj = event["data"]["object"]
    kind = event["type"]
    if kind in ("checkout.session.completed", "checkout.session.async_payment_succeeded"):
        order_id = (obj.get("metadata") or {}).get("market_order")
        if order_id and obj.get("payment_status") == "paid":
            await order_paid(request, order_id, obj.get("payment_intent"))
    elif kind == "account.updated":
        await _account_changed(request, obj)
    elif kind == "charge.refunded":
        async with request.app.state.engine.begin() as conn:
            await conn.execute(text(
                "update public.market_orders set status = 'refunded' where stripe_charge_id = :c and status = 'paid'"),
                {"c": obj.get("id")})
    return {"received": True}


async def _account_changed(request: Request, account: dict) -> None:
    async with request.app.state.engine.begin() as conn:
        shop_id = (await conn.execute(text(
            """update public.market_shops set payouts_enabled = :p, details_submitted = :d
                where stripe_account_id = :a returning id"""),
            {"p": bool(account.get("payouts_enabled")), "d": bool(account.get("details_submitted")),
             "a": account.get("id")})).scalar_one_or_none()
    if shop_id and account.get("payouts_enabled"):
        await pay_owed(request, shop_id)


# ---------------------------------------------------------------------------
# The teacher's panel
# ---------------------------------------------------------------------------


async def _my_shop(conn, user_id):
    return (await conn.execute(text("select * from public.market_shops where owner_id = :u"),
                               {"u": user_id})).mappings().one_or_none()


async def _require_shop(conn, user_id):
    shop = await _my_shop(conn, user_id)
    if shop is None:
        raise ApiError(409, "no_shop", "Primero abre tu tienda.")
    return shop


@router.get("/me")
async def me(request: Request, user_id: UserId):
    async with request.app.state.engine.connect() as conn:
        profile = (await conn.execute(text(
            "select email, coalesce(author_name, display_name) as name, avatar_url, platform_role from public.profiles where id = :u"),
            {"u": user_id})).mappings().one_or_none()
        if profile is None:
            raise ApiError(401, "unauthorized", "Tu sesión no es válida.")
        shop = await _my_shop(conn, user_id)
        stats = None
        if shop:
            stats = dict((await conn.execute(text(
                """select (select count(*) from public.market_products where shop_id = :s and status <> 'removed') as products,
                          (select count(*) from public.market_products where shop_id = :s and status = 'published') as published,
                          (select count(*) from public.market_orders where shop_id = :s and status = 'paid' and amount_cents > 0) as sales,
                          (select count(*) from public.market_orders where shop_id = :s and status = 'paid' and amount_cents = 0) as free_downloads,
                          (select coalesce(sum(seller_cents), 0) from public.market_orders where shop_id = :s and status = 'paid') as earned_cents,
                          (select coalesce(sum(amount_cents), 0) from public.market_transfers where shop_id = :s and status = 'owed') as owed_cents"""),
                {"s": shop["id"]})).mappings().one())
        suggested = None if shop else await _free_handle(conn, slugify(profile["name"] or profile["email"].split("@")[0], 26))
    return {"profile": {"email": profile["email"], "name": profile["name"], "avatar_url": profile["avatar_url"],
                        "staff": profile["platform_role"] in ("staff", "admin")},
            "shop": _my_shop_out(request, shop, profile) if shop else None, "stats": stats,
            "suggested_handle": suggested}


def _my_shop_out(request: Request, shop, profile) -> dict:
    return {"id": str(shop["id"]), "handle": shop["handle"], "name": shop["name"], "bio": shop["bio"],
            "country": shop["country"], "currency": shop["currency"], "subjects": list(shop["subjects"]),
            "accent": shop["accent"], "links": shop["links"],
            "avatar_url": _public_url(request, shop["avatar_key"]) or profile["avatar_url"],
            "payouts_enabled": shop["payouts_enabled"], "details_submitted": shop["details_submitted"],
            "has_stripe": bool(shop["stripe_account_id"]), "price_presets": PRICE_PRESETS[shop["currency"]]}


async def _free_handle(conn, base: str) -> str:
    base = base if len(base) >= 3 else f"{base}-maestra".strip("-")
    for n in range(0, 50):
        handle = base if n == 0 else f"{base[:26]}-{n + 1}"
        if handle in RESERVED:
            continue
        taken = (await conn.execute(text("select 1 from public.market_shops where handle = :h"), {"h": handle})).first()
        if not taken:
            return handle
    return f"{base[:20]}-{secrets.token_hex(3)}"


class ShopBody(BaseModel):
    name: str = Field(min_length=2, max_length=60)
    handle: str = Field(min_length=3, max_length=30)
    bio: str = Field("", max_length=280)
    country: str = Field("MX", pattern=r"^[A-Z]{2}$")
    subjects: list[str] = Field(default_factory=list, max_length=6)
    accent: Literal["violet", "coral", "mint", "sky", "sun", "rose"] = "violet"
    links: dict[str, str] = Field(default_factory=dict)
    avatar_key: str | None = None


@router.get("/handles/{handle}")
async def handle_free(handle: str, request: Request, user_id: UserId):
    handle = handle.lower()
    async with request.app.state.engine.connect() as conn:
        owner = (await conn.execute(text("select owner_id from public.market_shops where handle = :h"),
                                    {"h": handle})).scalar_one_or_none()
    ok = bool(HANDLE.match(handle)) and handle not in RESERVED and (owner is None or owner == user_id)
    return {"handle": handle, "available": ok}


@router.put("/me/shop")
async def save_shop(body: ShopBody, request: Request, user_id: UserId):
    handle = body.handle.lower()
    if not HANDLE.match(handle) or handle in RESERVED:
        raise ApiError(422, "bad_handle", "Usa de 3 a 30 letras minúsculas, números o guiones.")
    links = {k: v.strip()[:200] for k, v in body.links.items() if k in ("instagram", "tiktok", "facebook", "web") and v.strip()}
    subjects = [s.strip()[:40] for s in body.subjects if s.strip()]
    async with request.app.state.engine.begin() as conn:
        taken = (await conn.execute(text("select owner_id from public.market_shops where handle = :h"),
                                    {"h": handle})).scalar_one_or_none()
        if taken is not None and taken != user_id:
            raise ApiError(409, "handle_taken", "Ese nombre de tienda ya lo usa otra maestra.")
        shop = await _my_shop(conn, user_id)
        avatar = body.avatar_key if body.avatar_key and body.avatar_key.startswith(f"avatars/{user_id}/") else None
        if shop is None:
            await conn.execute(text(
                """insert into public.market_shops (owner_id, handle, name, bio, country, currency, subjects, accent, links, avatar_key)
                   values (:u, :h, :n, :b, :c, :cur, :s, :a, cast(:l as jsonb), :av)"""),
                {"u": user_id, "h": handle, "n": body.name.strip(), "b": body.bio.strip(), "c": body.country,
                 "cur": currency_for(body.country), "s": subjects, "a": body.accent, "l": _json(links), "av": avatar})
        else:
            priced = (await conn.execute(text(
                "select 1 from public.market_products where shop_id = :s and price_cents > 0 limit 1"),
                {"s": shop["id"]})).first()
            currency = shop["currency"] if priced else currency_for(body.country)
            await conn.execute(text(
                """update public.market_shops set handle = :h, name = :n, bio = :b, country = :c, currency = :cur,
                          subjects = :s, accent = :a, links = cast(:l as jsonb), avatar_key = coalesce(:av, avatar_key)
                    where id = :i"""),
                {"i": shop["id"], "h": handle, "n": body.name.strip(), "b": body.bio.strip(), "c": body.country,
                 "cur": currency, "s": subjects, "a": body.accent, "l": _json(links), "av": avatar})
            await conn.execute(text("update public.market_products set currency = :c where shop_id = :s and price_cents = 0"),
                               {"c": currency, "s": shop["id"]})
    return await me(request, user_id)


class AvatarBody(BaseModel):
    content_type: Literal["image/png", "image/jpeg", "image/webp"]
    size: int = Field(gt=0, le=5 * 1024 * 1024)


@router.post("/me/avatar")
async def avatar_upload(body: AvatarBody, request: Request, user_id: UserId):
    ext = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}[body.content_type]
    key = f"avatars/{user_id}/{uuid.uuid4().hex[:12]}.{ext}"
    return {"key": key, "upload_url": await request.app.state.storage.upload_url(key, PUBLIC),
            "public_url": _public_url(request, key)}


class UploadFile(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    size: int = Field(gt=0)
    type: str


class UploadsBody(BaseModel):
    files: list[UploadFile] = Field(min_length=1, max_length=MAX_UPLOADS)


@router.post("/me/uploads")
async def start_uploads(body: UploadsBody, request: Request, user_id: UserId):
    """One product per file, created now so the page can show each one while it uploads."""
    for f in body.files:
        ext = "." + f.name.rsplit(".", 1)[-1].lower() if "." in f.name else ""
        if f.type not in FILE_TYPES and ext not in FILE_TYPES.values():
            raise ApiError(422, "bad_type", f"«{f.name}»: sube PDF, PowerPoint (.pptx), Word (.docx) o ZIP.")
        if f.size > MAX_FILE:
            raise ApiError(422, "too_big", f"«{f.name}» pesa más de 200 MB.")
    created = []
    async with request.app.state.engine.begin() as conn:
        shop = await _require_shop(conn, user_id)
        for f in body.files:
            product_id = uuid.uuid4()
            ext = f.name.rsplit(".", 1)[-1].lower() if "." in f.name else "pdf"
            ftype = f.type if f.type in FILE_TYPES else next((t for t, e in FILE_TYPES.items() if e == f".{ext}"),
                                                             "application/octet-stream")
            slug = await _free_slug(conn, shop["id"], slugify(f.name.rsplit(".", 1)[0]))
            key = f"{shop['id']}/{product_id}/{slugify(f.name.rsplit('.', 1)[0], 80)}.{ext}"
            await conn.execute(text(
                """insert into public.market_products (id, shop_id, slug, status, file_key, file_name, file_size,
                                                       file_type, currency)
                   values (:i, :s, :g, 'uploading', :k, :n, :z, :t, :c)"""),
                {"i": product_id, "s": shop["id"], "g": slug, "k": key, "n": f.name[:200], "z": f.size, "t": ftype,
                 "c": shop["currency"]})
            created.append({"product_id": str(product_id), "name": f.name, "key": key, "type": ftype})
    for c in created:
        c["upload_url"] = await request.app.state.storage.upload_url(c.pop("key"), FILES)
    return {"uploads": created}


async def _free_slug(conn, shop_id, base: str, exclude=None) -> str:
    for n in range(0, 100):
        slug = base if n == 0 else f"{base[:56]}-{n + 1}"
        taken = (await conn.execute(text(
            "select 1 from public.market_products where shop_id = :s and slug = :g and (cast(:x as uuid) is null or id <> :x)"),
            {"s": shop_id, "g": slug, "x": exclude})).first()
        if not taken:
            return slug
    return f"{base[:50]}-{secrets.token_hex(3)}"


@router.post("/me/products/{product_id}/uploaded")
async def uploaded(product_id: uuid.UUID, request: Request, user_id: UserId):
    async with request.app.state.engine.begin() as conn:
        shop = await _require_shop(conn, user_id)
        done = (await conn.execute(text(
            """update public.market_products set status = 'processing' where id = :p and shop_id = :s
                 and status = 'uploading' returning id"""), {"p": product_id, "s": shop["id"]})).scalar_one_or_none()
        if done:
            await conn.execute(text("insert into public.market_tasks (kind, product_id) values ('analyze', :p)"),
                               {"p": product_id})
    return {"status": "processing"}


@router.get("/me/products")
async def my_products(request: Request, user_id: UserId):
    async with request.app.state.engine.connect() as conn:
        shop = await _require_shop(conn, user_id)
        rows = (await conn.execute(text(
            f"""select {PRODUCT_COLS}, p.review, p.suggested_price_cents from public.market_products p
                 where p.shop_id = :s and p.status <> 'removed' order by p.created_at desc"""),
            {"s": shop["id"]})).mappings().all()
    return {"products": [_mine(request, r, shop) for r in rows]}


def _mine(request: Request, row, shop) -> dict:
    out = _product(request, row, full=True)
    out.update(status=row["status"], review=row["review"], suggested_price_cents=row["suggested_price_cents"],
               file_name=row["file_name"], file_size=row["file_size"],
               estimate=estimate(row["price_cents"], row["currency"]),
               url=f"/@{shop['handle']}/{row['slug']}")
    return out


@router.get("/me/products/{product_id}")
async def my_product(product_id: uuid.UUID, request: Request, user_id: UserId):
    async with request.app.state.engine.connect() as conn:
        shop = await _require_shop(conn, user_id)
        row = await _owned(conn, shop, product_id)
    return {"product": _mine(request, row, shop)}


async def _owned(conn, shop, product_id):
    row = (await conn.execute(text(
        f"""select {PRODUCT_COLS}, p.review, p.suggested_price_cents from public.market_products p
             where p.id = :p and p.shop_id = :s and p.status <> 'removed'"""),
        {"p": product_id, "s": shop["id"]})).mappings().one_or_none()
    if row is None:
        raise ApiError(404, "not_found", "No encontramos este material.")
    return row


class ProductPatch(BaseModel):
    title: str | None = Field(None, min_length=3, max_length=120)
    description: str | None = Field(None, max_length=4000)
    grades: list[str] | None = Field(None, max_length=8)
    subjects: list[str] | None = Field(None, max_length=5)
    resource_type: str | None = None
    price_cents: int | None = Field(None, ge=0, le=10_000_000)


@router.patch("/me/products/{product_id}")
async def edit_product(product_id: uuid.UUID, body: ProductPatch, request: Request, user_id: UserId):
    changes = body.model_dump(exclude_none=True)
    async with request.app.state.engine.begin() as conn:
        shop = await _require_shop(conn, user_id)
        row = await _owned(conn, shop, product_id)
        if "price_cents" in changes and not valid_price(changes["price_cents"], row["currency"]):
            raise ApiError(422, "bad_price", f"El precio mínimo es {_money(_min(row['currency']), row['currency'])} "
                                             "(o gratis).")
        if "title" in changes:
            changes["title"] = changes["title"].strip()
            if row["published_at"] is None:  # the link is born with the title; once shared it never changes
                changes["slug"] = await _free_slug(conn, shop["id"], slugify(changes["title"]), exclude=product_id)
        for k in ("grades", "subjects"):
            if k in changes:
                changes[k] = [v.strip()[:40] for v in changes[k] if v.strip()]
        if changes:
            sets = ", ".join(f"{k} = :{k}" for k in changes)
            await conn.execute(text(f"update public.market_products set {sets} where id = :id"),
                               {**changes, "id": product_id})
        row = await _owned(conn, shop, product_id)
    return {"product": _mine(request, row, shop)}


@router.post("/me/products/{product_id}/publish")
async def publish(product_id: uuid.UUID, request: Request, user_id: UserId):
    async with request.app.state.engine.begin() as conn:
        shop = await _require_shop(conn, user_id)
        row = await _owned(conn, shop, product_id)
        if row["status"] in ("uploading", "processing"):
            raise ApiError(409, "not_ready", "Aún estamos leyendo tu archivo; tarda menos de un minuto.")
        if len(row["title"].strip()) < 3:
            raise ApiError(422, "no_title", "Ponle un título antes de publicar.")
        if not valid_price(row["price_cents"], row["currency"]):
            raise ApiError(422, "bad_price", "Revisa el precio.")
        held = (row["review"] or {}).get("verdict") == "hold"
        status = "held" if held else "published"
        slug = row["slug"] if row["published_at"] else await _free_slug(conn, shop["id"], slugify(row["title"]),
                                                                         exclude=product_id)
        await conn.execute(text(
            """update public.market_products set status = :st, slug = :g, published_at = coalesce(published_at, now())
                where id = :p"""), {"st": status, "g": slug, "p": product_id})
        row = await _owned(conn, shop, product_id)
    return {"product": _mine(request, row, shop), "held": held}


@router.post("/me/products/{product_id}/unpublish")
async def unpublish(product_id: uuid.UUID, request: Request, user_id: UserId):
    async with request.app.state.engine.begin() as conn:
        shop = await _require_shop(conn, user_id)
        await _owned(conn, shop, product_id)
        await conn.execute(text("update public.market_products set status = 'draft' where id = :p and status = 'published'"),
                           {"p": product_id})
        row = await _owned(conn, shop, product_id)
    return {"product": _mine(request, row, shop)}


@router.delete("/me/products/{product_id}")
async def delete_product(product_id: uuid.UUID, request: Request, user_id: UserId):
    """Sold at least once: hidden, the file kept for the buyers. Never sold: gone, files and all."""
    async with request.app.state.engine.begin() as conn:
        shop = await _require_shop(conn, user_id)
        row = await _owned(conn, shop, product_id)
        sold = (await conn.execute(text("select 1 from public.market_orders where product_id = :p limit 1"),
                                   {"p": product_id})).first()
        if sold:
            await conn.execute(text("update public.market_products set status = 'removed' where id = :p"),
                               {"p": product_id})
        else:
            keys = (await conn.execute(text(
                "select file_key, cover_key, preview_keys from public.market_products where id = :p"),
                {"p": product_id})).mappings().one()
            await conn.execute(text("delete from public.market_products where id = :p"), {"p": product_id})
    if not sold and request.app.state.storage:
        try:
            if keys["file_key"]:
                await request.app.state.storage.delete(keys["file_key"], FILES)
            for k in [keys["cover_key"], *keys["preview_keys"]]:
                if k:
                    await request.app.state.storage.delete(k, PUBLIC)
        except Exception:
            log.warning("could not delete files of product %s", row["id"])
    return {"deleted": True}


@router.get("/me/sales")
async def my_sales(request: Request, user_id: UserId):
    async with request.app.state.engine.connect() as conn:
        shop = await _require_shop(conn, user_id)
        rows = (await conn.execute(text(
            """select o.id, o.amount_cents, o.currency, o.seller_cents, o.platform_fee_cents, o.stripe_fee_cents,
                      o.paid_at, o.buyer_email, p.title, t.status as transfer
                 from public.market_orders o join public.market_products p on p.id = o.product_id
                 left join public.market_transfers t on t.order_id = o.id
                where o.shop_id = :s and o.status in ('paid', 'refunded') order by o.paid_at desc limit 200"""),
            {"s": shop["id"]})).mappings().all()
    return {"sales": [{"id": str(r["id"]), "title": r["title"], "amount_cents": r["amount_cents"],
                       "currency": r["currency"], "seller_cents": r["seller_cents"],
                       "platform_fee_cents": r["platform_fee_cents"], "stripe_fee_cents": r["stripe_fee_cents"],
                       "paid_at": r["paid_at"].isoformat() if r["paid_at"] else None,
                       "buyer": r["buyer_email"].split("@")[0][:2] + "•••",
                       "transfer": r["transfer"] or ("free" if r["amount_cents"] == 0 else "owed")} for r in rows]}


@router.post("/me/payouts")
async def payouts(request: Request, user_id: UserId):
    """Opens Stripe's own form for her identity and bank account (or, once set up, her Stripe dashboard)."""
    gateway = _gateway(request)
    async with request.app.state.engine.connect() as conn:
        shop = await _require_shop(conn, user_id)
        email = (await conn.execute(text("select email from public.profiles where id = :u"), {"u": user_id})).scalar_one()
    account = shop["stripe_account_id"]
    if not account:
        account = await gateway.create_account(email=email, country=shop["country"], shop_id=str(shop["id"]))
        async with request.app.state.engine.begin() as conn:
            await conn.execute(text("update public.market_shops set stripe_account_id = :a where id = :s"),
                               {"a": account, "s": shop["id"]})
    if shop["details_submitted"] and shop["payouts_enabled"]:
        return {"url": await gateway.dashboard_link(account)}
    return {"url": await gateway.onboarding_link(account)}


@router.post("/me/payouts/refresh")
async def payouts_refresh(request: Request, user_id: UserId):
    gateway = _gateway(request)
    async with request.app.state.engine.connect() as conn:
        shop = await _require_shop(conn, user_id)
    if shop["stripe_account_id"]:
        await _account_changed(request, await gateway.account(shop["stripe_account_id"]))
    return await me(request, user_id)


# ---------------------------------------------------------------------------
# Our staff: what the automatic review held and what buyers reported
# ---------------------------------------------------------------------------


async def _staff(conn, user_id) -> None:
    role = (await conn.execute(text("select platform_role from public.profiles where id = :u"),
                               {"u": user_id})).scalar_one_or_none()
    if role not in ("staff", "admin"):
        raise ApiError(403, "forbidden", "Solo el equipo de la plataforma puede ver esto.")


@router.get("/admin/review")
async def review_queue(request: Request, user_id: UserId):
    async with request.app.state.engine.connect() as conn:
        await _staff(conn, user_id)
        held = (await conn.execute(text(
            f"""select {PRODUCT_COLS}, p.review, {SHOP_COLS},
                       (select coalesce(json_agg(json_build_object('reason', r.reason, 'details', r.details,
                               'created_at', r.created_at)), '[]') from public.market_reports r
                         where r.product_id = p.id and r.status = 'open') as reports
                  from public.market_products p join public.market_shops s on s.id = p.shop_id
                  join public.profiles pr on pr.id = s.owner_id
                 where p.status = 'held' or exists (select 1 from public.market_reports r
                                                     where r.product_id = p.id and r.status = 'open')
                 order by p.updated_at desc limit 100"""))).mappings().all()
    return {"products": [{**_product(request, r, full=True), "status": r["status"], "review": r["review"],
                          "reports": r["reports"]} for r in held]}


class Decision(BaseModel):
    action: Literal["approve", "remove"]


@router.post("/admin/products/{product_id}")
async def decide(product_id: uuid.UUID, body: Decision, request: Request, user_id: UserId):
    async with request.app.state.engine.begin() as conn:
        await _staff(conn, user_id)
        if body.action == "approve":
            await conn.execute(text(
                """update public.market_products set status = 'published', published_at = coalesce(published_at, now()),
                          review = jsonb_build_object('verdict', 'ok', 'reasons', '[]'::jsonb, 'by', 'staff')
                    where id = :p and status in ('held', 'published')"""), {"p": product_id})
            await conn.execute(text("update public.market_reports set status = 'dismissed' where product_id = :p and status = 'open'"),
                               {"p": product_id})
        else:
            await conn.execute(text("update public.market_products set status = 'removed' where id = :p"), {"p": product_id})
            await conn.execute(text("update public.market_reports set status = 'resolved' where product_id = :p and status = 'open'"),
                               {"p": product_id})
    return {"ok": True}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _gateway(request: Request):
    gateway = request.app.state.market_stripe
    if gateway is None:
        raise ApiError(503, "not_configured", "Los pagos de Market aún no están configurados.")
    return gateway


def _json(value) -> str:
    import json

    return json.dumps(value, ensure_ascii=False)


def _min(currency: str) -> int:
    from app.market.money import MIN_CENTS

    return MIN_CENTS[currency]


def _money(cents: int, currency: str) -> str:
    symbol = {"mxn": "$", "usd": "US$", "eur": "€"}[currency]
    amount = f"{cents / 100:,.2f}".replace(".00", "")
    return f"{amount} €" if currency == "eur" else f"{symbol}{amount} {currency.upper()}"


async def _send_purchase(request: Request, email: str, order_ids: list) -> None:
    async with request.app.state.engine.connect() as conn:
        rows = (await conn.execute(text(
            """select o.download_token, p.title, s.name from public.market_orders o
                 join public.market_products p on p.id = o.product_id join public.market_shops s on s.id = o.shop_id
                where o.id = any(:ids) and o.status = 'paid'"""), {"ids": list(order_ids)})).mappings().all()
    if not rows:
        return
    base = request.app.state.market_url
    subject, body = mail.purchase_mail([{"title": r["title"], "shop": r["name"],
                                         "url": f"{base}/descarga/{r['download_token']}"} for r in rows])
    try:
        await request.app.state.mailer.send(email, subject, body)
    except Exception:
        log.exception("purchase mail to %s failed", email)
