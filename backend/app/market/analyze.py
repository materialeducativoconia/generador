"""Reads a file a teacher uploaded: its pages become the cover and the watermarked samples, its words feed the
model that fills the listing, and a quick review holds what looks copied or not hers to sell."""

import io
import re
from pathlib import Path
from typing import Literal

from PIL import Image, ImageDraw, ImageFont
from pydantic import BaseModel, Field

from app.agents import AgentResult, _json_call
from app.llm import LLM

FONT = Path(__file__).resolve().parent.parent / "assets" / "fonts" / "Andika-Bold.ttf"
PREVIEW_PAGES = 3
MAX_TEXT = 7000
ACCENTS = {"violet": ((233, 229, 255), (124, 108, 255)), "coral": ((255, 230, 222), (255, 138, 107)),
           "mint": ((220, 247, 239), (61, 214, 181)), "sky": ((227, 246, 255), (79, 166, 235)),
           "sun": ((255, 244, 214), (240, 170, 40)), "rose": ((255, 228, 238), (232, 98, 150))}
RESOURCE_TYPES = ("worksheet", "presentation", "planning", "game", "reading", "assessment", "flashcards",
                  "coloring", "bundle", "other")

# Words that say the file is someone else's or not for resale. Any of them holds the listing for a person.
RED_FLAGS = [
    (r"teachers\s*pay\s*teachers|teacherspayteachers|\btpt\b", "Menciona Teachers Pay Teachers"),
    (r"personal\s+use\s+only|for\s+personal\s+use|solo\s+(para\s+)?uso\s+personal|uso\s+personal\s+(únicamente|unicamente)",
     "Dice que es solo para uso personal"),
    (r"prohibid[ao]\s+su\s+(venta|reventa|comercializaci[oó]n)|no\s+se\s+permite\s+(la\s+)?(venta|reventa)|"
     r"do\s+not\s+(sell|resell|redistribute)", "Prohíbe su venta"),
    (r"made\s+with\s+canva\s+free|plantilla\s+de\s+canva|canva\.com/p/", "Parece una plantilla de Canva"),
    (r"editorial\s+(santillana|sm|castillo|trillas|anaya|edelvives)|\bsep\b.*libro\s+de\s+texto\s+gratuito|"
     r"conaliteg", "Parece un libro de una editorial o de la SEP"),
]


class Review(BaseModel):
    verdict: Literal["ok", "hold"] = "ok"
    reasons: list[str] = Field(default_factory=list)


class Listing(BaseModel):
    title: str = Field(max_length=120)
    description: str = Field(max_length=1500)
    grades: list[str] = Field(default_factory=list, max_length=6)
    subjects: list[str] = Field(default_factory=list, max_length=4)
    resource_type: str = "worksheet"
    language: str = "es"
    price: float = 0  # in the shop's currency, whole units
    other_author: bool = False  # the file names an author, publisher or store that isn't the teacher
    other_author_name: str = ""


LISTING_SYSTEM = """Eres el editor de Jelyx Market, un marketplace donde maestras venden su propio material
educativo digital. Recibes el texto de las primeras páginas de un archivo que una maestra acaba de subir, el nombre
del archivo y el nombre de su tienda. Escribe la ficha del producto como la escribiría una maestra experta para
otras maestras: concreta, cálida y útil, sin exagerar ni inventar lo que el archivo no trae.

Responde solo con json:
{
 "title": "título claro de 4 a 10 palabras: qué es y para qué (p. ej. «Fichas de sílabas trabadas bl, br, cl»)",
 "description": "2 o 3 párrafos cortos separados por \\n\\n: qué incluye (número de páginas o actividades si se ve), cómo se usa en clase y para quién. Sin emojis ni mayúsculas sostenidas.",
 "grades": ["grados o niveles, p. ej. «1.º primaria», «Preescolar», «2.º ESO»"],
 "subjects": ["1 a 3 materias, p. ej. «Lectoescritura», «Matemáticas», «Ciencias»"],
 "resource_type": "uno de: worksheet, presentation, planning, game, reading, assessment, flashcards, coloring, bundle, other",
 "language": "es | en | pt | ca",
 "price": precio sugerido en la moneda indicada (número; 0 si el archivo dice que es gratis),
 "other_author": true si el texto dice que la obra es de otra autora, editorial o tienda distinta de la tienda indicada (un copyright, «elaborado por», una marca de agua de otra tienda); false si no o si coincide,
 "other_author_name": "ese nombre, o vacío"
}

Precio de referencia: material de 5 a 15 páginas ≈ 49 a 89 MXN (3 a 5 EUR o USD); 20 a 60 páginas ≈ 89 a 149 MXN
(5 a 8); planeaciones o paquetes grandes ≈ 149 a 299 MXN (8 a 15)."""


def read_pdf(data: bytes) -> tuple[int, str, bytes, list[bytes]]:
    """Page count, the text of the first pages, the cover (page 1) and the watermarked sample pages."""
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(data)
    count = len(pdf)
    words = []
    for i in range(min(count, 8)):
        page = pdf[i]
        words.append(page.get_textpage().get_text_range())
        if sum(map(len, words)) > MAX_TEXT:
            break
    cover = _jpeg(_render(pdf[0], 1100))
    picks = _sample_pages(count)
    previews = [_jpeg(watermark(_render(pdf[i], 900))) for i in picks]
    return count, " ".join(words)[:MAX_TEXT], cover, previews


