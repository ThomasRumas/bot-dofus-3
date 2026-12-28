<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { storeToRefs } from 'pinia'
import { Activity, CircleCheck, ListOrdered, Sprout } from '@lucide/vue'
import { useDashboardStore } from '@/stores/dashboard/dashboard'
import { errMessage, toastError } from '@/lib/toast'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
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
const refreshing = ref(false)

const resourceCount = computed(() => rows.value.length)
const confirmedPairs = computed(() =>
  rows.value.reduce(
    (total, row) => total + row.pairs.filter((pair) => pair.status === 'CONFIRMED').length,
    0,
  ),
)
const averageConfidence = computed(() => {
  const best = rows.value.filter((row) => row.pairs.length).map((row) => row.pairs[0]!.confidence)
  if (!best.length) return '—'
  return `${Math.round((best.reduce((total, value) => total + value, 0) / best.length) * 100)}%`
})

async function refresh() {
  refreshing.value = true
  try {
    await store.load()
  } catch (error) {
    toastError(errMessage(error))
  } finally {
    refreshing.value = false
  }
}

onMounted(refresh)
</script>

<template>
  <div data-view="dashboard" class="space-y-6">
    <section class="flex flex-wrap items-center justify-between gap-6">
      <div class="max-w-2xl space-y-2">
        <p class="flex items-center gap-2 text-xs font-bold tracking-widest text-gold">
          <span class="h-0.5 w-6 bg-gold" />
          MAPPING QUALITY
        </p>
        <h2 class="text-3xl font-bold">Resources &amp; confidence</h2>
        <p class="text-sm text-muted-foreground">
          Review how each resource is matched to its GFX artwork.
        </p>
      </div>
      <Button variant="outline" size="lg" :disabled="refreshing" @click="refresh">
        {{ refreshing ? 'Refreshing…' : 'Refresh sync' }}
      </Button>
    </section>

    <section class="grid gap-6 md:grid-cols-3">
      <Card class="flex-row items-center gap-4 p-5">
        <div class="flex size-11 shrink-0 items-center justify-center rounded-xl bg-mint-soft">
          <Sprout class="size-[22px] text-mint" />
        </div>
        <div>
          <p class="text-xs text-muted-foreground">Resources</p>
          <p class="text-2xl font-bold">{{ resourceCount }}</p>
        </div>
      </Card>
      <Card class="flex-row items-center gap-4 p-5">
        <div class="flex size-11 shrink-0 items-center justify-center rounded-xl bg-gold-soft">
          <CircleCheck class="size-[22px] text-gold" />
        </div>
        <div>
          <p class="text-xs text-muted-foreground">Confirmed pairs</p>
          <p class="text-2xl font-bold">{{ confirmedPairs }}</p>
        </div>
      </Card>
      <Card class="flex-row items-center gap-4 p-5">
        <div class="flex size-11 shrink-0 items-center justify-center rounded-xl bg-gold-soft">
          <Activity class="size-[22px] text-gold" />
        </div>
        <div>
          <p class="text-xs text-muted-foreground">Average confidence</p>
          <p class="text-2xl font-bold">{{ averageConfidence }}</p>
        </div>
      </Card>
    </section>

    <section class="grid gap-6 xl:grid-cols-[minmax(0,2fr)_minmax(280px,1fr)]">
      <Card>
        <CardHeader>
          <div class="flex items-start justify-between gap-4">
            <div class="space-y-1.5">
              <CardTitle>Resource pairs</CardTitle>
              <CardDescription>
                {{ rows.length }} harvest resources · pairs ranked by tier score (bot cells &gt; bot
                global &gt; human &gt; Dofus Maps &gt; Hungarian)
              </CardDescription>
            </div>
            <Badge variant="secondary">{{ rows.length }} resources</Badge>
          </div>
        </CardHeader>
        <CardContent>
          <!-- Cap the Table's own scroll container so the sticky header sticks while rows scroll. -->
          <div class="[&_[data-slot=table-container]]:max-h-80">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead
                    class="sticky top-0 z-10 bg-card text-xs font-bold tracking-wide text-muted-foreground uppercase"
                    >Resource</TableHead
                  >
                  <TableHead
                    class="sticky top-0 z-10 bg-card text-xs font-bold tracking-wide text-muted-foreground uppercase"
                    >GFX pairs</TableHead
                  >
                  <TableHead
                    class="sticky top-0 z-10 bg-card text-xs font-bold tracking-wide text-muted-foreground uppercase"
                    >Confidence</TableHead
                  >
                </TableRow>
              </TableHeader>
              <TableBody>
                <TableRow v-for="row in rows" :key="row.item_id" :data-item="row.item_id">
                  <TableCell>
                    {{ row.name_fr }} <span class="text-muted-foreground">({{ row.item_id }})</span>
                  </TableCell>
                  <TableCell>
                    <span v-if="!row.pairs.length" class="text-muted-foreground"
                      >no association</span
                    >
                    <span v-else class="inline-flex flex-wrap items-center gap-x-3 gap-y-1">
                      <span
                        v-for="pair in row.pairs"
                        :key="pair.gfx_id"
                        class="inline-flex items-center gap-1.5"
                      >
                        <Badge
                          :variant="
                            pair.status && pair.status !== 'UNKNOWN' ? 'secondary' : 'destructive'
                          "
                        >
                          {{ pair.status || '?' }}
                        </Badge>
                        gfx {{ pair.gfx_id }} · {{ pair.confidence.toFixed(2) }}
                      </span>
                    </span>
                  </TableCell>
                  <TableCell>
                    <span v-if="row.pairs.length" class="font-bold text-mint">{{
                      row.pairs[0]!.confidence.toFixed(2)
                    }}</span>
                    <span v-else class="text-muted-foreground">—</span>
                  </TableCell>
                </TableRow>
              </TableBody>
            </Table>
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Association ranking</CardTitle>
          <CardDescription>
            Bot cells are stronger than global bot, human, Dofus Maps, then Hungarian guesses.
          </CardDescription>
        </CardHeader>
        <CardContent class="space-y-4">
          <div class="flex size-11 items-center justify-center rounded-xl bg-mint-soft">
            <ListOrdered class="size-5 text-mint" />
          </div>
          <div class="flex flex-wrap gap-2">
            <Badge variant="secondary">Bot cells</Badge>
            <Badge variant="outline">Global</Badge>
            <Badge variant="outline">Human</Badge>
            <Badge variant="outline">Dofus Maps</Badge>
            <Badge variant="outline">Hungarian</Badge>
          </div>
          <p class="text-sm text-muted-foreground">
            The table above shows the best available pair per resource, with its confidence score.
          </p>
        </CardContent>
      </Card>
    </section>
  </div>
</template>
