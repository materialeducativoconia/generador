// The example covers on the landing, the topic grid and the static topic pages (scripts/seo.ts): the ones the
// worker painted once (backend/app/showcase.py, covers/showcase/<slug>.webp) and real books the team made and
// published in the free library (its cover thumbnail, images/library/books/<slug>/0.jpg).
// Plain data: paths under the storage's public objects (<supabase>/storage/v1/object/public).

const painted = (slug: string) => `covers/showcase/${slug}.webp`
const book = (slug: string) => `images/library/books/${slug}/0.jpg`

/** Every cover a page may show, by its key. */
export const COVERS: Record<string, [title: string, path: string]> = {
  'colorear-dinosaurios': ['Dinosaurios para colorear', painted('colorear-dinosaurios')],
  'escritura-letras': ['Mis primeras letras', painted('escritura-letras')],
  'matematicas-sumas': ['Sumo y cuento hasta 20', painted('matematicas-sumas')],
  'ciencias-espacio': ['Viaje al sistema solar', painted('ciencias-espacio')],
  'colorear-oceano': ['Animales del océano', painted('colorear-oceano')],
  'lectura-cuentos': ['Leo y comprendo', painted('lectura-cuentos')],
  'musica-ritmo': ['Mi primer piano', painted('musica-ritmo')],
  'granja-vocales': ['Las vocales de la granja', painted('granja-vocales')],
  felinos: ['Felinos salvajes: grandes cazadores del mundo', book('felinos-salvajes-grandes-cazadores-del-mundo')],
  'juanito-ia': ['Juanito, Laura y la IA', book('juanito-laura-y-la-ia-quien-piensa-quien-aprende')],
  'juanito-robot': ['Juanito, Laura y Torni: cómo hablar con un robot', book('juanito-laura-y-torni-como-hablar-con-un-robot')],
  karla: ['Karla y el pichón perdido en el bosque lluvioso', book('karla-y-el-pichon-perdido-en-el-bosque-lluvioso')],
  reptiles: ['Reptiles del mundo', book('reptiles-del-mundo-escamas-colas-y-rios')],
  'juntar-contar': ['Juntar y contar: primeras sumas con objetos', book('juntar-y-contar-primeras-sumas-con-objetos')],
}

/** The carousel's order: the team's books between the painted examples, each once. */
const ROW = ['felinos', 'colorear-dinosaurios', 'juanito-ia', 'escritura-letras', 'karla', 'matematicas-sumas',
  'reptiles', 'ciencias-espacio', 'juanito-robot', 'colorear-oceano', 'lectura-cuentos', 'musica-ritmo', 'granja-vocales']

export const coverPath = (key: string) => COVERS[key]?.[1] ?? painted(key)

/** The carousel with the given cover first, so a topic page opens on its own kind of book: [path, title] pairs. */
export function showcaseFrom(first?: string): [string, string][] {
  const i = Math.max(0, ROW.indexOf(first ?? ''))
  return [...ROW.slice(i), ...ROW.slice(0, i)].map((k) => [COVERS[k][1], COVERS[k][0]])
}
