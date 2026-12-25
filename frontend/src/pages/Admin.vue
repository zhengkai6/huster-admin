<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { adminApi, type Session } from '../admin-api'
import { ApiError, getStatus } from '../api'
import { passwordRule, validPassword, usernameRule, validUsername } from '../account-rules'
import AppNavbar from '../components/AppNavbar.vue'
import AppSearch from '../components/AppSearch.vue'
import AppSidebar from '../components/AppSidebar.vue'
import DashboardHome from '../components/DashboardHome.vue'
import EventCenter from '../components/EventCenter.vue'
import ImportCenter from '../components/ImportCenter.vue'
import ManagerPanel from '../components/ManagerPanel.vue'
import MemberCenter from '../components/MemberCenter.vue'
import RequestError from '../components/RequestError.vue'
import { memberSubsectionItems, useDashboard, type AdminSection, type MemberSubsection } from '../use-dashboard'

interface NavItem {
  key: AdminSection
  label: string
  description: string
  stage: string
  superOnly?: boolean
}

const items: NavItem[] = [
  { key: 'home', label: '工作台', description: '统一后台入口、状态和模块导航。', stage: '03' },
  { key: 'admins', label: '管理员账号', description: '超管维护助理账号。', stage: '02', superOnly: true },
  { key: 'audit', label: '审计日志', description: '只读查看脱敏审计结果。', stage: '02', superOnly: true },
  { key: 'members', label: '会员中心', description: '会员档案、分会管理和会员类型子页面。', stage: '03' },
  { key: 'events', label: '活动中心', description: '活动列表与活动详情工作区。', stage: '07' },
  { key: 'imports', label: '导入中心', description: '模板下载、预检、确认与批次复盘。', stage: '05' }
]

const route = useRoute()
const router = useRouter()
const session = shallowRef<Session>()
const error = ref<ApiError>()
const statusError = ref<ApiError>()
const ready = ref(false)
const busy = ref(false)
const pending = ref(false)
const checking = ref(true)
const expired = ref(false)
const notice = ref('')
const name = ref('')
const password = ref('')
const next = ref('')
const confirmPassword = ref('')

function clearSecrets() { password.value = next.value = confirmPassword.value = '' }
function clearSession() {
  session.value = undefined
  expired.value = true
  clearSecrets()
  notice.value = '请重新登录。'
}

const api = adminApi(() => session.value, clearSession)

const visibleItems = computed(() => items.filter(item => !item.superOnly || session.value?.user.role === 'SUPER'))
const currentSection = computed<AdminSection>(() => {
  const raw = Array.isArray(route.params.section) ? route.params.section[0] : route.params.section
  if (typeof raw !== 'string' || raw.length === 0) return 'home'
  return items.some(item => item.key === raw) ? raw as AdminSection : 'home'
})
const currentItem = computed(() => items.find(item => item.key === currentSection.value) ?? items[0])
const currentMemberSubsection = computed<MemberSubsection>(() => {
  const raw = Array.isArray(route.params.subsection) ? route.params.subsection[0] : route.params.subsection
  return raw === 'branches' || raw === 'types' ? raw : 'profile'
})
const currentMemberItem = computed(() => memberSubsectionItems.find(item => item.key === currentMemberSubsection.value) ?? memberSubsectionItems[0])
const forbidden = computed(() => currentItem.value.superOnly && session.value?.user.role !== 'SUPER')
const dashboard = useDashboard(currentSection, computed(() => session.value?.user.role === 'SUPER'))
const currentTitle = computed(() => currentSection.value === 'members' ? '会员中心' : currentItem.value.label)
const currentDescription = computed(() => currentSection.value === 'members' ? currentMemberItem.value.description : currentItem.value.description)
const currentBreadcrumb = computed(() => currentSection.value === 'members'
  ? `工作台 / 会员中心 / ${currentMemberItem.value.label}`
  : `工作台 / ${currentItem.value.label}`)

async function refreshStatus() {
  busy.value = true
  statusError.value = undefined
  try { ready.value = (await getStatus(() => { expired.value = true })).ready }
  catch (e) { statusError.value = e instanceof ApiError ? e : new ApiError(500, 'UNKNOWN') }
  finally { busy.value = false }
}

