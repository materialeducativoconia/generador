'use client'
import Link from 'next/link'
import { usePanel } from '@/components/panel'
import { ShopForm } from '@/components/ShopForm'

export default function MyShop() {
  const { me, setMe } = usePanel()
  return (
    <div>
      <div className="row" style={{ marginBottom: 18 }}>
        <h1 className="h2">Mi tienda</h1><span className="spacer" />
        <Link href={`/@${me.shop!.handle}`} className="btn sm">Ver mi tienda →</Link>
      </div>
      <ShopForm me={me} onSaved={setMe} />
    </div>
  )
}
