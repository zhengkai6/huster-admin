<script setup lang="ts">
import { computed } from 'vue'
import { useDashboard } from '../use-dashboard'

const props = withDefaults(defineProps<{
  title?: string
  section: import('../use-dashboard').AdminSection
  isSuper: boolean
}>(), {
  title: undefined
})

const { isSidebarOpen } = useDashboard(
  computed(() => props.section),
  computed(() => props.isSuper)
)
</script>

<template>
  <UDashboardNavbar :title="props.title" :toggle="false">
    <template #leading>
      <UButton
        icon="i-lucide-menu"
        color="neutral"
        variant="ghost"
        aria-label="Open sidebar"
        class="lg:hidden"
        @click="isSidebarOpen = true"
      />

      <UButton
        :icon="isSidebarOpen ? 'i-lucide-panel-left-close' : 'i-lucide-panel-left-open'"
        color="neutral"
        variant="ghost"
        :aria-label="isSidebarOpen ? 'Collapse sidebar' : 'Expand sidebar'"
        class="hidden lg:inline-flex"
        :aria-expanded="isSidebarOpen"
        @click="isSidebarOpen = !isSidebarOpen"
      />

      <slot name="leading" />
    </template>

    <template #right>
      <slot name="right" />
    </template>
  </UDashboardNavbar>
</template>
