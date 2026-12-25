<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { adminApi, lotteryBackgroundPath, type LotteryScreen, type Session } from '../admin-api'
import { ApiError } from '../api'
import RequestError from '../components/RequestError.vue'

const route = useRoute()
const session = ref<Session>()
const screen = ref<LotteryScreen>()
const checking = ref(true)
const loading = ref(false)
const error = ref<ApiError>()
const refreshedAt = ref<string>()
let timer: number | undefined

const api = adminApi(() => session.value, () => {
  session.value = undefined
  screen.value = undefined
})

const toolId = computed(() => {
  const raw = Array.isArray(route.params.toolId) ? route.params.toolId[0] : route.params.toolId
  const parsed = Number(raw)
  return Number.isSafeInteger(parsed) && parsed > 0 ? parsed : 0
})
const latestDraw = computed(() => screen.value?.draws[0] ?? null)
const activeLatestWinners = computed(() => latestDraw.value?.winners.filter(row => !row.revoked_at) ?? [])
const backgroundStyle = computed(() => {
  if (!screen.value?.tool.has_background) return {}
  const tool = screen.value.tool
  const url = `${lotteryBackgroundPath(tool.id)}?rev=${tool.background_digest ?? tool.updated_at}`
  return { backgroundImage: `linear-gradient(180deg, rgba(3,7,18,.35), rgba(3,7,18,.78)), url("${url}")` }
})
const canRender = computed(() => !!session.value && !session.value.user.must_change_password && !!screen.value)

function formatTime(value?: string | null, timezone = 'Asia/Shanghai') {
  if (!value) return '暂无'
  return new Intl.DateTimeFormat('zh-CN', {
    timeZone: timezone,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit'
  }).format(new Date(value))
}

function prizeTone(status: string) {
  return ({ UNDRAWN: 'neutral', PARTIAL: 'warning', FULL: 'success' } as const)[status as 'UNDRAWN' | 'PARTIAL' | 'FULL'] ?? 'neutral'
}

function prizeLabel(status: string) {
  return ({ UNDRAWN: '未抽', PARTIAL: '进行中', FULL: '已满' } as const)[status as 'UNDRAWN' | 'PARTIAL' | 'FULL'] ?? status
}

async function loadScreen() {
  if (!toolId.value) throw new ApiError(404, 'INVALID_TOOL_ID')
  screen.value = await api.lotteryScreen(toolId.value)
  refreshedAt.value = new Date().toISOString()
}

async function refresh(withSessionCheck = false) {
  loading.value = true
  error.value = undefined
  try {
    if (withSessionCheck || !session.value) session.value = await api.me()
    await loadScreen()
  } catch (e) {
    error.value = e instanceof ApiError ? e : new ApiError(500, 'UNKNOWN')
  } finally {
    loading.value = false
    checking.value = false
  }
}

async function toggleFullscreen() {
  if (typeof document === 'undefined') return
  if (document.fullscreenElement) {
    await document.exitFullscreen()
    return
  }
  await document.documentElement.requestFullscreen?.()
}

function startPolling() {
  stopPolling()
  timer = window.setInterval(() => {
    if (document.hidden || !session.value || session.value.user.must_change_password) return
    void refresh(false)
  }, 5000)
}

function stopPolling() {
  if (timer) window.clearInterval(timer)
  timer = undefined
}

watch(toolId, () => {
  if (!toolId.value) return
  void refresh(true)
})

onMounted(() => {
  void refresh(true)
  startPolling()
})

onBeforeUnmount(() => {
  stopPolling()
})
</script>

