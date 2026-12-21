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

const store = useBotStore()
const { run, resources, selected } = storeToRefs(store)

const mapX = ref('')
const mapY = ref('')
const resourceFilter = ref('')

// Manual coordinates: whole numbers ≥ 0 only (the POST body takes ints).
const coordsValid = computed(() => /^\d+$/.test(mapX.value) && /^\d+$/.test(mapY.value))
const coordsTouched = computed(() => mapX.value !== '' || mapY.value !== '')

const filteredResources = computed(() => {
  const needle = resourceFilter.value.trim().toLowerCase()
  if (!needle) return resources.value
  return resources.value.filter(
    (resource) =>
      resource.name_fr.toLowerCase().includes(needle) ||
      resource.name_en.toLowerCase().includes(needle),
  )
})

const runActive = computed(() => isRunActive(run.value))
// D2: launching requires at least one selected resource; no accidental full-map sweeps.
const canLaunch = computed(() => coordsValid.value && selected.value.length > 0 && !runActive.value)

function toggleResource(itemId: number, checked: boolean | 'indeterminate') {
  const next = selected.value.filter((id) => id !== itemId)
  if (checked === true) next.push(itemId)
  selected.value = next
}

// 409 bodies are {"detail": "..."} inside the apiGet error message ("409: {...}").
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

// On any launch/stop failure, refresh the current run so a 409 (RunAlreadyActive /
// NoActiveRun) surfaces the run the server actually has.
async function refreshRun() {
  try {
    await store.loadRun()
  } catch {
    // Keep the last known state; the action error is already toasted.
  }
}

async function launch() {
  if (!canLaunch.value) return
  try {
    await store.start(Number(mapX.value), Number(mapY.value))
    toastSuccess('Harvest run started')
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
    await store.loadResources()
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
          One map, manual coordinates; pick the resources to harvest (none selected cannot launch).
        </CardDescription>
      </CardHeader>
      <CardContent class="space-y-4">
        <div class="grid grid-cols-2 gap-4">
          <div class="space-y-1.5">
            <label class="text-sm font-medium" for="bot-map-x">Map X</label>
            <Input
              id="bot-map-x"
              v-model="mapX"
              type="number"
              min="0"
              step="1"
              placeholder="e.g. 3"
            />
          </div>
          <div class="space-y-1.5">
            <label class="text-sm font-medium" for="bot-map-y">Map Y</label>
            <Input
              id="bot-map-y"
              v-model="mapY"
              type="number"
              min="0"
              step="1"
              placeholder="e.g. 7"
            />
          </div>
        </div>
        <p
          v-if="coordsTouched && !coordsValid"
          class="text-sm text-destructive"
          data-testid="coords-error"
        >
          Coordinates must be whole numbers ≥ 0.
        </p>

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
                @update:model-value="toggleResource(resource.item_id, $event)"
              />
              <span>
                {{ resource.name_fr }}
                <span class="text-muted-foreground">
                  ({{ resource.name_en }} · #{{ resource.item_id
                  }}<template v-if="resource.level != null"> · lv {{ resource.level }}</template
                  ><template v-if="resource.job"> · {{ resource.job }}</template
                  >)
                </span>
              </span>
            </label>
            <p v-if="!filteredResources.length" class="px-2 py-1.5 text-sm text-muted-foreground">
              {{ resources.length ? 'No resources match the filter.' : 'No resources available.' }}
            </p>
          </div>
          <p class="text-sm text-muted-foreground" data-testid="selection-count">
            {{ selected.length }} selected
          </p>
        </div>

        <Button :disabled="!canLaunch" data-testid="launch-button" @click="launch">
          Launch harvest
        </Button>
        <p v-if="runActive" class="text-sm text-muted-foreground">
          A run is active — stop it before launching again.
        </p>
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
