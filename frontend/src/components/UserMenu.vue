<script setup lang="ts">
import { computed } from 'vue'
import type { DropdownMenuItem } from '@nuxt/ui'
import type { Session } from '../admin-api'

const props = defineProps<{
  session: Session
  collapsed?: boolean
  pending?: boolean
}>()

const emit = defineEmits<{ logout: [] }>()

const items = computed<DropdownMenuItem[][]>(() => [[{
  type: 'label',
  label: props.session.user.username
}], [{
  label: props.session.user.role === 'SUPER' ? '超级管理员' : '助理管理员',
  icon: props.session.user.role === 'SUPER' ? 'i-lucide-shield-check' : 'i-lucide-user-round'
}, {
  label: props.session.user.must_change_password ? '待修改密码' : '密码状态正常',
  icon: props.session.user.must_change_password ? 'i-lucide-key-round' : 'i-lucide-badge-check'
}], [{
  label: '退出登录',
  icon: 'i-lucide-log-out',
  disabled: props.pending,
  onSelect: () => emit('logout')
}]])
</script>

<template>
  <UDropdownMenu
    :items="items"
    :content="{ align: 'center', collisionPadding: 12 }"
    :ui="{ content: props.collapsed ? 'w-48' : 'w-(--reka-dropdown-menu-trigger-width)' }"
  >
    <UButton
      icon="i-lucide-user-round"
      color="neutral"
      variant="ghost"
      block
      :square="props.collapsed"
      :label="props.collapsed ? undefined : props.session.user.username"
      :trailing-icon="props.collapsed ? undefined : 'i-lucide-chevrons-up-down'"
      class="data-[state=open]:bg-elevated"
      :ui="{ trailingIcon: 'text-dimmed' }"
    />
  </UDropdownMenu>
</template>