async function submit(action: 'me' | 'login' | 'change' | 'logout') {
  if (pending.value) return
  pending.value = true
  error.value = undefined
  notice.value = ''
  try {
    if (action === 'me') {
      session.value = await api.me()
      await refreshStatus()
    }
    if (action === 'login') {
      if (!validUsername(name.value)) { notice.value = usernameRule; return }
      session.value = await api.login(name.value, password.value)
      await refreshStatus()
    }
    if (action === 'change') {
      if (!validPassword(next.value)) { notice.value = passwordRule; return }
      if (next.value !== confirmPassword.value) { notice.value = '两次输入的新密码不一致。'; return }
      session.value = await api.change(password.value, next.value)
      notice.value = '密码已更新。'
      await refreshStatus()
    }
    if (action === 'logout') {
      await api.logout()
      clearSession()
      name.value = ''
      notice.value = '已退出登录。'
      await router.replace('/admin')
    }
    clearSecrets()
  } catch (e) {
    const failure = e instanceof ApiError ? e : new ApiError(500, 'UNKNOWN')
    if (action !== 'me' || failure.status !== 401) error.value = failure
    if (action === 'login' && failure.status === 401) notice.value = '登录失败，请检查用户名和密码。'
  } finally {
    checking.value = false
    pending.value = false
  }
}

function onKeydown(event: KeyboardEvent) {
  if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
    event.preventDefault()
    dashboard.isSearchOpen.value = !dashboard.isSearchOpen.value
  }
}

onMounted(() => {
  void submit('me')
  window.addEventListener('keydown', onKeydown)
})

onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKeydown)
})
</script>

