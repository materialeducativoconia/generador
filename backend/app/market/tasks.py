"""Market's queue: reads each uploaded file once (cover, samples, listing, review). The worker runs keep_working
next to the tomes' queue; a task never holds a DB connection while it waits on Storage or DeepSeek."""

import asyncio
import hashlib
import logging
import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.market import analyze
from app.market.money import valid_price

log = logging.getLogger("market.tasks")
MAX_ATTEMPTS = 3
POLL_SECONDS = 2.0
PUBLIC = "market-public"
FILES = "market-files"
TYPE_LABEL = {"application/pdf": "PDF", "application/zip": "ZIP",
              "application/vnd.openxmlformats-officedocument.presentationml.presentation": "PowerPoint",
              "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "Word"}


async def claim(engine: AsyncEngine) -> dict | None:
    async with engine.begin() as conn:
        row = (await conn.execute(text(
            """update public.market_tasks set status = 'running', locked_at = now(), attempts = attempts + 1
                where id = (select id from public.market_tasks where status = 'queued' and run_after <= now()
                             order by run_after for update skip locked limit 1)
            returning id, kind, product_id, attempts"""))).mappings().one_or_none()
    return dict(row) if row else None


async def reap(engine: AsyncEngine) -> None:
    async with engine.begin() as conn:
        await conn.execute(text("""update public.market_tasks set status = 'queued', run_after = now()
                                    where status = 'running' and locked_at < now() - interval '10 minutes'"""))


async def keep_working(engine: AsyncEngine, llm, storage, stop: asyncio.Event | None = None) -> None:
    last_reap = 0.0
    loop = asyncio.get_running_loop()
    while not (stop and stop.is_set()):
        try:
            if loop.time() - last_reap > 60:
                await reap(engine)
                last_reap = loop.time()
            task = await claim(engine)
            if task is None:
                await asyncio.sleep(POLL_SECONDS)
                continue
            await run(engine, llm, storage, task)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("market loop error")
            await asyncio.sleep(5)


async def run(engine: AsyncEngine, llm, storage, task: dict) -> None:
    try:
        await analyze_product(engine, llm, storage, task["product_id"])
        async with engine.begin() as conn:
            await conn.execute(text("update public.market_tasks set status = 'done' where id = :i"), {"i": task["id"]})
    except Exception as exc:
        log.exception("market task %s failed", task["id"])
        final = task["attempts"] >= MAX_ATTEMPTS
        async with engine.begin() as conn:
            await conn.execute(text(
                """update public.market_tasks set status = :s, error = :e,
                          run_after = now() + make_interval(secs => :d) where id = :i"""),
                {"s": "failed" if final else "queued", "e": f"{type(exc).__name__}: {exc}"[:500],
                 "d": 20 * task["attempts"], "i": task["id"]})
            if final:  # she still gets a listing to fill by hand, never a product stuck «processing»
                await conn.execute(text(
                    """update public.market_products set status = 'draft',
                              title = case when title = '' then left(regexp_replace(file_name, '[.][^.]+$', ''), 120)
                                       else title end
                        where id = :p and status = 'processing'"""), {"p": task["product_id"]})


async def analyze_product(engine: AsyncEngine, llm, storage, product_id) -> None:
    async with engine.connect() as conn:
        row = (await conn.execute(text(
            """select p.id, p.file_key, p.file_name, p.file_type, p.title, p.price_cents, p.currency, p.shop_id,
                      s.name as shop_name, s.accent
                 from public.market_products p join public.market_shops s on s.id = p.shop_id where p.id = :p"""),
            {"p": product_id})).mappings().one_or_none()
    if row is None or not row["file_key"]:
        return
    data = await storage.download_private(row["file_key"], FILES)
    sha = hashlib.sha256(data).hexdigest()
    async with engine.connect() as conn:
        duplicate_of = (await conn.execute(text(
            """select s.handle from public.market_products p join public.market_shops s on s.id = p.shop_id
                where p.file_sha256 = :h and p.shop_id <> :s and p.status <> 'removed' limit 1"""),
            {"h": sha, "s": row["shop_id"]})).scalar_one_or_none()

    page_count, words, cover, previews = None, "", None, []
    is_pdf = row["file_type"] == "application/pdf" or row["file_name"].lower().endswith(".pdf")
    if is_pdf:
        page_count, words, cover, previews = await asyncio.to_thread(analyze.read_pdf, data)

    listing = None
    if llm is not None:
        try:
            listing = (await analyze.describe(llm, file_name=row["file_name"], words=words,
                                              shop_name=row["shop_name"], currency=row["currency"],
                                              page_count=page_count)).value
        except Exception as exc:  # the listing is a help, never a blocker
            log.warning("listing for %s skipped: %s", product_id, exc)
    title = row["title"] or (listing.title if listing else analyze.name_from_file(row["file_name"]))
    if cover is None:
        cover = await asyncio.to_thread(analyze.text_cover, title, row["shop_name"], row["accent"],
                                        TYPE_LABEL.get(row["file_type"], ""))
    review = analyze.review(words, listing, row["shop_name"], duplicate_of)

    stamp = uuid.uuid4().hex[:10]
    cover_key = f"products/{product_id}/{stamp}-cover.jpg"
    await storage.upload(cover_key, cover, "image/jpeg", bucket=PUBLIC)
    preview_keys = []
    for i, image in enumerate(previews):
        key = f"products/{product_id}/{stamp}-sample-{i + 1}.jpg"
        await storage.upload(key, image, "image/jpeg", bucket=PUBLIC)
        preview_keys.append(key)

    suggested = None
    if listing and listing.price > 0:
        suggested = int(round(listing.price)) * 100
        if not valid_price(suggested, row["currency"]):
            suggested = None
    async with engine.begin() as conn:
        await conn.execute(text(
            """update public.market_products set
                   status = case when status = 'processing' then 'draft' else status end,
                   title = case when title = '' then :title else title end,
                   description = case when description = '' then :description else description end,
                   grades = case when grades = '{}' then :grades else grades end,
                   subjects = case when subjects = '{}' then :subjects else subjects end,
                   resource_type = :rtype, language = :lang,
                   price_cents = case when price_cents = 0 and cast(:suggested as integer) is not null then cast(:suggested as integer) else price_cents end,
                   suggested_price_cents = cast(:suggested as integer), page_count = :pages, file_sha256 = :sha,
                   cover_key = :cover, preview_keys = :previews, review = cast(:review as jsonb)
             where id = :p"""),
            {"p": product_id, "title": title[:120], "description": (listing.description if listing else "")[:4000],
             "grades": listing.grades if listing else [], "subjects": listing.subjects if listing else [],
             "rtype": listing.resource_type if listing else ("presentation" if "presentation" in row["file_type"]
                                                             else "worksheet"),
             "lang": (listing.language if listing else "es")[:5], "suggested": suggested, "pages": page_count,
             "sha": sha, "cover": cover_key, "previews": preview_keys, "review": review.model_dump_json()})
