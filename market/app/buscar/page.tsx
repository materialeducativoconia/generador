import type { Metadata } from 'next'
import Link from 'next/link'
import { ProductGrid } from '@/components/ProductCard'
import { get } from '@/lib/api'
import { GRADES, RESOURCE_LABEL, SUBJECTS } from '@/lib/format'
import type { Product } from '@/lib/types'

type Params = { q?: string; materia?: string; grado?: string; tipo?: string; gratis?: string; pagina?: string }

export async function generateMetadata({ searchParams }: { searchParams: Promise<Params> }): Promise<Metadata> {
  const p = await searchParams
  const what = p.q || p.materia || p.grado
  return {
    title: what ? `${what}: material educativo` : 'Explorar material educativo',
    description: `Material de ${what ?? 'todas las materias'} hecho por maestras: fichas, planeaciones, presentaciones y juegos para descargar.`,
    alternates: { canonical: p.materia && !p.q ? `/buscar?materia=${encodeURIComponent(p.materia)}` : '/buscar' },
  }
}

function href(base: Params, change: Partial<Params>) {
  const next = { ...base, ...change, pagina: undefined }
  const qs = new URLSearchParams(Object.entries(next).filter(([, v]) => v) as [string, string][])
  return `/buscar${qs.size ? `?${qs}` : ''}`
}

export default async function SearchPage({ searchParams }: { searchParams: Promise<Params> }) {
  const p = await searchParams
  const qs = new URLSearchParams()
  if (p.q) qs.set('q', p.q)
  if (p.materia) qs.set('subject', p.materia)
  if (p.grado) qs.set('grade', p.grado)
  if (p.tipo) qs.set('type', p.tipo)
  if (p.gratis) qs.set('free', 'true')
  const page = Math.max(1, Number(p.pagina) || 1)
  qs.set('page', String(page))
  const data = await get<{ results: Product[]; total: number }>(`/search?${qs}`, 30).catch(() => ({ results: [], total: 0 }))
  const title = p.q ? `«${p.q}»` : p.materia ?? (p.gratis ? 'Material gratis' : 'Todo el material')

  return (
    <div className="wrap" style={{ paddingTop: 32 }}>
      <p className="eyebrow">{data.total} {data.total === 1 ? 'resultado' : 'resultados'}</p>
      <h1 className="h2" style={{ fontSize: 'clamp(26px,4vw,40px)' }}>{title}</h1>
      <form action="/buscar" className="hero-search" style={{ margin: '18px 0 0', maxWidth: 640 }}>
        <input name="q" defaultValue={p.q} className="input" placeholder="Buscar…" aria-label="Buscar" />
        {p.materia && <input type="hidden" name="materia" value={p.materia} />}
        <button className="btn primary">Buscar</button>
      </form>
      <div className="stack" style={{ margin: '18px 0 28px' }}>
        <div className="chips">
          <Link href={href(p, { materia: undefined })} className={`chip${!p.materia ? ' on' : ''}`}>Todas</Link>
          {SUBJECTS.slice(0, 10).map(s => <Link key={s} href={href(p, { materia: p.materia === s ? undefined : s })} className={`chip${p.materia === s ? ' on' : ''}`}>{s}</Link>)}
        </div>
        <div className="chips">
          {GRADES.map(g => <Link key={g} href={href(p, { grado: p.grado === g ? undefined : g })} className={`chip${p.grado === g ? ' on' : ''}`}>{g}</Link>)}
          <Link href={href(p, { gratis: p.gratis ? undefined : '1' })} className={`chip${p.gratis ? ' on' : ''}`}>Gratis</Link>
        </div>
        <div className="chips">
          {Object.entries(RESOURCE_LABEL).filter(([k]) => k !== 'other').map(([k, v]) => <Link key={k} href={href(p, { tipo: p.tipo === k ? undefined : k })} className={`chip${p.tipo === k ? ' on' : ''}`}>{v}</Link>)}
        </div>
      </div>
      <ProductGrid products={data.results} empty="No encontramos material con esos filtros. Prueba con otra palabra." />
      {data.total > page * 24 && (
        <div className="row" style={{ justifyContent: 'center', marginTop: 32 }}>
          <Link className="btn" href={`/buscar?${new URLSearchParams({ ...Object.fromEntries(Object.entries(p).filter(([, v]) => v) as [string, string][]), pagina: String(page + 1) })}`}>Ver más</Link>
        </div>
      )}
    </div>
  )
}
