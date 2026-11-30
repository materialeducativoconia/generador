'use client'
import { useEffect, useState } from 'react'
import { usePanel } from '@/components/panel'
import { call } from '@/lib/client'
import { money } from '@/lib/format'
import type { Currency } from '@/lib/types'

type Sale = { id: string; title: string; amount_cents: number; currency: Currency; seller_cents: number | null; paid_at: string | null; buyer: string; transfer: 'owed' | 'sent' | 'reversed' | 'free' }
const TRANSFER: Record<string, [string, string]> = { sent: ['Enviado a tu cuenta', 'ok'], owed: ['Por cobrar', 'busy'], free: ['Gratis', ''], reversed: ['Reembolsado', 'danger'] }

export default function Sales() {
  const { me } = usePanel()
  const [sales, setSales] = useState<Sale[] | null>(null)
  useEffect(() => { call<{ sales: Sale[] }>('/me/sales').then(r => setSales(r.sales)) }, [])
  const currency = me.shop!.currency
  return (
    <div>
      <h1 className="h2">Ventas</h1>
      <div className="kpis" style={{ margin: '18px 0 24px' }}>
        <div className="kpi"><small>Ventas</small><b>{me.stats!.sales}</b></div>
        <div className="kpi"><small>Descargas gratis</small><b>{me.stats!.free_downloads}</b></div>
        <div className="kpi"><small>Ganado</small><b>{money(me.stats!.earned_cents, currency, { free: false })}</b></div>
        <div className="kpi"><small>Por cobrar</small><b>{money(me.stats!.owed_cents, currency, { free: false })}</b></div>
      </div>
      {sales === null ? <p className="muted pulse">Cargando…</p> : sales.length === 0 ? (
        <div className="empty">Aún no hay ventas. Comparte el enlace de tu tienda en tus redes para que lleguen las primeras.</div>
      ) : (
        <div style={{ overflowX: 'auto' }}>
          <table className="sales">
            <thead><tr><th>Material</th><th>Fecha</th><th>Precio</th><th>Te quedó</th><th>Estado</th></tr></thead>
            <tbody>{sales.map(s => {
              const [label, tone] = TRANSFER[s.transfer] ?? ['', '']
              return (
                <tr key={s.id}>
                  <td><b>{s.title}</b><div className="small muted">{s.buyer}</div></td>
                  <td className="small">{s.paid_at ? new Date(s.paid_at).toLocaleDateString('es', { day: 'numeric', month: 'short' }) : '—'}</td>
                  <td>{money(s.amount_cents, s.currency)}</td>
                  <td>{s.amount_cents ? money(s.seller_cents ?? 0, s.currency, { free: false }) : '—'}</td>
                  <td><span className={`tag ${tone}`}>{label}</span></td>
                </tr>
              )
            })}</tbody>
          </table>
        </div>
      )}
    </div>
  )
}
