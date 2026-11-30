import Link from 'next/link'
import { ProductGrid } from '@/components/ProductCard'
import { get } from '@/lib/api'
import type { Product } from '@/lib/types'

type Home = { latest: Product[]; popular: Product[]; subjects: { subject: string; n: number }[]; counts: { products: number; shops: number } }

const EMPTY: Home = { latest: [], popular: [], subjects: [], counts: { products: 0, shops: 0 } }
const STARTER = ['Lectoescritura', 'Matemáticas', 'Planeación', 'Ciencias', 'Inglés', 'Socioemocional']

export default async function HomePage() {
  const home = await get<Home>('/home').catch(() => EMPTY)
  const subjects = home.subjects.length ? home.subjects.map(s => s.subject) : STARTER
  return (
    <>
      <section className="hero wrap">
        <p className="eyebrow">Hecho por maestras · para maestras</p>
        <h1 className="display">El material que funciona <span className="jelly">en el aula</span></h1>
        <p className="lede">Fichas, planeaciones, presentaciones y juegos de maestras de Latinoamérica y España. Pagas con tu correo y lo descargas al instante.</p>
        <form action="/buscar" className="hero-search" role="search">
          <label className="sr-only" htmlFor="q-hero">¿Qué necesitas para tu clase?</label>
          <input id="q-hero" name="q" className="input" placeholder="Sílabas trabadas, fracciones, día de muertos…" autoComplete="off" />
          <button className="btn primary">Buscar</button>
        </form>
        <div className="chips">
          {subjects.slice(0, 8).map(s => <Link key={s} href={`/buscar?materia=${encodeURIComponent(s)}`} className="chip">{s}</Link>)}
          <Link href="/buscar?gratis=1" className="chip">Gratis</Link>
        </div>
      </section>

      <div className="wrap">
        {home.popular.length > 0 && (
          <section className="section">
            <div className="section-head"><h2 className="h2">Lo que más usan las maestras</h2><Link href="/buscar">Ver todo →</Link></div>
            <ProductGrid products={home.popular} />
          </section>
        )}
        <section className="section">
          <div className="section-head"><h2 className="h2">Recién publicado</h2><Link href="/buscar">Ver todo →</Link></div>
          <ProductGrid products={home.latest} empty={<>Las primeras maestras están abriendo su tienda. <Link href="/vender" style={{ textDecoration: 'underline' }}>¿Quieres ser una?</Link></>} />
        </section>

        <section className="sell-band">
          <p className="eyebrow" style={{ color: 'rgb(255 255 255 / .6)' }}>Para maestras que venden su material</p>
          <h2 className="display" style={{ fontSize: 'clamp(30px, 5vw, 48px)', maxWidth: '16ch' }}>Tu tienda lista en 2 minutos. Te quedas con más.</h2>
          <p className="lede">Sube tus PDFs y nosotros escribimos la ficha, armamos la portada y las muestras. Sin exclusividad: sigue vendiendo donde ya vendes.</p>
          <div className="facts">
            <div><b>12%</b><span>de comisión, más la de Stripe. Nada más.</span></div>
            <div><b>0</b><span>exclusividad, mensualidades o costos por subir.</span></div>
            <div><b>1 enlace</b><span>para tu bio de Instagram y TikTok.</span></div>
          </div>
          <div className="row" style={{ marginTop: 28 }}><Link href="/vender" className="btn big">Abrir mi tienda gratis</Link></div>
        </section>
      </div>
    </>
  )
}
