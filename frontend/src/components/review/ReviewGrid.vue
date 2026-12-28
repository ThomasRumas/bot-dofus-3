<script setup lang="ts">
import { computed } from 'vue'
import type { CellView } from '@/services/studio/studio'
import { GRID_COLS, GRID_H, GRID_ROWS, GRID_W, cellFill, cellPoints } from './review-grid.utils'

const props = defineProps<{
  cells: CellView[]
  selectedResource: number | null
  selectedCell?: number | null
}>()
const emit = defineEmits<{ (event: 'cell-click', cellId: number): void }>()

// Old renderGrid: always draws the full 14×40 lattice; cells without data keep the empty fill.
const polygons = computed(() => {
  const byCell = new Map(props.cells.map((c) => [c.cell_id, c]))
  const rows: Array<{
    cellId: number
    points: string
    fill: string
    stroke: string
    strokeWidth: number
  }> = []
  for (let id = 0; id < GRID_COLS * GRID_ROWS; id++) {
    const cell = byCell.get(id)
    const selected =
      cell != null && props.selectedResource != null && cell.item_id === props.selectedResource
    const isSelectedCell = props.selectedCell === id
    rows.push({
      cellId: id,
      points: cellPoints(id),
      fill: isSelectedCell ? '#f4b860' : cell ? cellFill(cell) : '#20242b',
      stroke: isSelectedCell ? '#f5f7fb' : selected ? '#7fd1ff' : '#3a4048',
      strokeWidth: isSelectedCell || selected ? 2 : 1,
    })
  }
  return rows
})
</script>

<template>
  <svg
    :viewBox="`0 0 ${GRID_W} ${GRID_H}`"
    class="review-grid w-full rounded-lg border border-border bg-[#0e1013]"
    data-slot="review-grid"
  >
    <polygon
      v-for="polygon in polygons"
      :key="polygon.cellId"
      :data-cell="polygon.cellId"
      :points="polygon.points"
      :fill="polygon.fill"
      :stroke="polygon.stroke"
      :stroke-width="polygon.strokeWidth"
      class="cursor-pointer hover:stroke-[#7fd1ff]"
      @click="emit('cell-click', polygon.cellId)"
    />
  </svg>
</template>