def _sample_pages(count: int) -> list[int]:
    """Pages 2 to 4 when there are enough; a one-page file shows its only page, marked."""
    if count <= 1:
        return [0]
    return list(range(1, min(count, PREVIEW_PAGES + 1)))


def _render(page, width: int) -> Image.Image:
    scale = width / page.get_width()
    return page.render(scale=scale).to_pil().convert("RGB")


def _jpeg(image: Image.Image, quality: int = 82) -> bytes:
    out = io.BytesIO()
    image.save(out, "JPEG", quality=quality, optimize=True, progressive=True)
    return out.getvalue()


def watermark(image: Image.Image) -> Image.Image:
    """«MUESTRA» across the page, diagonal and repeated, so a sample can't be printed and used."""
    w, h = image.size
    layer = Image.new("RGBA", (w * 2, h * 2), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    font = ImageFont.truetype(str(FONT), max(28, w // 9))
    step_x, step_y = int(w * 0.75), int(h * 0.22)
    for row, y in enumerate(range(0, h * 2, step_y)):
        for x in range(-step_x if row % 2 else 0, w * 2, step_x):
            draw.text((x, y), "MUESTRA", font=font, fill=(91, 76, 240, 70))
    layer = layer.rotate(28, resample=Image.BICUBIC)
    layer = layer.crop((w // 2, h // 2, w // 2 + w, h // 2 + h))
    marked = Image.alpha_composite(image.convert("RGBA"), layer)
    band = ImageDraw.Draw(marked)
    small = ImageFont.truetype(str(FONT), max(14, w // 48))
    band.rectangle((0, h - max(30, h // 28), w, h), fill=(255, 255, 255, 235))
    band.text((w / 2, h - max(15, h // 56)), "Muestra · market.jelyx.app", font=small, fill=(107, 104, 100, 255),
              anchor="mm")
    return marked.convert("RGB")


def text_cover(title: str, shop: str, accent: str = "violet", label: str = "") -> bytes:
    """The cover of a file we can't draw (a presentation, a ZIP): its title on the shop's colours."""
    light, strong = ACCENTS.get(accent, ACCENTS["violet"])
    w, h = 900, 1200
    image = Image.new("RGB", (w, h), light)
    draw = ImageDraw.Draw(image)
    for y in range(h):  # a soft vertical wash towards the accent
        t = y / h * 0.35
        draw.line([(0, y), (w, y)], fill=tuple(round(a + (b - a) * t) for a, b in zip(light, strong)))
    font = ImageFont.truetype(str(FONT), 82)
    lines = _wrap(draw, title or "Material educativo", font, w - 160)
    y = 260
    for line in lines[:5]:
        draw.text((80, y), line, font=font, fill=(12, 10, 9))
        y += 100
    small = ImageFont.truetype(str(FONT), 34)
    if label:
        draw.rounded_rectangle((80, 150, 80 + draw.textlength(label, font=small) + 40, 205), 28, fill=(255, 255, 255))
        draw.text((100, 158), label, font=small, fill=strong)
    draw.text((80, h - 120), shop, font=small, fill=(12, 10, 9))
    return _jpeg(image)


def _wrap(draw, text: str, font, width: int) -> list[str]:
    lines, line = [], ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if draw.textlength(trial, font=font) <= width:
            line = trial
        else:
            if line:
                lines.append(line)
            line = word
    return [*lines, line] if line else lines


def name_from_file(file_name: str) -> str:
    stem = Path(file_name).stem
    stem = re.sub(r"[_\-.]+", " ", stem)
    stem = re.sub(r"\s+", " ", stem).strip()
    return stem[:1].upper() + stem[1:] if stem else "Material educativo"


def red_flags(words: str) -> list[str]:
    found = []
    for pattern, reason in RED_FLAGS:
        if re.search(pattern, words, re.IGNORECASE):
            found.append(reason)
    return found


def review(words: str, listing: Listing | None, shop_name: str, duplicate_of: str | None) -> Review:
    reasons = red_flags(words)
    if listing and listing.other_author and listing.other_author_name:
        name = listing.other_author_name.strip()
        if name and name.lower() not in shop_name.lower() and shop_name.lower() not in name.lower():
            reasons.append(f"El archivo lo firma otra persona o tienda: «{name[:80]}»")
    if duplicate_of:
        reasons.append(f"El mismo archivo ya está a la venta en la tienda @{duplicate_of}")
    return Review(verdict="hold" if reasons else "ok", reasons=reasons)


async def describe(llm: LLM, *, file_name: str, words: str, shop_name: str, currency: str,
                   page_count: int | None) -> AgentResult[Listing]:
    pages = f"Páginas: {page_count}\n" if page_count else ""
    messages = [{"role": "system", "content": LISTING_SYSTEM},
                {"role": "user", "content": f"Tienda: {shop_name}\nMoneda: {currency.upper()}\nArchivo: {file_name}\n"
                                            f"{pages}\nTexto de las primeras páginas:\n{words or '(sin texto)'}"}]
    result = await _json_call(llm, messages, Listing, temperature=0.4, max_tokens=1800)
    listing = result.value
    if listing.resource_type not in RESOURCE_TYPES:
        listing.resource_type = "other"
    return result
