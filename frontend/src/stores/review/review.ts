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
    const reqResource = resource.value
    const reqRegion = region.value
    const loaded = await getResourceMaps(reqResource, reqRegion ?? undefined)
    // Resource/region changed while the request was in flight — drop the late list
    // instead of replacing the maps of the current selection.
    if (resource.value !== reqResource || region.value !== reqRegion) return
    maps.value = loaded
  }

  async function loadCells() {
    if (map.value == null) {
      cells.value = null
      return
    }
    const reqMap = map.value
    const loaded = await getMapCells(reqMap)
    // The map changed (or went away) while the request was in flight — drop the late cells.
    if (map.value !== reqMap) return
    cells.value = loaded.cells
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
