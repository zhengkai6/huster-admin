import { computed, ref, watch, type Ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import type { CommandPaletteGroup, CommandPaletteItem, NavigationMenuItem } from '@nuxt/ui'

export type AdminSection = 'home' | 'admins' | 'audit' | 'members' | 'events' | 'imports'
export type MemberSubsection = 'profile' | 'branches' | 'types'

export const memberSubsectionItems = [
  { key: 'profile', label: '会员档案', icon: 'i-lucide-contact-round', to: '/admin/members', description: '会员看板、筛选条件与档案列表。', exact: true },
  { key: 'branches', label: '分会管理', icon: 'i-lucide-folder-tree', to: '/admin/members/branches', description: '维护分会名称、联系人、备注与启停状态。' },
  { key: 'types', label: '会员类型', icon: 'i-lucide-badge-check', to: '/admin/members/types', description: '维护会员类型字典、排序与启停状态。' }
] as const satisfies ReadonlyArray<{
  key: MemberSubsection
  label: string
  icon: string
  to: string
  description: string
  exact?: boolean
}>

export interface DashboardLink extends NavigationMenuItem {
  key: AdminSection | MemberSubsection | `members:${MemberSubsection}` | `external:${string}`
  stage?: string
  superOnly?: boolean
  children?: DashboardLink[]
}

const isSearchOpen = ref(false)
const isSidebarOpen = ref(true)
const initialized = ref(false)
const storageKey = 'aems-dashboard-sidebar-collapsed'

function isDesktop() {
  return typeof window !== 'undefined' && window.matchMedia('(min-width: 64rem)').matches
}

function loadSidebarPreference() {
  if (initialized.value || typeof window === 'undefined') return
  initialized.value = true
  isSidebarOpen.value = window.localStorage.getItem(storageKey) !== 'true'
}

function persistSidebarPreference() {
  if (typeof window === 'undefined' || !isDesktop()) return
  window.localStorage.setItem(storageKey, String(!isSidebarOpen.value))
}

function memberSubsectionFromRoute(value: unknown): MemberSubsection {
  return value === 'branches' || value === 'types' ? value : 'profile'
}

export function useDashboard(section: Ref<AdminSection>, isSuper: Ref<boolean>) {
  const route = useRoute()
  const router = useRouter()
  const currentMemberSubsection = computed(() => memberSubsectionFromRoute(
    Array.isArray(route.params.subsection) ? route.params.subsection[0] : route.params.subsection
  ))

  loadSidebarPreference()

  const primaryLinks = computed<DashboardLink[]>(() => {
    const memberChildren: DashboardLink[] = memberSubsectionItems.map(item => ({
      key: `members:${item.key}`,
      label: item.label,
      icon: item.icon,
      to: item.to,
      exact: item.key === 'profile'
    }))
    const items: DashboardLink[] = [
      { key: 'home', label: '工作台', icon: 'i-lucide-house', to: '/admin', exact: true, stage: '03' },
      { key: 'admins', label: '管理员账号', icon: 'i-lucide-users-round', to: '/admin/admins', stage: '02', superOnly: true },
      { key: 'audit', label: '审计日志', icon: 'i-lucide-logs', to: '/admin/audit', stage: '02', superOnly: true },
      {
        key: 'members',
        label: '会员中心',
        to: '/admin/members',
        icon: 'i-lucide-settings-2',
        defaultOpen: section.value === 'members',
        type: 'trigger',
        stage: '03',
        children: memberChildren
      },
      { key: 'events', label: '活动中心', icon: 'i-lucide-calendar-range', to: '/admin/events', stage: '07' },
      { key: 'imports', label: '导入中心', icon: 'i-lucide-sheet', to: '/admin/imports', stage: '05' }
    ]
    return items.filter(item => !item.superOnly || isSuper.value)
  })

  const secondaryLinks = computed<DashboardLink[]>(() => [
    {
      key: 'external:demo',
      label: '模板演示',
      icon: 'i-lucide-external-link',
      to: 'https://dashboard-template.nuxt.dev/',
      target: '_blank'
    },
    {
      key: 'external:ui-step',
      label: '02-UI 步骤',
      icon: 'i-lucide-layout-panel-top',
      to: '/admin/home'
    }
  ])

  const commandGroups = computed<CommandPaletteGroup<CommandPaletteItem>[]>(() => [{
    id: 'pages',
    label: '页面',
    items: primaryLinks.value.flatMap(item => {
      const parent = item.to ? [{
        id: String(item.key),
        label: String(item.label),
        icon: item.icon,
        suffix: item.stage,
        onSelect: () => router.push(String(item.to))
      }] : []
      const children = item.children?.map(child => ({
        id: String(child.key),
        label: `${String(item.label)} / ${String(child.label)}`,
        icon: child.icon,
        suffix: item.stage,
        onSelect: () => router.push(String(child.to))
      })) ?? []
      return [...parent, ...children]
    })
  }, {
    id: 'links',
    label: '参考',
    items: [{
      id: 'demo',
      label: '查看 Nuxt Dashboard 演示',
      icon: 'i-lucide-monitor-play',
      onSelect: () => window.open('https://dashboard-template.nuxt.dev/', '_blank', 'noopener')
    }, {
      id: 'source',
      label: '查看本页路由',
      icon: 'i-lucide-route',
      suffix: route.fullPath
    }]
  }])

  watch(isSidebarOpen, persistSidebarPreference)

  watch(() => route.fullPath, () => {
    if (!isDesktop()) isSidebarOpen.value = false
  })

  function navigate(link: DashboardLink) {
    if (!link.to) return
    if (typeof link.to === 'string' && /^https?:\/\//.test(link.to)) {
      window.open(link.to, link.target === '_blank' ? '_blank' : '_self', link.target === '_blank' ? 'noopener' : undefined)
      return
    }
    router.push(String(link.to))
  }

  return {
    isSearchOpen,
    isSidebarOpen,
    currentMemberSubsection,
    primaryLinks,
    secondaryLinks,
    commandGroups,
    navigate
  }
}
