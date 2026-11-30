import Link from 'next/link'

export default function NotFound() {
  return (
    <div className="center-page" style={{ textAlign: 'center' }}>
      <div>
        <p className="eyebrow">404</p>
        <h1 className="h2">No encontramos esta página</h1>
        <p className="muted">Puede que el material ya no esté a la venta o que el enlace esté mal escrito.</p>
        <div className="row" style={{ justifyContent: 'center' }}><Link href="/buscar" className="btn primary">Explorar material</Link></div>
      </div>
    </div>
  )
}
