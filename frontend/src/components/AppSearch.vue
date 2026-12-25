<script setup lang="ts">
import { computed } from 'vue'
import { useDashboard, type AdminSection } from '../use-dashboard'

const props = defineProps<{
  section: AdminSection
  isSuper: boolean
}>()

const { isSearchOpen, commandGroups } = useDashboard(
  computed(() => props.section),
  computed(() => props.isSuper)
)
</script>

<template>
  <UModal
    v-model:open="isSearchOpen"
    title="搜索"
    description="快速跳转到后台工作区"
    :ui="{ content: 'sm:max-w-3xl h-full sm:h-[34rem]' }"
  >
    <template #content>
      <UCommandPalette
        :groups="commandGroups"
        close
        placeholder="搜索页面、步骤或演示地址"
        @update:model-value="isSearchOpen = false"
        @update:open="isSearchOpen = $event"
      />
    </template>
  </UModal>
</template>