<template>
  <section>
    <div v-if="checking" class="flex min-h-svh items-center justify-center bg-muted/30 px-4">
      <UPageCard title="正在读取当前会话" description="如果会话已失效，系统会自动回到登录层。" class="w-full max-w-xl">
        <template #leading>
          <div class="flex size-10 items-center justify-center rounded-full bg-primary/10 text-primary">
            <UIcon name="i-lucide-loader-circle" class="size-5 animate-spin" />
          </div>
        </template>
      </UPageCard>
    </div>

    <div v-else-if="!session" class="flex min-h-svh items-center justify-center bg-[radial-gradient(circle_at_top,#dcfce7_0,#f8fafc_52%)] px-4 py-10">
      <UPageCard title="活动运营管理后台" description="基于 nuxt-ui-templates/dashboard 模版升级现有后台 UI，后续业务模块都会落在这一套工作台壳中。" class="w-full max-w-xl">
        <template #leading>
          <div class="flex size-12 items-center justify-center rounded-2xl bg-primary/10 text-primary">
            <UIcon name="i-lucide-layout-dashboard" class="size-6" />
          </div>
        </template>
        <template #footer>
          <form class="flex flex-col gap-4" @submit.prevent="submit('login')">
            <UFormField label="用户名" :help="usernameRule">
              <UInput v-model="name" autocomplete="username" icon="i-lucide-user-round" />
            </UFormField>
            <UFormField label="密码">
              <UInput v-model="password" type="password" autocomplete="current-password" icon="i-lucide-lock-keyhole" />
            </UFormField>
            <div class="flex items-center justify-between gap-3">
              <div class="text-sm text-muted">步骤 06 已通过，当前进入步骤 07 活动抽奖实施阶段。</div>
              <UButton type="submit" icon="i-lucide-log-in" :loading="pending">登录</UButton>
            </div>
          </form>
        </template>
        <UAlert
          v-if="notice"
          color="neutral"
          variant="subtle"
          icon="i-lucide-info"
          class="mt-4"
          :description="notice"
        />
        <RequestError v-if="error" :error="error" />
      </UPageCard>
    </div>

    <div v-else-if="session.user.must_change_password" class="flex min-h-svh items-center justify-center bg-muted/30 px-4 py-10">
      <UPageCard title="首次登录必须先修改密码" description="改密完成后，系统会换发新的会话和 CSRF 令牌，再进入后台工作台。" class="w-full max-w-xl">
        <template #leading>
          <div class="flex size-12 items-center justify-center rounded-2xl bg-warning/10 text-warning">
            <UIcon name="i-lucide-key-round" class="size-6" />
          </div>
        </template>
        <template #footer>
          <form class="flex flex-col gap-4" @submit.prevent="submit('change')">
            <UFormField label="当前密码">
              <UInput v-model="password" type="password" autocomplete="current-password" icon="i-lucide-lock-keyhole" />
            </UFormField>
            <UFormField label="新密码" :help="passwordRule">
              <UInput v-model="next" type="password" autocomplete="new-password" icon="i-lucide-badge-plus" />
            </UFormField>
            <UFormField label="确认新密码">
              <UInput v-model="confirmPassword" type="password" autocomplete="new-password" icon="i-lucide-check-check" />
            </UFormField>
            <div class="flex flex-wrap items-center justify-between gap-3">
              <UButton type="submit" icon="i-lucide-check" :loading="pending">修改密码</UButton>
              <UButton color="neutral" variant="outline" :loading="pending" @click="submit('logout')">退出登录</UButton>
            </div>
          </form>
        </template>
        <UAlert
          v-if="notice"
          color="neutral"
          variant="subtle"
          icon="i-lucide-info"
          class="mt-4"
          :description="notice"
        />
        <RequestError v-if="error" :error="error" />
      </UPageCard>
    </div>

    <div v-else class="flex h-svh overflow-hidden bg-default">
      <AppSidebar :section="currentSection" :session="session" :pending="pending" @logout="submit('logout')" />

      <div class="flex min-w-0 flex-1 flex-col">
        <AppNavbar :section="currentSection" :is-super="session.user.role === 'SUPER'" :title="currentTitle">
          <template #right>
            <UBadge color="neutral" variant="subtle" :label="currentItem.stage" />
            <UBadge :color="ready ? 'success' : 'warning'" variant="subtle" :label="ready ? 'API 已就绪' : 'API 未就绪'" />
            <UButton icon="i-lucide-refresh-cw" color="neutral" variant="ghost" :loading="busy" @click="refreshStatus" />
          </template>
        </AppNavbar>

        <div class="flex min-h-12 items-center gap-3 overflow-x-auto border-b border-default px-4 py-3 sm:px-6">
          <UBadge color="primary" variant="subtle" :label="currentItem.stage" />
          <span class="text-sm font-medium text-highlighted">{{ currentBreadcrumb }}</span>
          <USeparator orientation="vertical" class="h-4" />
          <span class="text-sm text-muted">{{ currentDescription }}</span>
          <div class="ms-auto flex items-center gap-2 text-xs text-muted">
            <UKbd value="meta" />
            <UKbd value="k" />
            <span>打开搜索</span>
          </div>
        </div>

        <div class="flex-1 overflow-y-auto p-4 sm:p-6">
          <DashboardHome
            v-if="currentSection === 'home'"
            :session="session"
            :ready="ready"
            :busy="busy"
            :error="statusError"
            :expired="expired"
            @refresh="refreshStatus"
          />
          <div v-else-if="forbidden" class="flex flex-col gap-4">
            <UPageCard title="此页面仅限超级管理员访问" description="助理账号仍处于同一后台壳中，但不会显示账号与审计菜单，直访此页也不能操作数据。">
              <template #leading>
                <div class="flex size-10 items-center justify-center rounded-full bg-warning/10 text-warning">
                  <UIcon name="i-lucide-shield-alert" class="size-5" />
                </div>
              </template>
            </UPageCard>
          </div>
          <ManagerPanel
            v-else-if="currentSection === 'admins' || currentSection === 'audit'"
            :key="currentSection"
            :section="currentSection === 'audit' ? 'audit' : 'admins'"
            :api="api"
          />
          <MemberCenter
            v-else-if="currentSection === 'members'"
            :api="api"
            :page="currentMemberSubsection"
          />
          <EventCenter
            v-else-if="currentSection === 'events'"
            :api="api"
            :is-super="session.user.role === 'SUPER'"
          />
          <ImportCenter
            v-else
            :api="api"
          />
        </div>
      </div>

      <AppSearch :section="currentSection" :is-super="session.user.role === 'SUPER'" />
    </div>
  </section>
</template>
