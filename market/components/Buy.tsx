'use client'
import { useRouter } from 'next/navigation'
import { useEffect, useRef, useState } from 'react'
import { call } from '@/lib/client'
import { money } from '@/lib/format'
import type { Currency } from '@/lib/types'

const EMAIL_KEY = 'market:email'

/** Buying with only an email: no account, no Google (it's blocked inside TikTok and Instagram). */
export function Buy({ productId, title, price, currency }: { productId: string; title: string; price: number; currency: Currency }) {
  const [open, setOpen] = useState(false)
  const [email, setEmail] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [docked, setDocked] = useState(false)
  const anchor = useRef<HTMLDivElement>(null)
  const router = useRouter()
  const free = price === 0
  const label = free ? 'Descargar gratis' : `Comprar · ${money(price, currency)}`

  useEffect(() => {
    try { setEmail(localStorage.getItem(EMAIL_KEY) ?? '') } catch { /* private mode */ }
    const el = anchor.current
    if (!el) return
    const io = new IntersectionObserver(([e]) => setDocked(!e.isIntersecting && e.boundingClientRect.top < 0))
    io.observe(el)
    return () => io.disconnect()
  }, [])

  async function go(e: React.FormEvent) {
    e.preventDefault()
    setBusy(true); setError('')
    try {
      try { localStorage.setItem(EMAIL_KEY, email.trim()) } catch { /* ignore */ }
      const r = await call<{ url?: string; free?: boolean; token?: string }>('/checkout', { body: { product_id: productId, email: email.trim() }, auth: false })
      if (r.url) { location.href = r.url; return }
      if (r.token) router.push(`/descarga/${r.token}?nuevo=1`)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'No pudimos continuar.')
      setBusy(false)
    }
  }

  return (
    <>
      <div ref={anchor}>
        <button type="button" className="btn primary big block" onClick={() => setOpen(true)}>{label}</button>
      </div>
      <div className={`sticky-buy${docked && !open ? ' show' : ''}`} aria-hidden={!docked}>
        <div style={{ minWidth: 0, flex: 1 }}>
          <div className="small muted" style={{ whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{title}</div>
          <b>{money(price, currency)}</b>
        </div>
        <button type="button" className="btn primary" onClick={() => setOpen(true)} tabIndex={docked ? 0 : -1}>{free ? 'Descargar' : 'Comprar'}</button>
      </div>
      {open && (
        <div className="overlay" onClick={() => !busy && setOpen(false)}>
          <form className="sheet" onClick={e => e.stopPropagation()} onSubmit={go}>
            <p className="eyebrow">{free ? 'Descarga gratis' : 'Compra segura'}</p>
            <h2 className="h3" style={{ fontSize: 20 }}>{title}</h2>
            <label className="field" style={{ marginTop: 18 }}>
              <span>Tu correo</span>
              <input className="input" type="email" inputMode="email" autoComplete="email" required autoFocus
                placeholder="tucorreo@gmail.com" value={email} onChange={e => setEmail(e.target.value)} />
              <small>Ahí te enviamos el archivo, para que lo descargues cuando quieras. No necesitas cuenta.</small>
            </label>
            {error && <p className="error">{error}</p>}
            <button className="btn primary big block" style={{ marginTop: 18 }} disabled={busy}>
              {busy ? 'Un momento…' : free ? 'Descargar ahora' : `Pagar ${money(price, currency)}`}
            </button>
            {!free && <p className="small muted" style={{ textAlign: 'center', margin: '12px 0 0' }}>Tarjeta, Apple Pay, Google Pay{currency === 'mxn' ? ' u OXXO' : ''} · Pago procesado por Stripe</p>}
            <button type="button" className="btn ghost block" style={{ marginTop: 6 }} onClick={() => setOpen(false)} disabled={busy}>Cancelar</button>
          </form>
        </div>
      )}
    </>
  )
}
