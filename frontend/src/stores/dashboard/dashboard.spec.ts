import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { getDashboard, type DashboardRow } from '@/services/studio/studio'
import { useDashboardStore } from './dashboard'

vi.mock('@/services/studio/studio')

const dashboardMock = vi.mocked(getDashboard)

function row(itemId: number, nameFr: string, pairs: DashboardRow['pairs']): DashboardRow {
  return {
    item_id: itemId,
    name_fr: nameFr,
    name_en: nameFr,
    level: 1,
    job: 'Gatherer',
    icon: 1,
    total: 10,
    pairs,
  }
}

describe('dashboard store', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
  })

  it('loads the dashboard rows', async () => {
    dashboardMock.mockResolvedValue([
      row(1, 'Herbe', [{ gfx_id: 7, status: 'CONFIRMED', confidence: 0.9 }]),
    ])
    const store = useDashboardStore()

    await store.load()

    expect(store.rows).toHaveLength(1)
    expect(store.rows[0]?.name_fr).toBe('Herbe')
  })

  it('propagates load errors to the caller', async () => {
    dashboardMock.mockRejectedValue(new Error('500: boom'))
    const store = useDashboardStore()

    await expect(store.load()).rejects.toThrow('500: boom')
    expect(store.rows).toEqual([])
  })
})
