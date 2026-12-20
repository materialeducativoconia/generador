"""OpenRouter image generation (POST /api/v1/images). Used by the cover agent."""

import asyncio
import base64
import ctypes
import json
import weakref
from collections.abc import Callable
from dataclasses import dataclass
from typing import TypeVar

import httpx

from app.llm import UpstreamAuthError, UpstreamError


@dataclass
class GeneratedImage:
    data: bytes
    media_type: str
    model: str
    cost_usd: float | None


class OpenRouterImages:
    def __init__(self, api_key: str, model: str, *, timeout: float = 180,
                 transport: httpx.AsyncBaseTransport | None = None, max_inflight: int = 1):
        self.api_key, self.model, self.timeout, self.transport = api_key, model, timeout, transport
        # A 4K answer is ~20 MB of base64 inside json, held several times while it is read: a dozen sheets
        # painted at once ran the worker out of memory. The rest wait their turn here.
        self.inflight = asyncio.Semaphore(max_inflight)

    async def generate(self, prompt: str, *, references: list[bytes] = (), aspect_ratio: str = "3:4",
                       resolution: str = "1K") -> GeneratedImage:
        body = {"model": self.model, "prompt": prompt, "aspect_ratio": aspect_ratio, "resolution": resolution}
        if references:
            body["input_references"] = [
                {"type": "image_url", "image_url": {"url": f"data:{_sniff(r)};base64,{base64.b64encode(r).decode()}"}}
                for r in references
            ]
        async with self.inflight:
            return await self._generate(body)

    async def _generate(self, body: dict) -> GeneratedImage:
        try:
            async with httpx.AsyncClient(timeout=self.timeout, transport=self.transport) as http:
                response = await http.post("https://openrouter.ai/api/v1/images", json=body, headers={
                    "Authorization": f"Bearer {self.api_key}", "X-Title": "Jelyx Docs"})
        except httpx.TimeoutException as exc:
            raise UpstreamError("timeout", "OpenRouter no respondió a tiempo.") from exc
        except httpx.HTTPError as exc:
            raise UpstreamError("upstream_unavailable", "No se pudo conectar con OpenRouter.") from exc
        if response.status_code in (401, 402, 403):
            raise UpstreamAuthError(f"OpenRouter {response.status_code}: {response.text[:300]}")
        if response.status_code == 429:
            raise UpstreamError("rate_limited", "OpenRouter limitó las peticiones.",
                                float(response.headers.get("retry-after", 0)) or None)
        if response.status_code >= 400:
            raise UpstreamError("upstream_unavailable", f"OpenRouter respondió {response.status_code}.")
        data, payload = _split_image(response.content)
        del response
        images = payload.get("data") or []
        if data is None:
            raise UpstreamError("upstream_unavailable", "OpenRouter no devolvió ninguna imagen.")
        media_type = images[0].get("media_type") if images and isinstance(images[0], dict) else None
        return GeneratedImage(data=data, media_type=media_type or _sniff(data), model=self.model,
                              cost_usd=(payload.get("usage") or {}).get("cost"))


_B64_KEY = b'"b64_json"'


def _split_image(body: bytes) -> tuple[bytes | None, dict]:
    """The picture and the rest of the answer. A 4K picture is ~40 MB of base64: parsed as json it would be held
    as bytes, then as a str, then decoded; cut out of the bytes it is decoded straight away (one copy less)."""
    at = body.find(_B64_KEY)
    if at < 0:
        return None, json.loads(body)
    start = body.index(b'"', body.index(b":", at + len(_B64_KEY))) + 1
    end = body.index(b'"', start)  # base64 has no quotes nor escapes
    try:
        data = base64.b64decode(memoryview(body)[start:end], validate=True) if end > start else None
    except ValueError:  # escaped slashes or anything unusual: the plain way
        payload = json.loads(body)
        b64 = ((payload.get("data") or [{}])[0] or {}).get("b64_json")
        return (base64.b64decode(b64) if b64 else None), payload
    return data, json.loads(body[:start] + body[end:])


T = TypeVar("T")
_PIXEL_SLOTS: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore]" = weakref.WeakKeyDictionary()


def pixel_slot() -> asyncio.Semaphore:
    """One heavy picture or PDF at a time in this process (the instance has 512 MB): a 4K painting is ~50 MB once
    decoded and more while it is cut and finished; WeasyPrint laying out an illustrated tome takes more still."""
    loop = asyncio.get_running_loop()
    return _PIXEL_SLOTS.setdefault(loop, asyncio.Semaphore(1))


def trim_memory() -> None:
    """Gives freed heap back to the system. Pillow and WeasyPrint free big blocks in worker threads, and glibc keeps
    them in its arenas: without this the process only grows, until a painting tips it over its memory limit."""
    try:
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except (OSError, AttributeError):  # not glibc (macOS, musl): nothing to trim
        pass


def _then_trim(fn: Callable[..., T], *args) -> T:
    try:
        return fn(*args)
    finally:
        trim_memory()


async def in_pixels(fn: Callable[..., T], *args) -> T:
    """Pillow work on a painted picture, off the event loop so the job's heartbeat keeps beating, and one at a time
    (see pixel_slot) so they never pile up in memory."""
    async with pixel_slot():
        return await asyncio.to_thread(_then_trim, fn, *args)


def _sniff(data: bytes) -> str:
    if data.startswith(b"\x89PNG"):
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return "image/jpeg"
