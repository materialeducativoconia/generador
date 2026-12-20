"""OpenRouter image generation (POST /api/v1/images). Used by the cover agent."""

import asyncio
import base64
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
                 transport: httpx.AsyncBaseTransport | None = None, max_inflight: int = 2):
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
        payload = json.loads(response.content)  # from the bytes: response.json() first copies them into a str
        del response
        images = payload.get("data") or []
        if not images or not images[0].get("b64_json"):
            raise UpstreamError("upstream_unavailable", "OpenRouter no devolvió ninguna imagen.")
        media_type, cost = images[0].get("media_type"), (payload.get("usage") or {}).get("cost")
        data = base64.b64decode(images[0].pop("b64_json"))
        del payload, images
        return GeneratedImage(data=data, media_type=media_type or _sniff(data), model=self.model, cost_usd=cost)


T = TypeVar("T")
_PIXEL_SLOTS: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore]" = weakref.WeakKeyDictionary()


async def in_pixels(fn: Callable[..., T], *args) -> T:
    """Pillow work on a painted picture (a 4K page is ~50 MB once decoded, more while it is cut and finished), off
    the event loop so the job's heartbeat keeps beating, and one picture at a time so they never pile up in memory."""
    loop = asyncio.get_running_loop()
    slot = _PIXEL_SLOTS.setdefault(loop, asyncio.Semaphore(1))
    async with slot:
        return await asyncio.to_thread(fn, *args)


def _sniff(data: bytes) -> str:
    if data.startswith(b"\x89PNG"):
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return "image/jpeg"
