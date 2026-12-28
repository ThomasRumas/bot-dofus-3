import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import {
  getHarvest,
  getViewerResources,
  getWorlds,
  type HarvestPosition,
  type ViewerResource,
  type WorldView,
} from '@/services/studio/studio'
import { useViewerStore } from './viewer'

vi.mock('@/services/studio/studio')

const worldsMock = vi.mocked(getWorlds)
const resourcesMock = vi.mocked(getViewerResources)
const harvestMock = vi.mocked(getHarvest)

function world(id: number): WorldView {
  return {
    id,
    name: `World ${id}`,
    originX: 0,
    originY: 0,
    cellW: 1,
    cellH: 1,
    width: 100,
    height: 100,
    maxZoom: 3,
    tileSize: 256,
  }
}

function resource(itemId: number, job = 'Gatherer'): ViewerResource {
  return { item_id: itemId, name: `Res ${itemId}`, level: 1, job, icon: itemId }
}

const positions: HarvestPosition[] = [
  { x: 1, y: 2, itemId: 11, count: 3 },
  { x: 4, y: 5, itemId: 12, count: 1 },
]

describe('viewer store', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
    worldsMock.mockResolvedValue([world(1), world(2)])
    resourcesMock.mockResolvedValue([resource(11), resource(12, 'Baker')])
    harvestMock.mockResolvedValue(positions)
  })

  it('loads worlds and resources and defaults to the first world', async () => {
    const store = useViewerStore()

    await store.load()

    expect(store.worlds).toHaveLength(2)
    expect(store.resources).toHaveLength(2)
    expect(store.world).toBe(1)
    expect(store.currentWorld?.id).toBe(1)
  })

  it('keeps a previously selected world that still exists', async () => {
    const store = useViewerStore()
    store.setWorld(2)

    await store.load()

    expect(store.world).toBe(2)
  })

  it('leaves the world null when there are no worlds', async () => {
    worldsMock.mockResolvedValue([])
    const store = useViewerStore()

    await store.load()

    expect(store.world).toBeNull()
    expect(store.currentWorld).toBeNull()
  })

  it('adds, de-duplicates and removes selected resources', () => {
    const store = useViewerStore()
    const first = resource(11)

    store.toggleResource(first, true)
    store.toggleResource(first, true)
    expect(store.selected).toHaveLength(1)

    store.toggleResource(resource(12), true)
    expect(store.selected.map((entry) => entry.item_id)).toEqual([11, 12])

    store.toggleResource(first, false)
    expect(store.selected.map((entry) => entry.item_id)).toEqual([12])
  })

  it('caches harvest positions per world and does not refetch on revisit', async () => {
    const store = useViewerStore()

    await expect(store.harvestFor(1)).resolves.toEqual(positions)
    await expect(store.harvestFor(1)).resolves.toEqual(positions)
    expect(harvestMock).toHaveBeenCalledTimes(1)

    await store.harvestFor(2)
    expect(harvestMock).toHaveBeenCalledTimes(2)
    expect(harvestMock).toHaveBeenLastCalledWith(2)
  })

  it('shares one in-flight harvest fetch between concurrent callers of a world', async () => {
    let resolveHarvest: (positions: HarvestPosition[]) => void = () => {}
    harvestMock.mockImplementationOnce(
      () => new Promise<HarvestPosition[]>((resolve) => (resolveHarvest = resolve)),
    )
    const store = useViewerStore()

    const first = store.harvestFor(1)
    const second = store.harvestFor(1) // same world while the first fetch is in flight
    resolveHarvest(positions)

    await expect(first).resolves.toEqual(positions)
    await expect(second).resolves.toEqual(positions)
    expect(harvestMock).toHaveBeenCalledTimes(1)
  })

  it('does not cache failed harvest fetches', async () => {
    harvestMock.mockRejectedValueOnce(new Error('500: boom'))
    const store = useViewerStore()

    await expect(store.harvestFor(1)).rejects.toThrow('500: boom')
    await store.harvestFor(1)
    expect(harvestMock).toHaveBeenCalledTimes(2)
    expect(store.harvestCache[1]).toEqual(positions)
  })

  it('propagates world and resource load errors', async () => {
    worldsMock.mockRejectedValue(new Error('503: down'))
    const store = useViewerStore()

    await expect(store.load()).rejects.toThrow('503: down')
  })
})
