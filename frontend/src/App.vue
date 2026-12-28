<script setup lang="ts">
import { computed } from 'vue'
import { Bot, CircleCheck, LayoutDashboard, Map, ScanSearch } from '@lucide/vue'
import { RouterLink, RouterView, useRoute } from 'vue-router'
import { Badge } from './components/ui/badge'
import { Toaster } from './components/ui/sonner'

const navItems = [
  { to: '/', label: 'Harvest', icon: Bot },
  { to: '/viewer', label: 'Map explorer', icon: Map },
  { to: '/review', label: 'Review mappings', icon: ScanSearch },
  { to: '/dashboard', label: 'Dashboard', icon: LayoutDashboard },
]

const route = useRoute()
const title = computed(() => route.meta.title ?? 'Dofus Studio')
</script>

<template>
  <div class="flex h-screen overflow-hidden bg-background text-foreground">
    <aside
      class="flex w-60 shrink-0 flex-col justify-between border-r border-sidebar-border bg-sidebar p-6"
    >
      <div class="flex flex-col gap-6">
        <RouterLink to="/" class="flex items-center gap-3">
          <span class="flex size-10 items-center justify-center rounded-xl bg-gold">
            <Bot class="size-[22px] text-primary-foreground" />
          </span>
          <span class="flex flex-col">
            <span class="text-lg font-bold">Dofus Studio</span>
            <span class="text-xs font-medium tracking-wider text-mint">GFX MAPPING</span>
          </span>
        </RouterLink>

        <nav aria-label="Studio views" class="flex flex-col gap-2">
          <p class="px-3 text-xs font-bold tracking-widest text-muted-foreground">WORKSPACE</p>
          <RouterLink
            v-for="item in navItems"
            :key="item.to"
            :to="item.to"
            class="group flex h-11 items-center gap-3 rounded-lg px-3 text-[13px] text-sidebar-foreground transition-colors hover:bg-sidebar-accent hover:text-sidebar-accent-foreground [&.router-link-active]:bg-gold-soft [&.router-link-active]:font-medium [&.router-link-active]:text-gold"
          >
            <component :is="item.icon" class="size-[18px] shrink-0" />
            <span class="grow">{{ item.label }}</span>
            <span class="hidden size-1.5 rounded-full bg-gold group-[.router-link-active]:block" />
          </RouterLink>
        </nav>
      </div>

      <div class="flex flex-col gap-2 rounded-xl border border-border bg-card p-3">
        <div class="flex items-center gap-2">
          <CircleCheck class="size-4 text-mint" />
          <span class="text-xs font-medium">Studio ready</span>
        </div>
        <p class="text-xs text-muted-foreground">GFX mapping workspace</p>
      </div>
    </aside>

    <div class="flex min-w-0 flex-1 flex-col">
      <header
        class="flex h-[72px] shrink-0 items-center justify-between border-b border-border bg-card px-8"
      >
        <div class="flex items-center gap-3">
          <h1 class="text-sm font-medium">{{ title }}</h1>
          <Badge variant="secondary">Local studio</Badge>
        </div>
        <div class="flex items-center gap-2 text-xs text-muted-foreground">
          <CircleCheck class="size-4 text-mint" />
          <span>Bot control available</span>
        </div>
      </header>

      <main class="min-h-0 flex-1 overflow-y-auto p-8">
        <RouterView />
      </main>
    </div>
    <Toaster position="top-right" rich-colors />
  </div>
</template>
