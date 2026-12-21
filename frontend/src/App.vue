<script setup lang="ts">
import { computed } from 'vue'
import { Bot, LayoutDashboard, Map, ScanSearch } from '@lucide/vue'
import { RouterLink, RouterView, useRoute } from 'vue-router'
import { Button } from './components/ui/button'
import { Toaster } from './components/ui/sonner'

// Active nav item: vue-router adds `router-link-active` to the matched link.
const navLinkClass =
  '[&.router-link-active]:bg-accent [&.router-link-active]:text-accent-foreground'

// The viewer fills the viewport below the header (old body.viewer-mode); other views scroll.
const route = useRoute()
const viewerMode = computed(() => route.name === 'viewer')
</script>

<template>
  <div class="flex flex-col" :class="viewerMode ? 'h-screen overflow-hidden' : 'min-h-screen'">
    <header class="flex h-12 shrink-0 items-center gap-4 border-b border-border px-4">
      <span class="text-sm font-semibold">Dofus GFX Mapping Studio</span>
      <nav aria-label="Studio views" class="flex items-center gap-1">
        <Button as-child variant="ghost" size="sm">
          <RouterLink to="/" :class="navLinkClass">
            <Bot />
            Bot
          </RouterLink>
        </Button>
        <Button as-child variant="ghost" size="sm">
          <RouterLink to="/dashboard" :class="navLinkClass">
            <LayoutDashboard />
            Dashboard
          </RouterLink>
        </Button>
        <Button as-child variant="ghost" size="sm">
          <RouterLink to="/viewer" :class="navLinkClass">
            <Map />
            Map viewer
          </RouterLink>
        </Button>
        <Button as-child variant="ghost" size="sm">
          <RouterLink to="/review" :class="navLinkClass">
            <ScanSearch />
            Review
          </RouterLink>
        </Button>
      </nav>
    </header>
    <main
      :class="
        viewerMode
          ? 'flex min-h-0 flex-1 overflow-hidden'
          : 'mx-auto w-full max-w-5xl flex-1 px-4 py-6'
      "
    >
      <RouterView />
    </main>
    <Toaster position="top-right" rich-colors />
  </div>
</template>
