import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig({
  base: process.env.GITHUB_ACTIONS ? '/spatial-asset-hub/' : '/',
  define: { __STATIC_SANDBOX__: JSON.stringify(Boolean(process.env.GITHUB_ACTIONS)) },
  plugins: [vue()],
  server: {
    port: 5173,
    proxy: {
      '/assets': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
  test: {
    environment: 'jsdom',
    globals: true,
    include: ['tests/**/*.spec.ts'],
  },
})
