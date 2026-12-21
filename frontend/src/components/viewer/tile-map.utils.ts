import type { WorldView } from '@/services/studio/studio'

/**
 * Replicates dofus-maps' projection: game cell (x,y) -> latlng via the world's
 * origin + cell size, unprojected at the world's native zoom (CRS.Simple).
 * `unproject` is injected so the math stays testable without a Leaflet map.
 */
export function cellLatLng<T>(
  world: WorldView,
  x: number,
  y: number,
  unproject: (point: [number, number], zoom: number) => T,
): T {
  return unproject(
    [world.originX + (x + 0.5) * world.cellW, world.originY + (y + 0.5) * world.cellH],
    world.maxZoom,
  )
}
