import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import {
  associateCell,
  getMapCells,
  getResourceMaps,
  getReviewRegions,
  getReviewResources,
  type CellView,
  type MapCells,
  type Region,
  type ResourceMap,
  type ReviewResource,
} from '@/services/studio/studio'
import { useReviewStore } from './review'

vi.mock('@/services/studio/studio')

const resourcesMock = vi.mocked(getReviewResources)
const regionsMock = vi.mocked(getReviewRegions)
const mapsMock = vi.mocked(getResourceMaps)
const cellsMock = vi.mocked(getMapCells)
const associateMock = vi.mocked(associateCell)

function reviewResource(itemId: number): ReviewResource {
  return {
    item_id: itemId,
    name_fr: `Herbe ${itemId}`,
    name_en: `Herb ${itemId}`,
    level: 1,
    job: 'Gatherer',
    icon: itemId,
    total: 10,
  }
}

function region(areaId: number): Region {
  return { area_id: areaId, name: `Region ${areaId}` }
}

function resourceMap(mapId: number): ResourceMap {
  return {
    map_id: mapId,
    world_map: 1,
    pos_x: mapId,
    pos_y: mapId + 1,
    sub_area: 'Sub',
    region: 'Reg',
    area_id: 3,
  }
}

function cell(itemId: number | null, verified = false, farm = false): CellView {
  return { cell_id: 12, gfx_ids: [1], item_id: itemId, verified, farm }
}

const mapCells: MapCells = { cells: [cell(5)], farm_cells: [] }

describe('review store', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
    resourcesMock.mockResolvedValue([reviewResource(5), reviewResource(6)])
    regionsMock.mockResolvedValue([region(3)])
    mapsMock.mockResolvedValue([resourceMap(9)])
    cellsMock.mockResolvedValue(mapCells)
    associateMock.mockResolvedValue({ old: null, new: null, superseded: [] })
  })

  it('loads the resource and region options', async () => {
    const store = useReviewStore()

    await store.loadOptions()

    expect(store.resources.map((entry) => entry.item_id)).toEqual([5, 6])
    expect(store.regions).toEqual([region(3)])
  })

  it('selecting a resource clears the map but keeps the region', async () => {
    const store = useReviewStore()
    store.selectRegion(3)
    store.selectMap(9)

    store.selectResource(5)

    expect(store.resource).toBe(5)
    expect(store.region).toBe(3)
    expect(store.map).toBeNull()
  })

  it('selecting a region clears the map but keeps the resource', async () => {
    const store = useReviewStore()
    store.selectResource(5)
    store.selectMap(9)

    store.selectRegion(3)
    expect(store.region).toBe(3)
    expect(store.resource).toBe(5)
    expect(store.map).toBeNull()

    store.selectRegion(null)
    expect(store.region).toBeNull()
    expect(store.map).toBeNull()
  })

  it('loads maps without a region filter when no region is set', async () => {
    const store = useReviewStore()
    store.selectResource(5)

    await store.loadMaps()

    expect(mapsMock).toHaveBeenCalledWith(5, undefined)
    expect(store.maps).toEqual([resourceMap(9)])
  })

  it('loads maps with the selected region filter', async () => {
    const store = useReviewStore()
    store.selectResource(5)
    store.selectRegion(3)

    await store.loadMaps()

    expect(mapsMock).toHaveBeenCalledWith(5, 3)
  })

  it('clears maps without fetching when no resource is selected', async () => {
    const store = useReviewStore()

    await store.loadMaps()

    expect(mapsMock).not.toHaveBeenCalled()
    expect(store.maps).toEqual([])
  })

  it('loads cells for the selected map and clears them when the map goes away', async () => {
    const store = useReviewStore()
    store.selectMap(9)

    await store.loadCells()
    expect(cellsMock).toHaveBeenCalledWith(9)
    expect(store.cells).toEqual([cell(5)])

    store.selectMap(11)
    store.selectResource(6) // clears the map
    await store.loadCells()
    expect(cellsMock).toHaveBeenCalledTimes(1)
    expect(store.cells).toBeNull()
  })

  it('drops a maps list that resolves after the resource changed mid-flight', async () => {
    let resolveLate: (maps: ResourceMap[]) => void = () => {}
    mapsMock.mockImplementationOnce(
      () => new Promise<ResourceMap[]>((resolve) => (resolveLate = resolve)),
    )
    const store = useReviewStore()
    store.selectResource(5)
    const late = store.loadMaps() // in flight for resource 5

    store.selectResource(6)
    await store.loadMaps() // resource 6's list lands first
    expect(store.maps).toEqual([resourceMap(9)])

    resolveLate([resourceMap(7)]) // the late resource-5 response arrives after
    await late

    expect(store.maps).toEqual([resourceMap(9)]) // the stale list was dropped
  })

  it('drops cells that resolve after the map changed mid-flight', async () => {
    let resolveLate: (cells: MapCells) => void = () => {}
    cellsMock.mockImplementationOnce(
      () => new Promise<MapCells>((resolve) => (resolveLate = resolve)),
    )
    const store = useReviewStore()
    store.selectMap(9)
    const late = store.loadCells() // in flight for map 9

    store.selectMap(11)
    resolveLate(mapCells) // the late map-9 response arrives after the switch
    await late

    expect(store.cells).toBeNull() // the stale cells were dropped, nothing drawn
  })

  it('posts the association through the service', async () => {
    const store = useReviewStore()

    await store.associate(9, 12, 5)

    expect(associateMock).toHaveBeenCalledWith(9, 12, 5)
  })

  it('applies integer deep-link query params', () => {
    const store = useReviewStore()

    store.applyQuery({ resource: '5', map: '9' })

    expect(store.resource).toBe(5)
    expect(store.map).toBe(9)
  })

  it('ignores invalid, missing or array query params', () => {
    const store = useReviewStore()

    store.applyQuery({ resource: 'abc', map: '' })
    expect(store.resource).toBeNull()
    expect(store.map).toBeNull()

    store.applyQuery({})
    expect(store.resource).toBeNull()

    store.applyQuery({ resource: ['5'], map: ['9', '1'] })
    expect(store.resource).toBe(5)
    expect(store.map).toBe(9)
  })
})
