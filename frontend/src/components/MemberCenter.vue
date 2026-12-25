<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import type { NavigationMenuItem } from '@nuxt/ui'
import type { AdminApi, Branch, Member, MemberCenterOverview, MemberType } from '../admin-api'
import { ApiError } from '../api'
import { memberSubsectionItems, type MemberSubsection } from '../use-dashboard'
import RequestError from './RequestError.vue'

const props = defineProps<{
  api: AdminApi
  page: MemberSubsection
}>()

const pageLinks = memberSubsectionItems.map(item => ({
  label: item.label,
  icon: item.icon,
  to: item.to,
  exact: item.key === 'profile'
})) satisfies NavigationMenuItem[]

const overview = ref<MemberCenterOverview>()
const members = ref<Member[]>([])
const branches = ref<Branch[]>([])
const memberTypes = ref<MemberType[]>([])
const branchLookup = ref<Branch[]>([])
const typeLookup = ref<MemberType[]>([])
const busy = ref(false)
const saving = ref(false)
const error = ref<ApiError>()
const notice = ref('')

const memberPage = ref(1)
const memberSize = ref(20)
const memberTotal = ref(0)
const branchPage = ref(1)
const branchSize = ref(20)
const branchTotal = ref(0)
const typePage = ref(1)
const typeSize = ref(20)
const typeTotal = ref(0)

const filters = ref({
  name: '',
  phone: '',
  branch_id: '',
  type_id: '',
  status: 'active' as 'active' | 'disabled' | 'deleted' | 'all'
})

const memberEditing = ref<Member>()
const branchEditing = ref<Branch>()
const typeEditing = ref<MemberType>()

const isMemberDrawerOpen = computed({
  get: () => memberEditing.value !== undefined,
  set: (open: boolean) => { if (!open) memberEditing.value = undefined }
})
const isBranchDrawerOpen = computed({
  get: () => branchEditing.value !== undefined,
  set: (open: boolean) => { if (!open) branchEditing.value = undefined }
})
const isTypeDrawerOpen = computed({
  get: () => typeEditing.value !== undefined,
  set: (open: boolean) => { if (!open) typeEditing.value = undefined }
})

const memberForm = ref({
  id: 0,
  version: 1,
  name: '',
  phone: '',
  gender: 'MALE' as 'MALE' | 'FEMALE',
  employer: '',
  major: '',
  graduation_year: '',
  type_id: '',
  branch_ids: [] as number[],
  enabled: true
})
const branchForm = ref({
  id: 0,
  name: '',
  contact: '',
  remark: '',
  enabled: true
})
const typeForm = ref({
  id: 0,
  label: '',
  sort_no: '0',
  enabled: true
})

const branchOptions = computed(() => branchLookup.value.map(item => ({ value: Number(item.id), label: item.name, enabled: item.enabled })))
const typeOptions = computed(() => typeLookup.value.map(item => ({ value: Number(item.id), label: item.label, enabled: item.enabled })))
const currentPage = computed(() => memberSubsectionItems.find(item => item.key === props.page) ?? memberSubsectionItems[0])
const createAction = computed(() => {
  if (props.page === 'branches') return { label: '新增分会', icon: 'i-lucide-folder-plus', action: () => openBranch() }
  if (props.page === 'types') return { label: '新增类型', icon: 'i-lucide-badge-plus', action: () => openType() }
  return { label: '新增会员', icon: 'i-lucide-user-plus', action: () => openMember() }
})

function genderLabel(value: Member['gender']) {
  return value === 'MALE' ? '男' : '女'
}

function memberStatus(row: Member) {
  if (row.deleted_at) return { label: '已删除', color: 'error' as const }
  return row.enabled ? { label: '启用', color: 'success' as const } : { label: '停用', color: 'warning' as const }
}

function resetNotice() {
  error.value = undefined
  notice.value = ''
}

async function run(task: () => Promise<void>) {
  busy.value = true
  resetNotice()
  try { await task() } catch (e) { error.value = e instanceof ApiError ? e : new ApiError(500, 'UNKNOWN') }
  finally { busy.value = false }
}

async function loadOverview() {
  overview.value = await props.api.memberOverview()
}

