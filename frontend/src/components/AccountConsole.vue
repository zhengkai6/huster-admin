<script setup lang="ts">
import { onMounted, ref, shallowRef } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { adminApi, type Session } from '../admin-api'
import { ApiError } from '../api'
import { passwordRule, validPassword, usernameRule, validUsername } from '../account-rules'
import ManagerPanel from './ManagerPanel.vue'
import RequestError from './RequestError.vue'

const route = useRoute(), router = useRouter()
const session = shallowRef<Session>(), error = ref<ApiError>()
const pending = ref(false), checking = ref(true), notice = ref('')
const name = ref(''), password = ref(''), next = ref(''), confirmPassword = ref('')
function clearSecrets() { password.value = next.value = confirmPassword.value = '' }
function clearSession() { session.value = undefined; clearSecrets(); notice.value = '请重新登录。' }
const api = adminApi(() => session.value, clearSession)

async function submit(action: 'me' | 'login' | 'change' | 'logout') {
  if (pending.value) return
  pending.value = true; error.value = undefined; notice.value = ''
  try {
    if (action === 'me') session.value = await api.me()
    if (action === 'login') {
      if (!validUsername(name.value)) { notice.value = usernameRule; return }
      session.value = await api.login(name.value, password.value)
    }
    if (action === 'change') {
      if (!validPassword(next.value)) { notice.value = passwordRule; return }
      if (next.value !== confirmPassword.value) { notice.value = '两次输入的新密码不一致。'; return }
      session.value = await api.change(password.value, next.value)
      notice.value = '密码已更新。'
    }
    if (action === 'logout') {
      await api.logout(); clearSession(); name.value = ''; notice.value = '已退出登录。'; await router.replace('/admin')
    }
    clearSecrets()
  } catch (e) {
    const failure = e instanceof ApiError ? e : new ApiError(500, 'UNKNOWN')
    if (action !== 'me' || failure.status !== 401) error.value = failure
    if (action === 'login' && failure.status === 401) notice.value = '登录失败，请检查用户名和密码。'
  } finally { checking.value = pending.value = false }
}
onMounted(() => submit('me'))
</script>

<template>
  <UCard class="console mt-6">
    <p v-if="checking">正在读取会话…</p>
    <form v-else-if="!session" @submit.prevent="submit('login')">
      <h2>管理员登录</h2>
      <label>用户名<input v-model="name" autocomplete="username" required></label>
      <label>密码<input v-model="password" type="password" autocomplete="current-password" required></label>
      <UButton type="submit" :disabled="pending">登录</UButton>
    </form>
    <template v-else>
      <div class="actions"><strong>{{ session.user.username }}</strong><span>{{ session.user.role === 'SUPER' ? '超级管理员' : '助理' }}</span>
        <UButton variant="outline" :disabled="pending" @click="submit('logout')">退出登录</UButton>
      </div>
      <form v-if="session.user.must_change_password" @submit.prevent="submit('change')">
        <h2>首次登录必须修改密码</h2>
        <label>当前密码<input v-model="password" type="password" autocomplete="current-password" required></label>
        <label>新密码<input v-model="next" type="password" autocomplete="new-password" required></label>
        <small>{{ passwordRule }}</small>
        <label>确认新密码<input v-model="confirmPassword" type="password" autocomplete="new-password" required></label>
        <UButton type="submit" :disabled="pending">修改密码</UButton>
      </form>
      <template v-else>
        <nav class="actions" aria-label="后台导航"><RouterLink to="/admin">工作台</RouterLink>
          <template v-if="session.user.role === 'SUPER'"><RouterLink to="/admin/admins">助理维护</RouterLink><RouterLink to="/admin/audit">审计查询</RouterLink></template>
        </nav>
        <p v-if="!route.params.section">已进入工作台。</p>
        <p v-else-if="session.user.role !== 'SUPER'" role="alert">此页面仅限超级管理员访问。</p>
        <ManagerPanel v-else-if="!pending" :key="String(route.params.section)" :section="route.params.section === 'audit' ? 'audit' : 'admins'" :api="api" />
      </template>
    </template>
    <p v-if="notice" role="status">{{ notice }}</p>
    <RequestError v-if="error" :error="error" />
  </UCard>
</template>
