import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import {
  getViewerResources,
  getWorlds,
  type ViewerResource,
  type WorldView,
} from '@/services/studio/studio'
import { toast } from 'vue-sonner'
import ViewerView from './ViewerView.vue'

vi.mock('@/services/studio/studio')
vi.mock('vue-sonner', () => {
  type ToastFn = (message: string, options?: { duration?: number }) => void
  const toastFn = () => vi.fn<ToastFn>()
  return {
    toast: { success: toastFn(), error: toastFn(), info: toastFn(), warning: toastFn() },
  }
})
// Leaflet needs a real browser layout engine; the tile map is verified live against the
// backend instead. Everything around it (sidebar, picker, world select) is unit-tested here.
vi.mock('@/components/viewer/TileMapView.vue', async () => {
  const { defineComponent, h } = await import('vue')
  return {
    default: defineComponent({
      name: 'TileMapViewStub',
      props: { world: { type: Object, required: true } },
      setup: (props) => () => h('div', { 'data-tilemap-stub': String(props.world.id) }),
    }),
  }
})

const worldsMock = vi.mocked(getWorlds)
const resourcesMock = vi.mocked(getViewerResources)
const toastErrorMock = vi.mocked(toast.error)

function world(id: number, name: string): WorldView {
  return {
    id,
    name,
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

const resources: ViewerResource[] = [
  { item_id: 11, name: 'Herbe', level: 1, job: 'Gatherer', icon: 11 },
  { item_id: 12, name: 'Farine', level: 2, job: 'Baker', icon: 12 },
]

function mountView() {
  const pinia = createPinia()
  const wrapper = mount(ViewerView, { global: { plugins: [pinia] } })
  return { wrapper, pinia }
}

describe('ViewerView', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('shows the old message when the backend has no worlds', async () => {
    worldsMock.mockResolvedValue([])
    resourcesMock.mockResolvedValue([])

    const { wrapper } = mountView()

    await vi.waitFor(() =>
      expect(wrapper.text()).toContain('No world metadata (run the fetch script).'),
    )
    expect(wrapper.find('[data-tilemap-stub]').exists()).toBe(false)
  })

  it('renders the sidebar, resource picker, tile map and world select', async () => {
    worldsMock.mockResolvedValue([world(1, 'World One'), world(2, 'World Two')])
    resourcesMock.mockResolvedValue(resources)

    const { wrapper } = mountView()

    await vi.waitFor(() => expect(wrapper.find('[data-tilemap-stub]').exists()).toBe(true))
    expect(wrapper.get('[data-tilemap-stub]').attributes('data-tilemap-stub')).toBe('1')
    expect(wrapper.text()).toContain('Harvest resources')
    expect(wrapper.text()).toContain('(2)')
    expect(wrapper.text()).toContain('Baker')
    expect(wrapper.text()).toContain('Gatherer')
    // World defaults to the first one; the select trigger exists for switching.
    expect(wrapper.find('[data-slot="select-trigger"]').exists()).toBe(true)
  })

  it('toasts the load error when worlds fail', async () => {
    worldsMock.mockRejectedValue(new Error('503: down'))

    mountView()

    await vi.waitFor(() =>
      expect(toastErrorMock).toHaveBeenCalledWith('503: down', { duration: 3500 }),
    )
  })
})
