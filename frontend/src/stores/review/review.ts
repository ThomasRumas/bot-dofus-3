import { ref } from 'vue'
import { defineStore } from 'pinia'
import {
  associateCell,
  getMapCells,
  getResourceMaps,
  getReviewRegions,
  getReviewResources,
  type CellView,
  type Region,
  type ResourceMap,
  type ReviewResource,
} from '@/services/studio/studio'

/** Route query values arrive as string | string[] | null; only accept clean integers (EC-5). */
function toIntParam(value: unknown): number | null {
  const raw = Array.isArray(value) ? value[0] : value
  if (typeof raw !== 'string' || raw.trim() === '') return null
  const parsed = Number(raw)
  return Number.isInteger(parsed) ? parsed : null
}

export const useReviewStore = defineStore('review', () => {
  const resources = ref<ReviewResource[]>([])
  const regions = ref<Region[]>([])
  const maps = ref<ResourceMap[]>([])
  /** null = no map selected (grid area shows its placeholder); [] = map with zero cells. */
  const cells = ref<CellView[] | null>(null)
  const resource = ref<number | null>(null)
  const region = ref<number | null>(null)
  const map = ref<number | null>(null)

  /** Resources + regions dropdown sources, fetched together like the old RENDER.review did. */
  async function loadOptions() {
    const [loadedResources, loadedRegions] = await Promise.all([
      getReviewResources(),
      getReviewRegions(),
    ])
    resources.value = loadedResources
    regions.value = loadedRegions
  }

  // Old change handlers: picking a resource or region clears the map selection;
  // picking a map keeps everything else.
  function selectResource(id: number) {
    resource.value = id
    map.value = null
  }

  function selectRegion(id: number | null) {
    region.value = id
    map.value = null
  }

  function selectMap(id: number) {
    map.value = id
  }

  async function loadMaps() {
    if (resource.value == null) {
      maps.value = []
      return
    }
    maps.value = await getResourceMaps(resource.value, region.value ?? undefined)
  }

  async function loadCells() {
    if (map.value == null) {
      cells.value = null
      return
    }
    const data = await getMapCells(map.value)
    cells.value = data.cells
  }

  function associate(mapId: number, cellId: number, itemId: number) {
    return associateCell(mapId, cellId, itemId)
  }

  /** Apply ?resource=&map= deep-link params (viewer marker click); invalid values are ignored. */
  function applyQuery(query: { resource?: unknown; map?: unknown }) {
    const res = toIntParam(query.resource)
    const mapId = toIntParam(query.map)
    if (res != null) resource.value = res
    if (mapId != null) map.value = mapId
  }

  return {
    resources,
    regions,
    maps,
    cells,
    resource,
    region,
    map,
    loadOptions,
    selectResource,
    selectRegion,
    selectMap,
    loadMaps,
    loadCells,
    associate,
    applyQuery,
  }
})
