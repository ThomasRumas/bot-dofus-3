import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import {
  getHarvest,
  getMapAt,
  type HarvestPosition,
  type ViewerResource,
  type WorldView,
} from '@/services/studio/studio'
import { useViewerStore } from '@/stores/viewer/viewer'
import TileMapView from './TileMapView.vue'

vi.mock('@/services/studio/studio')
vi.mock('vue-sonner', () => {
  type ToastFn = (message: string, options?: { duration?: number }) => void
  const toastFn = () => vi.fn<ToastFn>()
  return {
    toast: { success: toastFn(), error: toastFn(), info: toastFn(), warning: toastFn() },
  }
})

// Minimal Leaflet double: the component only needs map/layer/marker plumbing, and the
// real map needs a browser layout engine. The recorder lets tests inspect what was drawn.
const recorder = vi.hoisted(() => ({
  markers: [] as Array<{ tooltip: string | null; click: (() => void) | null }>,
  layerGroups: [] as Array<{ layers: unknown[] }>,
}))

vi.mock('leaflet', () => {
  function layerGroup() {
    const group = {
      layers: [] as unknown[],
      addTo: () => group,
      clearLayers: () => {
        group.layers.length = 0
      },
      addLayer: (layer: unknown) => {
        group.layers.push(layer)
      },
    }
    recorder.layerGroups.push(group)
    return group
  }
  function marker() {
    const entry = { tooltip: null as string | null, click: null as (() => void) | null }
    recorder.markers.push(entry)
    return {
      bindTooltip: (text: string) => {
        entry.tooltip = text
        return entry
      },
      on: (event: string, handler: () => void) => {
        if (event === 'click') entry.click = handler
        return entry
      },
    }
  }
  const mapInstance = {
    unproject: (point: [number, number]) => point,
    fitBounds: () => {},
    invalidateSize: () => {},
    remove: () => {},
  }
  return {
    default: {
      CRS: { Simple: {} },
      map: () => mapInstance,
      latLngBounds: (a: unknown, b: unknown) => ({ a, b }),
      tileLayer: () => ({ addTo: () => {} }),
      layerGroup,
      marker,
      icon: (options: unknown) => options,
    },
  }
})

const harvestMock = vi.mocked(getHarvest)
const mapAtMock = vi.mocked(getMapAt)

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

const herb: ViewerResource = { item_id: 11, name: 'Herbe', level: 1, job: 'Gatherer', icon: 11 }
const positions: HarvestPosition[] = [{ x: 1, y: 2, itemId: 11, count: 3 }]

function mountTileMap(worldId: number) {
  const pinia = createPinia()
  setActivePinia(pinia)
  const store = useViewerStore()
  store.toggleResource(herb, true)
  return mount(TileMapView, {
    props: { world: world(worldId) },
    global: { plugins: [pinia] },
  })
}

enableAutoUnmount(afterEach)

describe('TileMapView', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    recorder.markers.length = 0
    recorder.layerGroups.length = 0
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('draws one marker per selected resource position', async () => {
    harvestMock.mockResolvedValue(positions)

    mountTileMap(1)
    await flushPromises()

    expect(harvestMock).toHaveBeenCalledWith(1)
    expect(recorder.layerGroups[0]!.layers).toHaveLength(1)
    expect(recorder.markers[0]!.tooltip).toContain('Herbe ×3')
  })

  it('drops the markers of a world whose harvest resolves after the switch', async () => {
    let resolveLate: (positions: HarvestPosition[]) => void = () => {}
    harvestMock
      .mockImplementationOnce(
        () => new Promise<HarvestPosition[]>((resolve) => (resolveLate = resolve)),
      )
      .mockImplementationOnce(() => Promise.resolve(positions))

    const wrapper = mountTileMap(1)
    await flushPromises() // world 1's draw is in flight

    await wrapper.setProps({ world: world(2) })
    await flushPromises() // the switch redraws world 2, whose harvest resolves

    resolveLate(positions) // the late world-1 response arrives after the switch
    await flushPromises()

    expect(recorder.layerGroups[0]!.layers).toHaveLength(0) // stale draw dropped
    expect(recorder.layerGroups[1]!.layers).toHaveLength(1) // world 2's marker drawn
  })

  it('opens the review deep link when a marker is clicked', async () => {
    mapAtMock.mockResolvedValue({ map_id: 42, world_map: 1, pos_x: 1, pos_y: 2 })
    const openSpy = vi.spyOn(window, 'open').mockImplementation(() => null)
    harvestMock.mockResolvedValue(positions)

    mountTileMap(1)
    await flushPromises()

    recorder.markers[0]!.click!()
    await flushPromises()

    expect(mapAtMock).toHaveBeenCalledWith(1, 1, 2)
    expect(openSpy).toHaveBeenCalledWith('/review?resource=11&map=42', '_blank')
  })
})