async function loadMembers(page = memberPage.value, size = memberSize.value) {
  const result = await props.api.members({
    name: filters.value.name || undefined,
    phone: filters.value.phone || undefined,
    branch_id: filters.value.branch_id ? Number(filters.value.branch_id) : undefined,
    type_id: filters.value.type_id ? Number(filters.value.type_id) : undefined,
    status: filters.value.status
  }, page, size)
  members.value = result.items
  memberPage.value = result.page
  memberSize.value = result.size
  memberTotal.value = result.total
}

async function loadBranches(page = branchPage.value, size = branchSize.value) {
  const result = await props.api.branches(page, size)
  branches.value = result.items
  branchPage.value = result.page
  branchSize.value = result.size
  branchTotal.value = result.total
}

async function loadTypes(page = typePage.value, size = typeSize.value) {
  const result = await props.api.memberTypes(page, size)
  memberTypes.value = result.items
  typePage.value = result.page
  typeSize.value = result.size
  typeTotal.value = result.total
}

async function loadBranchLookup() {
  branchLookup.value = (await props.api.branches(1, 100)).items
}

async function loadTypeLookup() {
  typeLookup.value = (await props.api.memberTypes(1, 100)).items
}

async function refreshCurrent() {
  if (props.page === 'profile') {
    await Promise.all([loadOverview(), loadMembers(), loadBranchLookup(), loadTypeLookup()])
  } else if (props.page === 'branches') {
    await Promise.all([loadBranches(branchPage.value, branchSize.value), loadBranchLookup()])
  } else {
    await Promise.all([loadTypes(typePage.value, typeSize.value), loadTypeLookup()])
  }
}

function openMember(row?: Member) {
  memberEditing.value = row ?? ({ id: 0 } as Member)
  memberForm.value = row ? {
    id: Number(row.id),
    version: row.version,
    name: row.name,
    phone: row.phone_norm,
    gender: row.gender,
    employer: row.employer ?? '',
    major: row.major ?? '',
    graduation_year: row.graduation_year == null ? '' : String(row.graduation_year),
    type_id: row.type_id == null ? '' : String(row.type_id),
    branch_ids: row.branches.map(item => Number(item.id)),
    enabled: row.enabled
  } : {
    id: 0, version: 1, name: '', phone: '', gender: 'MALE', employer: '', major: '',
    graduation_year: '', type_id: '', branch_ids: [], enabled: true
  }
}

function openBranch(row?: Branch) {
  branchEditing.value = row ?? ({ id: 0 } as Branch)
  branchForm.value = row ? {
    id: Number(row.id),
    name: row.name,
    contact: row.contact ?? '',
    remark: row.remark ?? '',
    enabled: row.enabled
  } : { id: 0, name: '', contact: '', remark: '', enabled: true }
}

function openType(row?: MemberType) {
  typeEditing.value = row ?? ({ id: 0 } as MemberType)
  typeForm.value = row ? {
    id: Number(row.id),
    label: row.label,
    sort_no: String(row.sort_no),
    enabled: row.enabled
  } : { id: 0, label: '', sort_no: '0', enabled: true }
}

function toggleMemberBranch(id: number, checked: boolean) {
  memberForm.value.branch_ids = checked
    ? [...memberForm.value.branch_ids.filter(item => item !== id), id].sort((a, b) => a - b)
    : memberForm.value.branch_ids.filter(item => item !== id)
}

function onMemberBranchChange(id: number, event: Event) {
  toggleMemberBranch(id, (event.target as HTMLInputElement).checked)
}

function resetFilters() {
  filters.value = { name: '', phone: '', branch_id: '', type_id: '', status: 'active' }
}