<template>
  <div
    class="min-h-svh bg-[#020617] px-4 py-6 text-white"
    :style="backgroundStyle"
    style="background-position:center;background-size:cover;"
  >
    <div class="mx-auto flex max-w-7xl flex-col gap-4">
      <header class="rounded-3xl border border-white/10 bg-black/40 px-6 py-5 shadow-2xl backdrop-blur">
        <div class="flex flex-wrap items-start justify-between gap-4">
          <div>
            <p class="text-sm text-white/70">校友活动 · 登录后只读大屏</p>
            <h1 class="mt-2 text-3xl font-semibold">
              {{ screen?.tool.name || '抽奖结果大屏' }}
            </h1>
            <p class="mt-3 text-sm text-white/70">
              {{ screen?.tool.event_name || '正在加载活动信息' }}
              <span v-if="screen"> · {{ screen.tool.event_venue }}</span>
            </p>
          </div>
          <div class="flex flex-wrap items-center gap-3">
            <UBadge v-if="screen" color="neutral" variant="subtle" :label="`候选 ${screen.tool.eligible_candidates}`" />
            <UBadge v-if="screen" color="neutral" variant="subtle" :label="`有效中奖 ${screen.tool.active_winners}`" />
            <UButton color="neutral" variant="soft" icon="i-lucide-refresh-cw" :loading="loading" @click="refresh(true)">
              刷新
            </UButton>
            <UButton color="neutral" variant="soft" icon="i-lucide-expand" @click="toggleFullscreen">
              全屏
            </UButton>
          </div>
        </div>
      </header>

      <UPageCard v-if="checking" title="正在校验会话并加载大屏" description="该页面仅对已登录后台用户展示抽奖只读结果。">
        <div class="flex items-center gap-3 text-sm text-muted">
          <UIcon name="i-lucide-loader-circle" class="size-5 animate-spin" />
          <span>请稍候，正在读取最新抽奖结果。</span>
        </div>
      </UPageCard>

      <UPageCard
        v-else-if="!session"
        title="请先登录后台"
        description="大屏结果沿用后台登录态。请先在管理后台登录，再重新打开当前大屏。"
      >
        <template #footer>
          <UButton to="/admin" icon="i-lucide-log-in">前往后台登录</UButton>
        </template>
      </UPageCard>

      <UPageCard
        v-else-if="session.user.must_change_password"
        title="当前账号需要先改密"
        description="为了保持后台会话安全，首次登录或重置密码后需要先在后台完成改密。"
      >
        <template #footer>
          <UButton to="/admin" icon="i-lucide-key-round">返回后台处理</UButton>
        </template>
      </UPageCard>

      <template v-else-if="canRender">
        <div class="grid gap-4 xl:grid-cols-[1.8fr_1fr]">
          <UPageCard
            :title="latestDraw ? `${latestDraw.prize_name} 最新结果` : '等待首次抽奖'"
            :description="latestDraw ? `批次 #${latestDraw.id} · ${formatTime(latestDraw.created_at, screen!.tool.timezone)}` : '后台执行首次抽奖后，这里会展示最新中奖名单。'"
            class="bg-black/35 text-white"
          >
            <div v-if="latestDraw" class="space-y-5">
              <div class="grid gap-4 sm:grid-cols-3">
                <div class="rounded-2xl border border-white/10 bg-white/5 p-4">
                  <div class="text-xs text-white/60">本批抽取</div>
                  <div class="mt-2 text-4xl font-semibold">{{ latestDraw.draw_count }}</div>
                </div>
                <div class="rounded-2xl border border-white/10 bg-white/5 p-4">
                  <div class="text-xs text-white/60">抽取前候选池</div>
                  <div class="mt-2 text-4xl font-semibold">{{ latestDraw.candidate_count }}</div>
                </div>
                <div class="rounded-2xl border border-white/10 bg-white/5 p-4">
                  <div class="text-xs text-white/60">大屏刷新</div>
                  <div class="mt-2 text-lg font-semibold">{{ formatTime(refreshedAt, screen!.tool.timezone) }}</div>
                </div>
              </div>

              <div v-if="activeLatestWinners.length" class="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
                <div
                  v-for="winner in activeLatestWinners"
                  :key="winner.id"
                  class="rounded-3xl border border-emerald-300/20 bg-emerald-400/10 p-5 shadow-lg"
                >
                  <div class="text-sm text-emerald-100/80">中奖顺位 {{ winner.ordinal }}</div>
                  <div class="mt-3 text-3xl font-semibold tracking-wide">{{ winner.name_masked }}</div>
                  <div class="mt-2 text-xl text-white/80">{{ winner.phone_masked }}</div>
                </div>
              </div>
              <UAlert
                v-else
                color="warning"
                variant="subtle"
                icon="i-lucide-circle-off"
                title="当前批次暂无有效中奖"
                description="如果该批次中奖已全部撤奖，大屏会继续保留批次记录，但不会展示为有效中奖名单。"
              />
            </div>
            <UAlert
              v-else
              color="neutral"
              variant="subtle"
              icon="i-lucide-monitor-play"
              title="等待后台发起抽奖"
              description="大屏已经就绪。后台执行抽奖后，这里会自动轮询刷新最新结果。"
            />
          </UPageCard>

          <div class="flex flex-col gap-4">
            <UPageCard title="奖项进度" description="显示各奖项当前已抽人数、余量和状态。" class="bg-black/35 text-white">
              <div class="space-y-3">
                <div
                  v-for="prize in screen!.prizes"
                  :key="prize.id"
                  class="rounded-2xl border border-white/10 bg-white/5 p-4"
                >
                  <div class="flex items-start justify-between gap-3">
                    <div>
                      <div class="font-medium">{{ prize.name }}</div>
                      <div class="mt-1 text-sm text-white/60">{{ prize.description || '暂无奖品说明' }}</div>
                    </div>
                    <UBadge :color="prizeTone(prize.status)" variant="subtle" :label="prizeLabel(prize.status)" />
                  </div>
                  <div class="mt-3 grid grid-cols-3 gap-3 text-sm">
                    <div>
                      <div class="text-white/60">总名额</div>
                      <div class="mt-1 text-lg font-semibold">{{ prize.quota }}</div>
                    </div>
                    <div>
                      <div class="text-white/60">已抽</div>
                      <div class="mt-1 text-lg font-semibold">{{ prize.drawn_count }}</div>
                    </div>
                    <div>
                      <div class="text-white/60">余量</div>
                      <div class="mt-1 text-lg font-semibold">{{ prize.remaining_count }}</div>
                    </div>
                  </div>
                </div>
                <UAlert
                  v-if="!screen!.prizes.length"
                  color="neutral"
                  variant="subtle"
                  icon="i-lucide-award"
                  title="还没有配置奖项"
                  description="请先回到后台抽奖控制台创建奖项。"
                />
              </div>
            </UPageCard>

            <UPageCard title="最近批次" description="展示最近 5 个抽奖批次的脱敏结果。" class="bg-black/35 text-white">
              <div v-if="screen!.draws.length" class="space-y-3">
                <div
                  v-for="draw in screen!.draws.slice(0, 5)"
                  :key="draw.id"
                  class="rounded-2xl border border-white/10 bg-white/5 p-4"
                >
                  <div class="flex items-start justify-between gap-3">
                    <div>
                      <div class="font-medium">{{ draw.prize_name }}</div>
                      <div class="mt-1 text-sm text-white/60">
                        批次 #{{ draw.id }} · {{ formatTime(draw.created_at, screen!.tool.timezone) }}
                      </div>
                    </div>
                    <UBadge color="primary" variant="subtle" :label="`抽取 ${draw.draw_count} 人`" />
                  </div>
                  <div class="mt-3 flex flex-wrap gap-2">
                    <span
                      v-for="winner in draw.winners"
                      :key="winner.id"
                      class="rounded-full border border-white/10 bg-white/5 px-3 py-1 text-sm"
                      :class="winner.revoked_at ? 'opacity-50 line-through' : ''"
                    >
                      {{ winner.ordinal }}号 {{ winner.name_masked }} {{ winner.phone_masked }}
                    </span>
                  </div>
                </div>
              </div>
              <UAlert
                v-else
                color="neutral"
                variant="subtle"
                icon="i-lucide-history"
                title="还没有抽奖批次"
                description="首次抽奖后，这里会沉淀只读历史。"
              />
            </UPageCard>
          </div>
        </div>
      </template>

      <RequestError v-if="error" :error="error" />
    </div>
  </div>
</template>
