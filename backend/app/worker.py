"""Worker process: claims jobs from Postgres and runs up to DEEPSEEK_MAX_INFLIGHT of them at once.

Exactly one instance runs, so the in-memory rate limiter in app.llm is global (ARCHITECTURE.md §5.2).
"""

import asyncio
import logging
import signal
import socket

from app.config import Settings
from app.curriculum import ProgramSearch
from app.db import make_engine
from app.free_images import Finder, WorkersAI
from app.jobs import Deps, claim_job, heartbeat, process_job, reap_stale_jobs
from app.images import OpenRouterImages
from app.llm import DeepSeek
from app.research import Web
from app.vision import OpenRouterVision
from app.casting import keep_seeded
from app.showcase import keep_painted
from app.market.tasks import keep_working as keep_market
from app.storage import Storage

log = logging.getLogger("worker")
IDLE_POLL_SECONDS = 1.0
REAP_EVERY_SECONDS = 60
SHUTDOWN_GRACE_SECONDS = 25  # Render waits 30 s after SIGTERM


async def run(stop: asyncio.Event | None = None) -> None:
    """Runs until `stop` is set; standalone (stop=None) it stops on SIGTERM/SIGINT."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = Settings()
    engine = make_engine(settings.database_url, pool_size=5)
    deps = Deps(
        engine=engine,
        llm=DeepSeek(settings.deepseek_api_key, settings.deepseek_model, settings.deepseek_rpm,
                     settings.deepseek_max_inflight),
        storage=Storage(settings.supabase_url, settings.supabase_service_role_key),
        images=OpenRouterImages(settings.openrouter_api_key, settings.openrouter_image_model,
                         max_inflight=settings.openrouter_image_inflight)
        if settings.openrouter_api_key else None,
        vision=OpenRouterVision(settings.openrouter_api_key, settings.openrouter_review_model)
        if settings.openrouter_api_key else None,
        web=Web(),
        finder=Finder(),
        free_images=WorkersAI(settings.cloudflare_account_id, settings.cloudflare_ai_token)
        if settings.cloudflare_account_id and settings.cloudflare_ai_token else None,
        search=ProgramSearch(settings.openrouter_api_key, settings.openrouter_search_model)
        if settings.openrouter_api_key else None,
        preview_paint=settings.preview_paint,
    )
    worker_id = f"{socket.gethostname()}:{id(deps)}"
    # More jobs in flight than LLM slots: PDF exports and waits on the limiter shouldn't block the queue.
    slots = asyncio.Semaphore(settings.deepseek_max_inflight + 4)
    running: set[asyncio.Task] = set()

    loop = asyncio.get_running_loop()
    if stop is None:
        stop = asyncio.Event()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, stop.set)

    async def run_one(job):
        beat = asyncio.create_task(heartbeat(engine, job["id"]))
        try:
            await process_job(deps, job)
        finally:
            beat.cancel()
            slots.release()

    print("worker started", flush=True)
    # The landing's example covers, painted once; a shutdown simply cancels it.
    showcase = asyncio.create_task(keep_painted(deps.images, deps.storage)) if deps.images else None
    # The starter characters of the shared library, their model sheets painted once.
    seeding = asyncio.create_task(keep_seeded(engine, deps.images, deps.storage, deps.vision)) if deps.images else None
    # Jelyx Market's uploads: read one at a time, beside the tomes.
    market = asyncio.create_task(keep_market(engine, deps.llm, deps.storage, stop))
    last_reap = 0.0
    while not stop.is_set():
        try:
            if loop.time() - last_reap > REAP_EVERY_SECONDS:
                if reaped := await reap_stale_jobs(engine):
                    log.warning("requeued %s stale jobs", reaped)
                last_reap = loop.time()
            await slots.acquire()
            job = await claim_job(engine, worker_id)
            if job is None:
                slots.release()
                await _sleep_unless(stop, IDLE_POLL_SECONDS)
                continue
            log.info("job %s %s attempt %s", job["id"], job["kind"], job["attempts"])
            task = asyncio.create_task(run_one(job))
            running.add(task)
            task.add_done_callback(running.discard)
        except Exception:  # DB blip: back off instead of crashing the process
            log.exception("worker loop error")
            await _sleep_unless(stop, 5)

    market.cancel()
    if showcase:
        showcase.cancel()
    if seeding:
        seeding.cancel()
    if running:
        # Jobs still running after the grace period stay `running`; the reaper requeues them.
        await asyncio.wait(running, timeout=SHUTDOWN_GRACE_SECONDS)
    await engine.dispose()
    print("worker stopped", flush=True)


async def _sleep_unless(stop: asyncio.Event, seconds: float) -> None:
    try:
        await asyncio.wait_for(stop.wait(), seconds)
    except TimeoutError:
        pass


if __name__ == "__main__":
    asyncio.run(run())
