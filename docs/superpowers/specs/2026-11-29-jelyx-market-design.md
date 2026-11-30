# Jelyx Market — diseño v1 (2026-11-29)

## Intención

Marketplace en https://market.jelyx.app donde maestras de LatAm y España venden su material digital (PDFs,
presentaciones, worksheets). Alternativa a TPT (comisión alta, exclusividad) y Shopify (fricción técnica, sin
tráfico): **12% + comisión de Stripe, sin exclusividad, cero fricción técnica, SEO centralizado**.

Vendedoras: maestras que **ya venden en TPT o Canva** y tienen sus PDFs. Compradoras: llegan **desde las redes de
cada maestra** (Instagram, Facebook, WhatsApp, TikTok). Éxito: **cualquier maestra se registra sola y vende** sin
intervención del equipo.

## Metas / no-metas / anti-metas

- Metas: tienda propia que se arma sola (`/@handle`), subir varios PDFs a la vez y que la IA llene los datos,
  compra sin cuenta con el correo, pagos a la vendedora automáticos, se ve tan cuidado como Docs.
- No-metas v1: reseñas, cupones, bundles, seguidores, carrito con varios productos, editor visual de la tienda.
- Anti-metas: pedir datos fiscales o bancarios antes de publicar; pedir login para comprar (Google se bloquea en
  el navegador de TikTok/Instagram); que la tienda requiera decisiones de diseño.

## Enfoques considerados

1. **App nueva Next.js en el mismo repo, mismo Supabase y backend FastAPI (elegido).** Las páginas públicas se
   arman en el servidor: tarjeta de WhatsApp/OG, SEO y velocidad en móvil sin trucos.
2. App Vite como Docs + función que inyecta meta tags: menos stack nuevo, pero SEO y velocidad a medias.
3. Dentro del SPA de Docs según dominio: descartado (bundle pesado de Docs, mezcla dos productos).

## Decisiones

- **Moderación A:** publica al instante; revisión automática (IA + huella del archivo) retiene lo dudoso
  (`held`) para revisión humana en `/admin`; botón «Reportar» en cada producto.
- **Compra:** Stripe Checkout con el correo; Apple/Google Pay, tarjeta y OXXO (MXN). Tras pagar, descarga
  inmediata en `/gracias` y un correo con el enlace permanente (`/descarga/<token>`). `/descargas` reenvía los
  enlaces a un correo.
- **Cobro a vendedoras: Stripe Connect Express + *separate charges and transfers*.** El cargo lo hace la
  plataforma; la transferencia a la vendedora se crea cuando su cuenta tiene `payouts_enabled`. Así puede vender
  antes de dar sus datos. Al transferir se descuenta 12% + la comisión real de Stripe (del balance transaction).
- **Moneda por país de la tienda:** MX → MXN, ES → EUR, resto → USD.
- **Vendedora entra con Google** (Supabase, la misma cuenta que Docs) o con enlace mágico al correo.
- **Correo transaccional:** Resend (`RESEND_API_KEY`); sin clave, se registra en log y la descarga sigue en
  `/gracias`.
- **Formatos:** PDF con todo automático (portada, 3 páginas de muestra con «MUESTRA», texto para la IA).
  PPTX/DOCX/ZIP se aceptan con portada tipográfica y datos sugeridos desde el nombre del archivo.

## Arquitectura

- `market/` — Next.js (App Router). Público con Server Components: `/`, `/buscar`, `/@handle`,
  `/@handle/<slug>`, `/vender`, `/gracias`, `/descarga/<token>`, `/descargas`, `sitemap.xml`, `robots.txt`.
  Panel cliente: `/entrar`, `/panel` (tienda, subir, productos, ventas, cobros). `/@…` se reescribe a
  `/tienda/…`. Llama a la API (`API_URL`) en el servidor y por `/api/*` (rewrite) en el navegador.
- Backend: `app/market/` (tienda, productos, compras, pagos, análisis) y `app/api/market.py`.
  Cola propia `market_tasks` que el worker atiende junto a la de Docs.
- Storage: `market-files` (privado, archivos que se venden) y `market-public` (portadas, muestras, avatares).
- Tablas: `market_shops`, `market_products`, `market_orders`, `market_transfers`, `market_reports`,
  `market_tasks`. RLS activo sin políticas: solo el backend las toca.

## Pendientes antes de lanzar (no resueltos aquí)

- **Fiscal:** retenciones ISR/IVA a personas físicas en México (plataformas digitales) e IVA de productos
  digitales en España (posible «proveedor presunto»). Revisar con contador; puede cambiar a cargos directos o a
  un merchant of record.
- **Stripe Connect transfronterizo:** confirmar que la cuenta de plataforma puede transferir a cuentas Express
  de México y España (y el límite de retención de fondos antes de que la vendedora active cobros).
- Términos de servicio y política de derechos de autor (proceso de retiro).

## Para quien construye

Estética: tokens de `frontend/src/index.css` (blanco, Geist, degradado «jelly» solo en detalles). Móvil primero.
