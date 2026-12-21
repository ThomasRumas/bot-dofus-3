<script setup lang="ts">
import { Badge } from '../components/ui/badge'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '../components/ui/card'
</script>

<template>
  <Card data-view="dashboard">
    <CardHeader>
      <CardTitle>Dashboard</CardTitle>
      <CardDescription>Harvest overview for the mapping studio.</CardDescription>
    </CardHeader>
    <CardContent class="flex items-center gap-2">
      <Badge>Placeholder</Badge>
      <span class="text-sm text-muted-foreground">The real dashboard lands with feature 010.</span>
    </CardContent>
  </Card>
</template>
