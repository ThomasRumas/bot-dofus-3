<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { useRouter } from 'vue-router'
import { Activity, CircleCheck, Sprout } from '@lucide/vue'
import { isRunActive, useBotStore } from '@/stores/bot/bot'
import { errMessage, toastError, toastSuccess } from '@/lib/toast'
import type { PathStep } from '@/services/studio/studio'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Checkbox } from '@/components/ui/checkbox'
import { Input } from '@/components/ui/input'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'

const store = useBotStore()
const router = useRouter()
const { run, jobs, job, resources, selected, worlds, world, path, pathCounts, pollError } =
  storeToRefs(store)

const resourceFilter = ref('')

const filteredResources = computed(() => {
  const needle = resourceFilter.value.trim().toLowerCase()
  if (!needle) return resources.value
  return resources.value.filter((resource) => resource.name.toLowerCase().includes(needle))
})

const selectedResources = computed(() =>
  resources.value.filter((resource) => selected.value.includes(resource.item_id)),
)

const runActive = computed(() => isRunActive(run.value))
// Generate needs a zone + at least one resource; Start needs a generated path and no active run.
const canGenerate = computed(() => world.value != null && selected.value.length > 0)
const canStart = computed(() => path.value != null && !runActive.value)
const firstStep = computed(() => path.value?.[0] ?? null)

const pathSubtitle = computed(() => {
  if (!path.value || !pathCounts.value) return 'No route generated yet.'
  const zone = worlds.value.find((entry) => entry.id === world.value)?.name
  const { step_count: steps, map_count: maps, resource_count: harvests } = pathCounts.value
  const counts =
    `${steps} step${steps === 1 ? '' : 's'}` +
    ` · ${maps} map${maps === 1 ? '' : 's'}` +
    ` · ${harvests} resource${harvests === 1 ? '' : 's'}`
  return zone ? `${zone} · ${counts}` : counts
})

// Full step details don't fit the canvas tiles — they live in the tile title.
function stepTitle(step: PathStep): string {
  const holds = step.item_ids.length
    ? `Holds: ${step.item_ids.map(resourceName).join(', ')}`
    : 'Holds: nothing'
  const next = step.direction ? `Next: ${step.direction}` : 'End of path'
  return `Map ${step.map_id} (world map ${step.world_map} · ${step.pos_x}, ${step.pos_y}) — ${holds} — ${next}`
}

// Run status card: design workflow steps (Configure → Preview → Harvest).
const workflow = ['Configure', 'Preview', 'Harvest']
const currentStep = computed(() => (runActive.value ? 3 : path.value != null ? 2 : 1))

function stepClasses(step: number): string {
  if (step === 3 && runActive.value) return 'bg-mint-soft text-mint'
  return step <= currentStep.value ? 'bg-gold-soft text-gold' : 'bg-muted text-muted-foreground'
}

const runTitle = computed(() => {
  switch (run.value?.state) {
    case 'running':
      return 'Harvesting the route'
    case 'stopping':
      return 'Stopping the run'
    case 'stopped':
      return 'Run stopped'
    case 'completed':
      return 'Run completed'
    case 'error':
      return 'Run failed'
    default:
      return 'Ready when you are'
  }
})

const runHint = computed(() => {
  if (runActive.value) return 'Run in progress'
  return path.value != null ? 'Ready · path validated' : 'Ready · no route yet'
})

const jobModel = computed({
  get: () => job.value ?? '',
  set: (value: string) => void onJob(value),
})
const worldModel = computed({
  get: () => (world.value != null ? String(world.value) : ''),
  set: (value: string) => store.setWorld(value === '' ? null : Number(value)),
})

// A failed run poll stops the loop and reports the error here (the store presents
// nothing); surface it once and clear it so a later failure can report again.
watch(pollError, (error) => {
  if (error == null) return
  toastError(errMessage(error))
  pollError.value = null
})

async function onJob(value: string) {
  try {
    await store.setJob(value === '' ? null : value)
  } catch (error) {
    toastError(errMessage(error))
  }
}

