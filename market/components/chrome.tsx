import Link from 'next/link'

export function Logo() {
  return <Link href="/" className="logo" aria-label="Jelyx Market, inicio">jelyx <b>market</b></Link>
}

export function Header() {
  return (
    <header className="top">
      <div className="wrap">
        <Logo />
        <form action="/buscar" className="top-search" role="search">
          <label className="sr-only" htmlFor="q-top">Buscar material</label>
          <input id="q-top" name="q" className="input" placeholder="Buscar fichas, planeaciones, juegos…" autoComplete="off" />
        </form>
        <nav>
          <Link href="/vender" className="btn ghost sm">Vender</Link>
          <Link href="/panel" className="btn sm">Mi tienda</Link>
        </nav>
      </div>
    </header>
  )
}

export function Footer() {
  return (
    <footer className="foot">
      <div className="wrap">
        <div>
          <Logo />
          <p style={{ maxWidth: 280, marginTop: 10 }}>Material educativo hecho por maestras, para maestras. Sin exclusividad, con la comisión más baja.</p>
        </div>
        <div className="cols">
          <div>
            <p>Comprar</p>
            <Link href="/buscar">Explorar material</Link>
            <Link href="/buscar?gratis=1">Material gratis</Link>
            <Link href="/descargas">Mis descargas</Link>
          </div>
          <div>
            <p>Vender</p>
            <Link href="/vender">Abre tu tienda</Link>
            <Link href="/panel">Mi panel</Link>
            <a href="https://docs.jelyx.app">Crea material con Jelyx Docs</a>
          </div>
        </div>
      </div>
    </footer>
  )
}
