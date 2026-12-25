<script setup lang="ts">
import { computed } from 'vue'
import type { Session } from '../admin-api'
import { useDashboard, type AdminSection } from '../use-dashboard'
import UserMenu from './UserMenu.vue'

const props = defineProps<{
  section: AdminSection
  session: Session
  pending?: boolean
}>()

const emit = defineEmits<{ logout: [] }>()

const { isSidebarOpen, isSearchOpen, primaryLinks, secondaryLinks } = useDashboard(
  computed(() => props.section),
  computed(() => props.session.user.role === 'SUPER')
)
</script>

<template>
  <USidebar
    v-model:open="isSidebarOpen"
    collapsible="icon"
    rail
    :menu="{ title: '导航' }"
    :ui="{ container: 'bg-elevated/30 border-r border-default', header: 'border-b-0', body: 'py-2 gap-3', footer: 'border-t-0' }"
  >
    <template #header="{ state, close }">
      <UButton
        icon="i-lucide-x"
        color="neutral"
        variant="ghost"
        aria-label="Close sidebar"
        class="lg:hidden"
        @click="close"
      />

      <div class="flex items-center gap-3 min-w-0">
        <div class="flex size-9 items-center justify-center rounded-lg bg-primary/10 text-primary">
          <UIcon name="i-lucide-layout-dashboard" class="size-5" />
        </div>
        <div v-if="state === 'expanded'" class="min-w-0">
          <p class="text-sm font-semibold text-highlighted truncate">AEMS 0.1.0</p>
          <p class="text-xs text-muted truncate">校友活动运营后台</p>
        </div>
      </div>
    </template>

    <template #default="{ state }">
      <UDashboardSearchButton
        :collapsed="state === 'collapsed'"
        label="搜索..."
        color="neutral"
        class="bg-transparent ring-default"
        @click="isSearchOpen = true"
      />

      <UNavigationMenu
        :collapsed="state === 'collapsed'"
        :items="primaryLinks"
        orientation="vertical"
        tooltip
        popover
      >
        <template #item-label="{ item }">
          <div class="flex min-w-0 items-center gap-2">
            <span class="truncate">{{ item.label }}</span>
            <UBadge
              v-if="(item as any).stage && state !== 'collapsed'"
              :label="String((item as any).stage)"
              color="neutral"
              variant="subtle"
              size="sm"
            />
          </div>
        </template>
      </UNavigationMenu>

      <UNavigationMenu
        :collapsed="state === 'collapsed'"
        :items="secondaryLinks"
        orientation="vertical"
        tooltip
        class="mt-auto"
      />
    </template>

    <template #footer="{ state }">
      <UserMenu
        :session="props.session"
        :collapsed="state === 'collapsed'"
        :pending="props.pending"
        @logout="emit('logout')"
      />
    </template>
  </USidebar>
</template>
