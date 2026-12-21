import { ref } from 'vue'
import { defineStore } from 'pinia'
import { getDashboard, type DashboardRow } from '@/services/studio/studio'

export const useDashboardStore = defineStore('dashboard', () => {
  const rows = ref<DashboardRow[]>([])

  /** Fetch the dashboard rows; errors propagate to the caller (view toasts them). */
  async function load() {
    rows.value = await getDashboard()
  }

  return { rows, load }
})
