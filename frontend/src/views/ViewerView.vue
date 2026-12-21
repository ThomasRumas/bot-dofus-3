<script setup lang="ts">
import { Badge } from '../components/ui/badge'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '../components/ui/card'
</script>

<template>
  <Card data-view="viewer">
    <CardHeader>
      <CardTitle>Map viewer</CardTitle>
      <CardDescription>World map with harvest resources.</CardDescription>
    </CardHeader>
    <CardContent class="flex items-center gap-2">
      <Badge>Placeholder</Badge>
      <span class="text-sm text-muted-foreground">The real viewer lands with feature 010.</span>
    </CardContent>
  </Card>
</template>