// On any launch/stop failure, refresh the current run so a 409 (RunAlreadyActive /
// NoActiveRun) surfaces the run the server actually has.
async function refreshRun() {
  try {
    await store.loadRun()
  } catch {
    // Keep the last known state; the action error is already toasted.
  }
}

async function generate() {
  if (!canGenerate.value) return
  try {
    await store.generatePath()
  } catch (error) {
    // The NoHarvestPositions 422 carries its full explanation in detail —
    // surface it verbatim.
    toastError(errMessage(error))
  }
}

async function start() {
  if (!canStart.value) return
  try {
    await store.startPath()
    toastSuccess('Path run started')
  } catch (error) {
    toastError(errMessage(error))
    await refreshRun()
  }
}

async function stopRun() {
  try {
    await store.stop()
    toastSuccess('Stop requested')
  } catch (error) {
    toastError(errMessage(error))
    await refreshRun()
  }
}

// The preview names the resources each map holds; the loaded job's list knows them.
function resourceName(itemId: number): string {
  return resources.value.find((resource) => resource.item_id === itemId)?.name ?? `#${itemId}`
}

const badgeVariant = computed(() => {
  switch (run.value?.state) {
    case 'running':
      return 'default'
    case 'error':
      return 'destructive'
    case 'stopping':
    case 'stopped':
    case 'completed':
      return 'secondary'
    default:
      return 'outline'
  }
})

onMounted(async () => {
  store.setViewMounted(true)
  try {
    await store.loadJobs()
  } catch (error) {
    toastError(errMessage(error))
  }
  try {
    await store.loadWorlds()
  } catch (error) {
    toastError(errMessage(error))
  }
  // Reflect an in-flight run immediately; the store polls while it stays active.
  try {
    await store.loadRun()
  } catch (error) {
    toastError(errMessage(error))
  }
})

onUnmounted(() => {
  store.setViewMounted(false)
})
</script>

