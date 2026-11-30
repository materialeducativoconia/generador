"""Market's transactional mail (Resend). Without RESEND_API_KEY the mail is only logged: the buyer still downloads
from the thank-you page, and /descargas can send it again once mail is set up."""

import html
import logging

import httpx

log = logging.getLogger("market.mail")


class Mailer:
    def __init__(self, api_key: str, sender: str):
        self.api_key = api_key
        self.sender = sender

    async def send(self, to: str, subject: str, body_html: str) -> bool:
        if not self.api_key:
            log.info("mail not configured; would send %r to %s", subject, to)
            return False
        async with httpx.AsyncClient(timeout=15) as http:
            response = await http.post("https://api.resend.com/emails",
                                       headers={"Authorization": f"Bearer {self.api_key}"},
                                       json={"from": self.sender, "to": [to], "subject": subject, "html": body_html})
        if response.status_code >= 300:
            log.warning("resend refused mail to %s: %s %s", to, response.status_code, response.text[:300])
            return False
        return True


def _layout(title: str, inner: str) -> str:
    return f"""<!doctype html><html><body style="margin:0;background:#f7f7f6;font-family:-apple-system,Segoe UI,
Helvetica,Arial,sans-serif;color:#0c0a09"><div style="max-width:520px;margin:0 auto;padding:32px 20px">
<p style="font-weight:700;letter-spacing:-.02em;font-size:18px;margin:0 0 20px">jelyx <span style="color:#5b4cf0">market</span></p>
<div style="background:#fff;border:1px solid #e7e5e2;border-radius:16px;padding:24px">
<h1 style="font-size:20px;letter-spacing:-.02em;margin:0 0 12px">{html.escape(title)}</h1>{inner}</div>
<p style="font-size:12px;color:#a8a5a0;margin-top:18px">Jelyx Market · market.jelyx.app</p></div></body></html>"""


def _button(url: str, label: str) -> str:
    return (f'<a href="{html.escape(url)}" style="display:inline-block;background:#0c0a09;color:#fff;'
            f'text-decoration:none;font-weight:600;padding:12px 20px;border-radius:12px">{html.escape(label)}</a>')


def purchase_mail(items: list[dict]) -> tuple[str, str]:
    """items: [{title, shop, url}]"""
    if len(items) == 1:
        subject = f"Tu compra: {items[0]['title']}"
    else:
        subject = "Tus compras en Jelyx Market"
    rows = "".join(
        f'<div style="margin:0 0 18px"><p style="margin:0 0 4px;font-weight:600">{html.escape(i["title"])}</p>'
        f'<p style="margin:0 0 10px;color:#6b6864;font-size:14px">de {html.escape(i["shop"])}</p>'
        f'{_button(i["url"], "Descargar")}</div>' for i in items)
    inner = (f'<p style="color:#6b6864;margin:0 0 20px">Este enlace es tuyo: sirve siempre, desde cualquier '
             f'dispositivo. Guarda este correo.</p>{rows}')
    return subject, _layout("¡Gracias! Ya es tuyo" if len(items) == 1 else "Tus descargas", inner)


def sale_mail(title: str, amount: str, payouts_ready: bool, panel_url: str) -> tuple[str, str]:
    tip = ("" if payouts_ready else
           '<p style="color:#6b6864">Para recibir el dinero, activa tus cobros (unos 5 minutos). '
           'Lo guardamos a tu nombre mientras tanto.</p>')
    inner = (f'<p style="margin:0 0 6px">Vendiste <b>{html.escape(title)}</b>.</p>'
             f'<p style="margin:0 0 18px;color:#0f7b4f;font-weight:600">Te corresponden ≈ {html.escape(amount)}</p>'
             f'{tip}{_button(panel_url, "Ver mis ventas" if payouts_ready else "Activar mis cobros")}')
    return f"🎉 Vendiste «{title}»", _layout("¡Tienes una venta!", inner)
