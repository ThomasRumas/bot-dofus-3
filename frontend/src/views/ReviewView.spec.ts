import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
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
import { toast } from 'vue-sonner'
import ReviewView from './ReviewView.vue'

vi.mock('@/services/studio/studio')
vi.mock('vue-sonner', () => {
  type ToastFn = (message: string, options?: { duration?: number }) => void
  const toastFn = () => vi.fn<ToastFn>()
  return {
    toast: { success: toastFn(), error: toastFn(), info: toastFn(), warning: toastFn() },
  }
})

const resourcesMock = vi.mocked(getReviewResources)
const regionsMock = vi.mocked(getReviewRegions)
const mapsMock = vi.mocked(getResourceMaps)
const cellsMock = vi.mocked(getMapCells)
const associateMock = vi.mocked(associateCell)
const toastSuccessMock = vi.mocked(toast.success)
const toastErrorMock = vi.mocked(toast.error)

const resources: ReviewResource[] = [
  {
    item_id: 5,
    name_fr: 'Herbe mock',
    name_en: 'Herb',
    level: 1,
    job: 'Gatherer',
    icon: 5,
    total: 10,
  },
]
const regions: Region[] = [{ area_id: 3, name: 'Astub' }]
const maps: ResourceMap[] = [
  { map_id: 9, world_map: 1, pos_x: 2, pos_y: 3, sub_area: 'Sub', region: 'Reg', area_id: 3 },
]
const cells: CellView[] = [{ cell_id: 12, gfx_ids: [7], item_id: 5, verified: false, farm: false }]
const mapCells: MapCells = { cells, farm_cells: [] }

async function mountView(query = '') {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/review', name: 'review', component: { template: '<div />' } }],
  })
  await router.push(`/review${query}`)
  await router.isReady()
  const wrapper = mount(ReviewView, {
    global: { plugins: [createPinia(), router] },
  })
  return { wrapper, router }
}

describe('ReviewView', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    resourcesMock.mockResolvedValue(resources)
    regionsMock.mockResolvedValue(regions)
    mapsMock.mockResolvedValue(maps)
    cellsMock.mockResolvedValue(mapCells)
    associateMock.mockResolvedValue({ old: null, new: null, superseded: [] })
  })

  it('starts with the old placeholder messages and fetches nothing', async () => {
    const { wrapper } = await mountView()

    await vi.waitFor(() => expect(wrapper.text()).toContain('Confirm every cell with confidence'))
    expect(wrapper.text()).toContain('Choose a resource to list its maps.')
    expect(wrapper.text()).toContain('Choose a map to draw the grid.')
    expect(mapsMock).not.toHaveBeenCalled()
    expect(cellsMock).not.toHaveBeenCalled()
  })

  it('applies a marker deep link, strips the query and draws the grid', async () => {
    const { wrapper, router } = await mountView('?resource=5&map=9')

    await vi.waitFor(() => expect(mapsMock).toHaveBeenCalledWith(5, undefined))
    expect(cellsMock).toHaveBeenCalledWith(9)
    await vi.waitFor(() => expect(router.currentRoute.value.query).toEqual({}))
    await vi.waitFor(() => expect(wrapper.findAll('polygon')).toHaveLength(14 * 40))
  })

  it('ignores an invalid deep-link param', async () => {
    const { wrapper } = await mountView('?resource=abc')

    await vi.waitFor(() => expect(wrapper.text()).toContain('Confirm every cell with confidence'))
    expect(mapsMock).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('Choose a resource to list its maps.')
  })

  it('keeps both placeholders for a map-only deep link, like the old app', async () => {
    const { wrapper } = await mountView('?map=9')

    await vi.waitFor(() => expect(wrapper.text()).toContain('Confirm every cell with confidence'))
    expect(mapsMock).not.toHaveBeenCalled()
    expect(cellsMock).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('Choose a resource to list its maps.')
    expect(wrapper.text()).toContain('Choose a map to draw the grid.')
  })

  it('associates a clicked cell, toasts the old message and reloads the grid', async () => {
    const { wrapper } = await mountView('?resource=5&map=9')
    await vi.waitFor(() => expect(wrapper.findAll('polygon')).toHaveLength(14 * 40))

    // Clicking a cell selects it; the Confirm button performs the association.
    await wrapper.get('polygon[data-cell="12"]').trigger('click')
    await vi.waitFor(() =>
      expect(wrapper.get('[data-testid="confirm-cell"]').attributes('disabled')).toBeUndefined(),
    )
    await wrapper.get('[data-testid="confirm-cell"]').trigger('click')

    await vi.waitFor(() => expect(associateMock).toHaveBeenCalledWith(9, 12, 5))
    expect(toastSuccessMock).toHaveBeenCalledWith('cell 12 -> Herbe mock', { duration: 3500 })
    await vi.waitFor(() => expect(cellsMock).toHaveBeenCalledTimes(2))
  })

  it('toasts the error when the association fails and keeps the grid', async () => {
    associateMock.mockRejectedValue(new Error('409: conflict'))
    const { wrapper } = await mountView('?resource=5&map=9')
    await vi.waitFor(() => expect(wrapper.findAll('polygon')).toHaveLength(14 * 40))

    await wrapper.get('polygon[data-cell="12"]').trigger('click')
    await vi.waitFor(() =>
      expect(wrapper.get('[data-testid="confirm-cell"]').attributes('disabled')).toBeUndefined(),
    )
    await wrapper.get('[data-testid="confirm-cell"]').trigger('click')

    await vi.waitFor(() =>
      expect(toastErrorMock).toHaveBeenCalledWith('409: conflict', { duration: 3500 }),
    )
    expect(cellsMock).toHaveBeenCalledTimes(1)
  })

  it('shows the old empty-maps message', async () => {
    mapsMock.mockResolvedValue([])

    const { wrapper } = await mountView('?resource=5')

    await vi.waitFor(() => expect(wrapper.text()).toContain('No maps for this resource.'))
    expect(cellsMock).not.toHaveBeenCalled()
  })

  it('toasts the load error when the options fail', async () => {
    resourcesMock.mockRejectedValue(new Error('500: boom'))

    const { wrapper } = await mountView()

    await vi.waitFor(() =>
      expect(toastErrorMock).toHaveBeenCalledWith('500: boom', { duration: 3500 }),
    )
    expect(wrapper.text()).toContain('Confirm every cell with confidence')
  })
})
