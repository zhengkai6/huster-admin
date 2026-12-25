<script setup lang="ts">
import { computed, onMounted, onBeforeUnmount, ref } from 'vue'
import { ApiError } from '../api'
import { usernameRule, validUsername, passwordRule, validPassword } from '../account-rules'
import type { Account, Audit, AdminApi } from '../admin-api'
import RequestError from './RequestError.vue'
const props = defineProps<{ section: 'admins' | 'audit'; api: AdminApi }>()
const accounts = ref<Account[]>([]), logs = ref<Audit[]>([])
const page = ref(1), size = ref(20), total = ref(0), loaded = ref(false), busy = ref(false)
const error = ref<ApiError>(), notice = ref('')
let mounted = true
onBeforeUnmount(() => { mounted = false })
async function load(n: number, perPage = size.value) {
  const result = props.section === 'admins' ? await props.api.admins(n, perPage) : await props.api.audit(n, perPage)
  if (!mounted) return
  if (props.section === 'admins') accounts.value = result.items as Account[]
  else logs.value = result.items as Audit[]
  page.value = result.page; size.value = result.size; total.value = result.total; loaded.value = true
}
async function run(fn: () => Promise<void>) {
  if (busy.value) return
  busy.value = true; error.value = undefined; notice.value = ''
  try { await fn() } catch (e) { error.value = e instanceof ApiError ? e : new ApiError(500, 'UNKNOWN') }
  finally { busy.value = false }
}
type Action = 'create' | 'rename' | 'reset' | 'enable' | 'remove'
const editing = ref<Action>(), selected = ref<Account>(), name = ref(''), password = ref('')
const detail = ref<Audit>()
const isEditingOpen = computed({
  get: () => editing.value !== undefined,
  set: (open: boolean) => {
    if (!open) edit()
  }
})
const isDetailOpen = computed({
  get: () => detail.value !== undefined,
  set: (open: boolean) => {
    if (!open) detail.value = undefined
  }
})
function edit(action?: Action, row?: Account) {
  if (row && row.role !== 'ASSISTANT') return
  editing.value = action; selected.value = row; name.value = row?.username ?? ''; password.value = ''
}
function showDetail(row?: Audit) { detail.value = row }
const labels = { create: '创建助理', rename: '修改用户名', reset: '重置密码', enable: '变更账号状态', remove: '删除助理' }
function save() {
  return run(async () => {
    const row = selected.value, action = editing.value
    if (!action) return
    if ((action === 'create' || action === 'rename') && !validUsername(name.value)) { notice.value = usernameRule; return }
    if ((action === 'create' || action === 'reset') && !validPassword(password.value)) { notice.value = passwordRule; return }
    if (action === 'create') await props.api.create(name.value, password.value)
    else if (row?.role === 'ASSISTANT') {
      if (action === 'rename') await props.api.rename(row.id, name.value)
      if (action === 'reset') await props.api.reset(row.id, password.value)
      if (action === 'enable') await props.api.enable(row.id, !row.enabled)
      if (action === 'remove') await props.api.remove(row.id)
    } else return
    edit(); notice.value = `${labels[action]}成功。`
    if (mounted) { loaded.value = false; await load(action === 'create' ? 1 : page.value) }
  })
}
onMounted(() => run(() => load(1)))

