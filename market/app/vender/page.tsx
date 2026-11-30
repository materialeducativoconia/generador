import type { Metadata } from 'next'
import Link from 'next/link'
import { Calculator } from '@/components/Calculator'

export const metadata: Metadata = {
  title: 'Vende tu material educativo: 12% de comisión, sin exclusividad',
  description: 'Abre tu tienda en Jelyx Market en 2 minutos. Sube tus PDFs, nosotros escribimos la ficha y armamos las muestras. 12% + Stripe, sin exclusividad.',
  alternates: { canonical: '/vender' },
}

const FAQ = [
  ['¿Tengo que dejar TPT o mi tienda de Canva?', 'No. No pedimos exclusividad: vende tu mismo material aquí y donde ya lo vendes.'],
  ['¿Cuánto cuesta?', 'Abrir tu tienda y subir material es gratis. Cuando vendes, nos quedamos con el 12% y Stripe cobra su comisión por procesar el pago. No hay mensualidades.'],
  ['¿Cómo y cuándo recibo mi dinero?', 'Por Stripe, a tu cuenta bancaria (CLABE en México, IBAN en España). Te pedimos tus datos cuando hagas tu primera venta, en un formulario de Stripe de unos 5 minutos. Mientras tanto guardamos tus ventas a tu nombre.'],
  ['¿Qué puedo vender?', 'Material que tú hiciste: fichas, planeaciones, presentaciones, juegos, evaluaciones. No se permite revender material de otras personas, editoriales o plantillas con licencia de uso personal.'],
  ['¿Qué formatos acepta?', 'PDF (con portada y páginas de muestra automáticas), PowerPoint, Word y ZIP, de hasta 200 MB.'],
  ['¿Mis compradoras necesitan cuenta?', 'No. Pagan con su correo, con tarjeta, Apple Pay, Google Pay u OXXO, y descargan al instante, incluso desde el navegador de Instagram o TikTok.'],
]

export default function SellPage() {
  return (
    <>
      <section className="hero wrap">
        <p className="eyebrow">Para maestras que venden su material</p>
        <h1 className="display" style={{ maxWidth: '15ch' }}>Tu tienda de material, <span className="jelly">lista en 2 minutos</span></h1>
        <p className="lede">Arrastra tus PDFs. Nosotros escribimos la ficha, armamos la portada y las páginas de muestra. Tú compartes un enlace y cobras.</p>
        <div className="row" style={{ justifyContent: 'center', marginTop: 28 }}>
          <Link href="/entrar?siguiente=/panel" className="btn primary big">Abrir mi tienda gratis</Link>
        </div>
        <p className="small muted" style={{ marginTop: 12 }}>Sin tarjeta · sin mensualidad · sin exclusividad</p>
      </section>

      <div className="wrap">
        <section className="section">
          <h2 className="h2">Así de sencillo</h2>
          <div className="steps3">
            <div className="card"><div className="num">1</div><h3 className="h3">Entra con Google</h3><p className="muted">Pon tu nombre y una frase sobre ti. Tu tienda queda en <b>market.jelyx.app/@tu-nombre</b>.</p></div>
            <div className="card"><div className="num">2</div><h3 className="h3">Arrastra tus archivos</h3><p className="muted">Puedes soltar 20 de golpe. Leemos cada PDF y llenamos título, grado, materia, descripción y precio sugerido.</p></div>
            <div className="card"><div className="num">3</div><h3 className="h3">Revisa y publica</h3><p className="muted">Corrige lo que quieras y publica. Pega tu enlace en Instagram, TikTok o WhatsApp.</p></div>
          </div>
        </section>

        <section className="section">
          <h2 className="h2">Cuánto te queda por venta</h2>
          <Calculator />
        </section>

        <section className="section">
          <h2 className="h2">Comparado con lo que ya conoces</h2>
          <div className="compare">
            <div className="card us">
              <h3 className="h3">Jelyx Market</h3>
              <ul><li>12% + Stripe</li><li>Sin exclusividad</li><li>Tienda lista sola, sin diseñar nada</li><li>Ficha y muestras escritas por IA</li><li>Compra sin cuenta, también desde TikTok</li><li>Pesos, euros o dólares</li></ul>
            </div>
            <div className="card">
              <h3 className="h3">Teachers Pay Teachers</h3>
              <ul><li>45% de comisión en la cuenta básica (20% pagando membresía)</li><li>Cuota extra por transacción</li><li>Público sobre todo en inglés</li></ul>
            </div>
            <div className="card">
              <h3 className="h3">Tu propia tienda (Shopify)</h3>
              <ul><li>Mensualidad desde el primer día</li><li>Tienes que diseñarla y configurarla</li><li>No trae compradoras: todo el tráfico lo pones tú</li></ul>
            </div>
          </div>
        </section>

        <section className="section narrow">
          <h2 className="h2">Preguntas frecuentes</h2>
          <div className="stack" style={{ marginTop: 18 }}>
            {FAQ.map(([q, a]) => (
              <details key={q} className="card" style={{ padding: '14px 18px' }}>
                <summary style={{ fontWeight: 600, cursor: 'pointer' }}>{q}</summary>
                <p className="muted" style={{ margin: '10px 0 0' }}>{a}</p>
              </details>
            ))}
          </div>
        </section>

        <section className="sell-band" style={{ textAlign: 'center' }}>
          <h2 className="display" style={{ fontSize: 'clamp(28px, 5vw, 44px)', maxWidth: '18ch', margin: '0 auto' }}>Tu material merece llegar a más aulas</h2>
          <div className="row" style={{ justifyContent: 'center', marginTop: 24 }}><Link href="/entrar?siguiente=/panel" className="btn big">Abrir mi tienda gratis</Link></div>
        </section>
      </div>
    </>
  )
}
