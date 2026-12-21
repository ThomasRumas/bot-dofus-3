import { describe, expect, it } from 'vitest'
import type { CellView } from '@/services/studio/studio'
import { GRID_COLS, GRID_ROWS, cellFill, cellPoints, gridCellCenter } from './review-grid.utils'

function cell(overrides: Partial<CellView> = {}): CellView {
  return {
    cell_id: 0,
    gfx_ids: [],
    item_id: null,
    verified: false,
    farm: false,
    ...overrides,
  }
}

describe('gridCellCenter', () => {
  it('pins the first cell of row 0 (no stagger)', () => {
    const [cx, cy] = gridCellCenter(0)
    expect(cx).toBeCloseTo(((0.5 + 0) / 14.5) * 1270)
    expect(cy).toBeCloseTo((1 / 41) * 876)
  })

  it('stagger odd rows to the right', () => {
    const [cx] = gridCellCenter(GRID_COLS) // row 1, col 0, stagger 1
    expect(cx).toBeCloseTo(((0 + 0.5 + 0.5) / 14.5) * 1270)
  })

  it('pins the last cell of the lattice', () => {
    const last = GRID_COLS * GRID_ROWS - 1 // row 39 (staggered), col 13
    const [cx, cy] = gridCellCenter(last)
    expect(cx).toBeCloseTo(((13 + 0.5 + 0.5) / 14.5) * 1270)
    expect(cy).toBeCloseTo((40 / 41) * 876)
  })
})

describe('cellFill', () => {
  it('follows the old precedence: verified > item > farm > empty', () => {
    expect(cellFill(cell({ verified: true, item_id: 5, farm: true }))).toBe('#2e7d32')
    expect(cellFill(cell({ item_id: 5, farm: true }))).toBe('#c9a227')
    expect(cellFill(cell({ farm: true }))).toBe('#33506b')
    expect(cellFill(cell())).toBe('#20242b')
  })
})

describe('cellPoints', () => {
  it('builds the four hexagon corners around the center', () => {
    const [cx, cy] = gridCellCenter(3)
    const hw = 1270 / 29
    const hh = 876 / 41
    expect(cellPoints(3)).toBe(
      `${cx},${cy - hh} ${cx + hw},${cy} ${cx},${cy + hh} ${cx - hw},${cy}`,
    )
  })
})