async function saveMember() {
  if (saving.value) return
  saving.value = true
  resetNotice()
  try {
    const payload = {
      name: memberForm.value.name,
      phone: memberForm.value.phone,
      gender: memberForm.value.gender,
      employer: memberForm.value.employer || null,
      major: memberForm.value.major || null,
      graduation_year: memberForm.value.graduation_year ? Number(memberForm.value.graduation_year) : null,
      type_id: memberForm.value.type_id ? Number(memberForm.value.type_id) : null,
      branch_ids: memberForm.value.branch_ids,
      enabled: memberForm.value.enabled
    }
    if (memberForm.value.id) {
      await props.api.updateMember(memberForm.value.id, { ...payload, version: memberForm.value.version })
      notice.value = '会员档案已更新。'
    } else {
      await props.api.createMember(payload)
      notice.value = '会员档案已创建。'
    }
    memberEditing.value = undefined
    await Promise.all([loadOverview(), loadMembers(), loadBranchLookup(), loadTypeLookup(), loadBranches(branchPage.value, branchSize.value), loadTypes(typePage.value, typeSize.value)])
  } catch (e) {
    error.value = e instanceof ApiError ? e : new ApiError(500, 'UNKNOWN')
  } finally {
    saving.value = false
  }
}

async function softDeleteMember(row: Member) {
  await run(async () => {
    await props.api.deleteMember(row.id)
    notice.value = `已软删会员：${row.name}`
    await Promise.all([loadOverview(), loadMembers(), loadBranchLookup(), loadTypeLookup(), loadBranches(branchPage.value, branchSize.value), loadTypes(typePage.value, typeSize.value)])
  })
}

async function restoreMember(row: Member) {
  await run(async () => {
    await props.api.restoreMember(row.id)
    notice.value = `已恢复会员：${row.name}`
    await Promise.all([loadOverview(), loadMembers(), loadBranchLookup(), loadTypeLookup(), loadBranches(branchPage.value, branchSize.value), loadTypes(typePage.value, typeSize.value)])
  })
}

async function saveBranch() {
  if (saving.value) return
  saving.value = true
  resetNotice()
  try {
    const payload = {
      name: branchForm.value.name,
      contact: branchForm.value.contact || null,
      remark: branchForm.value.remark || null,
      enabled: branchForm.value.enabled
    }
    if (branchForm.value.id) {
      await props.api.updateBranch(branchForm.value.id, payload)
      notice.value = '分会已更新。'
    } else {
      await props.api.createBranch(payload)
      notice.value = '分会已创建。'
    }
    branchEditing.value = undefined
    await Promise.all([loadOverview(), loadBranches(branchPage.value, branchSize.value), loadBranchLookup(), loadMembers(), loadTypes(typePage.value, typeSize.value), loadTypeLookup()])
  } catch (e) {
    error.value = e instanceof ApiError ? e : new ApiError(500, 'UNKNOWN')
  } finally {
    saving.value = false
  }
}

async function saveType() {
  if (saving.value) return
  saving.value = true
  resetNotice()
  try {
    const payload = {
      label: typeForm.value.label,
      sort_no: Number(typeForm.value.sort_no || 0),
      enabled: typeForm.value.enabled
    }
    if (typeForm.value.id) {
      await props.api.updateMemberType(typeForm.value.id, payload)
      notice.value = '会员类型已更新。'
    } else {
      await props.api.createMemberType(payload)
      notice.value = '会员类型已创建。'
    }
    typeEditing.value = undefined
    await Promise.all([loadOverview(), loadTypes(typePage.value, typeSize.value), loadTypeLookup(), loadMembers(), loadBranches(branchPage.value, branchSize.value), loadBranchLookup()])
  } catch (e) {
    error.value = e instanceof ApiError ? e : new ApiError(500, 'UNKNOWN')
  } finally {
    saving.value = false
  }
}

onMounted(() => {
  void run(async () => {
    await loadOverview()
    await Promise.all([loadMembers(), loadBranches(), loadTypes(), loadBranchLookup(), loadTypeLookup()])
  })
})
</script>

