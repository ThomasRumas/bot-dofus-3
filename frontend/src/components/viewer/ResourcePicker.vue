<script setup lang="ts">
import { computed } from 'vue'
import type { ViewerResource } from '@/services/studio/studio'
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible'
import { Checkbox } from '@/components/ui/checkbox'

const props = defineProps<{ resources: ViewerResource[]; selectedIds: number[] }>()
const emit = defineEmits<{
  (event: 'toggle', resource: ViewerResource, checked: boolean): void
}>()

// Old sidebar: group by job (null jobs render as the literal "null" group, like the old app),
// sorted job keys, collapsible sections open when the job has a selection.
const jobs = computed(() => {
  const byJob = new Map<string, ViewerResource[]>()
  for (const resource of props.resources) {
    const key = String(resource.job)
    const list = byJob.get(key)
    if (list) list.push(resource)
    else byJob.set(key, [resource])
  }
  return [...byJob.entries()].sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0))
})

function isSelected(itemId: number): boolean {
  return props.selectedIds.includes(itemId)
}

function onToggle(resource: ViewerResource, checked: boolean | 'indeterminate') {
  emit('toggle', resource, checked === true)
}
</script>

<template>
  <div class="flex flex-col gap-1.5" data-slot="resource-picker">
    <Collapsible
      v-for="[job, resources] in jobs"
      :key="job"
      :default-open="resources.some((resource) => isSelected(resource.item_id))"
      class="rounded-md border border-border bg-[#161a20]"
    >
      <CollapsibleTrigger
        class="flex w-full items-center gap-2 px-2.5 py-2 text-left text-sm font-semibold hover:bg-accent"
      >
        {{ job }}
        <span class="font-normal text-muted-foreground">{{ resources.length }} resources</span>
      </CollapsibleTrigger>
      <CollapsibleContent>
        <div class="grid grid-cols-2 gap-1.5 p-2 pt-0">
          <label
            v-for="resource in resources"
            :key="resource.item_id"
            class="flex min-w-0 cursor-pointer items-center gap-2 rounded-md border border-border bg-[#0e1013] p-1.5 text-[13px] hover:border-primary"
          >
            <Checkbox
              :model-value="isSelected(resource.item_id)"
              @update:model-value="onToggle(resource, $event)"
            />
            <img
              :src="`/maps/icons/items/${resource.icon}.png`"
              alt=""
              width="22"
              height="22"
              @error="($event.target as HTMLImageElement).style.display = 'none'"
            />
            <span class="truncate">{{ resource.name }}</span>
            <span class="shrink-0 text-muted-foreground">lv {{ resource.level }}</span>
          </label>
        </div>
      </CollapsibleContent>
    </Collapsible>
  </div>
</template>
