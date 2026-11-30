export function Avatar({ name, url, small = false }: { name: string; url: string | null; small?: boolean }) {
  return (
    <div className={`avatar${small ? ' sm' : ''}`}>
      {url ? <img src={url} alt="" referrerPolicy="no-referrer" /> : <span>{name.trim().charAt(0).toUpperCase() || 'J'}</span>}
    </div>
  )
}