function badge(action: string) {
  if (action.startsWith('ops.')) return 'badge badge-neutral'
  if (action.startsWith('auth.')) return 'badge badge-info'
  if (action.endsWith('delete')) return 'badge badge-danger'
  return 'badge badge-success'
}
</script>
<template>
  <div class="flex flex-col gap-4 sm:gap-6" :aria-busy="busy">
    <UPageCard
      :title="section === 'admins' ? '管理员账号工作区' : '只读审计工作区'"
      :description="section === 'admins'
        ? '超管可在统一后台壳中创建助理、重置密码并管理启停状态。'
        : '审计日志只读展示敏感写操作的脱敏差异与请求追踪信息。'"
    >
      <template #leading>
        <div class="flex size-10 items-center justify-center rounded-full bg-primary/10 text-primary">
          <UIcon :name="section === 'admins' ? 'i-lucide-users-round' : 'i-lucide-logs'" class="size-5" />
        </div>
      </template>
      <div class="mt-4 flex flex-wrap items-center justify-between gap-3">
        <div class="text-sm text-muted">
          {{ section === 'admins' ? '管理员页支持刷新数据，并可直接创建助理账号。' : '审计页支持刷新数据，并继续按页浏览只读日志。' }}
        </div>
        <div class="flex flex-wrap items-center gap-3">
          <UButton icon="i-lucide-refresh-cw" color="neutral" variant="outline" :loading="busy" @click="run(() => load(page))">
            刷新
          </UButton>
          <UButton
            v-if="section === 'admins'"
            icon="i-lucide-user-plus"
            @click="edit('create')"
          >
            创建助理
          </UButton>
        </div>
      </div>
    </UPageCard>

    <div v-if="section === 'admins'" class="grid gap-4 lg:grid-cols-4">
      <UPageCard title="账号总数" :description="'含唯一超管与所有未软删助理'">
        <p class="text-3xl font-semibold text-highlighted">{{ total }}</p>
      </UPageCard>
      <UPageCard title="启用助理" :description="'当前页内统计，用于辅助核对状态'">
        <p class="text-3xl font-semibold text-highlighted">{{ accounts.filter(row => row.role === 'ASSISTANT' && row.enabled).length }}</p>
      </UPageCard>
      <UPageCard title="待改密" :description="'首次登录或被重置密码的账号需要改密'">
        <p class="text-3xl font-semibold text-highlighted">{{ accounts.filter(row => row.must_change_password).length }}</p>
      </UPageCard>
      <UPageCard title="停用助理" :description="'停用后旧会话应立即失效'">
        <p class="text-3xl font-semibold text-highlighted">{{ accounts.filter(row => row.role === 'ASSISTANT' && !row.enabled).length }}</p>
      </UPageCard>
    </div>

    <div v-else class="grid gap-4 lg:grid-cols-4">
      <UPageCard title="日志总数" :description="'按审计表的只读分页结果展示'">
        <p class="text-3xl font-semibold text-highlighted">{{ total }}</p>
      </UPageCard>
      <UPageCard title="账号动作" :description="'当前页中与管理员维护相关的操作数'">
        <p class="text-3xl font-semibold text-highlighted">{{ logs.filter(row => row.action.startsWith('admin.')).length }}</p>
      </UPageCard>
      <UPageCard title="离线操作" :description="'超管初始化或离线恢复等运维动作'">
        <p class="text-3xl font-semibold text-highlighted">{{ logs.filter(row => row.actor_id === null).length }}</p>
      </UPageCard>
      <UPageCard title="当前页" :description="'支持按页浏览与请求 ID 对账'">
        <p class="text-3xl font-semibold text-highlighted">{{ page }}</p>
      </UPageCard>
    </div>

    <UPageCard :title="section === 'admins' ? '管理员列表' : '审计列表'" :description="'按统一后台工作区样式展示分页数据。'">
      <div class="mb-4 flex flex-wrap items-center justify-between gap-3">
        <label class="flex items-center gap-2 text-sm text-muted">
          <span>每页条数</span>
          <USelect
            :model-value="String(size)"
            :items="['10', '20', '50', '100']"
            class="w-24"
            @update:model-value="(value: string | number) => run(() => load(1, Number(value)))"
          />
        </label>
        <div class="flex items-center gap-2 text-sm text-muted">
          <UButton color="neutral" variant="outline" :disabled="!loaded || page <= 1" @click="run(() => load(page - 1))">上一页</UButton>
          <span>第 {{ page }} 页<span v-if="loaded">，共 {{ total }} 条</span></span>
          <UButton color="neutral" variant="outline" :disabled="!loaded || page * size >= total" @click="run(() => load(page + 1))">下一页</UButton>
        </div>
      </div>

      <div v-if="loaded" class="table-wrap">
        <table v-if="section === 'admins' && accounts.length" class="dashboard-table">
          <thead>
            <tr>
              <th>用户名</th>
              <th>角色</th>
              <th>账号状态</th>
              <th>必须改密</th>
              <th>删除状态</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in accounts" :key="row.id">
              <td>
                <strong>{{ row.username }}</strong>
                <p class="cell-note">ID：{{ row.id }}</p>
              </td>
              <td>{{ row.role }}</td>
              <td><UBadge :color="row.enabled ? 'success' : 'warning'" variant="subtle" :label="row.enabled ? '启用' : '停用'" /></td>
              <td>{{ row.must_change_password ? '是' : '否' }}</td>
              <td>{{ row.deleted_at ? '已软删' : '正常' }}</td>
              <td>
                <div v-if="row.role === 'ASSISTANT'" class="flex flex-wrap gap-2">
                  <UButton color="neutral" variant="ghost" size="sm" @click="edit('rename', row)">编辑</UButton>
                  <UButton color="neutral" variant="ghost" size="sm" @click="edit('reset', row)">重置密码</UButton>
                  <UButton color="neutral" variant="ghost" size="sm" @click="edit('enable', row)">{{ row.enabled ? '停用' : '启用' }}</UButton>
                  <UButton color="error" variant="ghost" size="sm" @click="edit('remove', row)">删除</UButton>
                </div>
                <span v-else class="cell-note">受保护</span>
              </td>
            </tr>
          </tbody>
        </table>

        <table v-else-if="section === 'audit' && logs.length" class="dashboard-table">
          <thead>
            <tr>
              <th>动作</th>
              <th>时间</th>
              <th>操作者</th>
              <th>对象</th>
              <th>理由</th>
              <th>请求 ID</th>
              <th>详情</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in logs" :key="row.id">
              <td>
                <span :class="badge(row.action)">{{ row.action }}</span>
              </td>
              <td>{{ row.created_at }}</td>
              <td>{{ row.actor_id ?? '离线操作' }}</td>
              <td>{{ row.target_type }} / {{ row.target_id ?? '无' }}</td>
              <td>{{ row.reason }}</td>
              <td><code>{{ row.request_id }}</code></td>
              <td><UButton color="neutral" variant="ghost" size="sm" @click="showDetail(row)">查看</UButton></td>
            </tr>
          </tbody>
        </table>
        <UAlert v-else color="neutral" variant="subtle" icon="i-lucide-inbox" title="暂无记录" description="当前页还没有可展示的数据。" />
      </div>
    </UPageCard>

    <UAlert
      v-if="notice"
      color="success"
      variant="subtle"
      icon="i-lucide-badge-check"
      :title="busy ? '处理中' : '操作结果'"
      :description="busy ? '正在提交请求，请稍候。' : notice"
    />
    <RequestError v-if="error" :error="error" />

    <USlideover v-model:open="isEditingOpen" title="管理员账号操作" description="所有敏感写操作仍由后端权限与审计事务兜底。">
      <template #body>
        <form class="flex flex-col gap-4" @submit.prevent="save">
          <div>
            <p class="text-sm font-medium text-highlighted">{{ labels[editing!] }}{{ selected ? `：${selected.username}` : '' }}</p>
            <p class="mt-1 text-sm text-muted">创建、编辑、重置、启停和删除都会走统一工作区抽屉。</p>
          </div>
          <UFormField v-if="editing === 'create' || editing === 'rename'" label="用户名" :help="usernameRule">
            <UInput v-model="name" />
          </UFormField>
          <UFormField v-if="editing === 'create' || editing === 'reset'" label="新密码" :help="passwordRule">
            <UInput v-model="password" type="password" autocomplete="new-password" />
          </UFormField>
          <UAlert
            v-if="editing === 'enable'"
            color="warning"
            variant="subtle"
            icon="i-lucide-triangle-alert"
            :description="`确认${selected?.enabled ? '停用' : '启用'}此助理账号？`"
          />
          <UAlert
            v-if="editing === 'remove'"
            color="error"
            variant="subtle"
            icon="i-lucide-trash-2"
            description="确认删除此助理账号？该账号会被软删并撤销全部会话。"
          />
          <div class="flex flex-wrap gap-3">
            <UButton type="submit">确认</UButton>
            <UButton color="neutral" variant="outline" @click="edit()">取消</UButton>
          </div>
        </form>
      </template>
    </USlideover>

    <USlideover v-model:open="isDetailOpen" title="审计详情" description="审计日志仅展示脱敏字段，不回显敏感原值。">
      <template #body>
        <div v-if="detail" class="flex flex-col gap-4">
          <div class="grid gap-3 md:grid-cols-2">
            <UPageCard title="时间"><p class="text-sm text-muted">{{ detail.created_at }}</p></UPageCard>
            <UPageCard title="操作者"><p class="text-sm text-muted">{{ detail.actor_id ?? '离线操作' }}</p></UPageCard>
            <UPageCard title="对象"><p class="text-sm text-muted">{{ detail.target_type }} / {{ detail.target_id ?? '无' }}</p></UPageCard>
            <UPageCard title="请求 ID"><code class="text-sm">{{ detail.request_id }}</code></UPageCard>
          </div>
          <UPageCard title="理由"><p class="text-sm text-muted">{{ detail.reason }}</p></UPageCard>
          <UPageCard title="脱敏详情">
            <pre class="overflow-x-auto rounded-lg bg-neutral-950/95 p-4 text-xs text-neutral-100">{{ JSON.stringify(detail.detail_json, null, 2) }}</pre>
          </UPageCard>
        </div>
      </template>
    </USlideover>
  </div>
</template>
