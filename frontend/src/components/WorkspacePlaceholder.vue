<script setup lang="ts">
const props = defineProps<{
  title: string
  stage: string
  description: string
  bullets: string[]
}>()
</script>

<template>
  <div class="flex flex-col gap-4 sm:gap-6">
    <UPageCard :title="props.title" :description="props.description">
      <div class="mt-3">
        <UBadge color="neutral" variant="subtle" :label="props.stage" />
      </div>
      <UAlert
        color="neutral"
        variant="subtle"
        icon="i-lucide-clock-3"
        title="当前状态"
        description="本模块的业务实现还未开始，当前页面用于提前占位后台导航、工作区和后续实施入口。"
      />
    </UPageCard>

    <UPageCard title="后续实施要点" description="该模块会直接挂在当前 Dashboard 模版壳内继续开发。">
      <ul class="list-disc space-y-2 pl-5 text-sm text-muted">
        <li v-for="bullet in props.bullets" :key="bullet">{{ bullet }}</li>
      </ul>
    </UPageCard>
  </div>
</template>