<template>
  <div data-view="bot" class="space-y-6">
    <section class="flex flex-wrap items-center justify-between gap-6">
      <div class="max-w-2xl space-y-2">
        <p class="flex items-center gap-2 text-xs font-bold tracking-widest text-gold">
          <span class="h-0.5 w-6 bg-gold" />
          AUTOMATION CONSOLE
        </p>
        <h2 class="text-3xl font-bold">Plan the route. Harvest in rhythm.</h2>
        <p class="text-sm text-muted-foreground">
          Select resources and a zone. Review every map before the bot takes control.
        </p>
      </div>
      <div class="flex items-center gap-3">
        <Button variant="outline" size="lg" @click="router.push('/review')">
          Review mappings
        </Button>
        <Button size="lg" :disabled="!canGenerate" data-testid="generate-button" @click="generate">
          Generate route
        </Button>
      </div>
    </section>

    <div class="grid gap-6 xl:grid-cols-2">
      <Card>
        <CardHeader>
          <div class="flex items-start justify-between gap-4">
            <div class="space-y-1.5">
              <CardTitle>Build a harvest route</CardTitle>
              <CardDescription>
                Three choices. One optimized path. Up to 30 harvest steps, one zone.
              </CardDescription>
            </div>
            <Badge variant="secondary">Draft</Badge>
          </div>
        </CardHeader>
        <CardContent class="space-y-4">
          <div class="space-y-1.5">
            <label class="text-sm font-medium" for="bot-job">Job</label>
            <Select v-model="jobModel" data-testid="job-select">
              <SelectTrigger id="bot-job" class="w-full">
                <SelectValue placeholder="Select a job" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem v-for="name in jobs" :id="`job-${name}`" :key="name" :value="name">
                  {{ name }}
                </SelectItem>
              </SelectContent>
            </Select>
          </div>

          <div class="space-y-1.5">
            <label class="text-sm font-medium" for="bot-world">Zone</label>
            <Select v-model="worldModel" data-testid="zone-select">
              <SelectTrigger id="bot-world" class="w-full">
                <SelectValue placeholder="Select a zone" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem
                  v-for="zone in worlds"
                  :id="`zone-${zone.id}`"
                  :key="zone.id"
                  :value="String(zone.id)"
                >
                  {{ zone.name }}
                </SelectItem>
              </SelectContent>
            </Select>
          </div>

          <div class="space-y-1.5">
            <div class="flex items-center justify-between gap-4">
              <label class="text-sm font-medium" for="bot-resource-filter">Resources</label>
              <span class="text-sm text-muted-foreground" data-testid="selection-count">
                {{ selected.length }} selected
              </span>
            </div>
            <Input
              id="bot-resource-filter"
              v-model="resourceFilter"
              placeholder="Filter resources…"
            />
            <div
              class="max-h-64 space-y-0.5 overflow-y-auto rounded-md border p-1"
              data-testid="resource-list"
            >
              <label
                v-for="resource in filteredResources"
                :key="resource.item_id"
                class="flex cursor-pointer items-center gap-2 rounded-sm px-2 py-1.5 text-sm hover:bg-accent"
              >
                <Checkbox
                  :model-value="selected.includes(resource.item_id)"
                  :data-item="resource.item_id"
                  @update:model-value="store.toggleResource(resource.item_id, $event)"
                />
                <span>
                  {{ resource.name }}
                  <span class="text-muted-foreground">
                    (#{{ resource.item_id
                    }}<template v-if="resource.level != null"> · lv {{ resource.level }}</template
                    ><template v-if="resource.job"> · {{ resource.job }}</template
                    >)
                  </span>
                </span>
              </label>
              <p v-if="!filteredResources.length" class="px-2 py-1.5 text-sm text-muted-foreground">
                {{
                  job == null
                    ? 'Select a job first.'
                    : resources.length
                      ? 'No resources match the filter.'
                      : 'No resources available.'
                }}
              </p>
            </div>
          </div>

          <p v-if="runActive" class="text-sm text-muted-foreground">
            A run is active — stop it before launching again.
          </p>
          <p v-else class="text-sm text-muted-foreground">Path preview runs before launch.</p>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <div class="flex items-start justify-between gap-4">
            <div class="space-y-1.5">
              <CardTitle>Route preview</CardTitle>
              <CardDescription data-testid="path-count">{{ pathSubtitle }}</CardDescription>
            </div>
            <Badge v-if="path" variant="secondary">Ready</Badge>
          </div>
        </CardHeader>
        <CardContent class="space-y-4">
          <template v-if="path">
            <!-- shortcut: the design's gold route polyline is approximated by ordered tiles —
                 map geometry isn't in the path payload; upgrade when tiles carry coordinates. -->
            <div
              class="max-h-64 overflow-y-auto rounded-xl border border-[#243249] bg-[#0b1424] p-4"
              data-testid="path-list"
            >
              <div class="flex flex-wrap gap-2">
                <div
                  v-for="(step, index) in path"
                  :key="`${step.map_id}-${index}`"
                  class="flex h-11 w-16 flex-col items-center justify-center rounded-md border border-[#243249] text-xs font-medium"
                  :class="
                    step.item_ids.length ? 'bg-mint-soft text-mint' : 'bg-card text-foreground'
                  "
                  data-testid="path-step"
                  :title="stepTitle(step)"
                >
                  <!-- Coordinates, not the internal map id: that's what the player reads off the zone map. -->
                  <span>{{ step.pos_x }},{{ step.pos_y }}</span>
                  <span v-if="index === 0" class="text-[9px] font-bold tracking-wide text-gold"
                    >START</span
                  >
                  <span
                    v-else-if="index === path.length - 1"
                    class="text-[9px] font-bold tracking-wide text-gold"
                    >FINISH</span
                  >
                </div>
              </div>
            </div>
            <div
              class="flex flex-wrap items-center justify-between gap-2 text-xs"
              data-testid="path-stats"
            >
              <p class="flex items-center gap-4">
                <span class="font-medium">{{ path.length }} maps</span>
                <span class="text-muted-foreground"
                  >{{ selected.length }} resource{{ selected.length === 1 ? '' : 's' }}</span
                >
              </p>
              <p class="flex items-center gap-1.5 text-mint">
                <CircleCheck class="size-3.5" />
                Path validated
              </p>
            </div>
          </template>
          <p v-else class="text-sm text-muted-foreground">
            Generate a route to preview the maps before launch.
          </p>

          <p v-if="firstStep" class="text-sm text-muted-foreground" data-testid="first-map">
            Stand on map {{ firstStep.map_id }} (world map {{ firstStep.world_map }},
            {{ firstStep.pos_x }}, {{ firstStep.pos_y }}) — the path starts there.
          </p>
        </CardContent>
      </Card>
    </div>

    <div class="grid gap-6 xl:grid-cols-2">
      <Card>
        <CardHeader>
          <div class="flex items-start justify-between gap-4">
            <div class="flex items-center gap-2.5">
              <Activity class="size-[18px] shrink-0 text-mint" />
              <CardTitle>{{ runTitle }}</CardTitle>
            </div>
            <Badge :variant="badgeVariant" data-testid="run-state">{{
              run?.state ?? 'idle'
            }}</Badge>
          </div>
        </CardHeader>
        <CardContent class="space-y-4">
          <div class="flex flex-wrap items-center gap-4">
            <div v-for="(step, index) in workflow" :key="step" class="flex items-center gap-2">
              <span
                class="flex size-6 items-center justify-center rounded-md text-xs font-bold"
                :class="stepClasses(index + 1)"
              >
                {{ index + 1 }}
              </span>
              <span
                class="text-xs"
                :class="index + 1 <= currentStep ? 'text-foreground' : 'text-muted-foreground'"
              >
                {{ step }}
              </span>
            </div>
          </div>
          <p v-if="run?.map_index != null && run.map_count != null" data-testid="run-progress">
            Map {{ run.map_index }}/{{ run.map_count }}
            <template v-if="run.map_id != null">
              — map {{ run.map_id
              }}<template v-if="run.map_x != null && run.map_y != null">
                ({{ run.map_x }}, {{ run.map_y }})</template
              >
            </template>
          </p>
          <p v-if="run?.result" data-testid="run-result">
            Harvested {{ run.result.harvested }}/{{ run.result.available }} over
            {{ run.result.rounds }} round{{ run.result.rounds === 1 ? '' : 's' }}.
          </p>
          <p v-if="run?.error" class="text-sm text-destructive" data-testid="run-error">
            {{ run.error }}
          </p>
          <div class="flex flex-wrap items-center justify-between gap-3">
            <p class="text-xs text-muted-foreground">{{ runHint }}</p>
            <div class="flex flex-wrap gap-2">
              <Button :disabled="!canStart" data-testid="start-button" @click="start">
                Start
              </Button>
              <Button
                variant="outline"
                disabled
                title="Pause is not available in this version"
                data-testid="pause-button"
              >
                Pause
              </Button>
              <Button
                variant="destructive"
                :disabled="!runActive"
                data-testid="stop-button"
                @click="stopRun"
              >
                Stop
              </Button>
            </div>
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <div class="flex items-start justify-between gap-4">
            <div class="space-y-1.5">
              <CardTitle>Resource mix</CardTitle>
              <CardDescription>{{ selectedResources.length }} resources</CardDescription>
            </div>
          </div>
        </CardHeader>
        <CardContent>
          <div v-if="selectedResources.length" class="flex flex-wrap gap-3">
            <div
              v-for="resource in selectedResources"
              :key="resource.item_id"
              class="flex flex-col gap-1 rounded-lg bg-secondary px-3 py-2.5"
            >
              <p class="flex items-center gap-2 text-[13px] font-medium">
                <Sprout class="size-4 shrink-0 text-mint" />
                {{ resource.name }}
              </p>
              <p
                v-if="resource.level != null || resource.job"
                class="text-xs text-muted-foreground"
              >
                <span v-if="resource.level != null">lv {{ resource.level }}</span>
                <span v-if="resource.job"> · {{ resource.job }}</span>
              </p>
            </div>
          </div>
          <p v-else class="text-sm text-muted-foreground">No resources selected yet.</p>
        </CardContent>
      </Card>
    </div>
  </div>
</template>
