<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { publicCheckinApi, type PublicCheckinState } from '../admin-api'
import { ApiError } from '../api'
import RequestError from '../components/RequestError.vue'

const route = useRoute()
const api = publicCheckinApi()

const state = ref<PublicCheckinState>()
const busy = ref(false)
const submitting = ref(false)
const error = ref<ApiError>()
const notice = ref('')
const form = ref({
  name: '',
  phone: '',
  major: '',
  graduation_year: ''
})

const token = computed(() => {
  const raw = Array.isArray(route.params.token) ? route.params.token[0] : route.params.token
  return typeof raw === 'string' ? raw : ''
})
const isSubmitDisabled = computed(() => !state.value?.can_submit || !!state.value?.receipt)

function formatTime(value?: string, timezone = 'Asia/Shanghai') {
  if (!value) return '-'
  return new Intl.DateTimeFormat('zh-CN', {
    timeZone: timezone,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit'
  }).format(new Date(value))
}

function clearFeedback() {
  error.value = undefined
  notice.value = ''
}

async function run(task: () => Promise<void>) {
  busy.value = true
  clearFeedback()
  try { await task() } catch (e) { error.value = e instanceof ApiError ? e : new ApiError(500, 'UNKNOWN') }
  finally { busy.value = false }
}

async function loadState() {
  if (!token.value) return
  state.value = await api.state(token.value)
}

async function submit() {
  if (!token.value || submitting.value || isSubmitDisabled.value) return
  submitting.value = true
  clearFeedback()
  try {
    state.value = await api.submit(token.value, {
      name: form.value.name,
      phone: form.value.phone,
      major: form.value.major || null,
      graduation_year: form.value.graduation_year ? Number(form.value.graduation_year) : null
    })
    notice.value = '签到成功，当前设备会保留一份脱敏回执。'
  } catch (e) {
    error.value = e instanceof ApiError ? e : new ApiError(500, 'UNKNOWN')
  } finally {
    submitting.value = false
  }
}

watch(token, () => {
  if (!token.value) return
  void run(loadState)
})

onMounted(() => {
  if (!token.value) return
  void run(loadState)
})
</script>

<template>
  <div class="min-h-svh bg-[radial-gradient(circle_at_top,#dcfce7_0,#f8fafc_45%)] px-4 py-6 text-default">
    <div class="mx-auto flex max-w-xl flex-col gap-4">
      <header class="rounded-2xl border border-default bg-default/90 p-5 shadow-sm">
        <p class="text-sm text-muted">校友活动 · 手机入口</p>
        <h1 class="mt-2 text-2xl font-semibold text-highlighted">现场签到</h1>
        <p class="mt-3 text-sm text-muted">
          仅展示本场活动公开信息、签到表单和当前设备回执，不显示后台数据。
        </p>
      </header>

      <UPageCard :title="state?.event.name || '签到信息'" :description="state ? state.event.venue : '正在加载活动信息'">
        <div v-if="state" class="space-y-3 text-sm">
          <div class="flex flex-wrap items-center gap-2">
            <UBadge
              :color="state.event.is_checkin_open ? 'success' : state.event.effective_status === 'PUBLISHED' ? 'warning' : 'neutral'"
              variant="subtle"
              :label="state.event.is_checkin_open ? '签到开放中' : state.event.effective_status === 'PUBLISHED' ? '暂未开放 / 已关闭' : '当前不可签到'"
            />
            <UBadge color="neutral" variant="subtle" :label="state.event.allow_walk_in ? '允许现场补录' : '仅限已报名人员'" />
          </div>
          <div><span class="text-muted">活动时间：</span>{{ formatTime(state.event.start_at, state.event.timezone) }} - {{ formatTime(state.event.end_at, state.event.timezone) }}</div>
          <div><span class="text-muted">签到窗口：</span>{{ formatTime(state.event.checkin_start, state.event.timezone) }} - {{ formatTime(state.event.checkin_end, state.event.timezone) }}</div>
          <div class="text-sm text-muted">{{ state.event.description || '暂无活动简介。' }}</div>
        </div>
      </UPageCard>

      <UPageCard title="隐私告知" description="提交前请确认填写的是报名时使用的四项信息。">
        <div class="text-sm text-muted">{{ state?.privacy_notice || '正在加载隐私提示。' }}</div>
      </UPageCard>

      <UPageCard title="签到表单" description="姓名、手机号、专业和毕业年份需与报名快照一致。">
        <form class="flex flex-col gap-4" @submit.prevent="submit">
          <UFormField label="姓名">
            <UInput v-model="form.name" placeholder="请输入姓名" />
          </UFormField>
          <UFormField label="手机号">
            <UInput v-model="form.phone" placeholder="支持 +86 / 0086 / 全角数字" />
          </UFormField>
          <div class="grid gap-4 sm:grid-cols-2">
            <UFormField label="华科就读专业">
              <UInput v-model="form.major" placeholder="与报名信息保持一致" />
            </UFormField>
            <UFormField label="毕业年份">
              <UInput v-model="form.graduation_year" type="number" placeholder="四位年份" />
            </UFormField>
          </div>
          <div class="flex flex-wrap items-center justify-between gap-3">
            <div class="text-xs text-muted">
              {{ state?.receipt ? '当前设备已持有回执，如需更正请联系现场工作人员。' : '提交成功后会在当前设备保留一份脱敏回执。' }}
            </div>
            <UButton type="submit" :loading="submitting" :disabled="isSubmitDisabled">
              {{ state?.receipt ? '已签到' : '提交签到' }}
            </UButton>
          </div>
        </form>
      </UPageCard>

      <UPageCard v-if="state?.receipt" title="签到回执" description="仅当前设备可回访脱敏信息，旧回执在撤销或重签后失效。">
        <div class="space-y-2 text-sm">
          <div><span class="text-muted">姓名：</span>{{ state.receipt.name_masked }}</div>
          <div><span class="text-muted">手机号：</span>{{ state.receipt.phone_masked }}</div>
          <div><span class="text-muted">签到时间：</span>{{ formatTime(state.receipt.checked_at, state.event.timezone) }}</div>
        </div>
      </UPageCard>

      <UAlert v-if="notice" color="success" variant="subtle" icon="i-lucide-badge-check" :description="notice" />
      <RequestError v-if="error" :error="error" />
    </div>
  </div>
</template>
