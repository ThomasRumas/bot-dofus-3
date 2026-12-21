<script setup lang="ts">
import { onMounted } from 'vue'
import { storeToRefs } from 'pinia'
import { useDashboardStore } from '@/stores/dashboard/dashboard'
import { errMessage, toastError } from '@/lib/toast'
import { Badge } from '@/components/ui/badge'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'

const store = useDashboardStore()
const { rows } = storeToRefs(store)

onMounted(async () => {
  try {
    await store.load()
  } catch (error) {
    toastError(errMessage(error))
  }
})
</script>

<template>
  <div data-view="dashboard" class="space-y-3">
    <h1 class="text-lg font-semibold">Resources &amp; confidence</h1>
    <p class="text-sm text-muted-foreground">
      {{ rows.length }} harvest resources · pairs ranked by tier score (bot cells &gt; bot global
      &gt; human &gt; Dofus Maps &gt; Hungarian)
    </p>
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>Resource</TableHead>
          <TableHead>GFX pairs</TableHead>
          <TableHead>Best confidence</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        <TableRow v-for="row in rows" :key="row.item_id" :data-item="row.item_id">
          <TableCell>
            {{ row.name_fr }} <span class="text-muted-foreground">({{ row.item_id }})</span>
          </TableCell>
          <TableCell>
            <span v-if="!row.pairs.length" class="text-muted-foreground">no association</span>
            <span v-else class="inline-flex flex-wrap items-center gap-x-3 gap-y-1">
              <span
                v-for="pair in row.pairs"
                :key="pair.gfx_id"
                class="inline-flex items-center gap-1.5"
              >
                <Badge
                  :variant="pair.status && pair.status !== 'UNKNOWN' ? 'secondary' : 'destructive'"
                >
                  {{ pair.status || '?' }}
                </Badge>
                gfx {{ pair.gfx_id }} · {{ pair.confidence.toFixed(2) }}
              </span>
            </span>
          </TableCell>
          <TableCell>{{ row.pairs.length ? row.pairs[0]!.confidence.toFixed(2) : '—' }}</TableCell>
        </TableRow>
      </TableBody>
    </Table>
  </div>
</template>
