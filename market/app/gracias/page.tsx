'use client'
import Link from 'next/link'
import { useRouter } from 'next/navigation'
import { Suspense, useEffect, useState } from 'react'
import { call } from '@/lib/client'

type Order = { status: 'pending' | 'paid' | 'refunded'; token: string | null; title: string; shop: string; handle: string }

function Thanks() {
  const router = useRouter()
  const [order, setOrder] = useState<Order | null>(null)
  const [tries, setTries] = useState(0)
  const [missing, setMissing] = useState(false)

  useEffect(() => {
    const session = new URLSearchParams(location.search).get('sesion')
    if (!session) { setMissing(true); return }
    let stop = false
    const check = async () => {
      try {
        const o = await call<Order>(`/orders/session/${encodeURIComponent(session)}`, { auth: false })
        if (stop) return
        setOrder(o)
        if (o.status === 'paid' && o.token) { router.replace(`/descarga/${o.token}?nuevo=1`); return }
      } catch { if (!stop) setMissing(true); return }
      setTries(t => t + 1)
    }
    const id = setTimeout(check, tries === 0 ? 0 : 2500)
    return () => { stop = true; clearTimeout(id) }
  }, [tries, router])

  if (missing) return (
    <div className="card lift auth-card" style={{ textAlign: 'center' }}>
      <h1 className="h2">No encontramos esta compra</h1>
      <p className="muted">Si ya pagaste, el archivo está en tu correo. También puedes pedirlo de nuevo.</p>
      <Link className="btn primary block" href="/descargas">Recuperar mis descargas</Link>
    </div>
  )
  return (
    <div className="card lift auth-card" style={{ textAlign: 'center' }}>
      <p className="eyebrow pulse">Confirmando tu pago…</p>
      <h1 className="h2">{order ? order.title : 'Un momento'}</h1>
      <p className="muted">{tries > 6 ? 'Tu banco está tardando un poco. Si pagaste en OXXO, te enviamos el archivo a tu correo en cuanto se confirme.' : 'En unos segundos empieza tu descarga.'}</p>
    </div>
  )
}

export default function ThanksPage() {
  return <div className="center-page"><Suspense><Thanks /></Suspense></div>
}
