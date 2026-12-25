<script setup lang="ts">
import type { ApiError } from '../api'
import type { Session } from '../admin-api'
import RequestError from './RequestError.vue'

const props = defineProps<{
  session: Session
  ready: boolean
  busy: boolean
  error?: ApiError
  expired: boolean
}>()

const emit = defineEmits<{ refresh: [] }>()

const cards = [
  { title: '会员中心', section: 'members', state: '步骤 03', text: '会员档案、分会管理、会员类型拆成父菜单下的三个子页面。', icon: 'i-lucide-contact-round' },
  { title: '活动中心', section: 'events', state: '步骤 07', text: '活动工作区已承载报名、现场签到、抽奖控制台与只读大屏入口。', icon: 'i-lucide-calendar-range' },
  { title: '导入中心', section: 'imports', state: '步骤 05', text: '模板下载、预检、确认和批次复盘统一管理。', icon: 'i-lucide-sheet' }
]
</script>

<template>
  <div class="flex flex-col gap-4 sm:gap-6">
    <UPageCard
      title="后台入口已经统一到 Dashboard 模版壳"
      description="当前账号、系统状态和后续模块入口已经全部收口到同一套后台工作区。"
      variant="subtle"
    >
      <template #leading>
        <div class="flex size-10 items-center justify-center rounded-full bg-primary/10 text-primary">
          <UIcon name="i-lucide-layout-dashboard" class="size-5" />
        </div>
      </template>
      <div class="mt-4 flex flex-wrap items-center justify-between gap-3">
        <div class="text-sm text-muted">这里集中展示当前账号、系统状态和工作区入口。</div>
        <UButton
          icon="i-lucide-refresh-cw"
          color="neutral"
          variant="outline"
          :loading="props.busy"
          @click="emit('refresh')"
        >
          刷新状态
        </UButton>
      </div>
      <div class="mt-4 flex flex-wrap items-center gap-3 text-sm text-muted">
        <span>当前账号：{{ props.session.user.username }}</span>
        <USeparator orientation="vertical" class="h-4" />
        <span>{{ props.session.user.role === 'SUPER' ? '超级管理员' : '助理管理员' }}</span>
        <USeparator orientation="vertical" class="h-4" />
          <span>当前实施步骤：07</span>
      </div>
    </UPageCard>

    <div class="grid gap-4 lg:grid-cols-4">
      <UPageCard title="API 状态" variant="subtle">
        <template #description>`/api/v1/status` 与后台会话共用同源入口</template>
        <div class="mt-3 flex items-center gap-3">
          <UBadge :color="props.ready ? 'success' : 'warning'" variant="subtle" :label="props.ready ? '已就绪' : '未就绪'" />
          <span class="text-sm text-muted">{{ props.ready ? '接口已可用' : '等待服务恢复' }}</span>
        </div>
      </UPageCard>

      <UPageCard title="账号角色" variant="subtle">
        <template #description>菜单会按角色裁剪，但权限仍以后端校验为准</template>
        <p class="mt-3 text-2xl font-semibold text-highlighted">{{ props.session.user.role }}</p>
      </UPageCard>

      <UPageCard title="安全提醒" variant="subtle">
        <template #description>停用、重置或退出后，旧会话应立即失效</template>
        <div class="mt-3">
          <UBadge :color="props.session.user.must_change_password ? 'warning' : 'success'" variant="subtle" :label="props.session.user.must_change_password ? '待改密' : '状态正常'" />
        </div>
      </UPageCard>

      <UPageCard title="UI 基线" variant="subtle">
        <template #description>02-UI 已完成，当前后台继续在同一套 Dashboard 壳内推进 03–07</template>
        <p class="mt-3 text-2xl font-semibold text-highlighted">Dashboard</p>
      </UPageCard>
    </div>

    <RequestError v-if="props.error" :error="props.error" />
    <UAlert
      v-else-if="props.expired"
      color="warning"
      variant="subtle"
      icon="i-lucide-triangle-alert"
      title="会话提示"
      description="会话刚刚失效，刷新前请先重新登录。"
    />

    <div class="grid gap-4 xl:grid-cols-2">
      <UPageCard
        v-for="card in cards"
        :key="card.section"
        :title="card.title"
        :description="card.text"
      >
        <template #leading>
          <div class="flex size-10 items-center justify-center rounded-full bg-primary/10 text-primary">
            <UIcon :name="card.icon" class="size-5" />
          </div>
        </template>
        <div class="mt-3">
          <UBadge color="neutral" variant="subtle" :label="card.state" />
        </div>
        <template #footer>
          <UButton color="neutral" variant="ghost" :to="`/admin/${card.section}`" trailing-icon="i-lucide-arrow-right">
            进入工作区
          </UButton>
        </template>
      </UPageCard>

      <UPageCard
        v-if="props.session.user.role === 'SUPER'"
        title="账号与审计"
        description="超管在统一后台壳中继续维护助理账号并查看审计日志。"
      >
        <template #leading>
          <div class="flex size-10 items-center justify-center rounded-full bg-primary/10 text-primary">
            <UIcon name="i-lucide-shield-check" class="size-5" />
          </div>
        </template>
        <div class="mt-3">
          <UBadge color="neutral" variant="subtle" label="步骤 02" />
        </div>
        <template #footer>
          <UButton color="neutral" variant="ghost" to="/admin/admins" trailing-icon="i-lucide-arrow-right">
            查看账号与审计
          </UButton>
        </template>
      </UPageCard>
    </div>
  </div>
</template>
