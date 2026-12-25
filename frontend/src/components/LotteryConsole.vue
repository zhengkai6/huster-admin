<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import type {
  AdminApi,
  LotteryDraw,
  LotteryPrize,
  LotteryTool
} from '../admin-api'
import { lotteryBackgroundPath } from '../admin-api'
import { ApiError } from '../api'
import RequestError from './RequestError.vue'

const props = defineProps<{
  api: AdminApi
  eventId: number
  timezone: string
  canWriteEvent: boolean
  isSuper: boolean
}>()

const emit = defineEmits<{ changed: [] }>()

const tools = ref<LotteryTool[]>([])
const prizes = ref<LotteryPrize[]>([])
const draws = ref<LotteryDraw[]>([])
const selectedToolId = ref<number>()
const busy = ref(false)
const saving = ref(false)
const error = ref<ApiError>()
const notice = ref('')
const backgroundFile = ref<File>()

const createToolForm = ref({
  name: '抽奖工具',
  enabled: true
})
const toolForm = ref({
  name: '',
  enabled: true
})
const prizeForm = ref({
  id: 0,
  name: '',
  description: '',
  quota: 1,
  sort_no: 10
})
const drawForm = ref({
  prize_id: '',
  count: 1,
  request_key: makeRequestKey()
})

const selectedTool = computed(() => tools.value.find(item => Number(item.id) === selectedToolId.value))
const selectedPrize = computed(() => prizes.value.find(item => Number(item.id) === Number(drawForm.value.prize_id)))
const backgroundUrl = computed(() => selectedTool.value ? `${lotteryBackgroundPath(selectedTool.value.id)}?rev=${selectedTool.value.background_digest ?? selectedTool.value.updated_at}` : '')

function clearFeedback() {
  error.value = undefined
  notice.value = ''
}

function makeRequestKey() {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function')
    return crypto.randomUUID().replace(/-/g, '').slice(0, 24)
  return Math.random().toString(36).slice(2, 18)
}

function formatTime(value: string | null | undefined) {
  if (!value) return '暂无'
  const date = new Date(value)
  return new Intl.DateTimeFormat('zh-CN', {
    timeZone: props.timezone,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit'
  }).format(date)
}

function toolStatusLabel(row: LotteryTool) {
  if (!row.enabled) return '停用'
  if (row.effective_status !== 'PUBLISHED') return '待发布/已结束'
  return '可抽取'
}

function prizeStatusLabel(row: LotteryPrize) {
  return ({ UNDRAWN: '未抽', PARTIAL: '部分抽取', FULL: '已满' })[row.status]
}

function prizeStatusTone(row: LotteryPrize) {
  return ({ UNDRAWN: 'neutral', PARTIAL: 'warning', FULL: 'success' })[row.status] as 'neutral' | 'warning' | 'success'
}

function winnerTone(row: { revoked_at: string | null }) {
  return row.revoked_at ? 'warning' : 'success'
}

async function encodeFileBase64(file: File) {
  const bytes = new Uint8Array(await file.arrayBuffer())
  let binary = ''
  for (let index = 0; index < bytes.length; index += 0x8000)
    binary += String.fromCharCode(...bytes.subarray(index, index + 0x8000))
  return btoa(binary)
}

async function run(task: () => Promise<void>) {
  busy.value = true
  clearFeedback()
  try { await task() } catch (e) { error.value = e instanceof ApiError ? e : new ApiError(500, 'UNKNOWN') }
  finally { busy.value = false }
}

function syncToolForm(row?: LotteryTool) {
  toolForm.value = {
    name: row?.name ?? '',
    enabled: row?.enabled ?? true
  }
}

function resetPrizeForm() {
  prizeForm.value = {
    id: 0,
    name: '',
    description: '',
    quota: 1,
    sort_no: (prizes.value.at(-1)?.sort_no ?? 0) + 10
  }
}

async function loadTools() {
  tools.value = await props.api.lotteryTools(props.eventId)
  const currentId = selectedToolId.value
  if (currentId && tools.value.some(item => Number(item.id) === currentId)) return
  selectedToolId.value = tools.value.length ? Number(tools.value[0].id) : undefined
  syncToolForm(tools.value[0])
}

