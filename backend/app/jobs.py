"""Job queue on Postgres (FOR UPDATE SKIP LOCKED) and the handlers the worker runs.

A handler never holds a DB connection while waiting on DeepSeek: claim + commit, call the
model with no connection open, then a second transaction saves the result (ARCHITECTURE.md §5.2b).
"""

import asyncio
import json
import logging
import random
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.agents import (PROMPT_VERSION, AgentFailed, AgentResult, Attempt, Brief, apply_fixes, architect,
                        art_director, brand_strategist, cover_director, designer, editor, fact_sheet,
                        identity_designer, narrator, picture_match, program_review, program_sheet, research_planner,
                        story_section, writer)
from app.content import ArtPlan, Brand, Design, Outline, OutlineSection, Story
from app.identity import describe, guard, initials, look_key
from app import credits
from app.free_images import FREE_STYLE
from app.llm import LLM, UpstreamAuthError, UpstreamError
from app.artwork import ImageRequest, plan_sheets, sheet_prompt, slice_sheet
from app.house_styles import BY_KEY, STYLE_NOTE, finish, style_references
from app.house_styles import apply as apply_house_style
from app.content import PLATE_GENRES
from app.layout import COMPOSE, INSET_COMPOSE, lay_out
from app.illustrator import (ASPECT, cover_jpeg, line_art_coverage, normalize_subject, prepare_image, reference_image,
                             upscale, vectorize)
from app.references import find_covers
from app.research import cited_documents
from app.styles import contact_sheet, read_spec, sample_pages, theme_from_spec
from app.themes import FONT_MOOD
from app.images import in_pixels
from app.vision import Review, for_review

log = logging.getLogger("worker")


@dataclass
class Deps:
    engine: AsyncEngine
    llm: LLM
    storage: Any  # app.storage.Storage; pdf_export and cover use it
    images: Any = None  # app.images.OpenRouterImages; None when OPENROUTER_API_KEY is unset
    vision: Any = None  # app.vision.OpenRouterVision, the image Reviewer; None skips the visual review
    references: Callable[..., Awaitable[list]] = find_covers
    web: Any = None  # app.research.Web (Wikipedia, Commons); None skips research and real photos
    search: Any = None  # app.curriculum.ProgramSearch (official programs on the web); None skips it
    edit: bool = True  # the Editor proofreads each section after the Writer
    finder: Any = None  # app.free_images.Finder (openly licensed pictures); the free preview's first stop
    free_images: Any = None  # app.free_images.WorkersAI; None leaves the preview with what the Finder found
    preview_paint: bool = True  # a preview picture the shared library lacks: painted free (True) or left for later


