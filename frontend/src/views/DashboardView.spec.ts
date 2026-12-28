import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { getDashboard, type DashboardRow } from '@/services/studio/studio'
import { toast } from 'vue-sonner'
import DashboardView from './DashboardView.vue'

vi.mock('@/services/studio/studio')
vi.mock('vue-sonner', () => {
  type ToastFn = (message: string, options?: { duration?: number }) => void
  const toastFn = () => vi.fn<ToastFn>()
  return {
    toast: { success: toastFn(), error: toastFn(), info: toastFn(), warning: toastFn() },
  }
})

const dashboardMock = vi.mocked(getDashboard)
const toastErrorMock = vi.mocked(toast.error)

function row(overrides: Partial<DashboardRow> & { item_id: number }): DashboardRow {
  return {
    name_fr: 'Herbe',
    name_en: 'Herb',
    level: 1,
    job: 'Gatherer',
    icon: 1,
    total: 10,
    pairs: [],
    ...overrides,
  }
}

function mountView() {
  return mount(DashboardView, { global: { plugins: [createPinia()] } })
}

describe('DashboardView', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('renders resources, ranked pairs and best confidence like the old table', async () => {
    dashboardMock.mockResolvedValue([
      row({
        item_id: 5,
        name_fr: 'Herbe mock',
        pairs: [
          { gfx_id: 7, status: 'CONFIRMED', confidence: 0.9512 },
          { gfx_id: 8, status: 'PROBABLE', confidence: 0.4 },
        ],
      }),
      row({ item_id: 6, name_fr: 'Poireau', pairs: [] }),
    ])

    const wrapper = mountView()

    await vi.waitFor(() => expect(wrapper.text()).toContain('gfx 7'))
    expect(wrapper.text()).toContain('Resources & confidence')
    expect(wrapper.text()).toContain(
      '2 harvest resources · pairs ranked by tier score (bot cells > bot global > human > Dofus Maps > Hungarian)',
    )
    expect(wrapper.text()).toContain('Herbe mock (5)')
    expect(wrapper.text()).toContain('CONFIRMED')
    expect(wrapper.text()).toContain('gfx 7 · 0.95')
    expect(wrapper.text()).toContain('PROBABLE')
    expect(wrapper.text()).toContain('gfx 8 · 0.40')
    // Empty pairs: "no association" cell and "—" best confidence.
    expect(wrapper.text()).toContain('no association')
    expect(wrapper.text()).toContain('—')
  })

  it('toasts the load error when the dashboard fetch fails', async () => {
    dashboardMock.mockRejectedValue(new Error('500: boom'))

    mountView()

    await vi.waitFor(() =>
      expect(toastErrorMock).toHaveBeenCalledWith('500: boom', { duration: 3500 }),
    )
  })
})
