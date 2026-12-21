import { ref } from 'vue'
import { defineStore } from 'pinia'
import {
  getBotRun,
  getReviewResources,
  startBotRun,
  stopBotRun,
  type HarvestRunInfo,
  type ReviewResource,
} from '@/services/studio/studio'
import { errMessage, toastError } from '@/lib/toast'

/** Poll the current run this often while a run is active (spec D3). */
export const BOT_POLL_MS = 2000

/** A run is active while it runs or is mid cooperative-stop; terminal states are not. */
export function isRunActive(info: HarvestRunInfo | null): boolean {
  return info != null && (info.state === 'running' || info.state === 'stopping')
}

export const useBotStore = defineStore('bot', () => {
  const run = ref<HarvestRunInfo | null>(null)
  const resources = ref<ReviewResource[]>([])
  const selected = ref<number[]>([])

  let timer: ReturnType<typeof setInterval> | null = null
  // The store outlives the view: a poll/start resolving after unmount must not
  // restart the interval, so syncPolling only arms the timer while mounted.
  let viewMounted = true

  function stopPolling() {
    if (timer !== null) {
      clearInterval(timer)
      timer = null
    }
  }

  async function poll() {
    try {
      await loadRun()
    } catch (error) {
      // The server went away mid-run: stop the failing loop and surface it once.
      stopPolling()
      toastError(errMessage(error))
    }
  }

  /** Keep the poll interval in sync with the current run state and the mounted view. */
  function syncPolling() {
    if (viewMounted && isRunActive(run.value)) {
      timer ??= setInterval(poll, BOT_POLL_MS)
    } else {
      stopPolling()
    }
  }

  /** View lifecycle: unmount stops polling for good (even mid-flight); remount re-arms it. */
  function setViewMounted(mounted: boolean) {
    viewMounted = mounted
    if (mounted) syncPolling()
    else stopPolling()
  }

  /** Fetch the resource list for the multi-select; errors propagate to the caller. */
  async function loadResources() {
    resources.value = await getReviewResources()
  }

  /** Fetch the current run; polls while it stays active, stops on terminal states. */
  async function loadRun() {
    run.value = await getBotRun()
    syncPolling()
  }

  /** Launch the bot on the selected resources; the view validates coords and selection. */
  async function start(mapX: number, mapY: number) {
    run.value = await startBotRun(mapX, mapY, [...selected.value])
    syncPolling()
  }

  /** Request the cooperative stop; the runner ends between cells. */
  async function stop() {
    run.value = await stopBotRun()
    syncPolling()
  }

  return {
    run,
    resources,
    selected,
    loadResources,
    loadRun,
    start,
    stop,
    stopPolling,
    setViewMounted,
  }
})
