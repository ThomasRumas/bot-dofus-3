import { describe, expect, it, vi } from 'vitest'
import type { WorldView } from '@/services/studio/studio'
import { cellLatLng } from './tile-map.utils'

const world: WorldView = {
  id: 1,
  name: 'World 1',
  originX: 10,
  originY: 20,
  cellW: 2,
  cellH: 3,
  width: 100,
  height: 100,
  maxZoom: 5,
  tileSize: 256,
}

describe('cellLatLng', () => {
  it('projects the cell center through the world origin and cell size at maxZoom', () => {
    const unproject = vi.fn<(point: [number, number], zoom: number) => [number, number]>(
      (point) => point,
    )

    const result = cellLatLng(world, 3, 4, unproject)

    // (3 + 0.5) * 2 + 10 = 17 ; (4 + 0.5) * 3 + 20 = 33.5
    expect(result).toEqual([17, 33.5])
    expect(unproject).toHaveBeenCalledWith([17, 33.5], 5)
  })

  it('returns whatever the injected unproject returns', () => {
    const marker = { lat: 1, lng: 2 }
    expect(cellLatLng(world, 0, 0, () => marker)).toBe(marker)
  })
})
