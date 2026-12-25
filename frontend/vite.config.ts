import { defineConfig, loadEnv } from 'vite'
import vue from '@vitejs/plugin-vue'
import ui from '@nuxt/ui/vite'

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), 'API_')
  const proxy = { '^/api/v1(?:/|\\?|$)': { target: env.API_PROXY_TARGET || 'http://127.0.0.1:8000' } }
  return { plugins: [vue(), ui()], server: { proxy }, preview: { proxy } }
})
