'use client'
import { useEffect, useState } from 'react'
import { usePanel } from '@/components/panel'
import { call } from '@/lib/client'
import { money } from '@/lib/format'
import type { Me } from '@/lib/types'

export default function Payouts() {
  const { me, setMe } = usePanel()
  const shop = me.shop!
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    // Back from Stripe's form: ask Stripe how it went right away (the webhook may be a few seconds behind).
    if (shop.has_stripe && !shop.payouts_enabled) call<Me>('/me/payouts/refresh', { method: 'POST' }).then(setMe).catch(() => null)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  async function open() {
    setBusy(true); setError('')
    try { location.href = (await call<{ url: string }>('/me/payouts', { method: 'POST' })).url }
    catch (e) { setError(e instanceof Error ? e.message : 'No pudimos abrir Stripe.'); setBusy(false) }
  }

  return (
    <div style={{ maxWidth: 620 }}>
      <h1 className="h2">Cobros</h1>
      {shop.payouts_enabled ? (
        <div className="card" style={{ marginTop: 18 }}>
          <span className="tag ok">Cobros activos</span>
          <p style={{ marginTop: 12 }}>Cada venta se envía a tu cuenta de Stripe en cuanto se paga, y Stripe la deposita en tu banco (normalmente en 2 a 7 días).</p>
          <button className="btn" onClick={open} disabled={busy}>Ver mis depósitos en Stripe</button>
        </div>
      ) : (
        <div className="card lift" style={{ marginTop: 18 }}>
          {me.stats!.owed_cents > 0 && <div className="notice busy" style={{ marginBottom: 14 }}>Tienes <b>{money(me.stats!.owed_cents, shop.currency, { free: false })}</b> guardados a tu nombre.</div>}
          <h2 className="h3" style={{ fontSize: 19 }}>Activa tus cobros</h2>
          <p className="muted">Stripe, la empresa que procesa los pagos, te pide unos datos una sola vez (unos 5 minutos):</p>
          <ul className="muted" style={{ paddingLeft: 18, margin: '0 0 16px' }}>
            <li>Tu nombre, fecha de nacimiento y dirección</li>
            <li>{shop.country === 'MX' ? 'Tu RFC y tu CLABE interbancaria' : shop.country === 'ES' ? 'Tu NIF y tu IBAN' : 'Tu identificación fiscal y tu cuenta bancaria'}</li>
            <li>A veces, una foto de tu identificación</li>
          </ul>
          <p className="small muted">Tus datos los guarda Stripe, no Jelyx. Puedes seguir publicando y vendiendo mientras tanto.</p>
          <button className="btn primary big block" onClick={open} disabled={busy}>{busy ? 'Abriendo Stripe…' : shop.has_stripe ? 'Continuar con mis datos' : 'Activar mis cobros'}</button>
          {shop.details_submitted && <p className="small muted" style={{ marginTop: 10 }}>Ya enviaste tus datos: Stripe los está verificando.</p>}
        </div>
      )}
      {error && <p className="error">{error}</p>}
    </div>
  )
}
