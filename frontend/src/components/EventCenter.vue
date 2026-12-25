<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import type { NavigationMenuItem } from '@nuxt/ui'
import QRCode from 'qrcode'
import LotteryConsole from './LotteryConsole.vue'
import type {
  AdminApi,
  CheckinFilters,
  EventCenterOverview,
  EventCheckin,
  EventCheckinTool,
  EventDetail,
  EventRegistration,
  EventSummary,
  EventTool,
  Member
} from '../admin-api'
import { ApiError } from '../api'
import RequestError from './RequestError.vue'

type DetailTab = 'overview' | 'registrations' | 'checkins' | 'tools'

const props = defineProps<{ api: AdminApi; isSuper: boolean }>()
const route = useRoute()
const router = useRouter()

const overview = ref<EventCenterOverview>()
const events = ref<EventSummary[]>([])
const currentEvent = ref<EventDetail>()
const registrations = ref<EventRegistration[]>([])
const checkins = ref<EventCheckin[]>([])
const tools = ref<EventTool[]>([])
const activeMembers = ref<Member[]>([])
const checkinTool = ref<EventCheckinTool>()
const qrDataUrl = ref('')

const busy = ref(false)
const saving = ref(false)
const error = ref<ApiError>()
const notice = ref('')

const eventPage = ref(1)
const eventSize = ref(20)
const eventTotal = ref(0)
const registrationPage = ref(1)
const registrationSize = ref(20)
const registrationTotal = ref(0)
const checkinPage = ref(1)
const checkinSize = ref(20)
const checkinTotal = ref(0)
const toolPage = ref(1)
const toolSize = ref(20)
const toolTotal = ref(0)

const eventFilters = ref({
  q: '',
  status: 'all' as 'draft' | 'published' | 'live' | 'ended' | 'cancelled' | 'all'
})
const registrationFilters = ref({
  match: 'all' as 'matched' | 'unmatched' | 'all',
  status: 'active' as 'active' | 'deleted' | 'all'
})
const checkinFilters = ref<CheckinFilters>({
  q: '',
  match: 'all',
  status: 'active',
  entry: 'all'
})

const eventEditing = ref<EventDetail>()
const registrationEditing = ref<EventRegistration>()

const isEventDrawerOpen = computed({
  get: () => eventEditing.value !== undefined,
  set: (open: boolean) => { if (!open) eventEditing.value = undefined }
})
const isRegistrationDrawerOpen = computed({
  get: () => registrationEditing.value !== undefined,
  set: (open: boolean) => { if (!open) registrationEditing.value = undefined }
})

const selectedEventId = computed<number | undefined>(() => {
  const raw = Array.isArray(route.query.event) ? route.query.event[0] : route.query.event
  const parsed = Number(raw)
  return Number.isSafeInteger(parsed) && parsed > 0 ? parsed : undefined
})
const currentTab = computed<DetailTab>(() => {
  const raw = Array.isArray(route.query.tab) ? route.query.tab[0] : route.query.tab
  return raw === 'registrations' || raw === 'checkins' || raw === 'tools' ? raw : 'overview'
})
const detailLinks = computed<NavigationMenuItem[]>(() => {
  if (!selectedEventId.value) return []
  const eventId = String(selectedEventId.value)
  return [
    { label: '概览', icon: 'i-lucide-layout-dashboard', to: `/admin/events?event=${eventId}&tab=overview` },
    { label: '报名人员', icon: 'i-lucide-list-checks', to: `/admin/events?event=${eventId}&tab=registrations` },
    { label: '签到人员', icon: 'i-lucide-badge-check', to: `/admin/events?event=${eventId}&tab=checkins` },
    { label: '活动工具', icon: 'i-lucide-wrench', to: `/admin/events?event=${eventId}&tab=tools` }
  ]
})
const activeMemberOptions = computed(() => activeMembers.value.map(row => ({
  value: Number(row.id),
  label: `${row.name} · ${row.phone_norm}`
})))
const publicCheckinUrl = computed(() => {
  if (!checkinTool.value?.public_path || typeof window === 'undefined') return ''
  return new URL(checkinTool.value.public_path, window.location.origin).toString()
})
const canEditEvent = computed(() => currentEvent.value?.status === 'DRAFT')
const canWriteEvent = computed(() => !!currentEvent.value?.is_writable)
const canManageCheckin = computed(() => !!currentEvent.value?.is_writable && currentEvent.value?.effective_status === 'PUBLISHED')

const eventForm = ref({
  id: 0,
  name: '',
  venue: '',
  description: '',
  timezone: 'Asia/Shanghai',
  start_at: '',
  end_at: '',
  checkin_start: '',
  checkin_end: '',
  allow_walk_in: false
})
const registrationForm = ref({
  id: 0,
  name: '',
  phone: '',
  major: '',
  graduation_year: '',
  entry_method: 'MANUAL' as 'SELECT' | 'MANUAL' | 'IMPORT' | 'WALK_IN',
  reason: '',
  member_id: ''
})

const statusOptions = [
  { value: 'all', label: '全部状态' },
  { value: 'draft', label: '草稿' },
  { value: 'published', label: '已发布' },
  { value: 'live', label: '进行中' },
  { value: 'ended', label: '已结束' },
  { value: 'cancelled', label: '已取消' }
] as const

function clearFeedback() {
  error.value = undefined
  notice.value = ''
}

function statusTone(status: EventSummary['effective_status']) {
  if (status === 'PUBLISHED') return 'success' as const
  if (status === 'DRAFT') return 'warning' as const
  if (status === 'CANCELLED') return 'error' as const
  return 'neutral' as const
}

function statusLabel(status: EventSummary['effective_status']) {
  return ({ DRAFT: '草稿', PUBLISHED: '已发布', ENDED: '已结束', CANCELLED: '已取消' })[status]
}

function entryLabel(value: EventRegistration['entry_method'] | EventCheckin['entry_method']) {
  return ({ SELECT: '选会员', MANUAL: '手录', IMPORT: '导入', WALK_IN: '现场补录' })[value]
}

function checkinState(row: EventCheckin) {
  if (row.revoked_at) return { tone: 'warning' as const, label: '已撤销' }
  return { tone: 'success' as const, label: '有效' }
}

function qrStatusLabel() {
  if (!checkinTool.value?.has_token) return '未生成'
  return checkinTool.value.is_open ? '已开放' : '已生成'
}

