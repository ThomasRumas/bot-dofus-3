import { ref } from 'vue'
import { defineStore } from 'pinia'
import {
  generatePath as requestPath,
  getBotRun,
  getJobs,
  getViewerResources,
  getWorlds,
  startPathBotRun,
  stopBotRun,
  type HarvestRunInfo,
  type PathRoute,
  type PathStep,
  type ViewerResource,
  type WorldView,
} from '@/services/studio/studio'

/** Poll the current run this often while a run is active (spec D3). */
export const BOT_POLL_MS = 2000

/** A run is active while it runs or is mid cooperative-stop; terminal states are not. */
export function isRunActive(info: HarvestRunInfo | null): boolean {
  return info != null && (info.state === 'running' || info.state === 'stopping')
}

export const useBotStore = defineStore('bot', () => {
  const run = ref<HarvestRunInfo | null>(null)
  const jobs = ref<string[]>([])
  const job = ref<string | null>(null)
  const resources = ref<ViewerResource[]>([])
  const selected = ref<number[]>([])
  const worlds = ref<WorldView[]>([])
  const world = ref<number | null>(null)
  /** The generated route steps; null until generated, cleared whenever the inputs that shaped it change. */
  const path = ref<PathStep[] | null>(null)
  /** The route's counts (feature 021), set atomically with `path` and cleared with it. */
  const pathCounts = ref<Pick<PathRoute, 'step_count' | 'map_count' | 'resource_count'> | null>(
    null,
  )
  /** Last failed run poll (raw error); the mounted view toasts it and clears it. */
  const pollError = ref<unknown>(null)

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
      // The server went away mid-run: stop the failing loop and report it to the view.
      stopPolling()
      pollError.value = error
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

  /**
   * Fetch the harvesting jobs (Alchimiste, Bûcheron, …) of the job select.
   *
   * shortcut: BotView refetches jobs + worlds on every mount instead of reusing the loaded
   * store value (reactivity-005); both GETs are small and idempotent — revisit if a write
   * endpoint can change them server-side.
   */
  async function loadJobs() {
    jobs.value = await getJobs()
  }

  /** Fetch the visible worlds, flat and sorted by name (the zone select). */
  async function loadWorlds() {
    const list = await getWorlds()
    worlds.value = [...list].sort((a, b) => a.name.localeCompare(b.name))
  }

  /** Fetch the resources of the selected job; errors propagate to the caller. */
  async function loadResources() {
    resources.value = await getViewerResources(job.value ?? undefined)
  }

  /** Pick the job: the selection and any generated path belong to the old job — drop both. */
  async function setJob(next: string | null) {
    job.value = next
    selected.value = []
    path.value = null
    pathCounts.value = null
    await loadResources()
  }

  /** Pick the zone: the route was generated for the old zone — drop it. */
  function setWorld(next: number | null) {
    world.value = next
    path.value = null
    pathCounts.value = null
  }

  /** Toggle one resource; any change invalidates the generated path. */
  function toggleResource(itemId: number, checked: boolean | 'indeterminate') {
    const next = selected.value.filter((id) => id !== itemId)
    if (checked === true) next.push(itemId)
    selected.value = next
    path.value = null
    pathCounts.value = null
  }

  /** Generate the route for the zone + selection; errors propagate to the caller. */
  async function generatePath() {
    if (world.value == null || selected.value.length === 0) return
    const reqWorld = world.value
    const reqSelection = [...selected.value]
    const route = await requestPath(reqWorld, reqSelection)
    // A job/zone/resource change while the request was in flight invalidated the
    // inputs — drop the late route instead of resurrecting a stale path.
    if (world.value !== reqWorld || selected.value.join(',') !== reqSelection.join(',')) return
    path.value = route.maps
    pathCounts.value = {
      step_count: route.step_count,
      map_count: route.map_count,
      resource_count: route.resource_count,
    }
  }

  /** Fetch the current run; polls while it stays active, stops on terminal states. */
  async function loadRun() {
    run.value = await getBotRun()
    syncPolling()
  }

  /** Launch the path run ("my character is on map 1 — go"); a path must exist. */
  async function startPath() {
    if (path.value == null) return
    run.value = await startPathBotRun(path.value, [...selected.value])
    syncPolling()
  }

  /** Request the cooperative stop; the runner ends between cells. */
  async function stop() {
    run.value = await stopBotRun()
    syncPolling()
  }

  return {
    run,
    jobs,
    job,
    resources,
    selected,
    worlds,
    world,
    path,
    pathCounts,
    pollError,
    loadJobs,
    loadWorlds,
    loadResources,
    setJob,
    setWorld,
    toggleResource,
    generatePath,
    loadRun,
    startPath,
    stop,
    stopPolling,
    setViewMounted,
  }
})
