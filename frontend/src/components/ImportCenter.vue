<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import type { AdminApi, EventSummary, ImportBatchDetail, ImportBatchSummary, ImportCenterOverview } from '../admin-api'
import { ApiError } from '../api'
import RequestError from './RequestError.vue'

const props = defineProps<{ api: AdminApi }>()

type ImportKind = 'MEMBER' | 'REGISTRATION'
type BatchKind = 'all' | 'member' | 'registration'

const overview = ref<ImportCenterOverview>()
const batches = ref<ImportBatchSummary[]>([])
const selectedBatch = ref<ImportBatchDetail>()
const events = ref<EventSummary[]>([])
const error = ref<ApiError>()
const notice = ref('')
const busy = ref(false)
const page = ref(1)
const size = ref(20)
const total = ref(0)
const importKind = ref<ImportKind>('MEMBER')
const batchKind = ref<BatchKind>('all')
const selectedEventId = ref('')
const selectedFile = ref<File>()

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

async function loadOverview() {
  overview.value = await props.api.importOverview()
}

async function loadBatches(nextPage = page.value, nextSize = size.value) {
  const result = await props.api.importBatches({ kind: batchKind.value }, nextPage, nextSize)
  batches.value = result.items
  page.value = result.page
  size.value = result.size
  total.value = result.total
  if (selectedBatch.value) {
    const current = result.items.find(item => String(item.id) === String(selectedBatch.value?.id))
    if (!current && result.items.length) {
      await loadBatchDetail(result.items[0].id)
    }
  } else if (result.items.length) {
    await loadBatchDetail(result.items[0].id)
  }
}

async function loadBatchDetail(id: number | string) {
  selectedBatch.value = await props.api.importBatchDetail(id)
}

async function loadEvents() {
  events.value = (await props.api.events({ status: 'published' }, 1, 100)).items
}

function statusColor(status: ImportBatchSummary['status']) {
  return ({ PREVIEWED: 'warning', COMPLETED: 'success', EXPIRED: 'neutral' } as const)[status]
}

function statusLabel(status: ImportBatchSummary['status']) {
  return ({ PREVIEWED: '待确认', COMPLETED: '已完成', EXPIRED: '已失效' })[status]
}

function kindLabel(kind: ImportKind) {
  return kind === 'MEMBER' ? '会员导入' : '报名导入'
}

function eventLabel(eventId: string) {
  const row = events.value.find(item => String(item.id) === eventId)
  return row ? `${row.name} · ${row.venue}` : '未选择目标活动'
}

function formatTime(value: string | null | undefined) {
  if (!value) return '未完成'
  return new Intl.DateTimeFormat('zh-CN', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit'
  }).format(new Date(value))
}

async function downloadBlob(task: Promise<{ blob: Blob; disposition?: string; contentType?: string }>, fallbackName: string) {
  const { blob, disposition } = await task
  const name = decodeURIComponent(disposition?.match(/filename\*=UTF-8''([^;]+)/)?.[1] ?? fallbackName)
  const href = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = href
  link.download = name
  link.click()
  URL.revokeObjectURL(href)
}

function chooseFile(event: Event) {
  const input = event.target as HTMLInputElement
  selectedFile.value = input.files?.[0]
}

function randomKey() {
  const bytes = new Uint8Array(16)
  crypto.getRandomValues(bytes)
  return Array.from(bytes, item => item.toString(16).padStart(2, '0')).join('')
}

function downloadSelectedBatchErrors() {
  const batch = selectedBatch.value
  if (!batch) return Promise.resolve()
  return downloadBlob(props.api.downloadImportErrors(batch.id), `import-batch-${batch.id}-errors.csv`)
}

async function previewImport() {
  if (!selectedFile.value) {
    notice.value = '请先选择一个 .xlsx 文件。'
    return
  }
  if (importKind.value === 'REGISTRATION' && !selectedEventId.value) {
    notice.value = '报名导入需要先选择目标活动。'
    return
  }
  const batch = await props.api.previewImport({
    import_type: importKind.value,
    event_id: importKind.value === 'REGISTRATION' ? selectedEventId.value : undefined,
    file: selectedFile.value
  })
  notice.value = `${kindLabel(importKind.value)}预检完成，可继续查看批次详情并确认导入。`
  selectedBatch.value = batch
  await Promise.all([loadOverview(), loadBatches(1, size.value)])
}

async function confirmImport() {
  if (!selectedBatch.value) return
  const batch = await props.api.confirmImport(selectedBatch.value.id, { confirm_key: randomKey() })
  notice.value = '批次已确认写库，结果统计已固定。'
  selectedBatch.value = batch
  await Promise.all([loadOverview(), loadBatches(page.value, size.value)])
}

const canConfirm = computed(() => selectedBatch.value?.is_owner && selectedBatch.value.status === 'PREVIEWED')

onMounted(() => {
  void run(async () => {
    await Promise.all([loadOverview(), loadEvents()])
    await loadBatches()
  })
})
</script>

