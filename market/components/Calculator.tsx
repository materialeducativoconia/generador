'use client'
import { useState } from 'react'
import { money } from '@/lib/format'
import type { Currency } from '@/lib/types'

// The same rules as the backend (app/market/money.py): 12% + Stripe's standard card fee.
const FEE: Record<Currency, [number, number]> = { mxn: [0.036 * 1.16, 348], eur: [0.015, 25], usd: [0.029, 30] }

export function Calculator() {
  const [currency, setCurrency] = useState<Currency>('mxn')
  const [price, setPrice] = useState(89)
  const cents = Math.round(price * 100)
  const stripe = Math.round(cents * FEE[currency][0] + FEE[currency][1])
  const ours = Math.round(cents * 0.12)
  const tpt = Math.round(cents * (1 - 0.45)) // TPT basic sellers keep 55%
  return (
    <div className="card lift calc">
      <div className="row">
        <b>Si vendes a</b>
        <div className="prefix" style={{ width: 150 }}>
          <span>{currency === 'eur' ? '€' : '$'}</span>
          <input className="input" type="number" min={1} inputMode="decimal" value={price} onChange={e => setPrice(Math.max(0, Number(e.target.value)))} aria-label="Precio" />
        </div>
        <div className="chips">
          {(['mxn', 'eur', 'usd'] as Currency[]).map(c => <button key={c} type="button" className={`chip${c === currency ? ' on' : ''}`} onClick={() => setCurrency(c)}>{c.toUpperCase()}</button>)}
        </div>
      </div>
      <div style={{ marginTop: 16 }}>
        <div className="split"><span>Precio</span><span>{money(cents, currency, { free: false })}</span></div>
        <div className="split"><span>Jelyx Market (12%)</span><span>− {money(ours, currency, { free: false })}</span></div>
        <div className="split"><span>Stripe (procesamiento del pago)</span><span>− {money(stripe, currency, { free: false })}</span></div>
        <div className="split total"><span>Te quedas con</span><span>{money(Math.max(0, cents - ours - stripe), currency, { free: false })}</span></div>
        <p className="small muted" style={{ margin: '10px 0 0' }}>En una cuenta básica de TPT te quedarías con ≈ {money(tpt, currency, { free: false })}, menos su cuota por transacción.</p>
      </div>
    </div>
  )
}
