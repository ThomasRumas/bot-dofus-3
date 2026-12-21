<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { storeToRefs } from 'pinia'
import { isRunActive, useBotStore } from '@/stores/bot/bot'
import { errMessage, toastError, toastSuccess } from '@/lib/toast'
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
const { run, jobs, job, resources, selected, worlds, world, path } = storeToRefs(store)

const resourceFilter = ref('')

const filteredResources = computed(() => {
  const needle = resourceFilter.value.trim().toLowerCase()
  if (!needle) return resources.value
  return resources.value.filter((resource) => resource.name.toLowerCase().includes(needle))
})

const runActive = computed(() => isRunActive(run.value))
// Generate needs a zone + at least one resource; Start needs a generated path and no active run.
const canGenerate = computed(() => world.value != null && selected.value.length > 0)
const canStart = computed(() => path.value != null && !runActive.value)
const firstStep = computed(() => path.value?.[0] ?? null)

const jobModel = computed({
  get: () => job.value ?? '',
  set: (value: string) => void onJob(value),
})
const worldModel = computed({
  get: () => (world.value != null ? String(world.value) : ''),
  set: (value: string) => store.setWorld(value === '' ? null : Number(value)),
})

// 409/422 bodies are {"detail": "..."} inside the apiGet error message ("409: {...}").
function detailOf(error: unknown): string {
  const message = errMessage(error)
  const match = message.match(/^\d+: (.*)$/s)
  if (match?.[1]) {
    try {
      const body = JSON.parse(match[1]) as { detail?: unknown }
      if (typeof body.detail === 'string') return body.detail
    } catch {
      // Not JSON: fall through to the raw message.
    }
  }
  return message
}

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
    // The three path 422s (RouteTooLong / NoHarvestPositions / UnreachableMaps)
    // carry their full explanation in detail — surface it verbatim.
    toastError(detailOf(error))
  }
}

async function start() {
  if (!canStart.value) return
  try {
    await store.startPath()
    toastSuccess('Path run started')
  } catch (error) {
    toastError(detailOf(error))
    await refreshRun()
  }
}

async function stopRun() {
  try {
    await store.stop()
    toastSuccess('Stop requested')
  } catch (error) {
    toastError(detailOf(error))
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
  <div data-view="bot" class="space-y-4">
    <Card>
      <CardHeader>
        <CardTitle>Launch harvest</CardTitle>
        <CardDescription>
          Pick a job, its resources and a zone; the path is previewed before launch. Max 50 maps,
          one zone.
        </CardDescription>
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
          <label class="text-sm font-medium" for="bot-resource-filter">Resources</label>
          <Input id="bot-resource-filter" v-model="resourceFilter" placeholder="Filter by name…" />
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
          <p class="text-sm text-muted-foreground" data-testid="selection-count">
            {{ selected.length }} selected
          </p>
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

        <Button :disabled="!canGenerate" data-testid="generate-button" @click="generate">
          Generate path
        </Button>
        <p v-if="runActive" class="text-sm text-muted-foreground">
          A run is active — stop it before launching again.
        </p>
      </CardContent>
    </Card>

    <Card v-if="path">
      <CardHeader>
        <CardTitle>Path preview</CardTitle>
        <CardDescription data-testid="path-count">
          {{ path.length }} maps — max 50 maps, one zone.
        </CardDescription>
      </CardHeader>
      <CardContent class="space-y-4">
        <ol class="space-y-1" data-testid="path-list">
          <li
            v-for="(step, index) in path"
            :key="`${step.map_id}-${index}`"
            class="rounded-sm border p-2 text-sm"
            data-testid="path-step"
          >
            <span class="font-medium">{{ index + 1 }}. Map {{ step.map_id }}</span>
            <span class="text-muted-foreground">
              (world map {{ step.world_map }} · {{ step.pos_x }}, {{ step.pos_y }})
            </span>
            <p v-if="step.item_ids.length" class="text-muted-foreground">
              Holds: {{ step.item_ids.map(resourceName).join(', ') }}
            </p>
            <p class="text-muted-foreground" data-testid="step-direction">
              <template v-if="step.direction">Next: {{ step.direction }}</template>
              <template v-else>End of path</template>
            </p>
          </li>
        </ol>

        <div class="space-y-2">
          <p v-if="firstStep" class="text-sm" data-testid="first-map">
            Stand on map {{ firstStep.map_id }} (world map {{ firstStep.world_map }},
            {{ firstStep.pos_x }}, {{ firstStep.pos_y }}) — the path starts there.
          </p>
          <Button :disabled="!canStart" data-testid="start-button" @click="start">Start</Button>
          <p class="text-sm text-muted-foreground">
            Start means: my character is on map 1 of the path — go.
          </p>
        </div>
      </CardContent>
    </Card>

    <Card v-if="run">
      <CardHeader>
        <CardTitle class="flex items-center gap-2">
          Current run
          <Badge :variant="badgeVariant" data-testid="run-state">{{ run.state }}</Badge>
        </CardTitle>
        <CardDescription v-if="run.map_x != null && run.map_y != null">
          Map ({{ run.map_x }}, {{ run.map_y }})
        </CardDescription>
      </CardHeader>
      <CardContent class="space-y-3">
        <p v-if="run.map_index != null && run.map_count != null" data-testid="run-progress">
          Map {{ run.map_index }}/{{ run.map_count }}
          <template v-if="run.map_id != null">
            — map {{ run.map_id
            }}<template v-if="run.map_x != null && run.map_y != null">
              ({{ run.map_x }}, {{ run.map_y }})</template
            >
          </template>
        </p>
        <p v-if="run.result" data-testid="run-result">
          Harvested {{ run.result.harvested }}/{{ run.result.available }} over
          {{ run.result.rounds }} round{{ run.result.rounds === 1 ? '' : 's' }}.
        </p>
        <p v-if="run.error" class="text-sm text-destructive" data-testid="run-error">
          {{ run.error }}
        </p>
        <Button v-if="runActive" variant="destructive" data-testid="stop-button" @click="stopRun">
          Stop
        </Button>
      </CardContent>
    </Card>
  </div>
</template>