<template>
  <div class="flex flex-col gap-4 sm:gap-6">
    <div class="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-default bg-default/40 px-4 py-3">
      <div class="space-y-1">
        <div class="text-sm font-medium text-highlighted">导入中心工作区</div>
        <div class="text-sm text-muted">模板下载、上传预检、确认导入和错误明细都在这一层批次上下文里完成。</div>
      </div>
      <div class="flex flex-wrap items-center gap-3">
        <select v-model="importKind" class="rounded-md border border-default bg-default px-3 py-2 text-sm">
          <option value="MEMBER">会员导入</option>
          <option value="REGISTRATION">报名导入</option>
        </select>
        <select
          v-if="importKind === 'REGISTRATION'"
          v-model="selectedEventId"
          class="min-w-72 rounded-md border border-default bg-default px-3 py-2 text-sm"
        >
          <option value="">选择目标活动</option>
          <option v-for="item in events" :key="item.id" :value="String(item.id)">
            {{ item.name }} · {{ item.venue }}
          </option>
        </select>
        <UButton color="neutral" variant="outline" @click="run(() => downloadBlob(props.api.downloadImportTemplate('member'), '会员导入模板.xlsx'))">
          下载会员模板
        </UButton>
        <UButton color="neutral" variant="outline" @click="run(() => downloadBlob(props.api.downloadImportTemplate('registration'), '报名导入模板.xlsx'))">
          下载报名模板
        </UButton>
        <label class="inline-flex cursor-pointer items-center gap-2 rounded-md border border-default px-3 py-2 text-sm text-muted hover:bg-muted/50">
          <UIcon name="i-lucide-paperclip" class="size-4" />
          <span>{{ selectedFile?.name ?? '选择 .xlsx 文件' }}</span>
          <input class="hidden" type="file" accept=".xlsx" @change="chooseFile">
        </label>
        <UButton icon="i-lucide-upload" :loading="busy" @click="run(previewImport)">
          上传并预检
        </UButton>
      </div>
    </div>

    <div class="grid gap-4 lg:grid-cols-4">
      <UPageCard title="批次总数" description="当前账号创建的全部导入批次">
        <p class="text-3xl font-semibold text-highlighted">{{ overview?.total_batches ?? '-' }}</p>
      </UPageCard>
      <UPageCard title="待确认批次" description="预检成功但尚未写库">
        <p class="text-3xl font-semibold text-highlighted">{{ overview?.pending_batches ?? '-' }}</p>
      </UPageCard>
      <UPageCard title="已完成批次" description="确认写库并固定结果">
        <p class="text-3xl font-semibold text-highlighted">{{ overview?.completed_batches ?? '-' }}</p>
      </UPageCard>
      <UPageCard title="已失效批次" description="超过有效期后需要重新预检">
        <p class="text-3xl font-semibold text-highlighted">{{ overview?.expired_batches ?? '-' }}</p>
      </UPageCard>
    </div>

    <UPageCard title="批次列表" description="导入中心把预检结果、确认结果和错误详情都收口到批次记录中。">
      <div class="mb-4 flex flex-wrap items-center justify-between gap-3">
        <div class="flex flex-wrap items-center gap-3">
          <select v-model="batchKind" class="rounded-md border border-default bg-default px-3 py-2 text-sm" @change="run(() => loadBatches(1, size))">
            <option value="all">全部批次</option>
            <option value="member">会员导入</option>
            <option value="registration">报名导入</option>
          </select>
          <UButton color="neutral" variant="outline" icon="i-lucide-refresh-cw" :loading="busy" @click="run(async () => { await loadOverview(); await loadBatches(page, size) })">
            刷新
          </UButton>
        </div>
        <div class="flex items-center gap-2 text-sm text-muted">
          <UButton color="neutral" variant="outline" :disabled="page <= 1 || busy" @click="run(() => loadBatches(page - 1, size))">上一页</UButton>
          <span>第 {{ page }} 页，共 {{ total }} 条</span>
          <UButton color="neutral" variant="outline" :disabled="page * size >= total || busy" @click="run(() => loadBatches(page + 1, size))">下一页</UButton>
        </div>
      </div>

      <div class="table-wrap">
        <table v-if="batches.length" class="dashboard-table">
          <thead>
            <tr>
              <th>批次</th>
              <th>类型 / 活动</th>
              <th>预检统计</th>
              <th>确认结果</th>
              <th>状态</th>
              <th>到期 / 完成</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in batches" :key="row.id">
              <td>
                <strong>#{{ row.id }}</strong>
                <p class="cell-note">{{ row.file_name }}</p>
                <p class="cell-note">{{ formatTime(row.created_at) }}</p>
              </td>
              <td>
                <strong>{{ kindLabel(row.import_type) }}</strong>
                <p class="cell-note">{{ row.event_name ?? '会员导入无需绑定活动' }}</p>
              </td>
              <td>{{ row.valid_rows }} / {{ row.duplicate_rows }} / {{ row.error_rows }}</td>
              <td>{{ row.result_created }} / {{ row.result_skipped }} / {{ row.result_errors }}</td>
              <td><UBadge :color="statusColor(row.status)" variant="subtle" :label="statusLabel(row.status)" /></td>
              <td>
                <p class="cell-note">到期：{{ formatTime(row.expires_at) }}</p>
                <p class="cell-note">完成：{{ formatTime(row.completed_at) }}</p>
              </td>
              <td>
                <UButton color="neutral" variant="ghost" size="sm" @click="run(() => loadBatchDetail(row.id))">
                  查看详情
                </UButton>
              </td>
            </tr>
          </tbody>
        </table>
        <UAlert v-else color="neutral" variant="subtle" icon="i-lucide-inbox" title="暂无批次" description="先下载模板并上传 .xlsx 文件做预检。" />
      </div>
    </UPageCard>

    <UPageCard
      :title="selectedBatch ? `批次详情 #${selectedBatch.id}` : '批次详情'"
      :description="selectedBatch ? '这里固定展示预检摘要、确认结果和错误明细。' : '先从上方选择或创建一个批次。'"
    >
      <template v-if="selectedBatch">
        <div class="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-default bg-default/40 px-4 py-3">
          <div class="space-y-1 text-sm text-muted">
            <div>类型：{{ kindLabel(selectedBatch.import_type) }}</div>
            <div>目标：{{ selectedBatch.event_name ?? '会员导入无需绑定活动' }}</div>
            <div>批次状态：{{ statusLabel(selectedBatch.status) }}</div>
            <div v-if="selectedBatch.import_type === 'REGISTRATION' && selectedBatch.event_id">目标活动上下文：{{ eventLabel(String(selectedBatch.event_id)) }}</div>
          </div>
          <div class="flex flex-wrap items-center gap-3">
            <UButton
              v-if="selectedBatch.error_items.length"
              color="neutral"
              variant="outline"
              @click="run(downloadSelectedBatchErrors)"
            >
              下载错误明细
            </UButton>
            <UButton v-if="canConfirm" icon="i-lucide-check-check" :loading="busy" @click="run(confirmImport)">
              确认导入
            </UButton>
          </div>
        </div>

        <div class="mt-4 grid gap-4 lg:grid-cols-3">
          <UPageCard title="预检统计" description="合法 / 重复 / 错误">
            <p class="text-lg text-highlighted">{{ selectedBatch.valid_rows }} / {{ selectedBatch.duplicate_rows }} / {{ selectedBatch.error_rows }}</p>
          </UPageCard>
          <UPageCard title="确认结果" description="新增 / 跳过 / 错误">
            <p class="text-lg text-highlighted">{{ selectedBatch.result_created }} / {{ selectedBatch.result_skipped }} / {{ selectedBatch.result_errors }}</p>
          </UPageCard>
          <UPageCard title="有效期" description="预检批次的确认窗口">
            <p class="text-sm text-muted">{{ formatTime(selectedBatch.expires_at) }}</p>
            <p class="mt-2 text-sm text-muted">确认键：{{ selectedBatch.confirm_key ?? '尚未生成' }}</p>
          </UPageCard>
        </div>

        <div class="mt-4 grid gap-4 md:grid-cols-2">
          <UPageCard title="批次信息" description="文件、模板版本和创建时间。">
            <div class="space-y-2 text-sm text-muted">
              <div>文件名：{{ selectedBatch.file_name }}</div>
              <div>模板版本：{{ selectedBatch.template_version }}</div>
              <div>文件摘要：{{ selectedBatch.file_digest }}</div>
              <div>创建时间：{{ formatTime(selectedBatch.created_at) }}</div>
              <div>完成时间：{{ formatTime(selectedBatch.completed_at) }}</div>
            </div>
          </UPageCard>
          <UPageCard title="错误摘要" description="默认只展示前 100 条异常行，完整结果可下载。">
            <div v-if="selectedBatch.error_items.length" class="table-wrap">
              <table class="dashboard-table">
                <thead>
                  <tr>
                    <th>行号</th>
                    <th>预检</th>
                    <th>确认</th>
                    <th>原因</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="item in selectedBatch.error_items" :key="`${item.row_no}-${item.preview_status}-${item.confirm_status}`">
                    <td>{{ item.row_no }}</td>
                    <td>{{ item.preview_status }}</td>
                    <td>{{ item.confirm_status ?? '未确认' }}</td>
                    <td>{{ item.error_text ?? '无' }}</td>
                  </tr>
                </tbody>
              </table>
            </div>
            <UAlert v-else color="success" variant="subtle" icon="i-lucide-badge-check" title="当前没有错误行" description="这个批次目前没有需要展开查看的异常数据。" />
          </UPageCard>
        </div>
      </template>

      <UAlert v-else color="neutral" variant="subtle" icon="i-lucide-sheet" title="等待批次" description="先上传并预检，或者从上方列表里选择一个已有批次。" />
    </UPageCard>

    <UAlert v-if="notice" color="success" variant="subtle" icon="i-lucide-badge-check" :description="notice" />
    <RequestError v-if="error" :error="error" />
  </div>
</template>
