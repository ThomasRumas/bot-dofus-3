import type { CellView } from '@/services/studio/studio'

// Isometric review grid geometry — exact port of the old app's constants and math.
export const GRID_COLS = 14
export const GRID_ROWS = 40
export const GRID_W = 1270
export const GRID_H = 876

/** Center of hexagon `cell_id` in SVG coordinates (odd rows staggered right by half a cell). */
export function gridCellCenter(cellId: number): [number, number] {
  const row = Math.floor(cellId / GRID_COLS)
  const col = cellId % GRID_COLS
  const stagger = row % 2
  return [((col + 0.5 + 0.5 * stagger) / 14.5) * GRID_W, ((row + 1) / 41.0) * GRID_H]
}

/** Old fill precedence: verified green > probable yellow > farm blue > empty. */
export function cellFill(cell: CellView): string {
  if (cell.verified) return '#2e7d32'
  if (cell.item_id != null) return '#c9a227'
  if (cell.farm) return '#33506b'
  return '#20242b'
}

/** SVG points of one hexagon around its center. */
export function cellPoints(cellId: number): string {
  const [cx, cy] = gridCellCenter(cellId)
  const hw = GRID_W / 29
  const hh = GRID_H / 41
  return `${cx},${cy - hh} ${cx + hw},${cy} ${cx},${cy + hh} ${cx - hw},${cy}`
}
