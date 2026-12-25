import { createApp } from 'vue'
import { createRouter, createWebHistory } from 'vue-router'
import ui from '@nuxt/ui/vue-plugin'
import App from './App.vue'
import './style.css'

const router = createRouter({ history: createWebHistory(), routes: [
  { path: '/', redirect: '/admin' },
  { path: '/admin/:section?/:subsection?', component: () => import('./pages/Admin.vue') },
  { path: '/s/:token', component: () => import('./pages/Checkin.vue') },
  { path: '/screen/:toolId', component: () => import('./pages/Screen.vue') },
  { path: '/:pathMatch(.*)*', component: () => import('./pages/NotFound.vue') }
] })
createApp(App).use(router).use(ui).mount('#app')
