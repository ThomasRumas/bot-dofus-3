import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import type { CellView } from '@/services/studio/studio'
import ReviewGrid from './ReviewGrid.vue'

function cell(cellId: number, overrides: Partial<CellView> = {}): CellView {
  return {
    cell_id: cellId,
    gfx_ids: [],
    item_id: null,
    verified: false,
    farm: false,
    ...overrides,
  }
}

describe('ReviewGrid', () => {
  it('draws the full 14×40 lattice even without cell data', () => {
    const wrapper = mount(ReviewGrid, { props: { cells: [], selectedResource: null } })
    expect(wrapper.findAll('polygon')).toHaveLength(14 * 40)
  })

  it('applies the old fill colors and the selection stroke', () => {
    const cells = [
      cell(0, { verified: true }),
      cell(1, { item_id: 5 }),
      cell(2, { farm: true }),
      cell(3),
    ]
    const wrapper = mount(ReviewGrid, { props: { cells, selectedResource: 5 } })
    const attr = (id: number, name: string) =>
      wrapper.get(`polygon[data-cell="${id}"]`).attributes(name)

    expect(attr(0, 'fill')).toBe('#2e7d32')
    expect(attr(1, 'fill')).toBe('#c9a227')
    expect(attr(2, 'fill')).toBe('#33506b')
    expect(attr(3, 'fill')).toBe('#20242b')

    // Only the selected resource's cells get the highlight stroke.
    expect(attr(1, 'stroke')).toBe('#7fd1ff')
    expect(attr(1, 'stroke-width')).toBe('2')
    expect(attr(0, 'stroke')).toBe('#3a4048')
    expect(attr(0, 'stroke-width')).toBe('1')
  })

  it('highlights the selected cell with the gold fill and light stroke', () => {
    const cells = [cell(7, { item_id: 5, verified: true })]
    const wrapper = mount(ReviewGrid, {
      props: { cells, selectedResource: 5, selectedCell: 7 },
    })

    expect(wrapper.get('polygon[data-cell="7"]').attributes('fill')).toBe('#f4b860')
    expect(wrapper.get('polygon[data-cell="7"]').attributes('stroke')).toBe('#f5f7fb')
    expect(wrapper.get('polygon[data-cell="7"]').attributes('stroke-width')).toBe('2')
    expect(wrapper.get('polygon[data-cell="0"]').attributes('fill')).toBe('#20242b')
  })

  it('emits cell-click with the polygon id', async () => {
    const wrapper = mount(ReviewGrid, { props: { cells: [], selectedResource: null } })

    await wrapper.get('polygon[data-cell="42"]').trigger('click')

    expect(wrapper.emitted('cell-click')?.[0]).toEqual([42])
  })
})
