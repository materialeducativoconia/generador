'use client'
import Link from 'next/link'
import { usePathname } from 'next/navigation'
import { PanelProvider, usePanel } from '@/components/panel'
import { ShopForm } from '@/components/ShopForm'

const NAV = [
  ['/panel', 'Mi material'], ['/panel/subir', 'Subir'], ['/panel/ventas', 'Ventas'], ['/panel/cobros', 'Cobros'], ['/panel/tienda', 'Mi tienda'],
]

export default function PanelLayout({ children }: { children: React.ReactNode }) {
  const path = usePathname()
  return (
    <PanelProvider fallback={(me, setMe) => (
      <div className="wrap" style={{ paddingTop: 40, maxWidth: 680 }}>
        <p className="eyebrow">Paso 1 de 2</p>
        <h1 className="h2" style={{ fontSize: 'clamp(26px,4vw,36px)' }}>Abre tu tienda</h1>
        <p className="muted" style={{ marginBottom: 24 }}>Solo lo básico. Podrás cambiarlo cuando quieras.</p>
        <ShopForm me={me} first onSaved={m => { setMe(m); location.href = '/panel/subir?bienvenida=1' }} />
      </div>
    )}>
      <div className="wrap panel">
        <nav className="side" aria-label="Panel">
          {NAV.map(([href, label]) => <Link key={href} href={href} className={path === href ? 'on' : ''}>{label}</Link>)}
          <StaffLink path={path} />
        </nav>
        <div>{children}</div>
      </div>
    </PanelProvider>
  )
}

function StaffLink({ path }: { path: string }) {
  // Rendered inside the provider only once the shop exists; staff see the review queue.
  return <StaffOnly><Link href="/panel/revision" className={path === '/panel/revision' ? 'on' : ''}>Revisión</Link></StaffOnly>
}

function StaffOnly({ children }: { children: React.ReactNode }) {
  const { me } = usePanel()
  return me.profile.staff ? <>{children}</> : null
}