class JobFailed(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


async def claim_job(engine: AsyncEngine, worker_id: str) -> dict | None:
    async with engine.begin() as conn:
        row = (await conn.execute(text(
            """update public.generation_jobs
                  set status = 'running', locked_at = now(), locked_by = :w, attempts = attempts + 1
                where id = (select id from public.generation_jobs
                             where status = 'queued' and run_after <= now()
                             order by run_after for update skip locked limit 1)
            returning id, user_id, series_id, lesson_id, kind, payload, attempts, max_attempts"""
        ), {"w": worker_id})).mappings().one_or_none()
    if row is None:
        return None
    job = dict(row)
    job["payload"] = json.loads(job["payload"]) if isinstance(job["payload"], str) else job["payload"]
    return job


async def reap_stale_jobs(engine: AsyncEngine, lease_seconds: int = 600) -> int:
    """A worker that died mid-job leaves it `running`; give it back to the queue. A job that already spent its
    attempts fails instead: one that kills the worker (out of memory) would otherwise restart it forever."""
    async with engine.begin() as conn:
        result = await conn.execute(text(
            """update public.generation_jobs set status = 'queued', locked_at = null, locked_by = null
                where status = 'running' and attempts < max_attempts
                  and locked_at < now() - make_interval(secs => :lease)"""
        ), {"lease": lease_seconds})
        spent = (await conn.execute(text(
            """select id, user_id, series_id, lesson_id, kind, payload, attempts, max_attempts
                 from public.generation_jobs
                where status = 'running' and attempts >= max_attempts
                  and locked_at < now() - make_interval(secs => :lease)
                for update skip locked"""
        ), {"lease": lease_seconds})).mappings().all()
    for row in spent:
        job = dict(row)
        job["payload"] = json.loads(job["payload"]) if isinstance(job["payload"], str) else job["payload"]
        log.error("job %s (%s) died with its worker on its last attempt; failing it", job["id"], job["kind"])
        await _fail(engine, job, "worker_died", "El trabajo se interrumpió varias veces; inténtalo de nuevo.")
    return result.rowcount + len(spent)


async def heartbeat(engine: AsyncEngine, job_id, every: float = 60) -> None:
    """Keeps a running job's lease fresh until it is cancelled: a cover that paints its model sheets first can run
    longer than the lease, and the reaper must only take back jobs whose worker died, never run one twice."""
    while True:
        await asyncio.sleep(every)
        try:
            async with engine.begin() as conn:
                await conn.execute(text(
                    "update public.generation_jobs set locked_at = now() where id = :j and status = 'running'"),
                    {"j": job_id})
        except Exception:  # a DB blip: the next beat tries again
            log.warning("heartbeat of job %s failed", job_id)


async def process_job(deps: Deps, job: dict) -> None:
    handler = {"outline": _outline, "lesson": _lesson, "pdf_export": _pdf_export, "cover": _cover,
               "illustration": _illustration, "style": _style, "identity": _identity,
               "character": _character, "rewrite": _rewrite_text}[job["kind"]]
    try:
        await handler(deps, job)
    except UpstreamError as exc:
        if job["attempts"] < job["max_attempts"]:
            delay = exc.retry_after or (2 ** job["attempts"]) + random.uniform(0, 1)
            await _requeue(deps.engine, job, delay)
        else:
            await _fail(deps.engine, job, exc.code, str(exc))
    except UpstreamAuthError as exc:
        # Wrong key or no balance: don't burn attempts, park the job and shout for the operator.
        log.error("upstream auth/billing error, job %s parked: %s", job["id"], exc)
        await _requeue(deps.engine, job, 300, count_attempt=False)
    except (AgentFailed, JobFailed) as exc:
        await _fail(deps.engine, job, exc.code, str(exc))
    except Exception as exc:  # a bug: keep the queue moving and leave a trace
        log.exception("job %s crashed", job["id"])
        if job["attempts"] < job["max_attempts"]:
            await _requeue(deps.engine, job, 30)
        else:
            await _fail(deps.engine, job, "internal_error", f"Error interno: {type(exc).__name__}")


# ---------------------------------------------------------------------------
# Handlers
# ---------------------------------------------------------------------------


async def _outline(deps: Deps, job: dict) -> None:
    async with deps.engine.connect() as conn:
        series = await _series(conn, job["series_id"])
    if job["payload"].get("extend"):
        await _extend_outline(deps, job, series)
        return
    brief = _brief(series, job["payload"].get("brief"))
    search = None if series["preview"] else deps.search  # the free preview never spends OpenRouter
    if (deps.web is not None or search is not None) and series["research"] is None:
        research = await _research(deps, job, brief, search)
        brief.facts, brief.program = _facts(research), _program(research)
    if job["payload"].get("instructions"):
        brief.extra_instructions = "\n".join(filter(None, [brief.extra_instructions,
                                                           f"Rehaz el esquema: {job['payload']['instructions']}"]))
    try:
        result = await architect(deps.llm, brief)
    except AgentFailed as exc:
        await _log_attempts(deps.engine, job, "architect", exc.attempts)
        raise
    outline = result.value
    if brief.format != "auto":  # the user's pick wins over the Architect's
        outline.genre = brief.format
    review, review_attempts = None, []
    if brief.program:  # Program reviewer: does the outline follow the reference syllabus?
        try:
            checked = await program_review(deps.llm, brief, outline)
            review, review_attempts = checked.value.model_dump(), checked.attempts
        except (AgentFailed, UpstreamError) as exc:
            log.warning("program review skipped for %s: %s", job["series_id"], exc)
            review_attempts = getattr(exc, "attempts", [])
    design, design_attempts = None, []
    if not series["design"]:  # the look is chosen now, so the outline review can show it before anything is written
        try:
            design, design_attempts = await _design(deps, job, series, brief, outline.title, outline.genre,
                                                    [x.title for x in outline.sections])
        except (AgentFailed, UpstreamError) as exc:  # the cover job tries again
            log.warning("designer skipped for %s: %s", job["series_id"], exc)
    async with deps.engine.begin() as conn:
        await _insert_logs(conn, job, "architect", result.attempts)
        await _insert_logs(conn, job, "designer", design_attempts)
        await _insert_logs(conn, job, "program_review", review_attempts)
        if review:
            await conn.execute(text(
                """update public.series set research = jsonb_set(research, '{program,review}', cast(:r as jsonb))
                    where id = :s and research ? 'program'"""), {"s": job["series_id"], "r": json.dumps(review)})
        if design:
            await conn.execute(text("update public.series set design = cast(:d as jsonb) where id = :s"),
                               {"s": job["series_id"], "d": design.model_dump_json()})
        await conn.execute(text("delete from public.lessons where series_id = :s"), {"s": job["series_id"]})
        for position, section in enumerate(outline.sections, 1):
            await conn.execute(text(
                """insert into public.lessons (series_id, position, title, objectives, key_points, letters, pages,
                                               status)
                   values (:s, :p, :t, cast(:o as jsonb), cast(:k as jsonb), cast(:lt as jsonb), :pg, 'pending')"""
            ), {"s": job["series_id"], "p": position, "t": section.title, "lt": json.dumps(section.letters),
                "pg": section.pages,
                "o": json.dumps(section.objectives), "k": json.dumps(section.key_points)})
        if not brief.audience and outline.audience:  # the request said who it is for; the series keeps it
            await conn.execute(text(
                "update public.series set audience = cast(:a as jsonb) where id = :s"),
                {"s": job["series_id"], "a": json.dumps({"label": outline.audience})})
        await conn.execute(text(
            """update public.series set title = :t, genre = :g, plan = cast(:plan as jsonb), lesson_count = :n,
                      status = 'outline_ready', version = version + 1 where id = :s"""
        ), {"s": job["series_id"], "t": outline.title, "g": outline.genre, "n": len(outline.sections),
            "plan": json.dumps({"genre": outline.genre, "style_notes": outline.style_notes,
                                "known_letters": outline.known_letters, "teaches": outline.teaches,
                                "brand_characters": brief.brand_characters})})
        # The free preview is the real tome (up to 4 pages), its cover and pictures painted by the premium Illustrator
        # at our cost (the PDF downloads with «MUESTRA» across it). Its sections are written once the cover job has
        # cast the characters, so the story is theirs and the cover shows who the pages show. Only the first outline
        # (the job that carries the request): a redone outline is not another free tome.
        first_preview = bool(series["preview"] and job["payload"].get("brief"))
        cover_job = await enqueue_cover(conn, job["user_id"], job["series_id"], preview_lessons=first_preview)
        await credits.move_charge(conn, job["id"], cover_job, "Portada")  # paid when the tome was created
        await _succeed(conn, job)


async def _extend_outline(deps: Deps, job: dict, series) -> None:
    """Convertir en libro completo: new sections after the written ones, up to the pages asked for. The written
    sections, the cover and the design stay; the user reviews the longer outline and approves it."""
    target = int(job["payload"]["extend"])
    async with deps.engine.connect() as conn:
        lessons = (await conn.execute(text(
            "select position, title, objectives, pages from public.lessons where series_id = :s order by position"),
            {"s": job["series_id"]})).mappings().all()
    have = sum(lesson["pages"] or 1 for lesson in lessons)
    brief = _brief(series, None)
    brief.page_count, brief.section_count = max(1, target - have), None
    written = "; ".join(f"{lesson['position']}. {lesson['title']}" for lesson in lessons)
    brief.extra_instructions = "\n".join(filter(None, [brief.extra_instructions, (
        f"El tomo «{series['title'] or series['topic']}» ya tiene estas secciones escritas: {written}. Diseña SOLO las "
        f"secciones nuevas que lo continúan hasta completar el libro (no repitas esas, sigue después de ellas), con "
        f"el mismo género y público.")]))
    try:
        result = await architect(deps.llm, brief)
    except AgentFailed as exc:
        await _log_attempts(deps.engine, job, "architect", exc.attempts)
        raise
    added = result.value.sections[:max(0, 20 - len(lessons))]
    async with deps.engine.begin() as conn:
        await _insert_logs(conn, job, "architect", result.attempts)
        for position, section in enumerate(added, len(lessons) + 1):
            await conn.execute(text(
                """insert into public.lessons (series_id, position, title, objectives, key_points, letters, pages,
                                               status)
                   values (:s, :p, :t, cast(:o as jsonb), cast(:k as jsonb), cast(:lt as jsonb), :pg, 'pending')"""
            ), {"s": job["series_id"], "p": position, "t": section.title, "lt": json.dumps(section.letters),
                "pg": section.pages, "o": json.dumps(section.objectives), "k": json.dumps(section.key_points)})
        await conn.execute(text(
            """update public.series set lesson_count = :n, page_target = :pages, status = 'outline_ready',
                      version = version + 1 where id = :s"""),
            {"s": job["series_id"], "n": len(lessons) + len(added), "pages": target})
        await _succeed(conn, job)


async def _queue_preview(conn, job: dict) -> None:
    """Every section of a visitor's preview; the pages stay theirs when they buy a plan, so no credit pays twice.
    Only sections still pending: a retried cover job does not write them twice."""
    await conn.execute(text(
        """insert into public.generation_jobs (user_id, series_id, lesson_id, kind, status, payload)
           select :u, :s, id, 'lesson', 'queued', '{"preview": true}' from public.lessons
            where series_id = :s and status = 'pending'"""),
        {"u": job["user_id"], "s": job["series_id"]})
    await conn.execute(text("update public.lessons set status = 'queued' where series_id = :s and status = 'pending'"),
                       {"s": job["series_id"]})


async def _research(deps: Deps, job: dict, brief: Brief, search=None) -> dict:
    """Researcher: decide if the tome needs sources, read Wikipedia, keep a fact sheet. Never fails the outline.
    `search` (OpenRouter) finds published sources and programs for paid tomes; the free preview reads Wikipedia."""
    research: dict = {"needed": False}
    try:
        planned = await research_planner(deps.llm, brief)
        await _log_attempts(deps.engine, job, "research", planned.attempts)
        research = {"needed": planned.value.needed, "reason": planned.value.reason, "queries": planned.value.queries}
        if search is not None and planned.value.program_queries:
            research["program"] = await _program_search(deps, job, brief, planned.value.program_queries, search)
        if planned.value.needed and planned.value.queries:
            documents, research["facts_usd"] = await _published(deps, job, brief, planned.value.queries, search)
            if not documents and deps.web is not None:  # checks the facts; app.exports never prints it as a source
                documents = await deps.web.wikipedia(planned.value.queries, lang=brief.language)
            if documents:
                sheet = await fact_sheet(deps.llm, brief, documents)
                await _log_attempts(deps.engine, job, "facts", sheet.attempts)
                research["facts"], research["sources"] = only_cited(
                    [f.model_dump() for f in sheet.value.facts], [{"title": d.title, "url": d.url} for d in documents])
    except AgentFailed as exc:
        await _log_attempts(deps.engine, job, "research", exc.attempts)
        log.warning("research skipped for %s: %s", job["series_id"], exc)
    async with deps.engine.begin() as conn:
        await conn.execute(text("update public.series set research = cast(:r as jsonb) where id = :s"),
                           {"s": job["series_id"], "r": json.dumps(research)})
    return research



def only_cited(facts: list[dict], sources: list[dict]) -> tuple[list[dict], list[dict]]:
    """Only the articles a fact came from are sources: a search also brings near-misses (a Rex, a heraldic eagle)
    that would print as if the tome relied on them. Facts are renumbered to the kept list."""
    used = sorted({f["source"] for f in facts if 1 <= f.get("source", 0) <= len(sources)})
    renumber = {old: new for new, old in enumerate(used, 1)}
    return ([{**f, "source": renumber[f["source"]]} for f in facts if f.get("source") in renumber],
            [sources[i - 1] for i in used])

async def _published(deps: Deps, job: dict, brief: Brief, queries: list[str], search=None) -> tuple[list, float]:
    """Facts from published sources (books, encyclopedias, museums, universities), found by the search model."""
    if search is None:
        return [], 0.0
    found = await asyncio.gather(*(search.facts(q, language=brief.language) for q in queries[:3]),
                                 return_exceptions=True)
    for f in found:
        if isinstance(f, BaseException):
            log.warning("fact search failed for %s: %s", job["series_id"], f)
    findings = [f for f in found if not isinstance(f, BaseException) and f.text]
    return cited_documents(findings), round(sum(f.cost_usd or 0 for f in findings), 4)


async def _program_search(deps: Deps, job: dict, brief: Brief, queries: list[str], search) -> dict:
    """Program searcher + Program sheet: official programs and proven methods from the web, with their links."""
    found = await asyncio.gather(*(search.search(q, language=brief.language) for q in queries[:3]),
                                 return_exceptions=True)
    findings = [f for f in found if not isinstance(f, BaseException) and f.text]
    for f in found:
        if isinstance(f, BaseException):
            log.warning("program search failed for %s: %s", job["series_id"], f)
    sources = list({s["url"]: s for f in findings for s in f.sources}.values())
    out = {"queries": queries[:3], "sources": sources, "points": [], "program": "", "method": "",
           "cost_usd": round(sum(f.cost_usd or 0 for f in findings), 4),
           "findings": [{"query": f.query, "text": f.text} for f in findings]}  # kept for the testing panel
    if not findings:
        return out
    try:
        sheet = await program_sheet(deps.llm, brief, findings, sources)
    except (AgentFailed, UpstreamError) as exc:  # the links stay for the panel; the Architect works without
        await _log_attempts(deps.engine, job, "program", getattr(exc, "attempts", []))
        log.warning("program sheet skipped for %s: %s", job["series_id"], exc)
        return out
    await _log_attempts(deps.engine, job, "program", sheet.attempts)
    out.update(program=sheet.value.program, method=sheet.value.method,
               points=[p.model_dump() for p in sheet.value.points],
               levels=[lv.model_dump() for lv in sheet.value.levels])
    return out


def _program(research: dict | None) -> list[str] | None:
    program = (research or {}).get("program") or {}
    lines = [f"{p['text']} [programa {p['source']}]" for p in program.get("points") or []]
    if lines and program.get("method"):
        lines.insert(0, f"Método: {program['method']}")
    if lines and program.get("program"):
        lines.insert(0, f"Programa: {program['program']}")
    return lines or None


def _facts(research: dict | None) -> list[str] | None:
    facts = (research or {}).get("facts") or []
    return [f"{f['text']} [{f['source']}]" for f in facts] or None


async def _lesson(deps: Deps, job: dict) -> None:
    async with deps.engine.begin() as conn:
        series = await _series(conn, job["series_id"])
        lessons = (await conn.execute(text(
            "select id, position, title, objectives, key_points, letters, pages from public.lessons"
            " where series_id = :s"
            " order by position"), {"s": job["series_id"]})).mappings().all()
        await conn.execute(text("update public.lessons set status = 'generating' where id = :l"),
                           {"l": job["lesson_id"]})
    position = next(lesson["position"] for lesson in lessons if lesson["id"] == job["lesson_id"])
    plan = _json(series["plan"]) or {}
    outline = Outline(
        title=series["title"] or series["topic"],
        genre=series["genre"] or "lesson_series",
        style_notes=plan.get("style_notes", ""),
        known_letters=plan.get("known_letters", []),
        teaches=plan.get("teaches", ""),
        sections=[OutlineSection(title=lesson["title"], objectives=_json(lesson["objectives"]),
                                 key_points=_json(lesson["key_points"]), letters=_json(lesson["letters"]) or [],
                                 pages=lesson["pages"])
                  for lesson in lessons],
    )
    brief = _brief(series, None)
    sample = job["payload"].get("sample_pages")
    if sample:  # the free preview: only the section's first pages, to show what the tome will look like
        section = outline.sections[position - 1]
        section.pages = min(section.pages or sample, sample)
        brief.extra_instructions = "\n".join(filter(None, [brief.extra_instructions,
                                                           f"Esta sección es una muestra: escribe solo sus primeras "
                                                           f"{section.pages} páginas, con su mejor contenido."]))
    if job["payload"].get("instructions"):
        brief.extra_instructions = "\n".join(filter(None, [brief.extra_instructions,
                                                           f"Para esta sección: {job['payload']['instructions']}"]))
    try:
        if outline.genre == "story_book":  # the Narrator wrote the whole story once; this act takes its pages
            result = await _story(deps, job, series, outline, brief, lessons)
        else:
            result = await writer(deps.llm, brief, outline, position)
    except AgentFailed as exc:
        await _log_attempts(deps.engine, job, "narrator" if outline.genre == "story_book" else "writer", exc.attempts)
        raise
    content, review, edit_attempts = result.value, None, []
    if deps.edit:
        try:
            edited = await editor(deps.llm, brief, outline, position, content)
        except (AgentFailed, UpstreamError) as exc:  # the Writer's text is still worth keeping
            log.warning("editor skipped for lesson %s: %s", job["lesson_id"], exc)
            edit_attempts = getattr(exc, "attempts", [])
        else:
            content, applied = apply_fixes(content, edited.value.fixes)
            review = {"score": edited.value.score, "issues": edited.value.issues, "fixed": applied}
            edit_attempts = edited.attempts
    if result.notes:  # words with letters the child has not learnt yet, after the Writer's second try
        review = {"score": None, "issues": [], "fixed": 0, **(review or {}), "letters": result.notes[:20]}
    if outline.genre in PLATE_GENRES:  # the Layout designer: each plate's composition, before it is painted
        design = _json(series["design"]) or {}
        lay_out(content, position=position, pages=outline.sections[position - 1].pages,
                house_style=design.get("house_style"), story=outline.genre == "story_book")
    async with deps.engine.begin() as conn:
        await _lock_series(conn, job)
        await _insert_logs(conn, job, "writer", result.attempts)
        await _insert_logs(conn, job, "editor", edit_attempts)
        await conn.execute(text(
            """update public.lessons set content_json = cast(:c as jsonb), status = 'generated', review = cast(:r as jsonb),
                      content_version = content_version + 1, last_error = null, sample = :sample where id = :l"""
        ), {"l": job["lesson_id"], "c": content.model_dump_json(), "r": json.dumps(review) if review else None,
            "sample": bool(sample)})
        await conn.execute(text("select public.refresh_series_status(:s)"), {"s": job["series_id"]})
        await _queue_artwork(conn, job, sample=bool(sample))
        await _succeed(conn, job)



async def _story(deps: Deps, job: dict, series, outline: Outline, brief: Brief, lessons) -> AgentResult:
    """This act of the story. The Narrator writes the whole story once per outline (one arc, one voice, one refrain)
    and the tome keeps it; the acts are written in parallel, so the first one to arrive writes it while the others
    wait on the series' lock, then all take their pages from the same story."""
    key = [[s.title, s.pages] for s in outline.sections]
    position = next(lesson["position"] for lesson in lessons if lesson["id"] == job["lesson_id"])
    attempts: list = []
    async with deps.engine.connect() as lock:
        await lock.execute(text("select pg_advisory_lock(hashtext(:s))"), {"s": f"story:{job['series_id']}"})
        await lock.commit()
        try:
            async with deps.engine.connect() as conn:
                row = (await conn.execute(text(
                    "select plan->'story' as story, plan->'story_key' as story_key from public.series where id = :s"),
                    {"s": job["series_id"]})).mappings().one()
            story = Story.model_validate(_json(row["story"])) if row["story"] and _json(row["story_key"]) == key \
                else None
            if story is None:
                written = await _written_acts(deps, job["series_id"], job["lesson_id"])
                result = await narrator(deps.llm, brief, outline, _json(series["cast"]) or None, written)
                story, attempts = result.value, result.attempts
                async with deps.engine.begin() as conn:
                    await conn.execute(text(
                        """update public.series set plan = coalesce(plan, '{}'::jsonb)
                                  || jsonb_build_object('story', cast(:story as jsonb), 'story_key', cast(:k as jsonb))
                            where id = :s"""), {"story": story.model_dump_json(), "k": json.dumps(key),
                                               "s": job["series_id"]})
                    await _insert_logs(conn, job, "narrator", attempts)
        finally:
            await lock.execute(text("select pg_advisory_unlock(hashtext(:s))"), {"s": f"story:{job['series_id']}"})
            await lock.commit()
    return AgentResult(value=story_section(story, outline, position), attempts=[])


async def _written_acts(deps: Deps, series_id, lesson_id) -> dict[int, list[str]]:
    """The narration of acts already written (a preview being made into the whole book): the story continues them."""
    async with deps.engine.connect() as conn:
        rows = (await conn.execute(text(
            """select position, content_json from public.lessons
                where series_id = :s and id <> :l and status in ('generated', 'edited', 'approved')
                order by position"""), {"s": series_id, "l": lesson_id})).mappings().all()
    acts = {}
    for r in rows:
        blocks = (_json(r["content_json"]) or {}).get("blocks", [])
        texts = [b["narration"] for b in blocks if b.get("type") == "image" and b.get("narration")]
        if texts:
            acts[r["position"]] = texts
    return acts


COVER_RULES = """Book cover illustration for a printed educational workbook, portrait 3:4, full bleed.
Absolutely NO text, letters, numbers, words, logos or watermarks anywhere in the image.
Keep the top third calm and simple (plain sky or soft background) so a title can sit on top.
Palette: {palette}.
The attached images are covers of real published educational books, given only as references for
quality, genre conventions and composition. Do NOT copy their characters, artwork, layout or branding:
create an original illustration that would sit proudly next to them on a bookstore shelf."""


LETTERED_RULES = """Children's picture-book cover, portrait 3:4, full bleed, as published picture books on a bookstore shelf.
The title is hand-lettered INSIDE the illustration, the way a professional illustrator letters a picture-book cover:
exactly «{title}», every letter, accent (á é í ó ú ñ ü) and Spanish sign (¿ ¡) as written here, nothing added, no
word left out, spelled correctly.
Big, bold, playful display lettering in the top third, readable even as a small thumbnail: the most evocative word
gets the biggest letters, the small connecting words smaller; the letters have the texture, outline and colours of
the illustration and the book's palette ({font}); the characters may lean on, hold or peek around the letters but
never hide any of them. Leave the bottom fifth calm.
No other text anywhere: no author, publisher, logos, age, barcode or watermark.
Palette: {palette}.
The attached images are covers of real published books, given only as references for quality and genre
conventions. Do NOT copy their characters, artwork, lettering, layout or branding."""
LETTERED_GENRES = ("picture_book", "story_book")  # a picture book's cover carries its title painted in


def _letters(text_: str) -> str:
    """What a reader checks in a painted title: its letters and accents, in order, whatever the case or spacing."""
    return "".join(ch for ch in text_.casefold() if ch.isalnum())


async def enqueue_cover(conn, user_id, series_id, free: bool = False, illustrate: bool = False,
                        instructions: str | None = None, preview_lessons: bool = False) -> uuid.UUID:
    """`illustrate`: the plates are painted after the cover (a tome redone in another style); `instructions`: what
    the user asked of a new cover in the page editor; `preview_lessons`: a visitor's preview, written once cast."""
    job_id = uuid.uuid4()
    await conn.execute(text(
        """insert into public.generation_jobs (id, user_id, series_id, kind, status, payload, max_attempts)
           values (:j, :u, :s, 'cover', 'queued', cast(:p as jsonb), 3)"""),
        {"j": job_id, "u": user_id, "s": series_id,
         "p": json.dumps({"free": True} if free else {"illustrate": True} if illustrate else
                         {"instructions": instructions} if instructions else
                         {"preview_lessons": True} if preview_lessons else {})})
    return job_id


async def _design(deps: Deps, job: dict, series, brief: Brief, title: str, genre: str,
                  sections: list[str]) -> tuple[Design, list[Attempt]]:
    """The tome's look, wearing the illustration style the user picked when creating it."""
    design, attempts = await _base_design(deps, job, series, brief, title, genre, sections)
    if series.get("house_style") in BY_KEY:
        design = apply_house_style(design, series["house_style"])
    return design, attempts


async def _base_design(deps: Deps, job: dict, series, brief: Brief, title: str, genre: str,
                       sections: list[str]) -> tuple[Design, list[Attempt]]:
    """The tome's look: its identity, the style the user pinned, or the Designer's pick among their library and
    the themes."""
    async with deps.engine.connect() as conn:
        if series["identity_id"]:  # the collection's editorial line: every tome looks the same, no Designer call
            identity = (await conn.execute(text(
                "select design from public.identities where id = :id and status = 'ready'"),
                {"id": series["identity_id"]})).scalar_one_or_none()
            if identity:
                return Design.model_validate(_json(identity)), []
        library = {str(r["id"]): r for r in (await conn.execute(text(
            """select id, name, spec, design from public.styles where user_id = :u and status = 'ready'
                order by created_at desc limit 12"""), {"u": job["user_id"]})).mappings().all()}
        recent = [Design.model_validate(_json(d)) for d in (await conn.execute(text(
            """select design from public.series where user_id = :u and id <> :s and design is not null
                order by created_at desc limit 5"""), {"u": job["user_id"], "s": job["series_id"]})).scalars()]
    pinned = library.get(str(series["style_id"])) if series["style_id"] else None
    if pinned:  # the user chose a style for this tome: no Designer call at all
        return Design.model_validate(_json(pinned["design"])), []
    try:
        designed = await designer(deps.llm, brief, title, genre, sections, [
            {"id": k, "name": r["name"], **{f: (_json(r["spec"]) or {}).get(f) for f in ("suits", "traits")}}
            for k, r in library.items()], recent)
    except AgentFailed as exc:
        await _log_attempts(deps.engine, job, "designer", exc.attempts)
        raise
    design = designed.value
    chosen = library.get(design.style_id or "")
    design = Design.model_validate(_json(chosen["design"])) if chosen else design.model_copy(update={"style_id": None})
    return design, designed.attempts


async def _cover(deps: Deps, job: dict) -> None:
    marks = [("start", time.monotonic())]  # where a slow cover spent its time, in the worker's log
    async with deps.engine.connect() as conn:
        series = await _series(conn, job["series_id"])
        sections = (await conn.execute(text(
            "select title from public.lessons where series_id = :s order by position"),
            {"s": job["series_id"]})).scalars().all()
    brief = _brief(series, None)
    if job["payload"].get("instructions"):
        brief.extra_instructions = "\n".join(filter(None, [brief.extra_instructions,
                                                           f"Para la portada: {job['payload']['instructions']}"]))
    title, genre = series["title"] or series["topic"], series["genre"] or ""
    # The Designer runs with the Architect; this is the fallback when it failed there.
    design = Design.model_validate(_json(series["design"])) if series["design"] else None
    if design is None:
        design, attempts = await _design(deps, job, series, brief, title, genre, list(sections))
        async with deps.engine.begin() as conn:
            await _insert_logs(conn, job, "designer", attempts)
            await conn.execute(text("update public.series set design = cast(:d as jsonb) where id = :s"),
                               {"s": job["series_id"], "d": design.model_dump_json()})
    free = bool(job["payload"].get("free"))
    if deps.images is None and not free:
        raise JobFailed("not_configured", "Falta OPENROUTER_API_KEY para generar portadas.")
    from app.casting import cast_line, cast_sheets, cast_tome, complete_sheets  # casting imports this module

    # The guide comes before the cover so the cover shows it.
    cast, cast_usd = await cast_tome(deps, job, series, design, brief, paint=not free)
    if job["payload"].get("preview_lessons"):  # the story is written with this cast, while the cover is painted
        async with deps.engine.begin() as conn:
            await _queue_preview(conn, job)
    if not free and any(not c.get("sheet_key") for c in cast):  # a preview: its characters get their sheets
        cast, sheets_usd = await complete_sheets(deps, job["series_id"], design)
        cast_usd += sheets_usd
    marks.append(("cast", time.monotonic()))
    # A story already written whose hero the cast lacks (a child the Narrator created): the cover follows the plates.
    story = (_json(series["plan"]) or {}).get("story") if series.get("plan") else None
    hero = (story or {}).get("protagonist", "") if not any(c.get("role") == "protagonist" for c in cast) else ""
    seen = await _plate_images(deps, job["series_id"], 2) if hero and not free else []
    try:
        result = await cover_director(deps.llm, brief, title, genre, list(sections), design, cast, protagonist=hero)
    except AgentFailed as exc:
        await _log_attempts(deps.engine, job, "cover", exc.attempts)
        raise
    await _log_attempts(deps.engine, job, "cover", result.attempts)  # a retry below must not redo this log
    marks.append(("director", time.monotonic()))
    plan = result.value
    plan.palette = design.palette  # cover and interior share one palette
    if free:
        await _free_cover(deps, job, plan)
        return
    sheets = await cast_sheets(deps, cast)
    house = await style_references(deps.engine, deps.storage, design.house_style)
    references = await deps.references(plan.search_queries, limit=max(0, 4 - len(sheets) - len(house)))
    who = (f"\nThe first attached image(s) are the model sheets of this book's characters ({cast_line(cast)}): draw "
           "them on the cover exactly as on their sheets (face, hair, outfit, colours, proportions). The other "
           "images are only references for quality.") if sheets else ""
    if house:
        who += f"\nThe image after the character sheets is a style reference. {STYLE_NOTE}"
    if seen:
        who += (f"\nThe last {len(seen)} attached image(s) are pages of this very book: draw its protagonist exactly as "
                "there (face, hair, skin, outfit, colours) and in front, bigger than the others.")
    marks.append(("references", time.monotonic()))
    refs = sheets + house + [r.data for r in references][:max(0, 4 - len(sheets) - len(house) - len(seen))] + seen
    palette = ", ".join(plan.palette)
    lettered, spent_paint, review_usd, paintings = None, 0.0, 0.0, 0
    if genre in LETTERED_GENRES and deps.vision is not None:
        # The title painted into the art, read back letter by letter; once more with the misreading named, then
        # the art without words and the title set in type.
        mood = FONT_MOOD.get(design.head_font or "", "letras de álbum ilustrado")
        rules = LETTERED_RULES.format(title=title, font=f"lettering with this character: {mood}", palette=palette)
        fix = ""
        for _ in range(2):
            image = await deps.images.generate(f"{plan.illustration_prompt}\n\n{rules}{fix}{who}", references=refs,
                                               aspect_ratio="3:4", resolution="4K")
            spent_paint, paintings = spent_paint + (image.cost_usd or 0), paintings + 1
            try:
                read, cost = await deps.vision.read_text(image.data)
            except UpstreamError as exc:
                log.warning("cover title not read: %s", exc)
                read, cost = "", None
            review_usd += cost or 0
            if read and _letters(read) == _letters(title):
                lettered = title
                break
            fix = (f"\nThe previous attempt lettered «{read}» instead of «{title}»: letter every word exactly as "
                   "written.") if read else ""
    if lettered is None:
        image = await deps.images.generate(f"{plan.illustration_prompt}\n\n{COVER_RULES.format(palette=palette)}{who}",
                                           references=refs, aspect_ratio="3:4", resolution="4K")  # 300+ dpi
        spent_paint, paintings = spent_paint + (image.cost_usd or 0), paintings + 1
    marks.append(("paint", time.monotonic()))
    log.info("cover %s timings: %s (%d paintings, %d characters)", job["series_id"],
             ", ".join(f"{name} {t - marks[i][1]:.0f}s" for i, (name, t) in enumerate(marks[1:])), paintings, len(cast))
    key = f"{job['user_id']}/{job['series_id']}/{job['id']}.jpg"
    await deps.storage.upload(key, await in_pixels(_cover_file, image.data, design), "image/jpeg",
                              bucket="covers")
    prior = _json(series["cover"]) or {}  # "Otra portada" adds up: the tome paid for every cover it painted
    spent = (prior.get("spent_usd") or prior.get("cost_usd") or 0) + spent_paint + review_usd + cast_usd
    cover = {"concept": plan.concept, "palette": plan.palette, "model": image.model,
             "cost_usd": round(spent_paint + review_usd, 4), "spent_usd": round(spent, 4), "lettered": lettered,
             "references": [{"title": r.title, "source_url": r.source_url, "image_url": r.image_url}
                            for r in references]}
    async with deps.engine.begin() as conn:
        await conn.execute(text(
            "update public.series set cover_key = :k, cover = cast(:c as jsonb) where id = :s"
        ), {"s": job["series_id"], "k": key, "c": json.dumps(cover)})
        if job["payload"].get("illustrate"):  # a tome in another style: its plates after the cast is restyled
            await _queue_artwork(conn, job)
        await _succeed(conn, job)


async def _plate_images(deps: Deps, series_id, limit: int) -> list[bytes]:
    """The first painted plates of a tome, smaller, as references for a cover painted after the book."""
    async with deps.engine.connect() as conn:
        keys = (await conn.execute(text(
            """select a.storage_key from public.lessons l
                 cross join lateral jsonb_array_elements(l.content_json->'blocks') b
                 join public.assets a on a.id = (b->>'asset_id')::uuid
                where l.series_id = :s and b->>'size' = 'plate' order by l.position limit :n"""),
            {"s": series_id, "n": limit})).scalars().all()
    out = []
    for key in keys:
        try:
            out.append(await in_pixels(reference_image, await deps.storage.download(key, bucket="images"), 1024))
        except Exception:  # a reference less, never a failed cover
            log.warning("plate %s unavailable for the cover", key)
    return out


def _cover_file(data: bytes, design: Design) -> bytes:
    """The cover as stored: the house style's finish (paper grain, its palette) when the tome has one."""
    if design.house_style in BY_KEY:
        return finish(data, BY_KEY[design.house_style], quality=92)
    return cover_jpeg(data)


def _cut_sheet(data: bytes, sheet, design: Design | None) -> tuple[list[tuple[bytes, str]], bytes]:
    """A painted sheet cut into its finished panels, plus the small copy the Reviewer looks at."""
    kind = sheet.requests[0].kind
    panels = [_finished(prepare_image(p, kind), kind, design)
              for p in slice_sheet(data, sheet.cols, sheet.rows)[:len(sheet.requests)]]
    return panels, for_review(data)


def _finished(panel: tuple[bytes, str], kind: str, design: Design | None) -> tuple[bytes, str]:
    if kind == "illustration" and design and design.house_style in BY_KEY:
        return finish(panel[0], BY_KEY[design.house_style]), "image/jpeg"
    return panel


async def _free_cover(deps: Deps, job: dict, plan) -> None:
    """The preview's cover at no cost: the free Illustrator if it is available, else the typeset cover (title on
    the palette). `free` marks it so buying the tome paints the premium one."""
    key, model = None, None
    if deps.free_images is not None:
        try:
            image = await deps.free_images.generate(
                f"{plan.illustration_prompt}\n\n{COVER_RULES.format(palette=', '.join(plan.palette))}",
                aspect_ratio="3:4")
        except UpstreamError as exc:
            log.warning("free cover skipped: %s", exc)
        else:
            key, model = f"{job['user_id']}/{job['series_id']}/{job['id']}.jpg", image.model
            await deps.storage.upload(key, await asyncio.to_thread(cover_jpeg, image.data), "image/jpeg",
                                      bucket="covers")
    cover = {"concept": plan.concept, "palette": plan.palette, "model": model, "cost_usd": 0, "spent_usd": 0,
             "free": True}
    async with deps.engine.begin() as conn:
        await conn.execute(text(
            "update public.series set cover_key = coalesce(:k, cover_key), cover = cast(:c as jsonb) where id = :s"
        ), {"s": job["series_id"], "k": key, "c": json.dumps(cover)})
        await _succeed(conn, job)


MAX_IMAGES_PER_TOME = 48
MAX_ICONS_PER_TOME = 240  # worksheet pictures: 15 sheets of 16 at most, and the library reuses most of them
ICON_LIBRARY = "icon"  # style key of the worksheet pictures every tome shares
# Where each worksheet block keeps the words that get a picture.
PICTURED = {"syllable_chart": ("words", "word"), "picture_words": ("items", "word"), "reading": ("sentences", "picture"),
            "fill_sentences": ("items", "answer"), "word_search": ("words", None), "counting": ("items", "object"),
            "picture_math": ("operations", "object"), "maze": (("start", "goal"), "fields")}


def _picture_requests(lessons) -> list[ImageRequest]:
    """Image blocks still without a picture, then worksheet words without one (capped separately)."""
    images, icons = [], []
    for lesson in lessons:
        for b in (_json(lesson["content_json"]) or {}).get("blocks", []):
            ref = f"{lesson['position']}:{b['id']}"
            if b.get("type") == "image" and not b.get("asset_id"):
                # A plate with an exact diagram: its card and the find strip take the lower half, the question the
                # top fifth, so the characters live in between, never under the card.
                compose = INSET_COMPOSE if b.get("inset") else COMPOSE.get(b.get("layout") or "", "")
                facts = [b.get("question"), b.get("answer"), *(b.get("notes") or [])]
                check = ". ".join(f for f in facts if f) or None
                images.append(ImageRequest(ref=ref, lesson_id=lesson["id"], block_id=b["id"], kind=b["kind"],
                                           size=b.get("size", "half"), subject=b["subject"], layout=b.get("layout"),
                                           compose=compose, check=f"{b['subject']} | Datos: {check}" if check else None))
            elif b.get("type") in PICTURED:
                field, attr = PICTURED[b["type"]]
                words = [b.get(k) for k in field] if attr == "fields" else \
                    [i if attr is None else i.get(attr) for i in b.get(field) or []]
                for w in dict.fromkeys(w for w in words if w and w not in (b.get("pictures") or {})):
                    icons.append(ImageRequest(ref=f"{ref}:{w}", lesson_id=lesson["id"], block_id=b["id"],
                                              kind="icon", size="icon", subject=w, word=w))
    return images[:MAX_IMAGES_PER_TOME] + icons[:MAX_ICONS_PER_TOME]
EXTENSION = {"image/png": "png", "image/svg+xml": "svg", "image/jpeg": "jpg"}


async def _queue_artwork(conn, job: dict, sample: bool = False) -> None:
    """Once every section is written, one job illustrates the whole tome (style needs the full picture).
    The free preview's sample is illustrated right away: a colouring book without drawings shows nothing. A preview
    is illustrated once all its sections are written (the series stays outline_ready, so it never turns ready)."""
    ready = (await conn.execute(text(
        """select s.status = 'ready' or (s.preview and not exists (
                  select 1 from public.lessons l where l.series_id = s.id and l.status in ('pending', 'queued', 'generating')))
             from public.series s where s.id = :s"""), {"s": job["series_id"]})).scalar_one()
    if not ready and not sample:
        return
    await conn.execute(text(
        """insert into public.generation_jobs (user_id, series_id, kind, status, payload, max_attempts)
           select :u, :s, 'illustration', 'queued', cast(:p as jsonb), 3
            where exists (select 1 from public.lessons l, jsonb_array_elements(l.content_json->'blocks') b
                           where l.series_id = :s and (b->>'type' = 'image' and b->>'asset_id' is null
                                                        or b->>'type' = any(cast(:pictured as text[]))))
              and not exists (select 1 from public.generation_jobs where series_id = :s and kind = 'illustration'
                                 and status in ('queued', 'running'))"""),
        {"u": job["user_id"], "s": job["series_id"], "pictured": list(PICTURED),
         "p": json.dumps({"free": True} if sample else {"preview": True} if await _is_preview(conn, job["series_id"]) else {})})


async def _is_preview(conn, series_id) -> bool:
    """A visitor's preview not bought yet (approving it needs a plan)."""
    return bool((await conn.execute(text(
        "select preview and outline_approved_at is null from public.series where id = :s"), {"s": series_id})).scalar_one())


async def _drop_free_pictures(deps: Deps, series, lessons) -> list:
    """A bought preview: the free pictures its plates and drawings wore (FLUX or the web) come off, so the premium
    Illustrator paints them; worksheet icons stay. Returns the lessons as they are now."""
    ids = {b["asset_id"] for lesson in lessons for b in (_json(lesson["content_json"]) or {}).get("blocks", [])
           if b.get("type") == "image" and b.get("asset_id")}
    if not ids:
        return lessons
    async with deps.engine.begin() as conn:
        free = set((await conn.execute(text(
            "select id::text from public.assets where id::text = any(:ids) and style_key = :fs"),
            {"ids": list(ids), "fs": FREE_STYLE})).scalars())
        if not free:
            return lessons
        out = []
        for lesson in lessons:
            content = _json(lesson["content_json"]) or {}
            dropped = False
            for b in content.get("blocks", []):
                if b.get("type") == "image" and b.get("asset_id") in free:
                    b.pop("asset_id")
                    dropped = True
            if dropped:
                await conn.execute(text("update public.lessons set content_json = cast(:c as jsonb) where id = cast(:id as uuid)"),
                                   {"id": lesson["id"], "c": json.dumps(content)})
            out.append({**lesson, "content_json": content})
    return out


async def _upscale_drafts(deps: Deps, series) -> None:
    """A bought preview: its 1K pictures go to print size (free, local) and, without a brand, join the library."""
    async with deps.engine.connect() as conn:
        drafts = (await conn.execute(text(
            "select id, storage_key, media_type from public.assets where series_id = :s and draft"),
            {"s": series["id"]})).mappings().all()
    shareable = not ((_json(series["design"]) or {}).get("brand") or {}).get("mascot")
    for d in drafts:
        if d["media_type"] == "image/svg+xml":  # line art is vector: any size already
            data, media_type, key = None, d["media_type"], d["storage_key"]
        else:
            data, media_type = await asyncio.to_thread(upscale, await deps.storage.download(d["storage_key"], bucket="images"))
            key = f"{d['id']}-print.jpg"
            await deps.storage.upload(key, data, media_type, bucket="images")
        async with deps.engine.begin() as conn:
            await conn.execute(text(
                """update public.assets set draft = false, storage_key = :k, media_type = :mt, library = :lib,
                          topic_norm = :t where id = :id"""),
                {"id": d["id"], "k": key, "mt": media_type, "lib": shareable,
                 "t": normalize_subject(series["title"] or series["topic"])})


async def _from_library(conn, r: "ImageRequest", topic: str):
    """The shared library's closest premium picture of the same kind and shape, or None. Only from a tome on the same
    topic, or the very same scene: long scene descriptions share their generic words («escena», «salón infantil»,
    «alfombra de colores»), and a counting book's plates came out of a tome about talking to a robot."""
    return (await conn.execute(text(
        """select id from public.assets
            where library and kind = :k and aspect = :a and extensions.similarity(subject_norm, :sn) > 0.3
              and (extensions.similarity(coalesce(topic_norm, ''), :tn) > 0.35
                   or extensions.similarity(subject_norm, :sn) > 0.6)
            order by extensions.similarity(subject_norm, :sn) + 0.5 * extensions.similarity(coalesce(topic_norm, ''), :tn)
                     desc, use_count desc limit 1"""),
        {"k": r.kind, "a": ASPECT.get(r.size, "3:4"), "sn": normalize_subject(r.subject), "tn": topic})).scalar_one_or_none()


async def _illustration(deps: Deps, job: dict) -> None:
    """Art director + Illustrator + Reviewer over every picture the tome still lacks."""
    async with deps.engine.connect() as conn:
        series = await _series(conn, job["series_id"])
        lessons = (await conn.execute(text(
            "select id::text, position, content_json from public.lessons where series_id = :s order by position"
        ), {"s": job["series_id"]})).mappings().all()
    preview = bool(job["payload"].get("preview"))  # a visitor's preview: the shared library, then the free pictures
    if not preview:
        await _upscale_drafts(deps, series)
        lessons = await _drop_free_pictures(deps, series, lessons)
    requests = _picture_requests(lessons)
    free = bool(job["payload"].get("free"))  # the free preview's sample: library, web and free Illustrator only
    if free:
        requests = requests[:MAX_FREE_PICTURES]
    if not requests:
        async with deps.engine.begin() as conn:
            await _succeed(conn, job)
        return
    design = Design.model_validate(_json(series["design"])) if series["design"] else None
    key = f"tome:{job['series_id']}"  # colour art and pages with the tome's characters stay in the tome
    # Generic colouring pages (no recurring character) are shared by every tome for the same audience.
    shared = f"line:{normalize_subject((_json(series['audience']) or {}).get('label', ''))}"

    # Curator: one picture per distinct subject; repeats (and earlier runs) reuse it.
    unique: dict[tuple[str, str], list[ImageRequest]] = {}
    for r in requests:
        unique.setdefault((r.kind, normalize_subject(r.subject)), []).append(r)
    async with deps.engine.begin() as conn:
        for (kind, norm), group in list(unique.items()):
            asset_id = (await conn.execute(text(
                """update public.assets set use_count = use_count + :n
                    where id = (select id from public.assets where kind = :k and subject_norm = :sn
                                   and style_key = any(cast(:st as text[]))
                                 order by style_key = :own desc, created_at desc limit 1) returning id"""),
                {"n": len(group), "k": kind, "own": key, "sn": norm,
                 "st": {"line_art": [key, shared], "icon": [ICON_LIBRARY]}.get(kind, [key]) + ([FREE_STYLE] if free else [])
                 })).scalar_one_or_none()
            if asset_id:
                for r in group:
                    await _attach_image(conn, r.lesson_id, r.block_id, asset_id, r.word)
                del unique[(kind, norm)]
    if preview and not _json(series["cast"]):  # what paying users painted serves visitors (never other characters)
        topic = normalize_subject(series["title"] or series["topic"])
        async with deps.engine.begin() as conn:
            for (kind, norm), group in list(unique.items()):
                if group[0].kind != "icon" and (asset_id := await _from_library(conn, group[0], topic)):
                    await conn.execute(text("update public.assets set use_count = use_count + :n where id = :id"),
                                       {"n": len(group), "id": asset_id})
                    for r in group:
                        await _attach_image(conn, r.lesson_id, r.block_id, asset_id, r.word)
                    del unique[(kind, norm)]
    if not unique or (preview and not deps.preview_paint):
        async with deps.engine.begin() as conn:
            await _succeed(conn, job)
        return
    if free:  # a free sample gets FLUX or an open picture; a visitor's preview, the premium Illustrator in 1K
        await _free_pictures(deps, job, series, design, unique)
        return
    if deps.images is None:
        raise JobFailed("not_configured", "Falta OPENROUTER_API_KEY para ilustrar.")

    plan = ArtPlan.model_validate(_json(series["art"])) if series["art"] else None
    todo = [group[0] for group in unique.values()]
    # Bought art without a brand mascot joins the shared library; a preview's 1K drafts join once upscaled.
    library = not preview and not ((_json(series["design"]) or {}).get("brand") or {}).get("mascot")
    topic_norm = normalize_subject(series["title"] or series["topic"])
    if plan is None and any(r.kind != "icon" for r in todo):  # worksheet pictures need no art direction
        cover_concept = (_json(series["cover"]) or {}).get("concept")
        try:
            directed = await art_director(deps.llm, _brief(series, None), series["title"] or series["topic"], design,
                                          cover_concept, [r for r in todo if r.kind != "icon"],
                                          _json(series["cast"]) or None)
        except AgentFailed as exc:
            await _log_attempts(deps.engine, job, "art", exc.attempts)
            raise
        plan = directed.value
        async with deps.engine.begin() as conn:
            await _insert_logs(conn, job, "art", directed.attempts)
            await conn.execute(text("update public.series set art = cast(:a as jsonb) where id = :s"),
                               {"s": job["series_id"], "a": plan.model_dump_json()})
    plan = plan or ArtPlan(style="Simple clean black line icons.")
    if deps.web is not None:
        for r in [r for r in todo if r.kind == "photo"]:
            photo = await deps.web.commons_photo(plan.photo_queries.get(r.ref) or plan.prompts.get(r.ref) or r.subject)
            if photo:
                data, media_type = prepare_image(photo.data, "photo")
                await _store_image(deps, job, (key, shared), r, unique[(r.kind, normalize_subject(r.subject))], data,
                                   media_type, None, 1, Review(ok=True), 1, plan,
                                   attribution={"author": photo.author, "license": photo.license,
                                                "source_url": photo.source_url, "credit": photo.credit})
                todo.remove(r)
        if not todo:
            async with deps.engine.begin() as conn:
                await _succeed(conn, job)
            return
    references = []
    if series["cover_key"]:
        try:
            references = [await in_pixels(reference_image, await deps.storage.download(series["cover_key"]))]
        except Exception:  # the cover is a style anchor, not a requirement
            log.warning("cover %s unavailable as reference", series["cover_key"])
    from app.casting import cast_sheets, complete_sheets  # casting imports this module

    cast = _json(series["cast"]) or []
    if any(not c.get("sheet_key") for c in cast):  # a preview: the cover's faces
        cast, _ = await complete_sheets(deps, job["series_id"], design)
    character_sheets = await cast_sheets(deps, cast)  # the guide the same on every page
    references += character_sheets
    house = await style_references(deps.engine, deps.storage, design.house_style if design else None)

    feedback: dict[str, str] = {}
    for round_ in range(2):  # paint, then repaint only what failed, all together
        failed: list[ImageRequest] = []

        async def paint(sheet):
            note = "; ".join(f"{r.ref}: {feedback[r.ref]}" for r in sheet.requests if r.ref in feedback) or None
            # Worksheet pictures are shared by every tome, so they never borrow this tome's cover style.
            colour = sheet.family not in ("icon", "line")
            prompt = sheet_prompt(sheet, plan, design, note, sheets=len(character_sheets))
            if colour and house:
                prompt += f" The last attached image is a style reference. {STYLE_NOTE}"
            image = await deps.images.generate(prompt,
                                               references=[] if sheet.family == "icon" else
                                               references + (house if colour else []),
                                               aspect_ratio=sheet.aspect,
                                               resolution="1K" if preview else sheet.resolution)
            panels, seen = await in_pixels(_cut_sheet, image.data, sheet, design)
            image = replace(image, data=b"")  # only its model and cost are needed from here: free the 4K painting
            reviews = await _review_sheet(deps, seen, panels, sheet)
            last_round = round_ == 1
            for r, (data, media_type), review in zip(sheet.requests, panels, reviews):
                if review.ok or last_round:
                    await _store_image(deps, job, (key, shared), r, unique[(r.kind, normalize_subject(r.subject))], data,
                                       media_type, image, len(sheet.requests), review, round_ + 1, plan,
                                       draft=preview, library=library, topic=topic_norm)
                else:
                    failed.append(r)
                    feedback[r.ref] = review.issues or "did not match the request"

        # Sheets are independent: paint them side by side (at most 12 per tome, see MAX_IMAGES_PER_TOME).
        await asyncio.gather(*(paint(sheet) for sheet in plan_sheets(todo)))
        if not failed:
            break
        todo = failed
    async with deps.engine.begin() as conn:
        await _succeed(conn, job)


async def _free_pictures(deps: Deps, job: dict, series, design, unique: dict) -> None:
    """The preview's pictures at no cost. The Art director (text only) writes English prompts; then for each
    subject the Finder looks for an openly licensed picture and, failing that, the free Illustrator paints it.
    Whatever they bring joins the free library. A subject neither can serve stays as an empty frame."""
    todo = [group[0] for group in unique.values()]
    try:
        directed = await art_director(deps.llm, _brief(series, None), series["title"] or series["topic"], design,
                                      (_json(series["cover"]) or {}).get("concept"), todo)
        plan = directed.value
        await _log_attempts(deps.engine, job, "art", directed.attempts)
    except AgentFailed as exc:
        await _log_attempts(deps.engine, job, "art", exc.attempts)
        plan = ArtPlan(style="Simple clean children's book pictures.")

    async def one(r: ImageRequest) -> None:
        prompt = plan.prompts.get(r.ref) or r.subject
        query = plan.photo_queries.get(r.ref) or " ".join(prompt.split(",")[0].split()[:6])
        found = image = None
        if r.kind == "photo" and deps.web is not None:  # a real photo beats a painted one
            found = await deps.web.commons_photo(query)
        if found is None and deps.free_images is not None:  # fast (~5 s) and on topic: the Illustrator first
            try:
                image = await deps.free_images.generate(f"{FREE_STYLE_PROMPT.get(r.kind, '')}{prompt}. {plan.style}",
                                                        aspect_ratio=ASPECT.get(r.size, "3:4"))
            except UpstreamError as exc:
                log.warning("free picture failed for %s: %s", r.ref, exc)
        if found is None and image is None and r.kind != "icon" and deps.finder is not None:
            try:  # the web index is slow and rarely on topic: a fallback with a time limit
                found = await asyncio.wait_for(
                    deps.finder.find(query, r.kind, accept=lambda data, item: _named(deps, item, r)), FINDER_SECONDS)
            except TimeoutError:
                log.warning("finder gave up on %s", r.ref)
        if found is None and image is None:
            return
        data, media_type = prepare_image(found.data if found else image.data, r.kind)
        attribution = {"author": found.author, "license": found.license, "source_url": found.source_url,
                       "credit": f"{found.author}, {found.license}"} if found else None
        await _store_image(deps, job, (FREE_STYLE, FREE_STYLE), r, unique[(r.kind, normalize_subject(r.subject))],
                           data, media_type, image, 1, Review(ok=True), 1, plan, attribution=attribution,
                           style_key=FREE_STYLE, source="openverse" if found else None)

    await asyncio.gather(*(one(r) for r in todo))
    async with deps.engine.begin() as conn:
        await _succeed(conn, job)


async def _named(deps: Deps, item: dict, r: ImageRequest) -> bool:
    """The free Reviewer: DeepSeek judges a found picture by its title and tags, so the preview never pays a vision
    model (OpenRouter is for paid tomes only). Without a title or tags there is nothing to judge: it is skipped."""
    title = (item.get("title") or "").strip()
    tags = [t.get("name", "") for t in item.get("tags") or [] if isinstance(t, dict) and t.get("name")]
    if not title and not tags:
        return False
    try:
        return (await picture_match(deps.llm, r.subject, title, tags)).value.matches
    except (AgentFailed, UpstreamError, UpstreamAuthError):
        return False


FINDER_SECONDS = 30
MAX_FREE_PICTURES = 8  # a two-page sample rarely needs more; worksheet words beyond it stay as text
FREE_STYLE_PROMPT = {
    "line_art": "Black and white colouring page for children, clean thick outlines, pure white background, "
                "no shading, no grey, no text. ",
    "icon": "Simple flat icon for a children's worksheet, white background, no text. ",
    "colour": "Children's book illustration, no text, no letters. ",
    "photo": "Realistic photo, no text. ",
}


async def _review_sheet(deps: Deps, sheet_image: bytes, panels: list[tuple[bytes, str]], sheet) -> list[Review]:
    """Deterministic checks per panel, then one vision call for the whole sheet."""
    checks = []
    for data, _ in panels:
        coverage = line_art_coverage(data) if sheet.family in ("line", "icon") else None
        if coverage is not None and coverage < 0.005:
            checks.append(Review(ok=False, issues="the panel came out blank"))
        elif coverage is not None and coverage > (0.3 if sheet.family == "line" else 0.5):  # silhouettes
            checks.append(Review(ok=False, issues="too much solid black, use outlines only"))
        else:
            checks.append(None)
    if deps.vision is None:
        return [c or Review(ok=True) for c in checks]
    try:
        seen = await deps.vision.review_sheet(sheet_image, [r.check or r.subject for r in sheet.requests],
                                              kind=sheet.requests[0].kind)
    except (UpstreamError, UpstreamAuthError) as exc:  # a reviewer outage must not block the tome
        log.warning("image review skipped: %s", exc)
        seen = [Review(ok=True, issues="sin revisar") for _ in sheet.requests]
    # Only hard failures earn a repaint: text in the picture, the wrong subject, a fact drawn wrong (three horns on
    # a triceratops), a visible AI defect (extra fingers, fused bodies), or a deterministic check.
    return [replace(c or (v if v.has_text or not v.matches_subject or v.defect or v.fact_wrong
                          else Review(ok=True, issues=v.issues)),
                    cost_usd=v.cost_usd) for c, v in zip(checks, seen)]


async def _store_image(deps, job, keys, request, group, data, media_type, image, share, review, attempts, plan,
                       attribution=None, style_key=None, source=None, draft=False, library=False, topic=None):
    prompt = plan.prompts.get(request.ref) or request.subject
    generic = not any(c.name.lower() in f"{prompt} {request.subject}".lower() for c in plan.characters)
    key = style_key or (ICON_LIBRARY if request.kind == "icon" else keys[1] if request.kind == "line_art" and generic
                        else keys[0])
    if request.kind in ("line_art", "icon") and media_type == "image/png":
        svg = await asyncio.to_thread(vectorize, data)
        if svg:
            data, media_type = svg, "image/svg+xml"
    asset_id = uuid.uuid4()
    storage_key = f"{asset_id}.{EXTENSION.get(media_type, 'jpg')}"
    await deps.storage.upload(storage_key, data, media_type, bucket="images")
    async with deps.engine.begin() as conn:
        await conn.execute(text(
            """insert into public.assets (id, kind, subject, subject_norm, style_key, storage_key, media_type, model,
                                          cost_usd, review, created_by, use_count, attribution, series_id,
                                          draft, library, aspect, topic_norm)
               values (:id, :k, :subj, :n, :st, :key, :mt, :model, :cost, cast(:review as jsonb), :u, :uses,
                       cast(:attr as jsonb), :s, :draft, :lib, :aspect, :topic)"""
        ), {"id": asset_id, "k": request.kind, "subj": request.subject, "n": normalize_subject(request.subject),
            "st": key, "key": storage_key, "mt": media_type, "model": image.model if image else source or "wikimedia-commons",
            "u": job["user_id"], "s": job["series_id"], "uses": len(group),
            "draft": draft, "lib": library and request.kind in ("illustration", "line_art"),
            "aspect": ASPECT.get(request.size, "3:4"), "topic": topic,
            "cost": ((image.cost_usd or 0) / share) if image else 0,
            "attr": json.dumps(attribution) if attribution else None,
            "review": json.dumps({"ok": review.ok, "has_text": review.has_text, "issues": review.issues,
                                  "cost_usd": review.cost_usd,
                                  "attempts": attempts, "prompt": plan.prompts.get(request.ref)})})
        for r in group:  # every block in the tome that asked for this same subject
            await _attach_image(conn, r.lesson_id, r.block_id, asset_id, r.word)


async def _attach_image(conn, lesson_id: str, block_id: str, asset_id, word: str | None = None) -> None:
    # Row lock: the section may be rewritten meanwhile; we patch whatever content is current.
    content = _json((await conn.execute(text("select content_json from public.lessons where id = :l for update"),
                                        {"l": lesson_id})).scalar_one_or_none())
    for block in (content or {}).get("blocks", []):
        if block["id"] == block_id:
            if word:
                block.setdefault("pictures", {})[word] = str(asset_id)
            else:
                block["asset_id"] = str(asset_id)
            await conn.execute(text(
                """update public.lessons set content_json = cast(:c as jsonb), content_version = content_version + 1
                    where id = :l"""), {"l": lesson_id, "c": json.dumps(content)})
            return


TEXT_FIELDS = ("narration", "question", "answer", "notes", "find")


async def _rewrite_text(deps: Deps, job: dict) -> None:
    """Reescribir el texto: the plates' words rewritten over the pictures the tome already has. If it can't be done
    the copy keeps the original text and asks for attention; nothing is painted."""
    from app.agents import rewriter

    async with deps.engine.connect() as conn:
        series = await _series(conn, job["series_id"])
        lessons = (await conn.execute(text(
            "select id, content_json from public.lessons where series_id = :s order by position"),
            {"s": job["series_id"]})).mappings().all()
    contents = {row["id"]: _json(row["content_json"]) or {"blocks": []} for row in lessons}
    # Block ids repeat across sections (each starts at b1): a page is known by its section and its block.
    pages = [{"id": f"{n}:{b['id']}", "escena": b.get("subject", ""), **{f: b[f] for f in TEXT_FIELDS if b.get(f)}}
             for n, c in enumerate(contents.values(), 1) for b in c.get("blocks", []) if b.get("size") == "plate"]
    try:
        result = await rewriter(deps.llm, _brief(series, None), series["title"] or series["topic"], pages,
                                job["payload"]["changes"], _json(series["cast"]),
                                (_json(series["plan"]) or {}).get("teaches", ""))
    except Exception as exc:
        retry = isinstance(exc, UpstreamError) and job["attempts"] < job["max_attempts"]
        if not retry and not isinstance(exc, UpstreamAuthError):
            if isinstance(exc, AgentFailed):
                await _log_attempts(deps.engine, job, "rewriter", exc.attempts)
            async with deps.engine.begin() as conn:
                await conn.execute(text("update public.series set status = 'needs_attention' where id = :s"),
                                   {"s": job["series_id"]})
        raise
    new = {p.id: p for p in result.value.pages}
    for n, content in enumerate(contents.values(), 1):
        for b in content.get("blocks", []):
            page = new.get(f"{n}:{b.get('id')}")
            if page is None:
                continue
            for f in TEXT_FIELDS:  # only the fields the page had: a story page doesn't turn into a quiz
                value = getattr(page, f)
                if b.get(f) and value:
                    b[f] = value
    async with deps.engine.begin() as conn:
        await _insert_logs(conn, job, "rewriter", result.attempts)
        for lesson_id, content in contents.items():
            await conn.execute(text("update public.lessons set content_json = cast(:c as jsonb) where id = :id"),
                               {"id": lesson_id, "c": json.dumps(content)})
        await conn.execute(text("update public.series set status = 'ready' where id = :s"), {"s": job["series_id"]})
        await _succeed(conn, job)


async def _character(deps: Deps, job: dict) -> None:
    from app.casting import make_character  # casting imports this module

    await make_character(deps, job)


async def _style(deps: Deps, job: dict) -> None:
    """Style library: sample the user's reference file, let one vision call pick the best pages and read their
    style, and turn that into a Design (app.styles)."""
    style_id = job["payload"]["style_id"]
    async with deps.engine.connect() as conn:
        style = (await conn.execute(text("select * from public.styles where id = :id and user_id = :u"),
                                    {"id": style_id, "u": job["user_id"]})).mappings().one_or_none()
    if style is None:  # deleted meanwhile
        async with deps.engine.begin() as conn:
            await _succeed(conn, job)
        return
    if deps.vision is None:
        raise JobFailed("not_configured", "Falta OPENROUTER_API_KEY para analizar estilos.")
    try:
        data = await deps.storage.download_private(style["source_key"], bucket="references")
        pages = await asyncio.to_thread(sample_pages, data, style["source_type"])
    except Exception as exc:  # a broken or missing upload will not get better on retry
        log.warning("style %s unreadable: %s", style_id, exc)
        raise JobFailed("unreadable", "No pudimos leer el archivo. Sube un PDF o una imagen válidos.") from exc
    raw, cost = await deps.vision.analyze_style(await asyncio.to_thread(contact_sheet, pages), len(pages))
    spec = read_spec(raw, len(pages))
    best = [pages[i - 1] for i in spec.best_pages] or pages[:3]
    keys = []
    for n, page in enumerate(best, 1):  # previews for the library page, private like the upload
        key = f"{job['user_id']}/{style_id}/best-{n}.jpg"
        await deps.storage.upload(key, page, "image/jpeg", bucket="references")
        keys.append(key)
    design = theme_from_spec(spec, name=style["name"], style_id=str(style_id))
    async with deps.engine.begin() as conn:
        await conn.execute(text(
            """update public.styles set status = 'ready', spec = cast(:spec as jsonb), design = cast(:d as jsonb),
                      pages = cast(:p as jsonb), error = null where id = :id"""),
            {"id": style_id, "spec": json.dumps({**spec.model_dump(), "cost_usd": cost}),
             "d": design.model_dump_json(), "p": json.dumps(keys)})
        await _succeed(conn, job)


async def _identity(deps: Deps, job: dict) -> None:
    """Mis identidades: the Brand strategist proposes three editorial lines, the Identity designer gives each a
    visual system, and the Brand guard (app.identity) keeps them printable and unlike anything already in use."""
    identity_id = job["payload"]["identity_id"]
    async with deps.engine.connect() as conn:
        row = (await conn.execute(text("select brief from public.identities where id = :id and user_id = :u"),
                                  {"id": identity_id, "u": job["user_id"]})).mappings().one_or_none()
        if row is None:  # deleted meanwhile
            mine, popular, hint = [], [], None
        else:
            mine = [Design.model_validate(_json(d)) for d in (await conn.execute(text(
                """select design from public.identities where user_id = :u and status = 'ready' and id <> :id"""),
                {"u": job["user_id"], "id": identity_id})).scalars()]
            # Other users' lines, as bare look combinations only: no names, no briefs.
            popular = [Design.model_validate(_json(d)) for d in (await conn.execute(text(
                """select (array_agg(design))[1] from public.identities where status = 'ready' and user_id <> :u
                    group by design->>'theme', design->>'illustration', design->>'cover_layout', design->>'head_font'
                   having count(*) >= 2 order by count(*) desc limit 12"""), {"u": job["user_id"]})).scalars()]
            brief = _json(row["brief"])
            hint = None
            if brief.get("style_id"):
                spec = (await conn.execute(text(
                    "select spec from public.styles where id = :id and user_id = :u and status = 'ready'"),
                    {"id": brief["style_id"], "u": job["user_id"]})).scalar_one_or_none()
                spec = _json(spec) or {}
                hint = "; ".join(filter(None, [spec.get("suits"), *spec.get("traits", [])[:4]])) or None
    if row is None:
        async with deps.engine.begin() as conn:
            await _succeed(conn, job)
        return
    text_brief = "\n".join(filter(None, [
        f"Qué publica: {brief['about']}", f"Público: {brief.get('audience') or 'variado'}",
        f"Personalidad deseada: {brief['personality']}" if brief.get("personality") else None,
        f"Idioma: {brief.get('language', 'es')}"]))
    try:
        strategy = await brand_strategist(deps.llm, text_brief, [describe(d) for d in mine])
    except AgentFailed as exc:
        await _log_attempts(deps.engine, job, "brand", exc.attempts)
        raise
    await _log_attempts(deps.engine, job, "brand", strategy.attempts)
    try:
        styled = await identity_designer(deps.llm, strategy.value, [describe(d) for d in [*mine, *popular]], hint)
    except AgentFailed as exc:
        await _log_attempts(deps.engine, job, "identity", exc.attempts)
        raise
    looks = guard(styled.value.looks, {look_key(d) for d in [*mine, *popular]})
    candidates = []
    for look, direction in zip(looks, strategy.value.directions):
        brand = Brand.model_validate(direction.model_dump(exclude={"visual_idea"}))
        brand.initials = (brand.initials or initials(brand.name))[:3]
        candidates.append(look.model_copy(update={"brand": brand, "identity_id": str(identity_id),
                                                  "rationale": direction.visual_idea or look.rationale}).model_dump())
    async with deps.engine.begin() as conn:
        await _insert_logs(conn, job, "identity", styled.attempts)
        await conn.execute(text(
            """update public.identities set status = 'choosing', candidates = cast(:c as jsonb), error = null
                where id = :id"""), {"id": identity_id, "c": json.dumps(candidates)})
        await _succeed(conn, job)


async def _pdf_export(deps: Deps, job: dict) -> None:
    from app.exports import run_export  # WeasyPrint is heavy; only load it when exporting

    await run_export(deps, job)


# ---------------------------------------------------------------------------
# Queue state transitions
# ---------------------------------------------------------------------------


async def _lock_series(conn, job: dict) -> None:
    # Serializes parallel section saves so refresh_series_status counts every committed lesson;
    # without it the last two writers can each miss the other and leave the tome "generating".
    await conn.execute(text("select 1 from public.series where id = :s for update"), {"s": job["series_id"]})


async def _succeed(conn, job: dict) -> None:
    await conn.execute(text(
        """update public.generation_jobs set status = 'succeeded', finished_at = now(), error = null,
                  locked_at = null, locked_by = null where id = :j"""), {"j": job["id"]})


async def _requeue(engine: AsyncEngine, job: dict, delay: float, count_attempt: bool = True) -> None:
    async with engine.begin() as conn:
        await conn.execute(text(
            """update public.generation_jobs
                  set status = 'queued', run_after = now() + make_interval(secs => :d),
                      attempts = attempts - :undo, locked_at = null, locked_by = null where id = :j"""
        ), {"j": job["id"], "d": delay, "undo": 0 if count_attempt else 1})
        if job["kind"] == "lesson":
            await conn.execute(text("update public.lessons set status = 'queued' where id = :l"),
                               {"l": job["lesson_id"]})


async def _fail(engine: AsyncEngine, job: dict, code: str, message: str) -> None:
    error = json.dumps({"code": code, "message": message})
    async with engine.begin() as conn:
        await credits.refund_job(conn, job["id"])  # the user pays for results, not for our failures
        await conn.execute(text(
            """update public.generation_jobs set status = 'failed', finished_at = now(), error = cast(:e as jsonb),
                      locked_at = null, locked_by = null where id = :j"""), {"j": job["id"], "e": error})
        if job["kind"] == "outline":  # a failed extension leaves the tome as it was, its sections written
            await conn.execute(text("update public.series set status = :st where id = :s"),
                               {"s": job["series_id"],
                                "st": "outline_ready" if job["payload"].get("extend") else "outline_failed"})
        elif job["kind"] == "lesson":
            await _lock_series(conn, job)
            await conn.execute(text(
                "update public.lessons set status = 'failed', last_error = cast(:e as jsonb) where id = :l"
            ), {"l": job["lesson_id"], "e": error})
            await conn.execute(text("select public.refresh_series_status(:s)"), {"s": job["series_id"]})
        elif job["kind"] == "cover" and job["payload"].get("preview_lessons"):  # the preview is written anyway
            await _queue_preview(conn, job)
        elif job["kind"] == "character":
            await conn.execute(text("update public.characters set status = 'failed', error = :m where id = :id"),
                               {"id": job["payload"].get("character_id"), "m": message[:300]})
        elif job["kind"] == "pdf_export":
            await conn.execute(text(
                "update public.exports set status = 'failed', finished_at = now() where job_id = :j"
            ), {"j": job["id"]})
        elif job["kind"] == "style":
            await conn.execute(text("update public.styles set status = 'failed', error = :m where id = :id"),
                               {"id": job["payload"]["style_id"], "m": message})
        elif job["kind"] == "identity":
            await conn.execute(text("update public.identities set status = 'failed', error = :m where id = :id"),
                               {"id": job["payload"]["identity_id"], "m": message})


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


async def _series(conn, series_id):
    return (await conn.execute(text("select * from public.series where id = :s"), {"s": series_id})).mappings().one()


def _brief(series, stored: dict | None) -> Brief:
    facts = _facts(_json(series["research"]))
    brand = (_json(series["design"]) or {}).get("brand") or {}
    voice = f"«{brand['name']}»: {brand['voice']}" if brand.get("voice") else None
    if stored:
        return Brief(request=stored["request"], audience=stored["audience"], language=stored.get("language", "es"),
                     section_count=stored.get("section_count"), extra_instructions=stored.get("extra_instructions"),
                     page_count=stored.get("page_count"), facts=facts,
                     program=_program(_json(series["research"])), voice=voice,
                     format=stored.get("format", "auto"), brand_characters=stored.get("brand_characters", False))
    brief = Brief(request=series["topic"], audience=(_json(series["audience"]) or {}).get("label", ""),
                 language=series["language"], section_count=series["lesson_count"],
                 extra_instructions=series["extra_instructions"], page_count=series["page_target"], facts=facts,
                 voice=voice, brand_characters=(_json(series["plan"]) or {}).get("brand_characters", False))
    brief.program = _program(_json(series["research"]))
    return brief


def _json(value):
    return json.loads(value) if isinstance(value, str) else value


async def _log_attempts(engine, job, agent, attempts: list[Attempt]) -> None:
    async with engine.begin() as conn:
        await _insert_logs(conn, job, agent, attempts)


async def _insert_logs(conn, job, agent, attempts: list[Attempt]) -> None:
    for n, a in enumerate(attempts, 1):
        u = a.completion.usage or {}
        await conn.execute(text(
            """insert into public.generation_logs
                 (job_id, user_id, series_id, lesson_id, attempt, model, prompt_version, request_messages,
                  response_text, finish_reason, prompt_tokens, completion_tokens, prompt_cache_hit_tokens,
                  prompt_cache_miss_tokens, latency_ms, time_to_first_token_ms, outcome)
               values (:j, :u, :s, :l, :n, :model, :pv, cast(:req as jsonb), :resp, :fin, :pt, :ct, :hit, :miss,
                       :lat, :ttft, cast(:outcome as public.generation_outcome))"""
        ), {"j": job["id"], "u": job["user_id"], "s": job["series_id"], "l": job["lesson_id"], "n": n,
            "model": a.completion.model, "pv": PROMPT_VERSION[agent], "req": json.dumps(a.messages),
            "resp": a.completion.text, "fin": a.completion.finish_reason, "pt": u.get("prompt_tokens"),
            "ct": u.get("completion_tokens"), "hit": u.get("prompt_cache_hit_tokens"),
            "miss": u.get("prompt_cache_miss_tokens"), "lat": a.completion.latency_ms,
            "ttft": a.completion.time_to_first_token_ms, "outcome": a.outcome})