<template>
  <div class="flex flex-col gap-4 sm:gap-6">
    <div class="shrink-0 flex items-center gap-1.5 overflow-x-auto min-h-12 px-1 border-b border-default">
      <UNavigationMenu :items="pageLinks" highlight class="-mx-1 flex-1" />
    </div>

    <template v-if="props.page === 'profile'">
      <div class="grid gap-4 lg:grid-cols-4">
        <UPageCard title="会员总数" description="未软删会员">
          <p class="text-3xl font-semibold text-highlighted">{{ overview?.members_total ?? '-' }}</p>
        </UPageCard>
        <UPageCard title="启用会员" description="当前可参与名单匹配">
          <p class="text-3xl font-semibold text-highlighted">{{ overview?.enabled_members ?? '-' }}</p>
        </UPageCard>
        <UPageCard title="分会数" description="会员中心维护的分会总数">
          <p class="text-3xl font-semibold text-highlighted">{{ overview?.branches_total ?? '-' }}</p>
        </UPageCard>
        <UPageCard title="停用类型" description="停用后不能新增引用，但旧关联保留">
          <p class="text-3xl font-semibold text-highlighted">{{ overview?.disabled_types ?? '-' }}</p>
        </UPageCard>
      </div>

      <UPageCard title="会员档案" description="会员看板保留在本页，筛选条件和列表合并到同一个工作板块中。">
        <div class="flex flex-col gap-6">
          <div class="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-default bg-default/40 px-4 py-3">
            <div class="text-sm text-muted">会员档案页支持刷新列表，并可直接从这里新增会员。</div>
            <div class="flex flex-wrap items-center gap-3">
              <UButton color="neutral" variant="outline" icon="i-lucide-refresh-cw" :loading="busy" @click="run(refreshCurrent)">
                刷新
              </UButton>
              <UButton icon="i-lucide-user-plus" @click="openMember()">
                新增会员
              </UButton>
            </div>
          </div>

          <section class="flex flex-col gap-4">
            <div class="flex flex-wrap items-start justify-between gap-3">
              <div class="space-y-1">
                <h3 class="text-base font-semibold text-highlighted">筛选条件</h3>
                <p class="text-sm text-muted">姓名模糊搜索、手机号、分会、类型和状态组合取交集。</p>
              </div>
              <div class="flex flex-wrap gap-3">
                <UButton icon="i-lucide-search" :loading="busy" @click="run(() => loadMembers(1, memberSize))">查询</UButton>
                <UButton color="neutral" variant="outline" @click="resetFilters(); run(() => loadMembers(1, memberSize))">重置</UButton>
              </div>
            </div>

            <div class="grid gap-4 lg:grid-cols-5">
              <UFormField label="姓名">
                <UInput v-model="filters.name" placeholder="输入姓名关键字" />
              </UFormField>
              <UFormField label="手机号">
                <UInput v-model="filters.phone" placeholder="支持 +86 / 0086 / 全角数字" />
              </UFormField>
              <UFormField label="分会">
                <select v-model="filters.branch_id" class="w-full rounded-md border border-default bg-default px-3 py-2 text-sm">
                  <option value="">全部分会</option>
                  <option v-for="item in branchOptions" :key="item.value" :value="String(item.value)">
                    {{ item.label }}{{ item.enabled ? '' : '（已停用）' }}
                  </option>
                </select>
              </UFormField>
              <UFormField label="会员类型">
                <select v-model="filters.type_id" class="w-full rounded-md border border-default bg-default px-3 py-2 text-sm">
                  <option value="">全部类型</option>
                  <option v-for="item in typeOptions" :key="item.value" :value="String(item.value)">
                    {{ item.label }}{{ item.enabled ? '' : '（已停用）' }}
                  </option>
                </select>
              </UFormField>
              <UFormField label="状态">
                <select v-model="filters.status" class="w-full rounded-md border border-default bg-default px-3 py-2 text-sm">
                  <option value="active">启用</option>
                  <option value="disabled">停用</option>
                  <option value="deleted">已删除</option>
                  <option value="all">全部</option>
                </select>
              </UFormField>
            </div>
          </section>

          <USeparator />

          <section class="flex flex-col gap-4">
            <div class="flex flex-wrap items-start justify-between gap-3">
              <div class="space-y-1">
                <h3 class="text-base font-semibold text-highlighted">会员列表</h3>
                <p class="text-sm text-muted">多分会成员保持一行展示，按标签显示所属分会。</p>
              </div>

              <div class="flex flex-wrap items-center gap-3">
                <label class="flex items-center gap-2 text-sm text-muted">
                  <span>每页条数</span>
                  <select v-model="memberSize" class="rounded-md border border-default bg-default px-3 py-2 text-sm" @change="run(() => loadMembers(1, Number(memberSize)))">
                    <option :value="10">10</option>
                    <option :value="20">20</option>
                    <option :value="50">50</option>
                    <option :value="100">100</option>
                  </select>
                </label>
                <div class="flex items-center gap-2 text-sm text-muted">
                  <UButton color="neutral" variant="outline" :disabled="memberPage <= 1 || busy" @click="run(() => loadMembers(memberPage - 1, memberSize))">上一页</UButton>
                  <span>第 {{ memberPage }} 页，共 {{ memberTotal }} 条</span>
                  <UButton color="neutral" variant="outline" :disabled="memberPage * memberSize >= memberTotal || busy" @click="run(() => loadMembers(memberPage + 1, memberSize))">下一页</UButton>
                </div>
              </div>
            </div>

            <div class="table-wrap">
              <table v-if="members.length" class="dashboard-table">
                <thead>
                  <tr>
                    <th>姓名 / 手机</th>
                    <th>性别</th>
                    <th>分会</th>
                    <th>会员类型</th>
                    <th>状态</th>
                    <th>更新时间</th>
                    <th>操作</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="row in members" :key="row.id">
                    <td>
                      <strong>{{ row.name }}</strong>
                      <p class="cell-note">{{ row.phone_norm }}</p>
                      <p v-if="row.major || row.graduation_year" class="cell-note">{{ row.major || '未填写专业' }} / {{ row.graduation_year ?? '未填年份' }}</p>
                    </td>
                    <td>{{ genderLabel(row.gender) }}</td>
                    <td>
                      <div class="flex flex-wrap gap-2">
                        <UBadge v-for="branch in row.branches" :key="branch.id" :color="branch.enabled ? 'primary' : 'warning'" variant="subtle" :label="branch.name" />
                        <span v-if="!row.branches.length" class="cell-note">未关联分会</span>
                      </div>
                    </td>
                    <td>{{ row.type_label ?? '未设置' }}</td>
                    <td><UBadge :color="memberStatus(row).color" variant="subtle" :label="memberStatus(row).label" /></td>
                    <td>{{ row.updated_at }}</td>
                    <td>
                      <div class="flex flex-wrap gap-2">
                        <UButton color="neutral" variant="ghost" size="sm" @click="openMember(row)">编辑</UButton>
                        <UButton v-if="!row.deleted_at" color="error" variant="ghost" size="sm" @click="softDeleteMember(row)">软删</UButton>
                        <UButton v-else color="primary" variant="ghost" size="sm" @click="restoreMember(row)">恢复</UButton>
                      </div>
                    </td>
                  </tr>
                </tbody>
              </table>
              <UAlert v-else color="neutral" variant="subtle" icon="i-lucide-inbox" title="暂无会员数据" description="可以从右上角开始新增会员档案。" />
            </div>
          </section>
        </div>
      </UPageCard>
    </template>

    <UPageCard v-else-if="props.page === 'branches'" title="分会管理" :description="currentPage.description">
      <div class="flex flex-col gap-4">
        <div class="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-default bg-default/40 px-4 py-3">
          <div class="text-sm text-muted">分会管理页支持刷新数据，并可继续新增或编辑分会。</div>
          <div class="flex flex-wrap items-center gap-3">
            <UButton color="neutral" variant="outline" icon="i-lucide-refresh-cw" :loading="busy" @click="run(refreshCurrent)">
              刷新
            </UButton>
            <UButton :icon="createAction.icon" @click="createAction.action()">
              {{ createAction.label }}
            </UButton>
          </div>
        </div>

        <div class="flex flex-wrap items-center justify-between gap-3">
          <div class="text-sm text-muted">停用后不可新增关联，但旧关联仍然保留可识别。</div>
          <div class="flex flex-wrap items-center gap-3">
            <label class="flex items-center gap-2 text-sm text-muted">
              <span>每页条数</span>
              <select v-model="branchSize" class="rounded-md border border-default bg-default px-3 py-2 text-sm" @change="run(() => loadBranches(1, Number(branchSize)))">
                <option :value="10">10</option>
                <option :value="20">20</option>
                <option :value="50">50</option>
                <option :value="100">100</option>
              </select>
            </label>
            <div class="flex items-center gap-2 text-sm text-muted">
              <UButton color="neutral" variant="outline" :disabled="branchPage <= 1 || busy" @click="run(() => loadBranches(branchPage - 1, branchSize))">上一页</UButton>
              <span>第 {{ branchPage }} 页，共 {{ branchTotal }} 条</span>
              <UButton color="neutral" variant="outline" :disabled="branchPage * branchSize >= branchTotal || busy" @click="run(() => loadBranches(branchPage + 1, branchSize))">下一页</UButton>
            </div>
          </div>
        </div>

        <div class="table-wrap">
          <table v-if="branches.length" class="dashboard-table">
            <thead>
              <tr>
                <th>分会名称</th>
                <th>联系人</th>
                <th>备注</th>
                <th>会员数</th>
                <th>状态</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in branches" :key="row.id">
                <td><strong>{{ row.name }}</strong></td>
                <td>{{ row.contact ?? '未填写' }}</td>
                <td>{{ row.remark ?? '未填写' }}</td>
                <td>{{ row.member_count }}</td>
                <td><UBadge :color="row.enabled ? 'success' : 'warning'" variant="subtle" :label="row.enabled ? '启用' : '停用'" /></td>
                <td><UButton color="neutral" variant="ghost" size="sm" @click="openBranch(row)">编辑</UButton></td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
      </UPageCard>

    <UPageCard v-else title="会员类型" :description="currentPage.description">
      <div class="flex flex-col gap-4">
        <div class="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-default bg-default/40 px-4 py-3">
          <div class="text-sm text-muted">会员类型页支持刷新字典，并可继续新增或编辑类型。</div>
          <div class="flex flex-wrap items-center gap-3">
            <UButton color="neutral" variant="outline" icon="i-lucide-refresh-cw" :loading="busy" @click="run(refreshCurrent)">
              刷新
            </UButton>
            <UButton :icon="createAction.icon" @click="createAction.action()">
              {{ createAction.label }}
            </UButton>
          </div>
        </div>

        <div class="flex flex-wrap items-center justify-between gap-3">
          <div class="text-sm text-muted">默认提供校友、秘书长、理事、会长，可继续扩展和排序。</div>
          <div class="flex flex-wrap items-center gap-3">
            <label class="flex items-center gap-2 text-sm text-muted">
              <span>每页条数</span>
              <select v-model="typeSize" class="rounded-md border border-default bg-default px-3 py-2 text-sm" @change="run(() => loadTypes(1, Number(typeSize)))">
                <option :value="10">10</option>
                <option :value="20">20</option>
                <option :value="50">50</option>
                <option :value="100">100</option>
              </select>
            </label>
            <div class="flex items-center gap-2 text-sm text-muted">
              <UButton color="neutral" variant="outline" :disabled="typePage <= 1 || busy" @click="run(() => loadTypes(typePage - 1, typeSize))">上一页</UButton>
              <span>第 {{ typePage }} 页，共 {{ typeTotal }} 条</span>
              <UButton color="neutral" variant="outline" :disabled="typePage * typeSize >= typeTotal || busy" @click="run(() => loadTypes(typePage + 1, typeSize))">下一页</UButton>
            </div>
          </div>
        </div>

        <div class="table-wrap">
          <table v-if="memberTypes.length" class="dashboard-table">
            <thead>
              <tr>
                <th>类型名称</th>
                <th>排序</th>
                <th>会员数</th>
                <th>状态</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in memberTypes" :key="row.id">
                <td><strong>{{ row.label }}</strong></td>
                <td>{{ row.sort_no }}</td>
                <td>{{ row.member_count }}</td>
                <td><UBadge :color="row.enabled ? 'success' : 'warning'" variant="subtle" :label="row.enabled ? '启用' : '停用'" /></td>
                <td><UButton color="neutral" variant="ghost" size="sm" @click="openType(row)">编辑</UButton></td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </UPageCard>

    <UAlert v-if="notice" color="success" variant="subtle" icon="i-lucide-badge-check" :description="notice" />
    <RequestError v-if="error" :error="error" />

    <USlideover v-model:open="isMemberDrawerOpen" title="会员档案" description="会员基础资料、分会集合和会员类型统一在一个抽屉中维护。">
      <template #body>
        <form class="flex flex-col gap-4" @submit.prevent="saveMember">
          <UFormField label="姓名">
            <UInput v-model="memberForm.name" />
          </UFormField>
          <UFormField label="手机号">
            <UInput v-model="memberForm.phone" placeholder="支持 +86 / 0086 / 全角数字" />
          </UFormField>
          <UFormField label="性别">
            <select v-model="memberForm.gender" class="w-full rounded-md border border-default bg-default px-3 py-2 text-sm">
              <option value="MALE">男</option>
              <option value="FEMALE">女</option>
            </select>
          </UFormField>
          <div class="grid gap-4 md:grid-cols-2">
            <UFormField label="单位">
              <UInput v-model="memberForm.employer" />
            </UFormField>
            <UFormField label="专业">
              <UInput v-model="memberForm.major" />
            </UFormField>
          </div>
          <div class="grid gap-4 md:grid-cols-2">
            <UFormField label="毕业年份">
              <UInput v-model="memberForm.graduation_year" type="number" />
            </UFormField>
            <UFormField label="会员类型">
              <select v-model="memberForm.type_id" class="w-full rounded-md border border-default bg-default px-3 py-2 text-sm">
                <option value="">未设置</option>
                <option v-for="item in typeOptions" :key="item.value" :value="String(item.value)">
                  {{ item.label }}{{ item.enabled ? '' : '（已停用）' }}
                </option>
              </select>
            </UFormField>
          </div>
          <UFormField label="所属分会">
            <div class="grid gap-2 rounded-lg border border-default p-3 md:grid-cols-2">
              <label v-for="item in branchOptions" :key="item.value" class="flex items-center gap-2 text-sm">
                <input
                  :checked="memberForm.branch_ids.includes(item.value)"
                  type="checkbox"
                  class="size-4"
                  @change="onMemberBranchChange(item.value, $event)"
                >
                <span>{{ item.label }}</span>
                <span v-if="!item.enabled" class="text-warning">（已停用）</span>
              </label>
            </div>
          </UFormField>
          <label class="flex items-center gap-2 text-sm">
            <input v-model="memberForm.enabled" type="checkbox" class="size-4">
            <span>启用会员</span>
          </label>
          <div class="flex flex-wrap gap-3">
            <UButton type="submit" :loading="saving">保存</UButton>
            <UButton color="neutral" variant="outline" @click="memberEditing = undefined">取消</UButton>
          </div>
        </form>
      </template>
    </USlideover>

    <USlideover v-model:open="isBranchDrawerOpen" title="分会信息" description="分会改名保留 ID，停用后不允许新增关联。">
      <template #body>
        <form class="flex flex-col gap-4" @submit.prevent="saveBranch">
          <UFormField label="分会名称">
            <UInput v-model="branchForm.name" />
          </UFormField>
          <UFormField label="联系人">
            <UInput v-model="branchForm.contact" />
          </UFormField>
          <UFormField label="备注">
            <textarea v-model="branchForm.remark" class="min-h-24 w-full rounded-md border border-default bg-default px-3 py-2 text-sm" />
          </UFormField>
          <label class="flex items-center gap-2 text-sm">
            <input v-model="branchForm.enabled" type="checkbox" class="size-4">
            <span>启用分会</span>
          </label>
          <div class="flex flex-wrap gap-3">
            <UButton type="submit" :loading="saving">保存</UButton>
            <UButton color="neutral" variant="outline" @click="branchEditing = undefined">取消</UButton>
          </div>
        </form>
      </template>
    </USlideover>

    <USlideover v-model:open="isTypeDrawerOpen" title="会员类型" description="会员类型可排序、可停用，与系统角色无关。">
      <template #body>
        <form class="flex flex-col gap-4" @submit.prevent="saveType">
          <UFormField label="类型名称">
            <UInput v-model="typeForm.label" />
          </UFormField>
          <UFormField label="排序">
            <UInput v-model="typeForm.sort_no" type="number" />
          </UFormField>
          <label class="flex items-center gap-2 text-sm">
            <input v-model="typeForm.enabled" type="checkbox" class="size-4">
            <span>启用类型</span>
          </label>
          <div class="flex flex-wrap gap-3">
            <UButton type="submit" :loading="saving">保存</UButton>
            <UButton color="neutral" variant="outline" @click="typeEditing = undefined">取消</UButton>
          </div>
        </form>
      </template>
    </USlideover>
  </div>
</template>