async function loadSelectedTool() {
  if (!selectedToolId.value) {
    prizes.value = []
    draws.value = []
    return
  }
  const result = await props.api.lotteryResults(selectedToolId.value)
  const toolId = Number(result.tool.id)
  const index = tools.value.findIndex(item => Number(item.id) === toolId)
  if (index >= 0) tools.value[index] = result.tool
  prizes.value = result.prizes
  draws.value = result.draws
  syncToolForm(result.tool)
  if (!selectedPrize.value && prizes.value.length) drawForm.value.prize_id = String(prizes.value[0].id)
}

async function refreshAll() {
  await loadTools()
  await loadSelectedTool()
}

async function createTool() {
  if (saving.value || !props.canWriteEvent) return
  saving.value = true
  clearFeedback()
  try {
    const tool = await props.api.createLotteryTool(props.eventId, createToolForm.value)
    notice.value = `已创建抽奖工具：${tool.name}`
    await refreshAll()
    selectedToolId.value = Number(tool.id)
    emit('changed')
  } catch (e) {
    error.value = e instanceof ApiError ? e : new ApiError(500, 'UNKNOWN')
  } finally {
    saving.value = false
  }
}

async function saveTool() {
  if (saving.value || !selectedToolId.value || !props.canWriteEvent) return
  saving.value = true
  clearFeedback()
  try {
    const tool = await props.api.updateLotteryTool(selectedToolId.value, toolForm.value)
    notice.value = `已更新工具：${tool.name}`
    await refreshAll()
    emit('changed')
  } catch (e) {
    error.value = e instanceof ApiError ? e : new ApiError(500, 'UNKNOWN')
  } finally {
    saving.value = false
  }
}

async function savePrize() {
  if (saving.value || !selectedToolId.value || !props.canWriteEvent) return
  saving.value = true
  clearFeedback()
  try {
    const payload = {
      name: prizeForm.value.name,
      description: prizeForm.value.description || null,
      quota: prizeForm.value.quota,
      sort_no: prizeForm.value.sort_no
    }
    if (prizeForm.value.id) {
      await props.api.updateLotteryPrize(selectedToolId.value, prizeForm.value.id, payload)
      notice.value = `已更新奖项：${prizeForm.value.name}`
    } else {
      await props.api.createLotteryPrize(selectedToolId.value, payload)
      notice.value = `已新增奖项：${prizeForm.value.name}`
    }
    resetPrizeForm()
    await refreshAll()
    emit('changed')
  } catch (e) {
    error.value = e instanceof ApiError ? e : new ApiError(500, 'UNKNOWN')
  } finally {
    saving.value = false
  }
}

function editPrize(row: LotteryPrize) {
  prizeForm.value = {
    id: Number(row.id),
    name: row.name,
    description: row.description ?? '',
    quota: row.quota,
    sort_no: row.sort_no
  }
}

async function uploadBackground() {
  if (saving.value || !selectedToolId.value || !backgroundFile.value || !props.canWriteEvent) return
  saving.value = true
  clearFeedback()
  try {
    await props.api.uploadLotteryBackground(selectedToolId.value, {
      file_name: backgroundFile.value.name,
      content_b64: await encodeFileBase64(backgroundFile.value)
    })
    notice.value = `已上传背景：${backgroundFile.value.name}`
    backgroundFile.value = undefined
    await refreshAll()
    emit('changed')
  } catch (e) {
    error.value = e instanceof ApiError ? e : new ApiError(500, 'UNKNOWN')
  } finally {
    saving.value = false
  }
}

async function draw() {
  if (saving.value || !selectedToolId.value || !drawForm.value.prize_id || !props.canWriteEvent) return
  saving.value = true
  clearFeedback()
  try {
    const result = await props.api.drawLottery(selectedToolId.value, {
      prize_id: Number(drawForm.value.prize_id),
      count: Number(drawForm.value.count),
      request_key: drawForm.value.request_key
    })
    notice.value = `已生成抽奖批次：${result.prize_name}`
    drawForm.value.request_key = makeRequestKey()
    await refreshAll()
    emit('changed')
  } catch (e) {
    error.value = e instanceof ApiError ? e : new ApiError(500, 'UNKNOWN')
  } finally {
    saving.value = false
  }
}

async function revokeWinner(drawId: number, winnerId: number) {
  if (saving.value || !selectedToolId.value || !props.isSuper) return
  const reason = window.prompt('撤奖原因', 'revoke_winner')
  if (!reason) return
  saving.value = true
  clearFeedback()
  try {
    await props.api.revokeLotteryWinner(selectedToolId.value, winnerId, { reason })
    notice.value = `已撤销中奖批次 #${drawId} 中的中奖结果`
    await refreshAll()
    emit('changed')
  } catch (e) {
    error.value = e instanceof ApiError ? e : new ApiError(500, 'UNKNOWN')
  } finally {
    saving.value = false
  }
}