function formatTime(value: string, timezone = 'Asia/Shanghai') {
  const date = new Date(value)
  return new Intl.DateTimeFormat('zh-CN', {
    timeZone: timezone,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit'
  }).format(date)
}

function toLocalInput(value: string) {
  const date = new Date(value)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`
}

function fromLocalInput(value: string) {
  return value ? new Date(value).toISOString() : ''
}

async function syncQrCode() {
  if (!publicCheckinUrl.value) {
    qrDataUrl.value = ''
    return
  }
  qrDataUrl.value = await QRCode.toDataURL(publicCheckinUrl.value, { width: 240, margin: 1 })
}

async function run(task: () => Promise<void>) {
  busy.value = true
  clearFeedback()
  try { await task() } catch (e) { error.value = e instanceof ApiError ? e : new ApiError(500, 'UNKNOWN') }
  finally { busy.value = false }
}

async function loadOverview() {
  overview.value = await props.api.eventOverview()
}

async function loadEvents(page = eventPage.value, size = eventSize.value) {
  const result = await props.api.events({
    q: eventFilters.value.q || undefined,
    status: eventFilters.value.status
  }, page, size)
  events.value = result.items
  eventPage.value = result.page
  eventSize.value = result.size
  eventTotal.value = result.total
}

async function loadCurrentEvent() {
  if (!selectedEventId.value) {
    currentEvent.value = undefined
    return
  }
  currentEvent.value = await props.api.eventDetail(selectedEventId.value)
}

async function loadCheckinTool() {
  if (!selectedEventId.value) {
    checkinTool.value = undefined
    qrDataUrl.value = ''
    return
  }
  checkinTool.value = await props.api.checkinTool(selectedEventId.value)
  await syncQrCode()
}

async function loadRegistrations(page = registrationPage.value, size = registrationSize.value) {
  if (!selectedEventId.value) return
  const result = await props.api.registrations(selectedEventId.value, {
    match: registrationFilters.value.match,
    status: registrationFilters.value.status
  }, page, size)
  registrations.value = result.items
  registrationPage.value = result.page
  registrationSize.value = result.size
  registrationTotal.value = result.total
}

async function loadCheckins(page = checkinPage.value, size = checkinSize.value) {
  if (!selectedEventId.value) return
  const result = await props.api.checkins(selectedEventId.value, {
    q: checkinFilters.value.q || undefined,
    match: checkinFilters.value.match,
    status: checkinFilters.value.status,
    entry: checkinFilters.value.entry
  }, page, size)
  checkins.value = result.items
  checkinPage.value = result.page
  checkinSize.value = result.size
  checkinTotal.value = result.total
}

async function loadTools(page = toolPage.value, size = toolSize.value) {
  if (!selectedEventId.value) return
  const result = await props.api.eventTools(selectedEventId.value, page, size)
  tools.value = result.items
  toolPage.value = result.page
  toolSize.value = result.size
  toolTotal.value = result.total
}

async function loadActiveMembers() {
  activeMembers.value = (await props.api.members({ status: 'active' }, 1, 100)).items
}

async function refreshCurrent() {
  await loadOverview()
  await loadEvents()
  if (!selectedEventId.value) return
  await Promise.all([loadCurrentEvent(), loadCheckinTool()])
  if (currentTab.value === 'registrations') await Promise.all([loadRegistrations(), loadActiveMembers()])
  if (currentTab.value === 'checkins') await loadCheckins()
  if (currentTab.value === 'tools') await loadTools()
}

function updateRoute(eventId?: number, tab: DetailTab = 'overview') {
  const query = { ...route.query }
  if (eventId) {
    query.event = String(eventId)
    query.tab = tab
  } else {
    delete query.event
    delete query.tab
  }
  void router.replace({ query })
}

function openEvent(row?: EventDetail | EventSummary) {
  eventEditing.value = row ? ({ ...row, is_checkin_open: false } as EventDetail) : ({ id: 0 } as EventDetail)
  eventForm.value = row ? {
    id: Number(row.id),
    name: row.name,
    venue: row.venue,
    description: row.description ?? '',
    timezone: row.timezone,
    start_at: toLocalInput(row.start_at),
    end_at: toLocalInput(row.end_at),
    checkin_start: toLocalInput(row.checkin_start),
    checkin_end: toLocalInput(row.checkin_end),
    allow_walk_in: row.allow_walk_in
  } : {
    id: 0,
    name: '',
    venue: '',
    description: '',
    timezone: 'Asia/Shanghai',
    start_at: '',
    end_at: '',
    checkin_start: '',
    checkin_end: '',
    allow_walk_in: false
  }
}

function openRegistration(row?: EventRegistration) {
  registrationEditing.value = row ?? ({ id: 0 } as EventRegistration)
  registrationForm.value = row ? {
    id: Number(row.id),
    name: row.name,
    phone: row.phone_norm,
    major: row.major ?? '',
    graduation_year: row.graduation_year == null ? '' : String(row.graduation_year),
    entry_method: row.entry_method,
    reason: '',
    member_id: ''
  } : {
    id: 0,
    name: '',
    phone: '',
    major: '',
    graduation_year: '',
    entry_method: 'MANUAL',
    reason: '',
    member_id: ''
  }
}

function fillFromMember(memberId: string) {
  const selected = activeMembers.value.find(item => Number(item.id) === Number(memberId))
  if (!selected) return
  registrationForm.value.member_id = memberId
  registrationForm.value.name = selected.name
  registrationForm.value.phone = selected.phone_norm
  registrationForm.value.major = selected.major ?? ''
  registrationForm.value.graduation_year = selected.graduation_year == null ? '' : String(selected.graduation_year)
  registrationForm.value.entry_method = 'SELECT'
}

async function saveEvent() {
  if (saving.value) return
  saving.value = true
  clearFeedback()
  try {
    const payload = {
      name: eventForm.value.name,
      venue: eventForm.value.venue,
      description: eventForm.value.description || null,
      timezone: eventForm.value.timezone,
      start_at: fromLocalInput(eventForm.value.start_at),
      end_at: fromLocalInput(eventForm.value.end_at),
      checkin_start: fromLocalInput(eventForm.value.checkin_start),
      checkin_end: fromLocalInput(eventForm.value.checkin_end),
      allow_walk_in: eventForm.value.allow_walk_in
    }
    let saved: EventDetail
    if (eventForm.value.id) {
      saved = await props.api.updateEvent(eventForm.value.id, payload)
      notice.value = '活动已更新。'
    } else {
      saved = await props.api.createEvent(payload)
      notice.value = '活动已创建。'
    }
    eventEditing.value = undefined
    updateRoute(Number(saved.id), 'overview')
    await Promise.all([loadOverview(), loadEvents(), loadCurrentEvent(), loadCheckinTool()])
  } catch (e) {
    error.value = e instanceof ApiError ? e : new ApiError(500, 'UNKNOWN')
  } finally {
    saving.value = false
  }
}

async function actOnEvent(row: EventSummary | EventDetail, action: 'publish' | 'finish' | 'cancel') {
  const title = action === 'publish' ? '发布活动' : action === 'finish' ? '结束活动' : '取消活动'
  const reason = window.prompt(`${title}原因`, action)
  if (!reason) return
  await run(async () => {
    if (action === 'publish') await props.api.publishEvent(row.id, { reason })
    if (action === 'finish') await props.api.finishEvent(row.id, { reason })
    if (action === 'cancel') await props.api.cancelEvent(row.id, { reason })
    notice.value = `${title}已完成。`
    await Promise.all([loadOverview(), loadEvents(), loadCurrentEvent(), loadCheckinTool()])
  })
}

async function saveRegistration() {
  if (saving.value || !selectedEventId.value) return
  saving.value = true
  clearFeedback()
  try {
    if (registrationForm.value.id) {
      await props.api.updateRegistration(selectedEventId.value, registrationForm.value.id, {
        name: registrationForm.value.name,
        phone: registrationForm.value.phone,
        major: registrationForm.value.major || null,
        graduation_year: registrationForm.value.graduation_year ? Number(registrationForm.value.graduation_year) : null,
        reason: registrationForm.value.reason || 'edit'
      })
      notice.value = '报名快照已更新。'
    } else {
      await props.api.createRegistration(selectedEventId.value, {
        name: registrationForm.value.name,
        phone: registrationForm.value.phone,
        major: registrationForm.value.major || null,
        graduation_year: registrationForm.value.graduation_year ? Number(registrationForm.value.graduation_year) : null,
        entry_method: registrationForm.value.entry_method
      })
      notice.value = '报名人员已新增。'
    }
    registrationEditing.value = undefined
    await Promise.all([loadCurrentEvent(), loadRegistrations(), loadEvents(), loadCheckinTool()])
  } catch (e) {
    error.value = e instanceof ApiError ? e : new ApiError(500, 'UNKNOWN')
  } finally {
    saving.value = false
  }
}

async function removeRegistration(row: EventRegistration) {
  const eventId = selectedEventId.value
  if (!eventId) return
  const reason = window.prompt('移除报名原因', 'remove')
  if (!reason) return
  await run(async () => {
    await props.api.removeRegistration(eventId, row.id, { reason })
    notice.value = `已移除报名：${row.name}`
    await Promise.all([loadCurrentEvent(), loadRegistrations(), loadEvents(), loadCheckinTool()])
  })
}

async function restoreRegistration(row: EventRegistration) {
  const eventId = selectedEventId.value
  if (!eventId) return
  const reason = window.prompt('恢复报名原因', 'restore')
  if (!reason) return
  await run(async () => {
    await props.api.restoreRegistration(eventId, row.id, { reason })
    notice.value = `已恢复报名：${row.name}`
    await Promise.all([loadCurrentEvent(), loadRegistrations(), loadEvents(), loadCheckinTool()])
  })
}

async function revokeCheckin(row: EventCheckin) {
  const eventId = selectedEventId.value
  if (!eventId) return
  const reason = window.prompt('撤销签到原因', 'revoke')
  if (!reason) return
  await run(async () => {
    await props.api.revokeCheckin(eventId, row.id, { reason })
    notice.value = `已撤销签到：${row.name}`
    await Promise.all([loadCurrentEvent(), loadCheckins(), loadEvents(), loadCheckinTool()])
  })
}

async function resignCheckin(row: EventCheckin) {
  const eventId = selectedEventId.value
  if (!eventId) return
  const reason = window.prompt('重签原因', 'resign')
  if (!reason) return
  await run(async () => {
    await props.api.resignCheckin(eventId, row.id, { reason })
    notice.value = `已完成重签：${row.name}`
    await Promise.all([loadCurrentEvent(), loadCheckins(), loadEvents(), loadCheckinTool()])
  })
}

async function rotateCheckinTool() {
  const eventId = selectedEventId.value
  if (!eventId) return
  await run(async () => {
    await props.api.rotateCheckinTool(eventId)
    notice.value = '现场签到码已轮换。'
    await Promise.all([loadCurrentEvent(), loadCheckinTool(), loadTools(), loadEvents()])
  })
}

async function copyPublicLink() {
  if (!publicCheckinUrl.value) return
  try {
    if (navigator.clipboard?.writeText) await navigator.clipboard.writeText(publicCheckinUrl.value)
    else window.prompt('请手动复制签到链接', publicCheckinUrl.value)
    notice.value = '公开签到链接已复制。'
  } catch {
    window.prompt('请手动复制签到链接', publicCheckinUrl.value)
  }
}

function openPublicLink() {
  if (!publicCheckinUrl.value) return
  window.open(publicCheckinUrl.value, '_blank', 'noopener')
}

watch(publicCheckinUrl, () => { void syncQrCode() })

watch(selectedEventId, () => {
  void run(async () => {
    if (!selectedEventId.value) {
      currentEvent.value = undefined
      checkinTool.value = undefined
      qrDataUrl.value = ''
      return
    }
    await Promise.all([loadCurrentEvent(), loadCheckinTool()])
    if (currentTab.value === 'registrations') await Promise.all([loadRegistrations(), loadActiveMembers()])
    if (currentTab.value === 'checkins') await loadCheckins()
    if (currentTab.value === 'tools') await loadTools()
  })
})

watch(currentTab, () => {
  if (!selectedEventId.value) return
  void run(async () => {
    await loadCheckinTool()
    if (currentTab.value === 'registrations') await Promise.all([loadRegistrations(), loadActiveMembers()])
    if (currentTab.value === 'checkins') await loadCheckins()
    if (currentTab.value === 'tools') await loadTools()
  })
})

onMounted(() => {
  void run(async () => {
    await Promise.all([loadOverview(), loadEvents()])
    if (selectedEventId.value) {
      await Promise.all([loadCurrentEvent(), loadCheckinTool()])
      if (currentTab.value === 'registrations') await Promise.all([loadRegistrations(), loadActiveMembers()])
      if (currentTab.value === 'checkins') await loadCheckins()
      if (currentTab.value === 'tools') await loadTools()
    }
  })
})
</script>

<template>
  <div class="flex flex-col gap-4 sm:gap-6">
    <template v-if="!selectedEventId">
      <div class="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-default bg-default/40 px-4 py-3">
        <div class="text-sm text-muted">活动列表页支持刷新当前数据，并可直接从这里发起新建活动。</div>
        <div class="flex flex-wrap items-center gap-3">
          <UButton color="neutral" variant="outline" icon="i-lucide-refresh-cw" :loading="busy" @click="run(refreshCurrent)">
            刷新
          </UButton>
          <UButton icon="i-lucide-calendar-plus-2" @click="openEvent()">
            新建活动
          </UButton>
        </div>
      </div>

      <div class="grid gap-4 lg:grid-cols-4">
        <UPageCard title="草稿活动" description="可继续编辑并发布">
          <p class="text-3xl font-semibold text-highlighted">{{ overview?.drafts_total ?? '-' }}</p>
        </UPageCard>
        <UPageCard title="已发布活动" description="已开放名单维护">
          <p class="text-3xl font-semibold text-highlighted">{{ overview?.published_total ?? '-' }}</p>
        </UPageCard>
        <UPageCard title="进行中活动" description="当前处于活动进行时段">
          <p class="text-3xl font-semibold text-highlighted">{{ overview?.live_total ?? '-' }}</p>
        </UPageCard>
        <UPageCard title="已结束活动" description="包含已到结束时间的活动">
          <p class="text-3xl font-semibold text-highlighted">{{ overview?.ended_total ?? '-' }}</p>
        </UPageCard>
      </div>

      <UPageCard title="活动列表" description="活动中心采用活动列表页 + 活动详情工作区两层结构。">
        <div class="flex flex-col gap-6">
          <section class="grid gap-4 lg:grid-cols-[2fr_1fr_auto]">
            <UFormField label="关键字">
              <UInput v-model="eventFilters.q" placeholder="按活动名称或地点搜索" />
            </UFormField>
            <UFormField label="状态">
              <select v-model="eventFilters.status" class="w-full rounded-md border border-default bg-default px-3 py-2 text-sm">
                <option v-for="option in statusOptions" :key="option.value" :value="option.value">{{ option.label }}</option>
              </select>
            </UFormField>
            <div class="flex items-end gap-3">
              <UButton icon="i-lucide-search" :loading="busy" @click="run(() => loadEvents(1, eventSize))">查询</UButton>
            </div>
          </section>

          <div class="flex flex-wrap items-center justify-between gap-3">
            <label class="flex items-center gap-2 text-sm text-muted">
              <span>每页条数</span>
              <select v-model="eventSize" class="rounded-md border border-default bg-default px-3 py-2 text-sm" @change="run(() => loadEvents(1, Number(eventSize)))">
                <option :value="10">10</option>
                <option :value="20">20</option>
                <option :value="50">50</option>
              </select>
            </label>
            <div class="flex items-center gap-2 text-sm text-muted">
              <UButton color="neutral" variant="outline" :disabled="eventPage <= 1 || busy" @click="run(() => loadEvents(eventPage - 1, eventSize))">上一页</UButton>
              <span>第 {{ eventPage }} 页，共 {{ eventTotal }} 条</span>
              <UButton color="neutral" variant="outline" :disabled="eventPage * eventSize >= eventTotal || busy" @click="run(() => loadEvents(eventPage + 1, eventSize))">下一页</UButton>
            </div>
          </div>

          <div class="table-wrap">
            <table v-if="events.length" class="dashboard-table">
              <thead>
                <tr>
                  <th>活动</th>
                  <th>状态</th>
                  <th>报名 / 签到</th>
                  <th>签到窗口</th>
                  <th>工具</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="row in events" :key="row.id">
                  <td>
                    <strong>{{ row.name }}</strong>
                    <p class="cell-note">{{ row.venue }}</p>
                    <p class="cell-note">{{ formatTime(row.start_at, row.timezone) }} - {{ formatTime(row.end_at, row.timezone) }}</p>
                  </td>
                  <td>
                    <UBadge :color="statusTone(row.effective_status)" variant="subtle" :label="statusLabel(row.effective_status)" />
                  </td>
                  <td>{{ row.registration_total }} / {{ row.valid_checkins }}</td>
                  <td>{{ formatTime(row.checkin_start, row.timezone) }} - {{ formatTime(row.checkin_end, row.timezone) }}</td>
                  <td>{{ row.tools_total }}</td>
                  <td>
                    <div class="flex flex-wrap gap-2">
                      <UButton color="primary" variant="ghost" size="sm" @click="updateRoute(Number(row.id), 'overview')">进入工作区</UButton>
                      <UButton v-if="row.status === 'DRAFT'" color="neutral" variant="ghost" size="sm" @click="openEvent(row)">编辑</UButton>
                      <UButton v-if="row.status === 'DRAFT'" color="success" variant="ghost" size="sm" @click="actOnEvent(row, 'publish')">发布</UButton>
                      <UButton v-if="row.effective_status === 'PUBLISHED'" color="warning" variant="ghost" size="sm" @click="actOnEvent(row, 'finish')">结束</UButton>
                      <UButton v-if="row.effective_status === 'DRAFT' || row.effective_status === 'PUBLISHED'" color="error" variant="ghost" size="sm" @click="actOnEvent(row, 'cancel')">取消</UButton>
                    </div>
                  </td>
                </tr>
              </tbody>
            </table>
            <UAlert v-else color="neutral" variant="subtle" icon="i-lucide-calendar-x-2" title="暂无活动" description="先新建活动，再进入详情工作区维护报名和工具。" />
          </div>
        </div>
      </UPageCard>
    </template>

    <template v-else>
      <div class="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-default bg-default/40 px-4 py-3">
        <div class="flex flex-wrap items-center gap-3">
          <UButton color="neutral" variant="ghost" icon="i-lucide-arrow-left" @click="updateRoute(undefined)">
            返回活动列表
          </UButton>
          <UBadge v-if="currentEvent" :color="statusTone(currentEvent.effective_status)" variant="subtle" :label="statusLabel(currentEvent.effective_status)" />
        </div>
        <div class="flex flex-wrap items-center gap-3">
          <UButton color="neutral" variant="outline" icon="i-lucide-refresh-cw" :loading="busy" @click="run(refreshCurrent)">
            刷新
          </UButton>
          <UButton v-if="canEditEvent" color="neutral" variant="outline" @click="openEvent(currentEvent)">编辑活动</UButton>
          <UButton v-if="currentEvent?.status === 'DRAFT'" color="success" @click="actOnEvent(currentEvent, 'publish')">发布活动</UButton>
          <UButton v-if="currentEvent?.effective_status === 'PUBLISHED'" color="warning" @click="actOnEvent(currentEvent, 'finish')">结束活动</UButton>
        </div>
      </div>

      <UPageCard :title="currentEvent?.name ?? '活动详情'" description="当前保持同一活动上下文，概览、报名、签到和工具都在这一层工作区中切换。">
        <div class="text-sm text-muted">
          {{ currentEvent?.venue }} · {{ currentEvent?.timezone }} · 签到窗口 {{ currentEvent ? `${formatTime(currentEvent.checkin_start, currentEvent.timezone)} - ${formatTime(currentEvent.checkin_end, currentEvent.timezone)}` : '-' }}
        </div>
      </UPageCard>

      <div class="shrink-0 flex min-h-12 items-center gap-1.5 overflow-x-auto border-b border-default px-1">
        <UNavigationMenu :items="detailLinks" highlight class="-mx-1 flex-1" />
      </div>

      <template v-if="currentTab === 'overview' && currentEvent">
        <div class="grid gap-4 lg:grid-cols-4">
          <UPageCard title="报名总人数" description="不含已移除报名">
            <p class="text-3xl font-semibold text-highlighted">{{ currentEvent.registration_total }}</p>
          </UPageCard>
          <UPageCard title="有效签到人数" description="不含已撤销签到">
            <p class="text-3xl font-semibold text-highlighted">{{ currentEvent.valid_checkins }}</p>
          </UPageCard>
          <UPageCard title="签到码状态" description="公开签到页入口与轮换状态">
            <div class="mt-1 flex items-center gap-2">
              <UBadge :color="checkinTool?.has_token ? 'success' : 'warning'" variant="subtle" :label="qrStatusLabel()" />
              <span class="text-sm text-muted">版本 {{ checkinTool?.token_version ?? 1 }}</span>
            </div>
          </UPageCard>
          <UPageCard title="现场补录" description="未报名时是否允许现场写入报名+签到">
            <div class="mt-1 flex items-center gap-2">
              <UBadge :color="currentEvent.allow_walk_in ? 'success' : 'neutral'" variant="subtle" :label="currentEvent.allow_walk_in ? '已开启' : '已关闭'" />
              <span class="text-sm text-muted">当前补录 {{ currentEvent.walk_in_total }} 人</span>
            </div>
          </UPageCard>
        </div>

        <UPageCard title="活动信息" description="概览页集中呈现签到窗口、二维码状态和补录开关。">
          <div class="grid gap-4 md:grid-cols-2">
            <div class="space-y-2">
              <div><span class="text-muted">活动名称：</span>{{ currentEvent.name }}</div>
              <div><span class="text-muted">活动地点：</span>{{ currentEvent.venue }}</div>
              <div><span class="text-muted">活动时区：</span>{{ currentEvent.timezone }}</div>
              <div><span class="text-muted">现场补录：</span>{{ currentEvent.allow_walk_in ? '允许' : '关闭' }}</div>
              <div><span class="text-muted">二维码状态：</span>{{ qrStatusLabel() }}</div>
            </div>
            <div class="space-y-2">
              <div><span class="text-muted">活动开始：</span>{{ formatTime(currentEvent.start_at, currentEvent.timezone) }}</div>
              <div><span class="text-muted">活动结束：</span>{{ formatTime(currentEvent.end_at, currentEvent.timezone) }}</div>
              <div><span class="text-muted">签到窗口：</span>{{ formatTime(currentEvent.checkin_start, currentEvent.timezone) }} - {{ formatTime(currentEvent.checkin_end, currentEvent.timezone) }}</div>
              <div><span class="text-muted">窗口状态：</span>{{ currentEvent.is_checkin_open ? '已开放' : '未开放 / 已关闭' }}</div>
              <div><span class="text-muted">签到链接：</span>{{ checkinTool?.public_path || '尚未生成' }}</div>
            </div>
          </div>
          <USeparator class="my-4" />
          <div class="text-sm text-muted">{{ currentEvent.description || '暂无活动简介。' }}</div>
        </UPageCard>
      </template>

      <UPageCard v-else-if="currentTab === 'registrations'" title="报名人员" description="报名新增、移除、恢复和快照更正尽量都在这一页签内完成。">
        <div class="flex flex-col gap-6">
          <div class="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-default bg-default/40 px-4 py-3">
            <div class="text-sm text-muted">当前页签支持刷新报名数据，并可直接新增本场活动的报名快照。</div>
            <div class="flex flex-wrap items-center gap-3">
              <UButton color="neutral" variant="outline" icon="i-lucide-refresh-cw" :loading="busy" @click="run(refreshCurrent)">
                刷新
              </UButton>
              <UButton icon="i-lucide-user-plus" :disabled="!canWriteEvent" @click="openRegistration()">
                新增报名
              </UButton>
            </div>
          </div>

          <section class="grid gap-4 lg:grid-cols-[1fr_1fr_auto]">
            <UFormField label="匹配状态">
              <select v-model="registrationFilters.match" class="w-full rounded-md border border-default bg-default px-3 py-2 text-sm">
                <option value="all">全部</option>
                <option value="matched">已匹配</option>
                <option value="unmatched">未匹配</option>
              </select>
            </UFormField>
            <UFormField label="报名状态">
              <select v-model="registrationFilters.status" class="w-full rounded-md border border-default bg-default px-3 py-2 text-sm">
                <option value="active">有效报名</option>
                <option value="deleted">已移除</option>
                <option value="all">全部</option>
              </select>
            </UFormField>
            <div class="flex items-end gap-3">
              <UButton icon="i-lucide-search" :loading="busy" @click="run(() => loadRegistrations(1, registrationSize))">查询</UButton>
            </div>
          </section>

          <div class="flex flex-wrap items-center justify-between gap-3">
            <div class="text-sm text-muted">左侧保留活动快照，右侧展示当前会员匹配，不保存固定会员关系。</div>
            <div class="flex flex-wrap items-center gap-3">
              <label class="flex items-center gap-2 text-sm text-muted">
                <span>每页条数</span>
                <select v-model="registrationSize" class="rounded-md border border-default bg-default px-3 py-2 text-sm" @change="run(() => loadRegistrations(1, Number(registrationSize)))">
                  <option :value="10">10</option>
                  <option :value="20">20</option>
                  <option :value="50">50</option>
                </select>
              </label>
              <div class="flex items-center gap-2 text-sm text-muted">
                <UButton color="neutral" variant="outline" :disabled="registrationPage <= 1 || busy" @click="run(() => loadRegistrations(registrationPage - 1, registrationSize))">上一页</UButton>
                <span>第 {{ registrationPage }} 页，共 {{ registrationTotal }} 条</span>
                <UButton color="neutral" variant="outline" :disabled="registrationPage * registrationSize >= registrationTotal || busy" @click="run(() => loadRegistrations(registrationPage + 1, registrationSize))">下一页</UButton>
              </div>
            </div>
          </div>

          <div class="table-wrap">
            <table v-if="registrations.length" class="dashboard-table">
              <thead>
                <tr>
                  <th>活动快照</th>
                  <th>当前会员匹配</th>
                  <th>录入方式</th>
                  <th>状态</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="row in registrations" :key="row.id">
                  <td>
                    <strong>{{ row.name }}</strong>
                    <p class="cell-note">{{ row.phone_norm }}</p>
                    <p class="cell-note">{{ row.major || '未填专业' }} / {{ row.graduation_year ?? '未填年份' }}</p>
                  </td>
                  <td>
                    <template v-if="row.current_match.matched">
                      <strong>{{ row.current_match.member_name }}</strong>
                      <p class="cell-note">{{ row.current_match.type_label || '未设置类型' }}</p>
                      <div class="mt-2 flex flex-wrap gap-2">
                        <UBadge v-for="branch in row.current_match.branches" :key="branch.id" color="primary" variant="subtle" :label="branch.name" />
                      </div>
                    </template>
                    <span v-else class="cell-note">当前未匹配到启用会员</span>
                  </td>
                  <td>{{ entryLabel(row.entry_method) }}</td>
                  <td>
                    <UBadge :color="row.deleted_at ? 'warning' : 'success'" variant="subtle" :label="row.deleted_at ? '已移除' : '有效'" />
                  </td>
                  <td>
                    <div class="flex flex-wrap gap-2">
                      <UButton color="neutral" variant="ghost" size="sm" :disabled="!!row.deleted_at || !canWriteEvent" @click="openRegistration(row)">更正</UButton>
                      <UButton v-if="!row.deleted_at" color="error" variant="ghost" size="sm" :disabled="!canWriteEvent" @click="removeRegistration(row)">移除</UButton>
                      <UButton v-else color="primary" variant="ghost" size="sm" :disabled="!canWriteEvent" @click="restoreRegistration(row)">恢复</UButton>
                    </div>
                  </td>
                </tr>
              </tbody>
            </table>
            <UAlert v-else color="neutral" variant="subtle" icon="i-lucide-users-round" title="暂无报名记录" description="发布活动后即可开始维护报名名单。" />
          </div>
        </div>
      </UPageCard>

      <UPageCard v-else-if="currentTab === 'checkins'" title="签到人员" description="后台在活动上下文内完成签到监看、撤销与核验重签。">
        <div class="flex flex-col gap-6">
          <div class="grid gap-4 lg:grid-cols-4">
            <UPageCard title="有效签到" description="用于后续抽奖候选池">
              <p class="text-3xl font-semibold text-highlighted">{{ checkinTool?.valid_checkins ?? currentEvent?.valid_checkins ?? 0 }}</p>
            </UPageCard>
            <UPageCard title="已撤销签到" description="撤销后回执立即失效">
              <p class="text-3xl font-semibold text-highlighted">{{ checkinTool?.revoked_checkins ?? 0 }}</p>
            </UPageCard>
            <UPageCard title="现场补录签到" description="补录报名的签到子集">
              <p class="text-3xl font-semibold text-highlighted">{{ checkinTool?.walk_in_checkins ?? 0 }}</p>
            </UPageCard>
            <UPageCard title="待处理异常" description="当前仍未匹配到会员的签到">
              <p class="text-3xl font-semibold text-highlighted">{{ checkinTool?.pending_anomalies ?? 0 }}</p>
            </UPageCard>
          </div>

          <div class="grid gap-4 lg:grid-cols-[1.3fr_1fr_1fr_1fr_auto]">
            <UFormField label="关键字">
              <UInput v-model="checkinFilters.q" placeholder="按姓名或手机号搜索" />
            </UFormField>
            <UFormField label="匹配状态">
              <select v-model="checkinFilters.match" class="w-full rounded-md border border-default bg-default px-3 py-2 text-sm">
                <option value="all">全部</option>
                <option value="matched">已匹配</option>
                <option value="unmatched">未匹配</option>
              </select>
            </UFormField>
            <UFormField label="签到状态">
              <select v-model="checkinFilters.status" class="w-full rounded-md border border-default bg-default px-3 py-2 text-sm">
                <option value="active">有效</option>
                <option value="revoked">已撤销</option>
                <option value="all">全部</option>
              </select>
            </UFormField>
            <UFormField label="录入方式">
              <select v-model="checkinFilters.entry" class="w-full rounded-md border border-default bg-default px-3 py-2 text-sm">
                <option value="all">全部</option>
                <option value="select">选会员</option>
                <option value="manual">手录</option>
                <option value="import">导入</option>
                <option value="walk_in">现场补录</option>
              </select>
            </UFormField>
            <div class="flex items-end gap-3">
              <UButton icon="i-lucide-search" :loading="busy" @click="run(() => loadCheckins(1, checkinSize))">查询</UButton>
            </div>
          </div>

          <div class="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-default bg-default/40 px-4 py-3">
            <div class="text-sm text-muted">撤销与重签都保留原签到 ID，只递增回执版本并写入审计。</div>
            <div class="flex flex-wrap items-center gap-3">
              <label class="flex items-center gap-2 text-sm text-muted">
                <span>每页条数</span>
                <select v-model="checkinSize" class="rounded-md border border-default bg-default px-3 py-2 text-sm" @change="run(() => loadCheckins(1, Number(checkinSize)))">
                  <option :value="10">10</option>
                  <option :value="20">20</option>
                  <option :value="50">50</option>
                </select>
              </label>
              <div class="flex items-center gap-2 text-sm text-muted">
                <UButton color="neutral" variant="outline" :disabled="checkinPage <= 1 || busy" @click="run(() => loadCheckins(checkinPage - 1, checkinSize))">上一页</UButton>
                <span>第 {{ checkinPage }} 页，共 {{ checkinTotal }} 条</span>
                <UButton color="neutral" variant="outline" :disabled="checkinPage * checkinSize >= checkinTotal || busy" @click="run(() => loadCheckins(checkinPage + 1, checkinSize))">下一页</UButton>
              </div>
            </div>
          </div>

          <div class="table-wrap">
            <table v-if="checkins.length" class="dashboard-table">
              <thead>
                <tr>
                  <th>签到快照</th>
                  <th>当前会员匹配</th>
                  <th>录入方式</th>
                  <th>签到时间</th>
                  <th>状态 / 回执</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="row in checkins" :key="row.id">
                  <td>
                    <strong>{{ row.name }}</strong>
                    <p class="cell-note">{{ row.phone_norm }}</p>
                    <p class="cell-note">{{ row.major || '未填专业' }} / {{ row.graduation_year ?? '未填年份' }}</p>
                  </td>
                  <td>
                    <template v-if="row.current_match.matched">
                      <strong>{{ row.current_match.member_name }}</strong>
                      <p class="cell-note">{{ row.current_match.type_label || '未设置类型' }}</p>
                      <div class="mt-2 flex flex-wrap gap-2">
                        <UBadge v-for="branch in row.current_match.branches" :key="branch.id" color="primary" variant="subtle" :label="branch.name" />
                      </div>
                    </template>
                    <span v-else class="cell-note">当前未匹配到启用会员</span>
                  </td>
                  <td>{{ entryLabel(row.entry_method) }}</td>
                  <td>{{ formatTime(row.checked_at, currentEvent?.timezone) }}</td>
                  <td>
                    <UBadge :color="checkinState(row).tone" variant="subtle" :label="checkinState(row).label" />
                    <p class="cell-note mt-2">回执版本 v{{ row.receipt_version }}</p>
                    <p v-if="row.revoke_reason" class="cell-note">原因：{{ row.revoke_reason }}</p>
                  </td>
                  <td>
                    <div class="flex flex-wrap gap-2">
                      <UButton
                        v-if="!row.revoked_at"
                        color="error"
                        variant="ghost"
                        size="sm"
                        :disabled="!canManageCheckin"
                        @click="revokeCheckin(row)"
                      >
                        撤销
                      </UButton>
                      <UButton
                        v-else
                        color="primary"
                        variant="ghost"
                        size="sm"
                        :disabled="!canManageCheckin || !currentEvent?.is_checkin_open"
                        @click="resignCheckin(row)"
                      >
                        重签
                      </UButton>
                    </div>
                  </td>
                </tr>
              </tbody>
            </table>
            <UAlert v-else color="neutral" variant="subtle" icon="i-lucide-badge-check" title="暂无签到数据" description="生成签到码并开放窗口后，这里会实时承接公开签到结果。" />
          </div>
        </div>
      </UPageCard>

      <UPageCard v-else title="活动工具" description="签到码、抽奖控制台、背景与大屏入口都在这一页签内维护。">
        <div class="flex flex-col gap-6">
          <div class="grid gap-4 xl:grid-cols-[320px_1fr]">
            <UPageCard title="现场签到二维码" description="仅存令牌摘要，轮换后旧码立即失效。">
              <div class="flex flex-col gap-4">
                <div class="flex items-center gap-2">
                  <UBadge :color="checkinTool?.has_token ? 'success' : 'warning'" variant="subtle" :label="qrStatusLabel()" />
                  <span class="text-sm text-muted">版本 {{ checkinTool?.token_version ?? 1 }}</span>
                </div>
                <div class="rounded-xl border border-default bg-muted/30 p-4">
                  <img v-if="qrDataUrl" :src="qrDataUrl" alt="现场签到二维码" class="mx-auto h-56 w-56 rounded-lg bg-white p-3" />
                  <div v-else class="flex h-56 items-center justify-center text-sm text-muted">
                    生成签到码后，这里显示可扫码二维码。
                  </div>
                </div>
                <div class="flex flex-wrap gap-3">
                  <UButton icon="i-lucide-refresh-cw" :disabled="!canWriteEvent" @click="rotateCheckinTool">
                    {{ checkinTool?.has_token ? '轮换签到码' : '生成签到码' }}
                  </UButton>
                  <UButton color="neutral" variant="outline" :disabled="!publicCheckinUrl" @click="copyPublicLink">复制链接</UButton>
                  <UButton color="neutral" variant="outline" :disabled="!publicCheckinUrl" @click="openPublicLink">打开公开页</UButton>
                </div>
              </div>
            </UPageCard>

            <div class="grid gap-4 md:grid-cols-2">
              <UPageCard title="公开页状态" description="链接、到期时间和窗口状态都在这里核对。">
                <div class="space-y-2 text-sm">
                  <div><span class="text-muted">公开路径：</span>{{ checkinTool?.public_path || '尚未生成' }}</div>
                  <div><span class="text-muted">公开链接：</span>{{ publicCheckinUrl || '尚未生成' }}</div>
                  <div><span class="text-muted">到期时间：</span>{{ checkinTool?.token_expires_at ? formatTime(checkinTool.token_expires_at, currentEvent?.timezone) : '未生成' }}</div>
                  <div><span class="text-muted">窗口状态：</span>{{ checkinTool?.is_open ? '开放中' : '未开放 / 已关闭' }}</div>
                  <div><span class="text-muted">允许现场补录：</span>{{ checkinTool?.allow_walk_in ? '允许' : '关闭' }}</div>
                </div>
              </UPageCard>

              <UPageCard title="签到监看" description="活动工具页签也能快速看到当前签到态势。">
                <div class="grid gap-3 sm:grid-cols-2">
                  <div class="rounded-lg border border-default p-3">
                    <div class="text-xs text-muted">有效签到</div>
                    <div class="mt-1 text-2xl font-semibold text-highlighted">{{ checkinTool?.valid_checkins ?? 0 }}</div>
                  </div>
                  <div class="rounded-lg border border-default p-3">
                    <div class="text-xs text-muted">已撤销</div>
                    <div class="mt-1 text-2xl font-semibold text-highlighted">{{ checkinTool?.revoked_checkins ?? 0 }}</div>
                  </div>
                  <div class="rounded-lg border border-default p-3">
                    <div class="text-xs text-muted">补录签到</div>
                    <div class="mt-1 text-2xl font-semibold text-highlighted">{{ checkinTool?.walk_in_checkins ?? 0 }}</div>
                  </div>
                  <div class="rounded-lg border border-default p-3">
                    <div class="text-xs text-muted">待处理异常</div>
                    <div class="mt-1 text-2xl font-semibold text-highlighted">{{ checkinTool?.pending_anomalies ?? 0 }}</div>
                  </div>
                </div>
              </UPageCard>
            </div>
          </div>

          <div class="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-default bg-default/40 px-4 py-3">
            <div class="text-sm text-muted">工具列表保留活动级工具全貌，签到码工具会和后续抽奖工具并列展示。</div>
            <div class="flex items-center gap-2 text-sm text-muted">
              <UButton color="neutral" variant="outline" :disabled="toolPage <= 1 || busy" @click="run(() => loadTools(toolPage - 1, toolSize))">上一页</UButton>
              <span>第 {{ toolPage }} 页，共 {{ toolTotal }} 条</span>
              <UButton color="neutral" variant="outline" :disabled="toolPage * toolSize >= toolTotal || busy" @click="run(() => loadTools(toolPage + 1, toolSize))">下一页</UButton>
            </div>
          </div>

          <div class="table-wrap">
            <table v-if="tools.length" class="dashboard-table">
              <thead>
                <tr>
                  <th>工具名称</th>
                  <th>类型</th>
                  <th>状态</th>
                  <th>更新时间</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="row in tools" :key="row.id">
                  <td><strong>{{ row.name }}</strong></td>
                  <td>{{ row.tool_type }}</td>
                  <td><UBadge :color="row.enabled ? 'success' : 'warning'" variant="subtle" :label="row.enabled ? '启用' : '停用'" /></td>
                  <td>{{ formatTime(row.updated_at, currentEvent?.timezone) }}</td>
                </tr>
              </tbody>
            </table>
            <UAlert v-else color="neutral" variant="subtle" icon="i-lucide-wrench" title="当前还没有工具" description="先生成签到码，后续抽奖等工具也会继续落在这一页签。" />
          </div>

          <LotteryConsole
            :api="props.api"
            :event-id="Number(selectedEventId)"
            :timezone="currentEvent?.timezone ?? 'Asia/Shanghai'"
            :can-write-event="canWriteEvent"
            :is-super="props.isSuper"
            @changed="run(refreshCurrent)"
          />
        </div>
      </UPageCard>
    </template>

    <UAlert v-if="notice" color="success" variant="subtle" icon="i-lucide-badge-check" :description="notice" />
    <RequestError v-if="error" :error="error" />

    <USlideover v-model:open="isEventDrawerOpen" title="活动信息" description="活动新增与草稿编辑优先在抽屉里完成。">
      <template #body>
        <form class="flex flex-col gap-4" @submit.prevent="saveEvent">
          <UFormField label="活动名称">
            <UInput v-model="eventForm.name" />
          </UFormField>
          <UFormField label="活动地点">
            <UInput v-model="eventForm.venue" />
          </UFormField>
          <UFormField label="活动简介">
            <textarea v-model="eventForm.description" class="min-h-24 w-full rounded-md border border-default bg-default px-3 py-2 text-sm" />
          </UFormField>
          <UFormField label="活动时区">
            <UInput v-model="eventForm.timezone" />
          </UFormField>
          <div class="grid gap-4 md:grid-cols-2">
            <UFormField label="活动开始">
              <UInput v-model="eventForm.start_at" type="datetime-local" />
            </UFormField>
            <UFormField label="活动结束">
              <UInput v-model="eventForm.end_at" type="datetime-local" />
            </UFormField>
          </div>
          <div class="grid gap-4 md:grid-cols-2">
            <UFormField label="签到开始">
              <UInput v-model="eventForm.checkin_start" type="datetime-local" />
            </UFormField>
            <UFormField label="签到结束">
              <UInput v-model="eventForm.checkin_end" type="datetime-local" />
            </UFormField>
          </div>
          <label class="flex items-center gap-2 text-sm">
            <input v-model="eventForm.allow_walk_in" type="checkbox" class="size-4">
            <span>允许现场补录</span>
          </label>
          <div class="flex flex-wrap gap-3">
            <UButton type="submit" :loading="saving">保存</UButton>
            <UButton color="neutral" variant="outline" @click="eventEditing = undefined">取消</UButton>
          </div>
        </form>
      </template>
    </USlideover>

    <USlideover v-model:open="isRegistrationDrawerOpen" title="报名快照" description="选会员只复制四项字段，不保存会员外键。">
      <template #body>
        <form class="flex flex-col gap-4" @submit.prevent="saveRegistration">
          <UFormField label="从会员档案带入">
            <select v-model="registrationForm.member_id" class="w-full rounded-md border border-default bg-default px-3 py-2 text-sm" @change="fillFromMember(registrationForm.member_id)">
              <option value="">不带入，直接手录</option>
              <option v-for="item in activeMemberOptions" :key="item.value" :value="String(item.value)">{{ item.label }}</option>
            </select>
          </UFormField>
          <UFormField label="姓名">
            <UInput v-model="registrationForm.name" />
          </UFormField>
          <UFormField label="手机号">
            <UInput v-model="registrationForm.phone" placeholder="支持 +86 / 0086 / 全角数字" />
          </UFormField>
          <div class="grid gap-4 md:grid-cols-2">
            <UFormField label="专业">
              <UInput v-model="registrationForm.major" />
            </UFormField>
            <UFormField label="毕业年份">
              <UInput v-model="registrationForm.graduation_year" type="number" />
            </UFormField>
          </div>
          <UFormField v-if="!registrationForm.id" label="录入方式">
            <select v-model="registrationForm.entry_method" class="w-full rounded-md border border-default bg-default px-3 py-2 text-sm">
              <option value="MANUAL">手录</option>
              <option value="SELECT">选会员</option>
              <option value="IMPORT">导入</option>
              <option value="WALK_IN">现场补录</option>
            </select>
          </UFormField>
          <UFormField v-else label="更正原因">
            <UInput v-model="registrationForm.reason" placeholder="记录本次更正原因" />
          </UFormField>
          <div class="flex flex-wrap gap-3">
            <UButton type="submit" :loading="saving">保存</UButton>
            <UButton color="neutral" variant="outline" @click="registrationEditing = undefined">取消</UButton>
          </div>
        </form>
      </template>
    </USlideover>
  </div>
</template>
