<script setup lang="ts">
import { Badge } from '../components/ui/badge'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '../components/ui/card'
</script>

<template>
  <Card data-view="review">
    <CardHeader>
      <CardTitle>Review</CardTitle>
      <CardDescription>Cell-by-cell icon review.</CardDescription>
    </CardHeader>
    <CardContent class="flex items-center gap-2">
      <Badge>Placeholder</Badge>
      <span class="text-sm text-muted-foreground">The real review lands with feature 010.</span>
    </CardContent>
  </Card>
</template>