function openScreen() {
  if (!selectedTool.value) return
  window.open(selectedTool.value.screen_path, '_blank', 'noopener')
}

function onBackgroundChange(event: Event) {
  const input = event.target as HTMLInputElement | null
  backgroundFile.value = input?.files?.[0]
}

watch(() => props.eventId, () => { void run(refreshAll) }, { immediate: true })
watch(selectedToolId, () => {
  syncToolForm(selectedTool.value)
  resetPrizeForm()
  drawForm.value.prize_id = ''
  drawForm.value.request_key = makeRequestKey()
  void run(loadSelectedTool)
})

onMounted(() => {
  resetPrizeForm()
})
</script>

<template>
  <UPageCard title="活动抽奖控制台" description="同场跨工具共享候选池；抽奖、大屏、奖项和背景在同一工作区完成。">
    <div class="flex flex-col gap-6">
      <div class="grid gap-4 lg:grid-cols-[1.2fr_2fr]">
        <UPageCard title="新增抽奖工具" description="一场可创建多个抽奖实例，分别用于主会场或分会场。">
          <form class="flex flex-col gap-4" @submit.prevent="createTool">
            <UFormField label="工具名称">
              <UInput v-model="createToolForm.name" :disabled="!props.canWriteEvent" />
            </UFormField>
            <label class="flex items-center gap-2 text-sm">
              <input v-model="createToolForm.enabled" type="checkbox" class="size-4">
              <span>创建后立即启用</span>
            </label>
            <UButton type="submit" icon="i-lucide-plus" :loading="saving" :disabled="!props.canWriteEvent">新增工具</UButton>
          </form>
        </UPageCard>

        <UPageCard title="工具卡片" description="先选中一个工具，再继续维护背景、奖项和抽取历史。">
          <div v-if="tools.length" class="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            <button
              v-for="row in tools"
              :key="row.id"
              type="button"
              class="rounded-xl border border-default bg-default p-4 text-left transition hover:border-primary/40"
              :class="Number(row.id) === selectedToolId ? 'ring-2 ring-primary/30' : ''"
              @click="selectedToolId = Number(row.id)"
            >
              <div class="flex items-start justify-between gap-3">
                <div>
                  <div class="font-medium text-highlighted">{{ row.name }}</div>
                  <div class="mt-1 text-sm text-muted">{{ toolStatusLabel(row) }}</div>
                </div>
                <UBadge :color="row.enabled ? 'success' : 'warning'" variant="subtle" :label="row.enabled ? '启用' : '停用'" />
              </div>
              <div class="mt-4 grid grid-cols-2 gap-3 text-sm">
                <div>
                  <div class="text-muted">奖项数</div>
                  <div class="font-semibold">{{ row.prize_total }}</div>
                </div>
                <div>
                  <div class="text-muted">候选池</div>
                  <div class="font-semibold">{{ row.eligible_candidates }}</div>
                </div>
                <div>
                  <div class="text-muted">有效中奖</div>
                  <div class="font-semibold">{{ row.active_winners }}</div>
                </div>
                <div>
                  <div class="text-muted">最近抽取</div>
                  <div class="font-semibold">{{ formatTime(row.last_draw_at) }}</div>
                </div>
              </div>
            </button>
          </div>
          <UAlert v-else color="neutral" variant="subtle" icon="i-lucide-gift" title="还没有抽奖工具" description="先在左侧新增一个工具，再进入奖项和抽奖控制台。" />
        </UPageCard>
      </div>

      <template v-if="selectedTool">
        <div class="grid gap-4 xl:grid-cols-[1.2fr_1.2fr_1fr]">
          <UPageCard title="当前工具设置" description="首抽后会冻结奖项配置，但工具名称和启停仍可调整。">
            <form class="flex flex-col gap-4" @submit.prevent="saveTool">
              <UFormField label="工具名称">
                <UInput v-model="toolForm.name" :disabled="!props.canWriteEvent" />
              </UFormField>
              <label class="flex items-center gap-2 text-sm">
                <input v-model="toolForm.enabled" type="checkbox" class="size-4">
                <span>启用工具</span>
              </label>
              <div class="grid gap-3 sm:grid-cols-2">
                <div class="rounded-lg border border-default p-3">
                  <div class="text-xs text-muted">候选人数</div>
                  <div class="mt-1 text-2xl font-semibold text-highlighted">{{ selectedTool.eligible_candidates }}</div>
                </div>
                <div class="rounded-lg border border-default p-3">
                  <div class="text-xs text-muted">有效中奖</div>
                  <div class="mt-1 text-2xl font-semibold text-highlighted">{{ selectedTool.active_winners }}</div>
                </div>
              </div>
              <UButton type="submit" icon="i-lucide-save" :loading="saving" :disabled="!props.canWriteEvent">保存工具</UButton>
            </form>
          </UPageCard>

          <UPageCard title="背景与大屏" description="大屏保持只读，后台只负责配置背景并打开展示页。">
            <div class="flex flex-col gap-4">
              <div class="rounded-xl border border-default bg-muted/20 p-3">
                <img v-if="selectedTool.has_background" :src="backgroundUrl" alt="抽奖背景预览" class="h-40 w-full rounded-lg object-cover" />
                <div v-else class="flex h-40 items-center justify-center rounded-lg bg-default text-sm text-muted">
                  当前未上传背景，将使用默认深色大屏。
                </div>
              </div>
              <div class="space-y-2 text-sm">
                <div><span class="text-muted">背景文件：</span>{{ selectedTool.background_name || '默认背景' }}</div>
                <div><span class="text-muted">最近更新：</span>{{ formatTime(selectedTool.background_updated_at) }}</div>
                <div><span class="text-muted">大屏地址：</span>{{ selectedTool.screen_path }}</div>
              </div>
              <input type="file" accept="image/png,image/jpeg,image/webp" @change="onBackgroundChange">
              <div class="flex flex-wrap gap-3">
                <UButton icon="i-lucide-image-up" :loading="saving" :disabled="!props.canWriteEvent || !backgroundFile" @click="uploadBackground">上传背景</UButton>
                <UButton color="neutral" variant="outline" icon="i-lucide-monitor-play" @click="openScreen">打开大屏</UButton>
              </div>
            </div>
          </UPageCard>

          <UPageCard title="抽取控制" description="抽奖前先确认奖项、余量、候选数和请求键。">
            <form class="flex flex-col gap-4" @submit.prevent="draw">
              <UFormField label="奖项">
                <select v-model="drawForm.prize_id" class="w-full rounded-md border border-default bg-default px-3 py-2 text-sm">
                  <option value="">请选择奖项</option>
                  <option v-for="row in prizes" :key="row.id" :value="String(row.id)">
                    {{ row.name }} · 余 {{ row.remaining_count }} / 候选 {{ row.candidate_count }}
                  </option>
                </select>
              </UFormField>
              <UFormField label="抽取人数">
                <UInput v-model="drawForm.count" type="number" min="1" />
              </UFormField>
              <UFormField label="请求键">
                <UInput v-model="drawForm.request_key" />
              </UFormField>
              <div v-if="selectedPrize" class="rounded-lg border border-default bg-default/40 p-3 text-sm">
                <div>奖项状态：{{ prizeStatusLabel(selectedPrize) }}</div>
                <div>剩余名额：{{ selectedPrize.remaining_count }}</div>
                <div>候选人数：{{ selectedPrize.candidate_count }}</div>
              </div>
              <div class="flex flex-wrap gap-3">
                <UButton type="submit" icon="i-lucide-sparkles" :loading="saving" :disabled="!props.canWriteEvent || !drawForm.prize_id">执行抽奖</UButton>
                <UButton color="neutral" variant="outline" @click="drawForm.request_key = makeRequestKey()">新请求键</UButton>
              </div>
            </form>
          </UPageCard>
        </div>

        <div class="grid gap-4 xl:grid-cols-[1.2fr_1.8fr]">
          <UPageCard title="奖项维护" description="首次成功抽奖后，该奖项会冻结，不再允许改名、改顺序或改名额。">
            <div class="flex flex-col gap-4">
              <form class="grid gap-4 md:grid-cols-2" @submit.prevent="savePrize">
                <UFormField label="奖项名称">
                  <UInput v-model="prizeForm.name" :disabled="!props.canWriteEvent" />
                </UFormField>
                <UFormField label="排序号">
                  <UInput v-model="prizeForm.sort_no" type="number" min="1" :disabled="!props.canWriteEvent" />
                </UFormField>
                <UFormField label="奖品说明" class="md:col-span-2">
                  <UInput v-model="prizeForm.description" :disabled="!props.canWriteEvent" />
                </UFormField>
                <UFormField label="名额">
                  <UInput v-model="prizeForm.quota" type="number" min="1" :disabled="!props.canWriteEvent" />
                </UFormField>
                <div class="flex items-end gap-3">
                  <UButton type="submit" icon="i-lucide-save" :loading="saving" :disabled="!props.canWriteEvent">
                    {{ prizeForm.id ? '保存奖项' : '新增奖项' }}
                  </UButton>
                  <UButton color="neutral" variant="outline" @click="resetPrizeForm">重置</UButton>
                </div>
              </form>

              <div class="table-wrap">
                <table v-if="prizes.length" class="dashboard-table">
                  <thead>
                    <tr>
                      <th>奖项</th>
                      <th>状态</th>
                      <th>已抽 / 余量</th>
                      <th>候选</th>
                      <th>操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr v-for="row in prizes" :key="row.id">
                      <td>
                        <strong>{{ row.name }}</strong>
                        <p class="cell-note">{{ row.description || '暂无说明' }}</p>
                        <p class="cell-note">排序 {{ row.sort_no }}</p>
                      </td>
                      <td>
                        <UBadge :color="prizeStatusTone(row)" variant="subtle" :label="prizeStatusLabel(row)" />
                        <p v-if="row.frozen" class="cell-note mt-2">已冻结</p>
                      </td>
                      <td>{{ row.drawn_count }} / {{ row.remaining_count }}</td>
                      <td>{{ row.candidate_count }}</td>
                      <td>
                        <UButton color="neutral" variant="ghost" size="sm" :disabled="row.frozen || !props.canWriteEvent" @click="editPrize(row)">编辑</UButton>
                      </td>
                    </tr>
                  </tbody>
                </table>
                <UAlert v-else color="neutral" variant="subtle" icon="i-lucide-award" title="还没有奖项" description="先新增奖项，再执行抽取。" />
              </div>
            </div>
          </UPageCard>

          <UPageCard title="历史批次" description="同键同参重试会回放原批次；超管可对有效中奖执行撤奖。">
            <div class="flex flex-col gap-4">
              <div v-if="draws.length" class="space-y-4">
                <div v-for="draw in draws" :key="draw.id" class="rounded-xl border border-default p-4">
                  <div class="flex flex-wrap items-start justify-between gap-3">
                    <div>
                      <div class="font-medium text-highlighted">{{ draw.prize_name }}</div>
                      <div class="mt-1 text-sm text-muted">批次 #{{ draw.id }} · 请求键 {{ draw.request_key }}</div>
                      <div class="mt-1 text-sm text-muted">{{ formatTime(draw.created_at) }} · 操作者 {{ draw.operator_username }} · 候选 {{ draw.candidate_count }}</div>
                    </div>
                    <UBadge color="primary" variant="subtle" :label="`抽取 ${draw.draw_count} 人`" />
                  </div>
                  <div class="mt-4 grid gap-3 md:grid-cols-2">
                    <div v-for="winner in draw.winners" :key="winner.id" class="rounded-lg border border-default bg-default/40 p-3">
                      <div class="flex items-start justify-between gap-3">
                        <div>
                          <div class="font-medium">{{ winner.ordinal }} 号 · {{ winner.name }}</div>
                          <div class="mt-1 text-sm text-muted">{{ winner.phone_norm }}</div>
                          <div v-if="winner.revoke_reason" class="mt-1 text-sm text-muted">撤奖原因：{{ winner.revoke_reason }}</div>
                        </div>
                        <UBadge :color="winnerTone(winner)" variant="subtle" :label="winner.revoked_at ? '已撤奖' : '有效中奖'" />
                      </div>
                      <div v-if="props.isSuper && !winner.revoked_at" class="mt-3">
                        <UButton color="error" variant="ghost" size="sm" :loading="saving" @click="revokeWinner(Number(draw.id), Number(winner.id))">
                          撤奖
                        </UButton>
                      </div>
                    </div>
                  </div>
                </div>
              </div>
              <UAlert v-else color="neutral" variant="subtle" icon="i-lucide-history" title="还没有抽奖批次" description="首次成功抽取后，这里会沉淀历史批次和中奖顺序。" />
            </div>
          </UPageCard>
        </div>
      </template>

      <UAlert v-if="notice" color="success" variant="subtle" icon="i-lucide-badge-check" :description="notice" />
      <RequestError v-if="error" :error="error" />
    </div>
  </UPageCard>
</template>
